import asyncio
import json
from contextlib import contextmanager

import httpx

from engine.api import create_app
from engine.bootstrap import load


@contextmanager
def asgi_client(app):
    """Exercise the real ASGI stack without opening network sockets.

    Poll the request task so restricted environments that deny socketpair writes
    still allow asyncio to process thread-completion callbacks. Bound each request.
    """

    class Client:
        def request(self, method, url, **kwargs):
            async def call():
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app), base_url="http://test"
                ) as client:
                    task = asyncio.create_task(client.request(method, url, **kwargs))
                    try:
                        for _ in range(1000):
                            if task.done():
                                return task.result()
                            await asyncio.sleep(0.01)
                        raise TimeoutError("ASGI request did not complete within 10 seconds")
                    finally:
                        if not task.done():
                            task.cancel()

            return asyncio.run(call())

        def get(self, url):
            return self.request("GET", url)

        def post(self, url, **kwargs):
            return self.request("POST", url, **kwargs)

    yield Client()


def test_api_contract(repo):
    with asgi_client(create_app(repo.path)) as client:
        base = "/tenants/demo"
        url = f"{base}/ingest/forge"
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get(f"{base}/athletes").json()[0]["athlete"] == "athlete-01"
        assert (
            client.get(f"{base}/athletes/athlete-01/sessions").json()[0]["session"] == "session-01"
        )
        session = f"{base}/sessions/session-01"
        assert client.get(session).status_code == 200
        assert client.get(f"{base}/athletes/athlete-01").status_code == 200
        payload = load("forge")[0]
        body = {"delivery": "d1", "payload": payload}
        accepted = client.post(url, json=body)
        assert accepted.status_code == 201
        assert accepted.json()["status"] == "accepted"
        assert client.post(url, json=body).status_code == 200
        assert client.get(f"{session}/summary").json()["volume_load_kg_reps"] == 800
        assert len(client.get(f"{session}/measurements").json()) == 3
        assert client.get(f"{session}/records").json()[0]["source"]["revision"] == 1
        assert len(client.get(f"{base}/records/forge/set-1/revisions").json()) == 1
        payload["reps"]["value"] = 5
        conflict = client.post(url, json=body)
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "delivery_content_conflict"
        assert conflict.json()["outcome"]["status"] == "conflict"
        assert client.post(url, json={"delivery": "d2", "payload": payload}).status_code == 409
        payload["lifter"] = "unknown"
        assert client.post(url, json={"delivery": "d3", "payload": payload}).status_code == 202
        rejected = client.post(url, json={"delivery": "d4", "payload": {}})
        assert rejected.status_code == 422
        assert rejected.json()["outcome"]["status"] == "rejected"
        assert len(client.get(f"{base}/audit?reviews=true").json()) == 4
        page = client.get(f"{base}/audit?limit=1").json()
        assert len(page) == 1
        assert client.get(f"{base}/audit?after={page[0]['id']}").json()[0]["id"] > page[0]["id"]
        assert client.get("/tenants/other/sessions/session-01/summary").status_code == 404
        assert client.get("/openapi.json").status_code == 200


def test_api_bounds_and_errors(repo):
    with asgi_client(create_app(repo.path)) as client:
        url = "/tenants/demo/ingest/forge"
        assert client.post(url, json={"delivery": "x" * 101, "payload": {}}).status_code == 422
        assert (
            client.post(url, json={"delivery": "d1", "payload": {"x": "a" * 41000}}).status_code
            == 413
        )
        assert (
            client.post(url, json={"delivery": "d1", "payload": {"x": "a" * 33000}}).status_code
            == 413
        )
        assert (
            client.post(url, content="{", headers={"Content-Type": "application/json"}).status_code
            == 422
        )
        body = json.dumps({"delivery": "d1", "payload": {"x": float("nan")}})
        assert (
            client.post(url, content=body, headers={"Content-Type": "application/json"}).status_code
            == 400
        )
        assert (
            client.post(
                "/tenants/demo/ingest/unknown", json={"delivery": "d1", "payload": {}}
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/tenants/unknown/ingest/forge", json={"delivery": "d1", "payload": {}}
            ).status_code
            == 404
        )
        assert client.get("/tenants/demo/audit?limit=501").status_code == 422
        assert repo.audit("demo") == []


def test_api_storage_failure(repo):
    with repo.connection(write=True) as db:
        db.execute(
            "CREATE TRIGGER fail_audit BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT,'fault'); END"
        )
    with asgi_client(create_app(repo.path)) as client:
        response = client.post(
            "/tenants/demo/ingest/forge", json={"delivery": "d1", "payload": load("forge")[0]}
        )
        assert response.status_code == 503
        assert response.json()["code"] == "storage_unavailable"
        assert client.get("/tenants/demo/sessions/session-01/measurements").json() == []

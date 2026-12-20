# Verification record

Local verification performed 2026-12-19 on Linux, Python 3.14.4. No provider APIs or athlete data were used.

| Check | Result |
|---|---|
| `make check` — Ruff lint | Passed |
| `make check` — Ruff formatting | Passed, all 15 Python files formatted |
| `make check` — `python -m compileall -q engine tests` | Passed |
| `make check` — `python -m pytest` | **45 passed, 0 failed, 0 skipped** |
| `make demo` | Passed, all calculated stages and identical reconciliation/reopen results; independent runs produced byte-identical JSON |
| `make run` | Bootstrap, Uvicorn startup and shutdown observed; loopback client blocked by sandbox |
| Fresh `make install` | Blocked by package-index connectivity in sandbox |
| GitHub Actions | [Run #1](https://github.com/vantablade-ai/performance-data-reliability-engine/actions/runs/50556400085) passed on Python 3.11, 3.12, 3.13 and 3.14; fresh install, make check and make demo succeeded in every job |

Test suite breakdown: 20 adapter tests, four analytics tests, three API tests, 18 reliability tests. The reliability suite injects a SQLite trigger failure at audit insertion after revision and current-pointer writes, verifies a complete rollback and successfully retries. It also races identical and differently versioned deliveries across eight threads, tests immutable history and rebuilds pointers from persisted history. API tests execute the real FastAPI ASGI application through `httpx.ASGITransport` without a socket listener. A short polling loop in the test harness supports restricted environments that deny the socketpair write used to wake asyncio on worker completion. A standalone socketpair send returned `PermissionError: [Errno 1] Operation not permitted` when investigating a hanging Starlette TestClient. Assertions are against actual responses and persisted state.

Runtime versions used locally: FastAPI 0.162.0, Pydantic 2.14.1, Uvicorn 0.54.0, pytest 8.4.2, Ruff 0.17.3, HTTPX 0.28.1, Starlette 1.10.0, AnyIO 4.15.1. The original `make install` failed resolving the package index (`Name or service not known`). A second fresh environment attempt with `PIP_RETRIES=0 PIP_NO_CACHE_DIR=1 make install VENV=.venv/fresh-install-check` failed with `No matching distribution found for fastapi==0.162.0` because the index was unavailable. Local copies of already-installed third-party packages and Ruff were placed inside the ignored `.venv` to run verification, with no modification to siblings. The repository does not depend on those sibling paths.

For clean installation from an environment with package-index access, run:

```sh
make install
make check
make demo
make run
```

Equivalent dependency command if a Python 3.11+ virtual environment already exists:

```sh
.venv/bin/python -m pip install -r requirements-dev.txt
```

[Actual demonstration output](demo-output.json) is generated with `make -s demo > docs/demo-output.json`. The calculation transitions from 2,400 kg-reps to 2,200 after correction and 1,600 after deletion. Replaying or receiving stale records does not reverse the state. The report includes current summary, quality, full source revision history and exact provenance.

`DATABASE_PATH=.venv/run-smoke.db timeout 5 make run` successfully seeded the database and started Uvicorn on port 8000, then shut down on the intentional timeout. A separate loopback client smoke test on port 8765 was blocked by `PermissionError: [Errno 1] Operation not permitted` during TCP socket creation.

## Remote verification

[GitHub Actions run #1](https://github.com/vantablade-ai/performance-data-reliability-engine/actions/runs/50556400085) completed successfully for implementation commit `f3fec94fa7c8fd745ec7f2263b8697f3765d1c91`. Each Python 3.11–3.14 matrix job completed `make install`, `make check` and `make demo`. The Python 3.14 job log explicitly recorded 45 passed, zero skipped (one warning). The remote runs resolve the clean-install and CI verification gaps; the local sandbox results above are preserved as historical evidence.

Remaining verification: a live loopback Uvicorn HTTP request outside the network-restricted sandbox. This is distinct from the passed offline engine and in-memory ASGI contract verification. Production performance, scientific validity and real provider compatibility are outside the scope of this implementation.

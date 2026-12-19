"""Explicit local configuration, never inferred from an incoming provider record."""

import json
import os
from pathlib import Path

from engine.models import Athlete, ProviderIdentity, TrainingSession
from engine.repository import Repository

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / f"{name}.json").read_text())


def seed(repository, tenant=None):
    config = load("config")
    t = tenant or config["tenant"]
    athlete = Athlete(tenant=t, athlete=config["athlete"], name=config["name"])
    session = TrainingSession(
        tenant=t, session=config["session"], athlete=athlete.athlete, label=config["label"]
    )
    with repository.connection(write=True) as db:
        db.execute("INSERT OR IGNORE INTO tenants VALUES(?)", (t,))
        db.execute(
            "INSERT OR IGNORE INTO athletes VALUES(?,?,?)", (t, athlete.athlete, athlete.name)
        )
        db.execute(
            "INSERT OR IGNORE INTO sessions VALUES(?,?,?,?)",
            (t, session.session, athlete.athlete, session.label),
        )
        for provider, external_athlete, external_session in config["bindings"]:
            identity = ProviderIdentity(
                tenant=t,
                provider=provider,
                external_athlete=external_athlete,
                athlete=athlete.athlete,
            )
            db.execute(
                "INSERT OR IGNORE INTO identities VALUES(?,?,?,?)",
                (identity.tenant, identity.provider, identity.external_athlete, identity.athlete),
            )
            db.execute(
                "INSERT OR IGNORE INTO session_bindings VALUES(?,?,?,?)",
                (t, provider, external_session, session.session),
            )
        for metric, provider, device, protocol in config["authorities"]:
            db.execute(
                "INSERT OR IGNORE INTO authorities VALUES(?,?,?,?,?,?)",
                (t, session.session, metric, provider, device, protocol),
            )


if __name__ == "__main__":
    seed(Repository(os.getenv("DATABASE_PATH", "performance.db")))
    print("Seeded synthetic demo athlete, session, provider mappings and metric authorities.")

"""Sign-in and reviews kept in the database. Uses made-up keys and an in-memory store, never the real project."""

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import HTTPException
from fastapi.testclient import TestClient

import backend.auth as auth
import backend.main as be
from backend.decisions import decided
from backend.orchestration.audit import AuditLog

ISSUER = "https://auth.test"
KEY = Ed25519PrivateKey.generate()
OLD_RUN, RUN = "20260101-000000-aaaaaa", "20260102-000000-bbbbbb"
REPORT = {"escalations": [{"escalation_id": "E-01"}]}


def token(sub="ann", key=KEY, **changes):
    now = int(time.time())
    claims = {
        "sub": sub, "iss": ISSUER, "aud": ISSUER, "iat": now, "exp": now + 900, "role": "authenticated", **changes,
    }  # fmt: skip
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="EdDSA")


def as_user(name):
    return {"Authorization": f"Bearer {token(name)}"}


class MemoryStore:
    def __init__(self):
        self.runs, self.steps, self.made = {}, {}, {}

    def create(self, run_id, owner):
        self.runs[run_id] = {"owner": owner, "state": "running", "error": None, "report": None}

    def recorder(self, run_id):
        return self.steps.setdefault(run_id, []).append

    def finish(self, run_id, state, error, report):
        self.runs[run_id].update(state=state, error=error, report=report)

    def exists(self, run_id):
        return run_id in self.runs

    def known(self, run_ids):
        return set(run_ids) & set(self.runs)

    def get(self, run_id, owner):
        run = self.runs.get(run_id)
        return run if run and run["owner"] == owner else None

    def progress(self, run_id):
        return self.steps.get(run_id, [])

    def decisions(self, run_id):
        return self.made.get(run_id, {})

    def decide(self, run_id, item, given):
        mine = self.made.setdefault(run_id, {})
        mine[item] = decided(mine.get(item), item, given)
        return mine[item]

    def list_for(self, owner):
        return [{"run_id": k, "state": v["state"]} for k, v in self.runs.items() if v["owner"] == owner]


@pytest.fixture()
def signing(monkeypatch):
    monkeypatch.setenv("NEON_AUTH_BASE_URL", ISSUER + "/db/auth")
    monkeypatch.setenv("NEON_AUTH_JWKS_URL", ISSUER + "/jwks")

    class Keys:
        def get_signing_key_from_jwt(self, _):
            return KEY.public_key()

    monkeypatch.setattr(auth, "_keys", lambda url: Keys())


@pytest.fixture()
def neon(signing, tmp_path, monkeypatch):
    store = MemoryStore()
    monkeypatch.setattr(be, "_store", lambda: store)
    monkeypatch.setattr(be, "_runs_dir", lambda: tmp_path)
    be._running.clear()
    return TestClient(be.app), store, tmp_path


@pytest.mark.parametrize(
    "bad",
    [
        "", "Bearer ", "Bearer junk", f"Basic {token()}",
        f"Bearer {token(exp=int(time.time()) - 60)}",
        f"Bearer {token(iss='https://evil.test')}",
        f"Bearer {token(aud='https://evil.test')}",
        f"Bearer {token(key=Ed25519PrivateKey.generate())}",
        f"Bearer {token(role='anonymous')}",
        f"Bearer {token(role=None)}",
        f"Bearer {token(banned=True)}",
        f"Bearer {token(exp=None)}",
    ],
)  # fmt: skip
def test_only_a_real_current_sign_in_is_accepted(signing, bad) -> None:
    with pytest.raises(HTTPException) as e:
        auth.current_user(bad)
    assert e.value.status_code == 401


def test_a_good_token_names_the_user_and_no_neon_means_no_sign_in(signing, monkeypatch) -> None:
    assert auth.current_user(f"Bearer {token('ann')}") == auth.User("ann")
    monkeypatch.setenv("NEON_AUTH_BASE_URL", "")
    assert auth.current_user("") is None


def test_every_call_about_runs_needs_a_sign_in_but_samples_do_not(neon) -> None:
    client, _, _ = neon
    calls = [
        client.get("/api/runs"),
        client.get(f"/api/runs/{RUN}"),
        client.post(f"/api/runs/{RUN}/live"),
        client.post("/api/runs", files={"file": ("d.md", b"x")}),
        client.put(f"/api/runs/{RUN}/decisions/E-01", json={"outcome": "confirmed"}),
    ]
    assert [c.status_code for c in calls] == [401] * 5
    assert client.get("/api/samples/edge_harborpoint/report").status_code == 200
    assert client.get("/api/policy").status_code == 200


def test_nobody_reads_or_changes_another_persons_run(neon) -> None:
    client, store, folder = neon
    store.create(RUN, "ann")
    store.finish(RUN, "done", None, REPORT)
    (folder / RUN).mkdir()  # the files are on this computer too, and must not be a way round
    (folder / RUN / "report.json").write_text('{"escalations": [{"escalation_id": "E-01"}]}')
    path, choice = f"/api/runs/{RUN}/decisions/E-01", {"outcome": "confirmed"}
    assert client.get(f"/api/runs/{RUN}", headers=as_user("bob")).status_code == 404
    assert client.put(path, json=choice, headers=as_user("bob")).status_code == 404
    assert client.get("/api/runs", headers=as_user("bob")).json() == []
    assert client.put(path, json=choice, headers=as_user("ann")).status_code == 200
    again = client.put(path, json={"outcome": "cleared", "note": "seen"}, headers=as_user("ann")).json()
    assert [h["outcome"] for h in again["history"]] == ["confirmed"]
    seen = client.get(f"/api/runs/{RUN}", headers=as_user("ann")).json()
    assert seen["report"] == REPORT and seen["decisions"]["E-01"]["outcome"] == "cleared"


def test_runs_from_before_neon_still_open_here_but_not_on_vercel(neon, monkeypatch) -> None:
    client, _, folder = neon
    (folder / OLD_RUN).mkdir()
    (folder / OLD_RUN / "report.json").write_text('{"escalations": []}')
    ann = as_user("ann")
    assert [r["run_id"] for r in client.get("/api/runs", headers=ann).json()] == [OLD_RUN]
    assert client.get(f"/api/runs/{OLD_RUN}", headers=ann).status_code == 200
    monkeypatch.setenv("VERCEL", "1")
    assert client.get("/api/runs", headers=ann).json() == []
    assert client.get(f"/api/runs/{OLD_RUN}", headers=ann).status_code == 404


def test_a_review_is_saved_step_by_step_for_the_person_who_started_it(neon, monkeypatch) -> None:
    client, store, _ = neon

    def fake(doc, folder, run_id, settings, policy_path, fail_inject, on_step=None):
        AuditLog(folder / "audit_log.jsonl", on_line=on_step).write(node="ingestion", status="ok")
        (folder / "report.json").write_text('{"escalations": []}')

    monkeypatch.setattr(be, "review_file", fake)
    ann = as_user("ann")
    run_id = client.post("/api/runs", files={"file": ("d.md", b"deal")}, headers=ann).json()["run_id"]
    for _ in range(100):
        run = client.get(f"/api/runs/{run_id}", headers=ann).json()
        if run["state"] != "running":
            break
        time.sleep(0.02)
    assert run["state"] == "done" and run["report"] == {"escalations": []}
    assert [p["node"] for p in run["progress"]] == ["ingestion"]
    assert store.runs[run_id]["owner"] == "ann"

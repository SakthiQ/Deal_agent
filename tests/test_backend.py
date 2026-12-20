"""Backend API: samples, uploads, a run with a scripted model, bad input."""

import time

import pytest
from fastapi.testclient import TestClient

import backend.main as be
from backend.config import Settings


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(be, "_runs_dir", lambda: tmp_path)
    be._running.clear()
    return TestClient(be.app)


def test_health_and_samples(client) -> None:
    assert client.get("/api/health").json()["status"] == "ok"
    names = {s["name"]: s["has_report"] for s in client.get("/api/samples").json()}
    assert names["edge_harborpoint"] and names["normal_northwind"]
    rep = client.get("/api/samples/edge_harborpoint/report").json()
    assert rep["executive_summary"]["recommendation"] == "decline"
    assert client.get("/api/samples/../x/report").status_code in (404, 422)
    assert client.get("/api/samples/nope/report").status_code == 404


def test_frontend_is_served_or_explains_the_build_step(client) -> None:
    r = client.get("/")
    assert r.status_code == 200
    built = (be.FRONTEND / "index.html").exists()
    assert ('id="root"' in r.text) if built else ("npm run build" in r.text)


def test_policy_lists_rule_titles(client) -> None:
    rules = client.get("/api/policy").json()
    assert len(rules) == 12 and rules[0]["id"] == "CR-01" and rules[0]["title"]


def test_rejects_wrong_file_type_and_unknown_node_and_unknown_run(client) -> None:
    assert client.post("/api/runs", files={"file": ("x.exe", b"abc")}).status_code == 400
    assert (
        client.post("/api/runs", files={"file": ("x.md", b"abc")}, data={"fail_inject": "nope"}).status_code
        == 400
    )
    assert client.get("/api/runs/not-a-run-id").status_code == 404
    assert client.get("/api/runs/20200101-000000-abcdef").status_code == 404


def test_an_uploaded_short_document_fails_fast_through_the_api(client, monkeypatch) -> None:
    monkeypatch.setattr(
        be, "get_settings", lambda: Settings(_env_file=None, DEAL_PROVIDER="gemini", GOOGLE_API_KEY="x")
    )  # type: ignore[arg-type]
    run_id = client.post("/api/runs", files={"file": ("../../evil.md", b"too short to review")}).json()[
        "run_id"
    ]
    for _ in range(100):
        st = client.get(f"/api/runs/{run_id}").json()
        if st["state"] != "running":
            break
        time.sleep(0.1)
    assert st["state"] == "done" and st["report"]["run"]["status"] == "failed"  # no model call was needed
    assert any(p["node"] == "ingestion" for p in st["progress"])
    assert [r["run_id"] for r in client.get("/api/runs").json()] == [run_id]

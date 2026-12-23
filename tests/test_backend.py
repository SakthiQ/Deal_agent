"""Backend API: samples, uploads, a run with a scripted model, bad input."""

import shutil
import time

import pytest
from fastapi.testclient import TestClient

import backend.main as be
from backend.config import Settings
from backend.domain.policy import load_policy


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


def test_on_vercel_reports_open_but_no_review_starts(client, tmp_path, monkeypatch) -> None:
    assert client.get("/api/health").json()["accepts_uploads"] is True
    monkeypatch.setenv("VERCEL", "1")
    assert client.get("/api/health").json()["accepts_uploads"] is False
    assert client.get("/api/samples/edge_harborpoint/report").status_code == 200
    r = client.post("/api/runs", files={"file": ("x.md", b"abc")})
    assert r.status_code == 503 and "saved reports only" in r.json()["detail"]
    assert not list(tmp_path.iterdir())  # its disk is not ours to write to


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


# ---- a rule set sent with the deal, uploads at the same time, and a person's decisions

RULES = """
rule_set: "Two rules"
version: "9.9"
rules:
  - {id: X-1, title: Short tenor, category: financial, type: threshold, check: deterministic,
     requires: [tenor_months], expression: "tenor_months <= 12", severity_if_fail: low}
"""


def _capture(monkeypatch):
    """Stand in for the review itself, so no model is called."""
    seen = []

    def fake(doc, folder, run_id, settings, policy_path, fail_inject, on_step=None):
        seen.append((doc.read_bytes(), load_policy(policy_path).version))

    monkeypatch.setattr(be, "review_file", fake)
    return seen


def _wait(client, run_id):
    for _ in range(100):
        st = client.get(f"/api/runs/{run_id}").json()
        if st["state"] != "running":
            return st
        time.sleep(0.02)
    raise AssertionError("still running")


def test_a_rule_set_sent_with_the_deal_is_the_one_used(client, monkeypatch) -> None:
    seen = _capture(monkeypatch)
    files = {"file": ("d.md", b"deal"), "rules": ("my.yaml", RULES.encode())}
    _wait(client, client.post("/api/runs", files=files).json()["run_id"])
    _wait(client, client.post("/api/runs", files={"file": ("d.md", b"other")}).json()["run_id"])
    assert [v for _, v in seen] == ["9.9", "1.0"]


@pytest.mark.parametrize(
    ("body", "says"),
    [
        (RULES.replace("[tenor_months]", "[tenor_weeks]"), "tenor_weeks"),
        (RULES.replace("severity_if_fail: low", "severity_if_fail: huge"), "severity_if_fail"),
        ("rules: [", "YAML"),
        ("just text", "not valid"),
    ],
)
def test_a_bad_rule_set_is_refused_with_the_reason_and_starts_nothing(
    client, monkeypatch, body, says
) -> None:
    seen = _capture(monkeypatch)
    r = client.post("/api/runs", files={"file": ("d.md", b"deal"), "rules": ("r.yaml", body.encode())})
    assert r.status_code == 400 and says in r.json()["detail"]
    assert seen == [] and client.get("/api/runs").json() == []


def test_the_same_file_sent_twice_at_once_gives_two_runs(client, monkeypatch) -> None:
    seen = _capture(monkeypatch)
    ids = [
        client.post("/api/runs", files={"file": ("d.md", b"same deal")}).json()["run_id"] for _ in range(2)
    ]
    for i in ids:
        _wait(client, i)
    assert len(set(ids)) == 2 and [d for d, _ in seen] == [b"same deal"] * 2


def _finished_run(tmp_path) -> str:
    run_id = "20260101-000000-abcdef"
    (tmp_path / run_id).mkdir()
    shutil.copy(be.SAMPLES / "edge_harborpoint" / "sample_output" / "report.json", tmp_path / run_id)
    return run_id


def test_a_decision_is_saved_beside_an_unchanged_report_with_its_history(client, tmp_path) -> None:
    run_id = _finished_run(tmp_path)
    before = (tmp_path / run_id / "report.json").read_bytes()
    url = f"/api/runs/{run_id}/decisions/E-01"
    assert client.put(url, json={"outcome": "confirmed"}).status_code == 200
    second = client.put(url, json={"outcome": "cleared", "note": "Guaranty signed separately."}).json()
    assert second["outcome"] == "cleared" and second["history"][0]["outcome"] == "confirmed"
    assert (
        client.get(f"/api/runs/{run_id}").json()["decisions"]["E-01"]["note"] == "Guaranty signed separately."
    )
    assert (tmp_path / run_id / "report.json").read_bytes() == before


def test_a_decision_needs_a_reason_to_clear_and_a_real_item(client, tmp_path) -> None:
    url = f"/api/runs/{_finished_run(tmp_path)}/decisions"
    assert client.put(f"{url}/E-01", json={"outcome": "cleared", "note": "  "}).status_code == 422
    assert client.put(f"{url}/E-99", json={"outcome": "confirmed"}).status_code == 404
    assert client.put("/api/runs/20200101-000000-abcdef/decisions/E-01", json={"outcome": "confirmed"}).status_code == 404  # fmt: skip

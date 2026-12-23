"""Backend API: upload a deal, run the review in the background, read the report.

    uv run uvicorn backend.main:app --port 8000      then open http://127.0.0.1:8000

Runs use the configured model (free Gemini by default). Keep to synthetic or public documents.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from backend import decisions
from backend.config import DEFAULT_POLICY, PROJECT_DIR, get_settings
from backend.domain.policy import PolicyError, load_policy
from backend.orchestration.graph import NODES
from backend.orchestration.service import RULES_COPY, prepare_run, review_file

ALLOWED = {".pdf", ".docx", ".md"}
MAX_BYTES = 20 * 1024 * 1024
MAX_RULES_BYTES = 256 * 1024
SAMPLES = PROJECT_DIR / "samples"
FRONTEND = PROJECT_DIR / "frontend" / "dist"  # built by: cd frontend && npm run build

app = FastAPI(title="Deal review pipeline")
_running: dict[str, dict[str, Any]] = {}  # run_id -> {"state": running|done|error, "error": str|None}
_lock = threading.Lock()


def _runs_dir() -> Path:
    return get_settings().runs_dir


def _run_folder(run_id: str) -> Path:
    if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}", run_id):
        raise HTTPException(404, "unknown run")
    return _runs_dir() / run_id


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _audit(folder: Path) -> list[dict[str, Any]]:
    f = folder / "audit_log.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


@app.get("/api/health")
def health() -> dict[str, Any]:
    s = get_settings()
    models = {"gemini": s.gemini_model, "groq": s.groq_model, "openrouter": s.openrouter_model}
    model = models.get(s.provider, s.main_model)
    return {"status": "ok", "provider": s.provider, "model": model, "accepts_uploads": not s.on_vercel}


@app.get("/api/samples")
def samples() -> list[dict[str, Any]]:
    out = []
    for d in sorted(p for p in SAMPLES.iterdir() if (p / "deal.pdf").exists()):
        out.append({"name": d.name, "has_report": (d / "sample_output" / "report.json").exists()})
    return out


@app.get("/api/samples/{name}/report")
def sample_report(name: str) -> Any:
    path = SAMPLES / name / "sample_output" / "report.json"
    if not re.fullmatch(r"[a-z_]+", name) or not path.exists():
        raise HTTPException(404, "no saved report for that sample")
    return _read_json(path)


@app.get("/api/policy")
def policy() -> list[dict[str, Any]]:
    """Rule titles, so the UI can show a name next to each rule id."""
    loaded = load_policy(DEFAULT_POLICY)
    return [
        {"id": r.id, "title": r.title, "category": r.category, "severity_if_fail": r.severity_if_fail}
        for r in loaded.rules
    ]


def _work(doc: Path, folder: Path, run_id: str, rules: Path, fail_inject: str | None) -> None:
    try:
        review_file(doc, folder, run_id, get_settings(), rules, fail_inject)
        state, err = "done", None
    except Exception as exc:  # noqa: BLE001 - reported to the caller, never raised in the thread
        state, err = "error", f"{type(exc).__name__}: {str(exc)[:300]}"
    with _lock:
        _running[run_id] = {"state": state, "error": err}


def _check_rules(path: Path) -> None:
    """Refuse a bad rule set now, with the reason, instead of failing in the background."""
    try:
        load_policy(path)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(x) for x in first["loc"]) or "the file"
        raise HTTPException(400, f"The rule set is not valid at {where}: {first['msg']}.") from exc
    except PolicyError as exc:
        raise HTTPException(400, f"The rule set is not valid: {exc}.") from exc
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise HTTPException(400, "The rule set is not readable YAML.") from exc


def _new_run(doc: Path) -> tuple[str, Path]:
    """A run ID holds the time to the second, so the same file sent twice in one second must wait."""
    while True:
        run_id, folder = prepare_run(doc, _runs_dir())
        try:
            folder.mkdir(parents=True)
            return run_id, folder
        except FileExistsError:
            time.sleep(0.25)


@app.post("/api/runs")
def start_run(
    file: UploadFile = File(...), rules: UploadFile | None = File(None), fail_inject: str = Form("")
) -> dict[str, str]:
    if get_settings().on_vercel:
        raise HTTPException(
            503, "This site shows saved reports only. Run the project locally to review a deal."
        )
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED:
        raise HTTPException(400, f"Upload a {', '.join(sorted(ALLOWED))} file.")
    if fail_inject and fail_inject not in NODES:
        raise HTTPException(400, f"fail_inject must be one of: {', '.join(NODES)}")
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File is larger than 20 MB.")
    rules_data = rules.file.read(MAX_RULES_BYTES + 1) if rules and rules.filename else b""
    if len(rules_data) > MAX_RULES_BYTES:
        raise HTTPException(413, "The rule set is larger than 256 KB.")
    staging = _runs_dir() / "_uploads"
    staging.mkdir(parents=True, exist_ok=True)
    # the client's file name is never used, and two uploads at once never share a file
    tmp, tmp_rules = staging / f"{uuid.uuid4().hex}{suffix}", staging / f"{uuid.uuid4().hex}.yaml"
    try:
        policy_path = DEFAULT_POLICY
        if rules_data:
            tmp_rules.write_bytes(rules_data)
            _check_rules(tmp_rules)
        tmp.write_bytes(data)
        run_id, folder = _new_run(tmp)
        doc = folder / f"input{suffix}"
        tmp.replace(doc)
        if rules_data:
            policy_path = folder / RULES_COPY
            tmp_rules.replace(policy_path)
    finally:
        tmp.unlink(missing_ok=True)
        tmp_rules.unlink(missing_ok=True)
    with _lock:
        _running[run_id] = {"state": "running", "error": None}
    args = (doc, folder, run_id, policy_path, fail_inject or None)
    threading.Thread(target=_work, args=args, daemon=True).start()
    return {"run_id": run_id}


@app.get("/api/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    folder = _run_folder(run_id)
    if not folder.exists():
        raise HTTPException(404, "unknown run")
    info = _running.get(run_id) or {
        "state": "done" if (folder / "report.json").exists() else "unknown",
        "error": None,
    }
    report_path = folder / "report.json"
    return {
        "run_id": run_id, **info, "progress": _audit(folder),
        "report": _read_json(report_path) if info["state"] == "done" and report_path.exists() else None,
        "decisions": decisions.load(folder),
    }  # fmt: skip


@app.put("/api/runs/{run_id}/decisions/{escalation_id}")
def decide(run_id: str, escalation_id: str, given: decisions.DecisionInput) -> decisions.Decision:
    """Record what a person decided about one escalated item. The report itself is not changed."""
    folder = _run_folder(run_id)
    report_path = folder / "report.json"
    if not report_path.exists():
        raise HTTPException(404, "unknown run")
    if escalation_id not in {e["escalation_id"] for e in _read_json(report_path)["escalations"]}:
        raise HTTPException(404, "that run has no such item")
    return decisions.record(folder, escalation_id, given)


@app.get("/api/runs")
def list_runs() -> list[dict[str, str]]:
    root = _runs_dir()
    if not root.exists():
        return []
    ids = sorted(
        (p.name for p in root.iterdir() if (p / "report.json").exists() and p.name[0].isdigit()), reverse=True
    )
    return [{"run_id": i} for i in ids[:30]]


if (FRONTEND / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=FRONTEND / "assets"), name="assets")

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(FRONTEND / "index.html")

else:

    @app.get("/")
    def index_missing() -> dict[str, str]:
        return {"message": "Frontend not built. Run: cd frontend && npm install && npm run build"}

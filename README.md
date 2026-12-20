# Multi-Agent Deal Review Pipeline

Reads a credit agreement, extracts its key terms with a quote for each, checks them against a 12-rule credit policy, scores the risks, and writes a report with a review queue for a human. Seven agents, two bounded feedback loops, and code (not the model) deciding every verdict that can be decided by arithmetic or by two independent signs.

> Data: only **synthetic** agreements (two, written for this project) and one **public** SEC EDGAR filing (see `samples/public_edgar/SOURCE.md`). No confidential or customer data.

## How it works

```mermaid
flowchart LR
  D[Deal PDF / DOCX / MD] --> A1[A1 Ingestion<br/>parse, clean, split into clauses]
  A1 --> A2[A2 Extraction<br/>34 terms, each with a quote]
  A2 --> A3[A3 Verification<br/>is the quote really in that clause?]
  A3 -- RetryRequest, max 2 --> A2
  A3 --> A4[A4 Compliance<br/>12 rules: code for numbers,<br/>model judge for clauses]
  A4 -- EvidenceRequest, 1 round --> A2
  A4 --> A5[A5 Risk and Summary]
  A5 --> A6[A6 Escalation<br/>review queue by tier]
  A6 --> R[report.json + audit_log.jsonl]
```

| Agent | Job | Decides with |
|---|---|---|
| A1 Ingestion | PDF/DOCX/MD to clauses with stable IDs like `p06-s3.1-c(a)`; fails fast on a scanned file | code |
| A2 Extraction | 34 terms in 6 groups; also searches for evidence when asked | model |
| A3 Verification | Quote must appear in the cited clause and contain the value; bad terms go back to A2 (max 2 times) | code |
| A4 Compliance | Pass / fail / needs human review per rule | code for thresholds; model judge for clauses, accepted only if its quotes check out and a second read agrees |
| A5 Risk and Summary | Risk register (likelihood x severity), executive summary | code builds risks from failed rules; model adds up to 5 more, dropped if its quote is not in the deal; recommendation capped by a rule table |
| A6 Escalation | Review queue sorted by tier | code, from reason codes |
| Orchestrator | LangGraph graph, routes typed messages, guards every node, checkpoints to SQLite | code |

Agents never call each other. They append typed messages (`RetryRequest`, `EvidenceRequest`, `EvidenceReply`) and the orchestrator routes them. The full message log is in `report.json`.

**Rule: degrade toward human review, never toward a silent pass.**
- A required clause is called absent (a **fail**) only when A2 says so *and* a keyword scan of every clause finds nothing. If the two disagree: `ABSENCE_UNCONFIRMED`, to a human.
- A clause that was found but whose quote did not verify is never failed as absent.
- Two different values for one term (margin 3.25% in the body, 3.75% in a schedule) is a `CONFLICT`, to a human.
- A node that crashes is caught: the report is still written with `status: partial`, and each affected rule becomes `needs_human_review / AGENT_FAILURE`.

## Setup

Needs Python 3.14 and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
copy .env.example .env      # then add one key, see below
uv run deal-review validate # checks policy, term list and prompts agree
uv run pytest -q            # 90 tests, offline, no key needed
```

**Free option (used for every result below):** a Google AI Studio key in `GOOGLE_API_KEY`, `DEAL_PROVIDER=gemini`. Default model `gemini-3.5-flash-lite`. The free tier allows 15 requests per minute, so calls are spaced 4.5 s apart (`DEAL_MIN_CALL_INTERVAL_S`). Free-tier prompts may be used by Google, which is another reason to use synthetic or public documents only.
Other free options: Groq (`DEAL_PROVIDER=groq`, `GROQ_API_KEY`) or OpenRouter (`DEAL_PROVIDER=openrouter`, `OPENROUTER_API_KEY`, use a model id ending in `:free`). Both use the OpenAI-compatible API with tool calling for structured output; set the model with `DEAL_GROQ_MODEL` / `DEAL_OPENROUTER_MODEL`. Groq's free tier allows only 7,000-8,000 tokens per minute per model, less than one extraction prompt (about 9,400 tokens), so it cannot run this pipeline as is.
Paid option: `ANTHROPIC_API_KEY` with `DEAL_PROVIDER=anthropic`. LangSmith tracing is off by default.

## Run

```powershell
uv run deal-review run --doc samples/normal_northwind/deal.pdf
uv run deal-review run --doc samples/edge_harborpoint/deal.pdf
uv run deal-review run --doc samples/edge_harborpoint/deal.pdf --fail-inject compliance   # demo a partial report
uv run deal-review run --resume <run_id>                                                   # continue a killed run
uv run deal-review eval --report runs/<run_id>/report.json --expected samples/edge_harborpoint/expected.json
```

Each run writes `runs/<run_id>/`: `report.json` (schema in `schemas/report.schema.json`), `audit_log.jsonl` (one line per node run: mode, seconds, calls, tokens, error) and `checkpoints.sqlite`. A run is about 16-22 model calls, 90-150k input tokens and 1-2 minutes on the free tier.

## Web app (backend + frontend)

```powershell
cd frontend; npm install; npm run build; cd ..   # once, and after any frontend change
uv run uvicorn backend.main:app --port 8000      # then open http://127.0.0.1:8000
```

For frontend work, run the API as above and `npm run dev` in `frontend/` (http://localhost:5173, proxies `/api`). Checks: `npm run typecheck`, `npm test`. After changing the report schema run `npm run types`.

`backend/` is a FastAPI service (upload a deal, run the review in the background, poll progress, read the report). `frontend/` is a React + TypeScript app (Vite). Open a saved sample (no model calls) or upload a file and watch the agent steps finish, then read the policy rules with their quotes, risks, review queue, agent messages and extracted terms. Report types are generated from `schemas/report.schema.json`, so the UI and the API share one contract. The agents live in `agents/`.

## Sample inputs and outputs

| Case | Input | What is planted | Saved output |
|---|---|---|---|
| Normal: Northwind term loan | `samples/normal_northwind/deal.pdf` | one real fail (reporting in 60 days, policy says 45) | `samples/normal_northwind/sample_output/` |
| Edge: Harbor Point SPV bridge | `samples/edge_harborpoint/deal.pdf` | margin conflict, collateral value "to be determined", no cross-default, no guarantor for an SPV, no governing law, 9-year tenor, vague liquidity covenant | `samples/edge_harborpoint/sample_output/` |
| Edge with a failure injected | same, `--fail-inject extraction` | extraction fails | `samples/edge_harborpoint/sample_output_failure_injected/` (`status: partial`, 1 model call) |
| Public: SEC EDGAR term loan | `samples/public_edgar/SOURCE.md` | none (not tuned for) | not run yet |

Hand-written gold labels are in each `expected.json`, written before the first run.

## Results (measured, `gemini-3.5-flash-lite`, free tier)

| Run | Rules matching gold | Recommendation | Escalations on rules the gold calls clear |
|---|---|---|---|
| Harbor Point (best / latest) | 11 / 12 and 10 / 12 | `decline`, correct both times | 1 (target: at most 3 on the normal case) |
| Northwind (latest / worst) | 9 / 12 and 8 / 12 | `approve_with_conditions` latest; wrong (`insufficient_information`) in the worst run | 6 (above the target of 3) |

What worked: all three planted absences (cross-default, governing law, guarantor) failed *with* evidence of absence; the margin conflict and the missing collateral value went to review; the 9-year tenor failed; the Critical guarantor risk forced `decline`.

What did not: results vary from run to run on the same deal (8 to 11 of 12 rules), because the small free model sometimes misquotes a clause or skips a term. The code refuses to pass anything unverified, so these show up as extra review items (false escalations) rather than wrong passes. Term recall was 72-94% across runs, with no wrong values after verification. A stronger model should help; one stronger free model (`gemini-3.8-flash`) was tried and was slow, and its full run was stopped to save quota, so there is no number for it.

## Limits and honest caveats

- Scanned PDFs are not supported (no OCR); the run stops with a clear message before any model call.
- Only one policy (`policies/credit_policy_v1.yaml`, 12 rules) and one document per run.
- A3 checks quotes, not meaning: a real quote cited for the wrong point can still pass verification.
- The EDGAR case and three repeat runs with the cache off are not done; the table above is from single runs.
- Not legal or credit advice. All figures and parties in the samples are invented.

## Layout

```
agents/      the six agents (A1 ingestion, A2 extraction, A3 verification, A4 compliance,
             A5 risk and summary, A6 escalation) and their versioned prompts in agents/prompts/
backend/     main.py      FastAPI service (upload, run in background, poll, report)
             orchestration/  LangGraph graph, node guard, audit log, checkpoints (the orchestrator)
             domain/      models, term list, policy loader, shared state
             infrastructure/  model gateway (Gemini, Claude, Groq, OpenRouter), parsers, clause splitter
             cli.py, config.py, evaluation.py
frontend/    React + TypeScript app (src/, tests, Vite build to dist/)
policies/    the rule set (YAML)      samples/  deals, gold labels, saved outputs
schemas/  scripts/  tests/  docs/
```

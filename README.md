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
| A2 Extraction | 34 terms in 6 groups; a second look at any term a rule needs that came back missing (one extra call, kept only if its quote verifies); also searches for evidence when asked | model |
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
uv run pytest -q            # 104 tests, offline, no key needed (frontend: cd frontend; npm test, 14 tests)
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

`backend/` is a FastAPI service (upload a deal, run the review in the background, poll progress, read the report). `frontend/` is a React + TypeScript app (Vite), checked end to end with live runs: upload a deal and watch the agent steps finish. Open a saved sample (no model calls) or upload a file, then read the policy rules with their quotes, risks, review queue, agent messages and extracted terms. Report types are generated from `schemas/report.schema.json`, so the UI and the API share one contract. The agents live in `agents/`.

## Sample inputs and outputs

| Case | Input | What is planted | Saved output |
|---|---|---|---|
| Normal: Northwind term loan | `samples/normal_northwind/deal.pdf` | one real fail (reporting in 60 days, policy says 45) | `samples/normal_northwind/sample_output/` |
| Edge: Harbor Point SPV bridge | `samples/edge_harborpoint/deal.pdf` | margin conflict, collateral value "to be determined", no cross-default, no guarantor for an SPV, no governing law, 9-year tenor, vague liquidity covenant | `samples/edge_harborpoint/sample_output/` |
| Edge with a failure injected | same, `--fail-inject extraction` | extraction fails | `samples/edge_harborpoint/sample_output_failure_injected/` (`status: partial`, 1 model call) |
| Public: SEC EDGAR term loan (Halston IP / Israel Discount Bank) | `samples/public_edgar/deal.pdf`, source in `SOURCE.md` | none (not tuned for); gold labels written before the run | `samples/public_edgar/sample_output/` (`status: partial`) |

Hand-written gold labels are in each `expected.json`, written before the first run.

## Results (measured, `gemini-3.5-flash-lite`, free tier)

The free model gives different answers on the same deal from run to run, so a single run is not a score. These are the Northwind runs made through the web app and CLI after the API was added, in order:

| Run | Rules matching gold | Recommendation | Term recall | Status |
|---|---|---|---|---|
| First API run | 7 / 12 | not recorded | 66% | complete |
| After fixing mangled chunk IDs | 7 / 12 | `insufficient_information` (wrong) | 78% | complete |
| After also fixing off-topic evidence for presence rules | 10 / 12 | `insufficient_information` (wrong) | 91% | complete |
| UI run 1 | 12 / 12 | `approve_with_conditions` | 100% | partial (a retry hit the over-long-quote bug, since fixed) |
| UI run 2 | 10 / 12 | `insufficient_information` (wrong) | 78% | complete |
| With the recovery pass | 12 / 12 | `approve_with_conditions` | 94% | complete |

Gold is `approve_with_conditions`, with CR-08 (quarterly reporting in 60 days, policy says 45) as the one real fail. In the later wrong runs the model missed a term a rule needs (for example `reporting_days_quarterly`, `borrower_type`, or margin), the rule went to a person, and the recommendation was capped. That is the intended failure: nothing was passed silently and no wrong term value survived verification. (The earlier 7 / 12 run also had a wrong fail on CR-10 from a mis-cited clause; that was fixed.) The recovery pass was added for exactly this. It has one live run so far, so it is evidence that it helps, not proof that the variance is gone.

Harbor Point, two measurements:

| Run | Rules matching gold | Recommendation | Term recall | Status |
|---|---|---|---|---|
| CLI, before the fixes above (two runs) | 10 to 11 / 12 | `decline`, correct both times | not recorded | complete |
| Web app, with the recovery pass | 9 / 12 | `decline`, correct | 77% | complete |

In the web-app run all four planted fails came back as fails with evidence (9-year tenor, no cross-default, no governing law, no guarantor for an SPV), and the Critical guarantor risk forced `decline`. The three mismatches all went to a person, not to a wrong pass: CR-05 was sent to review because the model missed the margin, not because it saw the 3.25% / 3.75% conflict (same outcome, wrong reason); CR-08 and CR-10 were sent to review on a clear-pass rule. Two escalations landed on rules the gold calls clear, under the target of three. The recovery pass ran but did not find the reporting-days term here, so it reduces the missing-term problem and does not remove it.

SEC EDGAR (a real 34-page term loan the pipeline was not written for; gold labels and their judgment calls are in `samples/public_edgar/SOURCE.md`, written before the run): **4 / 12 rules matching gold, term recall 29%, status partial**, recommendation `insufficient_information` (matches gold). Treat it as a stress test, not a score. Half the terms came back missing, including borrower and margin, and the evidence step hit the free tier's quota. Most misses went to a person, as intended, but there was **one wrong fail**: CR-07 (cross-default) failed although extraction had found the clause (Section 7.1(f)). The judge had been shown clauses that contain the policy's keywords instead of the clause extraction cited, because the cited clause words it differently. That was a bug in the compliance agent's evidence selection: it replaced the cited clause with the keyword clauses instead of adding them. It is fixed (the cited clause stays and the keyword clauses are added after it), with a regression test on this document. Replaying only CR-07 on the saved terms now gives `pass`; the full EDGAR run has not been repeated, so the 4 / 12 above is from before the fix.

Still missed in the latest Northwind run: fees and negative covenants (and in the Harbor Point run: facility type, currency, fees, interest period). No rule needs them, so the recovery pass does not look for them. A stronger model should help; one stronger free model (`gemini-3.8-flash`) was tried and was slow, and its full run was stopped to save quota, so there is no number for it.

## Limits and honest caveats

- Scanned PDFs are not supported (no OCR); the run stops with a clear message before any model call.
- Only one policy (`policies/credit_policy_v1.yaml`, 12 rules) and one document per run.
- A3 checks quotes, not meaning: a real quote cited for the wrong point can still pass verification.
- The EDGAR case was run once and went badly (see Results); there are no repeated runs per version (three would give a real spread), so every table above is single runs.
- A real agreement is about 26k tokens, and every call carries all of it, so one run is about 460k input tokens. The free Gemini tier's per-minute quota stopped one step of the EDGAR run; a paid key or a smaller context per call would be needed to measure it cleanly.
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

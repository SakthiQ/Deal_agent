# Multi-Agent Deal Review Pipeline

Reads a credit agreement, extracts its key terms with a quote for each, checks them against a credit policy (12 rules built in, or your own YAML file), scores the risks, and writes a report with a review queue for a human. Seven agents, two bounded feedback loops, and code (not the model) deciding every verdict that can be decided by arithmetic or by two independent signs.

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
| A2 Extraction | 34 terms in 6 groups; a second look at any term a rule needs that came back missing (one extra call, kept only if its quote verifies); searches for the evidence rules ask for, all in one call | model; if it gives a value without a usable quote, code looks for the clause that states it (`agents/grounding.py`) and A3 still checks it |
| A3 Verification | Quote must appear in the cited clause and state the value, and so must every step of a schedule; bad terms go back to A2 (max 2 times). Also looks for another clause that gives the margin, leverage, DSCR or tenor a different value | code |
| A4 Compliance | Pass / fail / needs human review per rule | code for thresholds; model judge for clauses, shown the clause with its lead-in and the definitions of its defined terms, accepted only if its quotes check out and a second read agrees |
| A5 Risk and Summary | Risk register (likelihood x severity), executive summary | code builds risks from failed rules; model adds up to 5 more, dropped if its quote is not in the deal; recommendation capped by a rule table; figures in the summary that are not in the reviewed data are listed |
| A6 Escalation | Review queue sorted by tier | code, from reason codes |
| Orchestrator | LangGraph graph, routes typed messages, guards every node, checkpoints to SQLite | code |

Agents never call each other. They append typed messages (`RetryRequest`, `EvidenceRequest`, `EvidenceReply`) and the orchestrator routes them. The full message log is in `report.json`.

**Rule: degrade toward human review, never toward a silent pass.**
- A required clause is called absent (a **fail**) only when A2 says so *and* a keyword scan of every clause finds nothing. If the two disagree: `ABSENCE_UNCONFIRMED`, to a human.
- A value that its own quote does not state is never used, even after the retries run out.
- A clause that was found but whose quote did not verify is never failed as absent.
- Two different values for one term (margin 3.25% in the body, 3.75% in a schedule) is a `CONFLICT`, to a human.
- "A Delaware limited liability company" is a legal form, not a kind of borrower. Neither that nor any wording the code does not know is read as "not an SPV", because that would switch off the guarantor rule.
- A rule still waiting for a person blocks a clean `approve`.
- One failed call costs only its own part: one term group, or one rule. If the summary call fails, code writes a plain one from the rule results.
- A node that crashes is caught: the report is still written with `status: partial`, and each affected rule becomes `needs_human_review / AGENT_FAILURE`.

## Setup

Needs Python 3.14 and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
copy .env.example .env      # then add one key, see below
uv run deal-review validate # checks policy, term list and prompts agree
bash scripts/check.sh       # every check at once: lint, types, 235 Python and 27 frontend tests, offline, no key needed
```

**Free option (used for every result below):** a Google AI Studio key in `GOOGLE_API_KEY`, `DEAL_PROVIDER=gemini`. Default model `gemini-3.5-flash-lite`. The free tier allows 15 requests per minute, and 250,000 input tokens per minute, so calls are paced by both (`DEAL_MIN_CALL_INTERVAL_S`, `DEAL_MAX_INPUT_TOKENS_PER_MIN`), and a 429 waits as long as the provider asks. Free-tier prompts may be used by Google, which is another reason to use synthetic or public documents only.
Other free options: Groq (`DEAL_PROVIDER=groq`, `GROQ_API_KEY`) or OpenRouter (`DEAL_PROVIDER=openrouter`, `OPENROUTER_API_KEY`, use a model id ending in `:free`). Both use the OpenAI-compatible API with tool calling for structured output; set the model with `DEAL_GROQ_MODEL` / `DEAL_OPENROUTER_MODEL`. Groq's free tier allows only 7,000-8,000 tokens per minute per model, less than one extraction prompt (about 9,400 tokens), so it cannot run this pipeline as is.
Paid option: `ANTHROPIC_API_KEY` with `DEAL_PROVIDER=anthropic`. Set `DEAL_CACHE_ENABLED=true` while developing to reuse answers to identical prompts; `benchmark` refuses to run with it on.

## Run

```powershell
uv run deal-review run --doc samples/normal_northwind/deal.pdf
uv run deal-review run --doc samples/edge_harborpoint/deal.pdf
uv run deal-review run --doc samples/edge_harborpoint/deal.pdf --fail-inject compliance   # demo a partial report
uv run deal-review run --resume <run_id>                                                   # continue a killed run
uv run deal-review run --doc my_deal.pdf --rules my_policy.yaml                            # your own rule set
uv run deal-review benchmark --repeat 2                                                    # all labelled samples, scored
uv run deal-review eval --report runs/<run_id>/report.json --expected samples/edge_harborpoint/expected.json
```

Each run writes `runs/<run_id>/`: `report.json` (schema in `schemas/report.schema.json`), `audit_log.jsonl` (one line per node run: mode, seconds, calls, tokens, error), `rules.yaml` (the rule set used; a resumed run keeps it) and `checkpoints.sqlite`. A run is about 15-18 model calls and 1-2 minutes on the free tier: about 80,000 input tokens for a synthetic deal, 265,000 for the SEC filing.

## Web app (backend + frontend)

```powershell
cd frontend; npm install; npm run build; cd ..   # once, and after any frontend change
uv run uvicorn backend.main:app --port 8000      # then open http://localhost:8000
```

For frontend work, run the API as above and `npm run dev` in `frontend/` (http://localhost:5173, proxies `/api`). Checks: `npm run typecheck`, `npm test`. After changing the report schema run `npm run types`.

`backend/` is a FastAPI service (upload a deal, run the review in the background, poll progress, read the report). `frontend/` is a React + TypeScript app (Vite), checked end to end with live runs: upload a deal and watch the agent steps finish. Open a saved sample (no model calls) or upload a file, then read the policy rules with their quotes, risks, review queue, agent messages and extracted terms. You can send your own rule set with the deal; a bad one, including a rule written so that it could never fail, is refused with the reason. In the review queue a person records a decision on each item (confirm, clear with a reason, or ask for more). Decisions are saved in `decisions.json` with their history, and the report itself is never changed. Without Neon (below) there is no sign-in, so a decision does not say who made it. Report types are generated from `schemas/report.schema.json`, so the UI and the API share one contract. The agents live in `agents/`.

### With Neon (optional)

Without it, everything above works from the `runs/` folder. With it, people sign in, each person sees only their own reviews, and reviews are kept in a database.

| Service | What it does here |
|---|---|
| Postgres | Keeps each review, its steps, its report and the decisions on it (`backend/infrastructure/runs_schema.sql`). The uploaded document itself stays in `runs/`. |
| Auth | Sign-in is needed to upload, open a run or record a decision. Saved samples stay open. The API checks every token (`backend/auth.py`). |
| Realtime | Shows each step as it finishes. The browser gets a sealed query for one run, never the secret. If it is unavailable, the page asks for progress every few seconds instead. |

```powershell
npm install; npx neon@latest deploy   # turns the services on (neon.ts) and writes their settings to .env
uv run deal-review db-setup           # creates the tables; safe to run again
```

Realtime needs Node on the machine running the API, because Neon seals queries only through its JavaScript package. Tests never use the real project. New accounts confirm their email with a code. A new Neon project has that off, so turn it on before other people use the app: `npx neon@latest neon-auth config email-password update --require-email-verification --send-verification-email-on-sign-up`.

### On Vercel

`vercel.json` deploys the API and the web page as two services of one project (Vercel Services is in beta). `/api/...` goes to FastAPI and everything else to the page. No API key is needed.

The deployed site shows the saved sample reports only. A review takes over a minute in a background thread and keeps its files on disk, and a Vercel function keeps neither after it answers. To review a new deal, run the app locally.

To let people sign in there and read the reviews they ran locally, add `DATABASE_URL`, `NEON_AUTH_BASE_URL` and `NEON_AUTH_JWKS_URL` to the Vercel project, and allow its address with `npx neon@latest neon-auth domain add https://<your-site>`. This has not been tried on a real deployment.

Try the routing locally with `vercel dev --local`.

## Sample inputs and outputs

| Case | Input | What is planted | Saved output |
|---|---|---|---|
| Normal: Northwind term loan | `samples/normal_northwind/deal.pdf` | one real fail (reporting in 60 days, policy says 45) | `samples/normal_northwind/sample_output/` |
| Edge: Harbor Point SPV bridge | `samples/edge_harborpoint/deal.pdf` | margin conflict, collateral value "to be determined", no cross-default, no guarantor for an SPV, no governing law, 9-year tenor, vague liquidity covenant | `samples/edge_harborpoint/sample_output/` |
| Edge with a failure injected | same, `--fail-inject extraction` | extraction fails | `samples/edge_harborpoint/sample_output_failure_injected/` (`status: partial`, 1 model call) |
| Public: SEC EDGAR term loan (Halston IP / Israel Discount Bank) | `samples/public_edgar/deal.pdf`, source in `SOURCE.md` | nothing planted; labels written before the first run | `samples/public_edgar/sample_output/` |

Hand-written gold labels are in each `expected.json`, written before the first run. The saved outputs are the first of the two runs measured below.

## Results (measured, `gemini-3.5-flash-lite`, free tier)

Two live runs of each sample on the same code (`deal-review benchmark --repeat 2`, 2026-12-23):

| Sample | Rules matching the labels | Terms found | Recommendation | Wrongly passed |
|---|---|---|---|---|
| Northwind (synthetic, normal) | 12 / 12, 12 / 12 | 100%, 100% | `approve_with_conditions`, right both times | 0 |
| Harbor Point (synthetic, edge) | 12 / 12, 12 / 12 | 88%, 92% | `decline`, right both times | 0 |
| Halston (real SEC filing, 34 pages) | 10 / 12, 9 / 12 | 93%, 93% | `insufficient_information`, right both times | 0 |

What still goes wrong on the SEC filing:

- **CR-06 (collateral described and perfected) fails in both runs; the label says pass.** The filing does require financing statements (Section 5), but the model quoted only the definitions, and the judge took "not in the text I was shown" for "not in the agreement". A wrong fail is stricter than it should be, not unsafe, but it is wrong.
- CR-10 (change of control) went to a person in one run of the two.
- CR-11 goes to a person as the label says, but for a different reason: the filing never says what kind of entity the borrower is.

**How to read this.** "Rules" compares verdict and reason with hand-written labels. "Terms" counts a term only if its value matches the label and its quote verified. "Wrongly passed" counts rules that passed although the label says fail or review: the error that matters most here.

**These are not held-out scores.** The labels were written before the first run, but bugs were then found and fixed on these same three documents, so expect a new agreement to do worse. The SEC filing shows by how much it can matter: its first run matched 4 of 12 rules with 29% of terms, before the fixes. One term definition was also changed after seeing that filing (a fixed charge coverage ratio counts when there is no DSCR covenant).

**What an adversarial review found.** A second reviewer attacked the finished pipeline with a scripted model and got wrong passes that these scores never showed. The worst: a document says 90 days, the model says 30, the verifier notices, the retries run out, and the rule passed anyway. Those cases are now regression tests in `tests/test_no_silent_pass.py`, each run through the whole graph.

## Limits and honest caveats

- Scanned PDFs are not supported (no OCR); the run stops with a clear message before any model call.
- One document per run. A custom rule set can use only the 34 terms in `backend/domain/taxonomy.py`.
- A3 checks quotes, not meaning: a real quote cited for the wrong point can still pass verification.
- Another clause with a different value is looked for only for margin, leverage, DSCR and tenor. For other terms a conflict is caught only if the model reports both places.
- "Business days", fractions in words and "$5M" are not converted; those values go to a person.
- A real agreement is about 26k tokens and each extraction call carries all of it, so the SEC filing takes about 265,000 input tokens per run, more than one minute of the free tier.
- Not legal or credit advice. All figures and parties in the samples are invented.

## Layout

```
agents/      the six agents (A1 ingestion, A2 extraction, A3 verification, A4 compliance,
             A5 risk and summary, A6 escalation) and their versioned prompts in agents/prompts/
backend/     main.py      FastAPI service (upload, run in background, poll, report)
             orchestration/  LangGraph graph, node guard, audit log, checkpoints (the orchestrator)
             domain/      models, term list, policy loader, shared state
             infrastructure/  model gateway (Gemini, Claude, Groq, OpenRouter), parsers, clause splitter
             cli.py, config.py, evaluation.py, benchmark.py, decisions.py
frontend/    React + TypeScript app (src/, tests, Vite build to dist/)
policies/    the rule set (YAML)      samples/  deals, gold labels, saved outputs
schemas/  scripts/  tests/  docs/  .github/workflows/ci.yml
```

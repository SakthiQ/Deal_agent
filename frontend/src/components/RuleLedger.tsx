import { useMemo, useState } from "react";
import type { PolicyRule } from "../api/client";
import { VERDICT_LABELS, sortRules } from "../lib/format";
import type { RuleResult, Verdict } from "../types/domain";
import { EvidenceQuote } from "./EvidenceQuote";

type Filter = "all" | Verdict;
const FILTERS: [Filter, string][] = [
  ["all", "All rules"],
  ["fail", "Fails"],
  ["needs_human_review", "Needs a person"],
  ["pass", "Passes"],
];

export function RuleLedger({ rules, policy }: { rules: RuleResult[]; policy: PolicyRule[] }) {
  const [filter, setFilter] = useState<Filter>("all");
  const titles = useMemo(() => new Map(policy.map((p) => [p.id, p.title])), [policy]);
  const shown = sortRules(rules).filter((r) => filter === "all" || r.verdict === filter);

  return (
    <div>
      <div className="filters" role="group" aria-label="Filter rules">
        {FILTERS.map(([value, label]) => (
          <button key={value} type="button" className="chip" aria-pressed={filter === value} onClick={() => setFilter(value)}>
            {label}
          </button>
        ))}
      </div>
      {shown.length === 0 && <p className="empty">No rules match this filter.</p>}
      <ul className="ledger">
        {shown.map((r) => (
          <li key={r.rule_id}>
            <details className={`rule rule-${r.verdict}`}>
              <summary>
                <span className="rule-id mono">{r.rule_id}</span>
                <span className="rule-title">{r.title || titles.get(r.rule_id) || r.rule_id}</span>
                <span className={`pill pill-${r.verdict}`}>{VERDICT_LABELS[r.verdict]}</span>
              </summary>
              <div className="rule-body">
                <p>{r.rationale}</p>
                <p className="hint">
                  Checked {r.method === "llm" ? "by the model, with gates" : "by a fixed rule"}.
                  {r.reason_codes?.length ? ` Reason: ${r.reason_codes.join(", ")}.` : ""}
                  {r.gates_failed?.length ? ` Gates not met: ${r.gates_failed.join(", ")}.` : ""}
                </p>
                {r.absence && (
                  <p className="hint">
                    Searched {r.absence.chunks_scanned} passages for {r.absence.keywords_scanned.join(", ")} and found nothing.
                  </p>
                )}
                {(r.evidence ?? []).map((e) => (
                  <EvidenceQuote key={`${e.chunk_id}-${e.quote.slice(0, 24)}`} item={e} />
                ))}
              </div>
            </details>
          </li>
        ))}
      </ul>
    </div>
  );
}

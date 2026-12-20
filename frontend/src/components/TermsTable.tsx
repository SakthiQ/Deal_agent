import { useState } from "react";
import { GROUP_LABELS, TERM_STATUS_LABELS, groupBy } from "../lib/format";
import type { ExtractedTerm } from "../types/domain";
import { EvidenceQuote } from "./EvidenceQuote";

function valueOf(t: ExtractedTerm): string {
  if (t.schedule && t.schedule.length > 1) return t.schedule.map((s) => `${s.value_text} (${s.applies})`).join("; ");
  return t.value_text ?? "Not stated";
}

export function TermsTable({ terms }: { terms: ExtractedTerm[] }) {
  const [onlyOpen, setOnlyOpen] = useState(false);
  const shown = terms.filter((t) => !onlyOpen || t.status !== "found");
  return (
    <div>
      <label className="check">
        <input type="checkbox" checked={onlyOpen} onChange={(e) => setOnlyOpen(e.target.checked)} />
        Show only terms that are missing, ambiguous or conflicting
      </label>
      {groupBy(shown, (t) => t.group).map(([group, items]) => (
        <section key={group} className="term-group">
          <h3>{GROUP_LABELS[group] ?? group}</h3>
          <ul className="ledger">
            {items.map((t) => (
              <li key={t.term_id}>
                <details className={`rule term-${t.status}`}>
                  <summary>
                    <span className="rule-title">{t.name}</span>
                    <span className="term-value">{valueOf(t)}</span>
                    <span className={`pill pill-term-${t.status}`}>{TERM_STATUS_LABELS[t.status]}</span>
                  </summary>
                  <div className="rule-body">
                    {t.derived && <p className="hint">Worked out from other terms, not quoted directly.</p>}
                    {(t.evidence ?? []).length === 0 && <p className="hint">No quote supports this term.</p>}
                    {(t.evidence ?? []).map((e) => (
                      <EvidenceQuote key={`${e.chunk_id}-${e.quote.slice(0, 24)}`} item={e} />
                    ))}
                  </div>
                </details>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

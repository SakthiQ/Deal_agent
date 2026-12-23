import { useId, useRef, useState, type KeyboardEvent } from "react";
import type { Decisions, PolicyRule } from "../api/client";
import type { Report } from "../types/domain";
import { AgentTrail } from "./AgentTrail";
import { ReviewQueue } from "./ReviewQueue";
import { RiskList } from "./RiskList";
import { RuleLedger } from "./RuleLedger";
import { TermsTable } from "./TermsTable";
import { VerdictHeader } from "./VerdictHeader";

const TABS = ["rules", "risks", "review", "trail", "terms"] as const;
type Tab = (typeof TABS)[number];

interface Props {
  report: Report;
  policy: PolicyRule[];
  source: string;
  runId?: string;
  decisions?: Decisions;
}

export function ReportView({ report, policy, source, runId, decisions }: Props) {
  // kept here, not in the queue, so switching tabs does not lose what was just decided
  const [decided, setDecided] = useState<Decisions>(decisions ?? {});
  const [tab, setTab] = useState<Tab>("rules");
  const base = useId();
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});

  const counts: Record<Tab, number> = {
    rules: report.compliance_matrix.length,
    risks: report.risk_register.length,
    review: report.escalations.length,
    trail: report.agent_messages.length + (report.errors?.length ?? 0),
    terms: report.extracted_terms.length,
  };
  const labels: Record<Tab, string> = {
    rules: "Policy rules",
    risks: "Risks",
    review: "Review queue",
    trail: "Agent trail",
    terms: "Extracted terms",
  };

  const onKey = (e: KeyboardEvent) => {
    const i = TABS.indexOf(tab);
    const next = e.key === "ArrowRight" ? TABS[(i + 1) % TABS.length] : e.key === "ArrowLeft" ? TABS[(i + TABS.length - 1) % TABS.length] : null;
    if (next) {
      e.preventDefault();
      setTab(next);
      refs.current[next]?.focus();
    }
  };

  return (
    <div className="stack-lg">
      <VerdictHeader report={report} source={source} />
      <section className="sheet">
        <div role="tablist" aria-label="Report sections" className="tabs" onKeyDown={onKey}>
          {TABS.map((t) => (
            <button
              key={t}
              ref={(el) => {
                refs.current[t] = el;
              }}
              role="tab"
              id={`${base}-tab-${t}`}
              aria-selected={tab === t}
              aria-controls={`${base}-panel-${t}`}
              tabIndex={tab === t ? 0 : -1}
              onClick={() => setTab(t)}
            >
              {labels[t]} <span className="count">{counts[t]}</span>
            </button>
          ))}
        </div>
        <div role="tabpanel" id={`${base}-panel-${tab}`} aria-labelledby={`${base}-tab-${tab}`} className="panel">
          {tab === "rules" && <RuleLedger rules={report.compliance_matrix} policy={policy} />}
          {tab === "risks" && <RiskList risks={report.risk_register} />}
          {tab === "review" && (
            <ReviewQueue
              escalations={report.escalations}
              gaps={report.gaps}
              followUps={report.executive_summary?.follow_ups ?? []}
              runId={runId}
              decisions={decided}
              onDecided={(d) => setDecided((old) => ({ ...old, [d.escalation_id]: d }))}
            />
          )}
          {tab === "trail" && <AgentTrail messages={report.agent_messages} errors={report.errors ?? []} />}
          {tab === "terms" && <TermsTable terms={report.extracted_terms} />}
        </div>
      </section>
    </div>
  );
}

import { RECOMMENDATION_LABELS, formatSeconds, recommendationTone, reportTally } from "../lib/format";
import type { Report } from "../types/domain";

export function VerdictHeader({ report, source }: { report: Report; source: string }) {
  const s = report.executive_summary;
  const t = reportTally(report);
  const total = t.pass + t.fail + t.needs_human_review || 1;
  const { document: doc, usage } = report.run;
  return (
    <header className={`verdict tone-${s ? recommendationTone(s.recommendation) : "unsure"}`}>
      <p className="hint">{source}</p>
      <h2 className="verdict-title">{s ? RECOMMENDATION_LABELS[s.recommendation] : "No recommendation was produced"}</h2>
      {s?.recommendation_capped && (
        <p className="note">
          The model suggested “{s.model_recommendation ? RECOMMENDATION_LABELS[s.model_recommendation] : "no change"}”. The
          rules changed it. {s.cap_reason}
        </p>
      )}
      {s?.narrative && <p className="narrative">{s.narrative}</p>}
      {(s?.unsupported_figures ?? []).length > 0 && (
        <p className="note" role="alert">
          Check these figures in the summary; they are not in the reviewed data: {s?.unsupported_figures?.join(", ")}.
        </p>
      )}
      {report.run.status !== "complete" && (
        <p className="note" role="alert">
          This report is {report.run.status}. {report.errors?.length ?? 0} agent error(s) are listed under Agent trail.
        </p>
      )}

      <div className="tally" role="img" aria-label={`${t.pass} pass, ${t.needs_human_review} need a person, ${t.fail} fail`}>
        <span className="seg seg-pass" style={{ flexGrow: t.pass }} />
        <span className="seg seg-review" style={{ flexGrow: t.needs_human_review }} />
        <span className="seg seg-fail" style={{ flexGrow: t.fail }} />
      </div>
      <dl className="facts">
        <div>
          <dt>Pass</dt>
          <dd>{t.pass}</dd>
        </div>
        <div>
          <dt>Need a person</dt>
          <dd>{t.needs_human_review}</dd>
        </div>
        <div>
          <dt>Fail</dt>
          <dd>{t.fail}</dd>
        </div>
        <div>
          <dt>Rules checked</dt>
          <dd>{total}</dd>
        </div>
        <div>
          <dt>Document</dt>
          <dd>
            {doc.file}, {doc.pages} pages
          </dd>
        </div>
        <div>
          <dt>Model calls</dt>
          <dd>
            {usage?.llm_calls ?? 0} in {formatSeconds(usage?.seconds)}
          </dd>
        </div>
      </dl>
    </header>
  );
}

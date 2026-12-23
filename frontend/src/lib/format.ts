import type { Priority, Recommendation, Report, RuleResult, TermStatus, Verdict } from "../types/domain";

export const NODES = [
  "ingestion",
  "extraction",
  "verification",
  "compliance",
  "risk_summary",
  "escalation",
  "assembly",
] as const;

export const NODE_LABELS: Record<string, string> = {
  ingestion: "Read the document",
  extraction: "Extract terms",
  verification: "Check quotes",
  compliance: "Check the policy",
  risk_summary: "Rate risk and summarise",
  escalation: "Route to review",
  assembly: "Assemble the report",
};

export const RECOMMENDATION_LABELS: Record<Recommendation, string> = {
  approve: "Approve",
  approve_with_conditions: "Approve with conditions",
  decline: "Decline",
  insufficient_information: "Not enough information to decide",
};

export const VERDICT_LABELS: Record<Verdict, string> = {
  pass: "Passes",
  fail: "Fails",
  needs_human_review: "Needs a person",
};

export const TERM_STATUS_LABELS: Record<TermStatus, string> = {
  found: "Found",
  missing: "Missing",
  ambiguous: "Ambiguous",
  conflicting: "Conflicting",
};

export const GROUP_LABELS: Record<string, string> = {
  // the names in backend/domain/taxonomy.py (tests/test_policy.py checks they agree)
  G1: "Parties and deal",
  G2: "Dates and tenor",
  G3: "Pricing",
  G4: "Covenants",
  G5: "Security",
  G6: "Legal",
};

export const TIER_LABELS: Record<number, string> = {
  1: "Decide now",
  2: "Check the evidence",
  3: "Confirm the reading",
  4: "Note for the file",
};

const VERDICT_ORDER: Verdict[] = ["fail", "needs_human_review", "pass"];

export function cleanChunkId(id: string): string {
  return id.replace(/^\[\[|\]\]$/g, "").replace(/`/g, "").trim();
}

export function tally(matrix: RuleResult[]): Record<Verdict, number> {
  const out: Record<Verdict, number> = { pass: 0, fail: 0, needs_human_review: 0 };
  for (const r of matrix) out[r.verdict] += 1;
  return out;
}

export function sortRules(matrix: RuleResult[]): RuleResult[] {
  return [...matrix].sort(
    (a, b) => VERDICT_ORDER.indexOf(a.verdict) - VERDICT_ORDER.indexOf(b.verdict) || a.rule_id.localeCompare(b.rule_id),
  );
}

export function groupBy<T>(items: T[], key: (item: T) => string): [string, T[]][] {
  const map = new Map<string, T[]>();
  for (const item of items) {
    const k = key(item);
    map.set(k, [...(map.get(k) ?? []), item]);
  }
  return [...map.entries()].sort(([a], [b]) => a.localeCompare(b));
}

export function formatSeconds(s: number | undefined): string {
  if (s === undefined) return "n/a";
  return s < 90 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
}

export function priorityRank(p: Priority | undefined): number {
  return ["Critical", "High", "Medium", "Low"].indexOf(p ?? "Low");
}

export function recommendationTone(r: Recommendation): "good" | "caution" | "bad" | "unsure" {
  return { approve: "good", approve_with_conditions: "caution", decline: "bad", insufficient_information: "unsure" }[r] as
    | "good"
    | "caution"
    | "bad"
    | "unsure";
}

export function reportTally(report: Report): Record<Verdict, number> {
  return tally(report.compliance_matrix);
}

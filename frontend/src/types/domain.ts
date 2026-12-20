import type {
  AgentMessage,
  Escalation,
  Evidence1,
  ExecutiveSummary,
  ExtractedTerm,
  Gap,
  Report,
  RiskItem,
  RuleResult,
} from "./report";

export type { AgentMessage, Escalation, ExecutiveSummary, ExtractedTerm, Gap, Report, RiskItem, RuleResult };
export type Evidence = Evidence1;
export type Verdict = RuleResult["verdict"];
export type TermStatus = ExtractedTerm["status"];
export type Recommendation = ExecutiveSummary["recommendation"];
export type Priority = NonNullable<RiskItem["priority"]>;

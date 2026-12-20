import { render, screen } from "@testing-library/react";
import type { AuditLine } from "../api/client";
import { Progress } from "./Progress";

const line = (node: string, seconds: number, calls: number, status: "ok" | "error" = "ok"): AuditLine => ({
  ts: "t", run_id: "r", node, status, seconds, llm_calls: calls, input_tokens: 0, output_tokens: 0,
});

describe("Progress", () => {
  it("adds up every pass of a node that ran more than once", () => {
    render(<Progress runId="r" progress={[line("extraction", 41, 6), line("extraction", 5, 1)]} />);
    expect(screen.getByText("Done in 46 s, 7 model calls")).toBeInTheDocument();
  });

  it("marks a node failed if any pass failed", () => {
    render(<Progress runId="r" progress={[line("extraction", 41, 6), line("extraction", 41, 4, "error")]} />);
    expect(screen.getByText(/Failed\. The review continues/)).toBeInTheDocument();
  });
});

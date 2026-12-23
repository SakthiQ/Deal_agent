import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "./App";
import { fixture } from "./test/fixture";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

function mockApi(overrides: Record<string, () => Response> = {}) {
  const routes: Record<string, () => Response> = {
    "/api/health": () => json({ status: "ok", provider: "gemini", model: "test-model", accepts_uploads: true }),
    "/api/samples": () => json([{ name: "edge_harborpoint", has_report: true }]),
    "/api/policy": () =>
      json(fixture.compliance_matrix.map((r) => ({ id: r.rule_id, title: `Title of ${r.rule_id}`, category: "x", severity_if_fail: "high" }))),
    "/api/runs": () => json([]),
    "/api/samples/edge_harborpoint/report": () => json(fixture),
    ...overrides,
  };
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    const handler = routes[String(input)];
    return handler ? handler() : json({ detail: "not found" }, 404);
  });
}

afterEach(() => vi.restoreAllMocks());

describe("App", () => {
  it("opens a saved sample and shows the recommendation, rule titles and a verbatim quote", async () => {
    mockApi();
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /Harbor Point/i }));
    expect(await screen.findByRole("heading", { level: 2, name: "Decline" })).toBeInTheDocument();
    const firstRule = fixture.compliance_matrix[0]!;
    const summary = await screen.findByText(`Title of ${firstRule.rule_id}`);
    await user.click(summary);
    expect(screen.getAllByText(/Quote found in the document|Quote not matched/).length).toBeGreaterThan(0);
  });

  it("filters the rule list", async () => {
    mockApi();
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /Harbor Point/i }));
    await screen.findByRole("tablist");
    await user.click(screen.getByRole("button", { name: "Fails" }));
    const fails = fixture.compliance_matrix.filter((r) => r.verdict === "fail").length;
    await waitFor(() => expect(document.querySelectorAll(".rule-fail").length).toBe(fails));
    expect(document.querySelectorAll(".rule-pass").length).toBe(0);
  });

  it("switches tabs with the arrow keys", async () => {
    mockApi();
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /Harbor Point/i }));
    const rules = await screen.findByRole("tab", { name: /Policy rules/ });
    rules.focus();
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: /Risks/ })).toHaveAttribute("aria-selected", "true");
  });

  it("offers no upload form where the API cannot run a review", async () => {
    mockApi({ "/api/health": () => json({ status: "ok", provider: "gemini", model: "m", accepts_uploads: false }) });
    render(<App />);
    expect(await screen.findByText(/run the project on your computer/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start review" })).not.toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Harbor Point/i })).toBeEnabled();
  });

  it("says so when the API is offline", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("fetch failed"));
    render(<App />);
    expect(await screen.findByText("API offline")).toBeInTheDocument();
  });

  it("records a person's decision on a run, and needs a reason to clear an item", async () => {
    const saved: unknown[] = [];
    const run = { run_id: "r1", state: "done", error: null, progress: [], report: fixture, decisions: {} };
    mockApi({ "/api/runs": () => json([{ run_id: "r1" }]), "/api/runs/r1": () => json(run) });
    const serve = vi.mocked(globalThis.fetch).getMockImplementation()!;
    vi.mocked(globalThis.fetch).mockImplementation(async (input, init) => {
      if (init?.method !== "PUT") return serve(input, init);
      saved.push([String(input), JSON.parse(String(init.body))]);
      return json({ escalation_id: "E-01", ...JSON.parse(String(init.body)), decided_at: "2026-12-23T10:00:00Z", history: [] });
    });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "r1" }));
    await user.click(await screen.findByRole("tab", { name: /Review queue/ }));
    expect(screen.getByText(/0 of 2 settled/)).toBeInTheDocument();
    const item = within(screen.getByText("CR-11", { selector: ".rule-id" }).closest("li")!);
    await user.click(item.getByText("CR-11", { selector: ".rule-id" }));
    await user.click(item.getByLabelText("Cleared"));
    expect(item.getByRole("button", { name: "Save decision" })).toBeDisabled();
    await user.type(item.getByLabelText(/Reason/), "Guaranty signed separately");
    await user.click(item.getByRole("button", { name: "Save decision" }));
    expect(await screen.findByText(/1 of 2 settled/)).toBeInTheDocument();
    expect(saved).toEqual([["/api/runs/r1/decisions/E-01", { outcome: "cleared", note: "Guaranty signed separately" }]]);
  });

  it("does not offer decisions on a saved sample", async () => {
    mockApi();
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /Harbor Point/i }));
    await user.click(await screen.findByRole("tab", { name: /Review queue/ }));
    expect(screen.getByText(/saved sample, so decisions cannot be recorded/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save decision" })).not.toBeInTheDocument();
  });

  it("shows the server's message when a run cannot be loaded", async () => {
    mockApi({ "/api/samples/edge_harborpoint/report": () => json({ detail: "no saved report for that sample" }, 404) });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /Harbor Point/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("no saved report for that sample");
  });
});

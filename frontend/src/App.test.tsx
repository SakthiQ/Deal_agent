import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "./App";
import { fixture } from "./test/fixture";

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });

function mockApi(overrides: Record<string, () => Response> = {}) {
  const routes: Record<string, () => Response> = {
    "/api/health": () => json({ status: "ok", provider: "gemini", model: "test-model" }),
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

  it("says so when the API is offline", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("fetch failed"));
    render(<App />);
    expect(await screen.findByText("API offline")).toBeInTheDocument();
  });

  it("shows the server's message when a run cannot be loaded", async () => {
    mockApi({ "/api/samples/edge_harborpoint/report": () => json({ detail: "no saved report for that sample" }, 404) });
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /Harbor Point/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("no saved report for that sample");
  });
});

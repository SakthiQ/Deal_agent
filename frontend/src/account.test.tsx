import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { App } from "./App";
import { setTokenSource } from "./api/client";
import type { LiveRow } from "./lib/live";
import type { Session } from "./lib/session";
import { fixture } from "./test/fixture";

const session = {
  current: vi.fn<Session["current"]>(),
  signIn: vi.fn<Session["signIn"]>(),
  signUp: vi.fn<Session["signUp"]>(),
  confirm: vi.fn<Session["confirm"]>(),
  sendCode: vi.fn<Session["sendCode"]>(),
  signOut: vi.fn<Session["signOut"]>(),
  token: vi.fn<Session["token"]>(),
};
vi.mock("./lib/session", () => ({ openSession: () => session }));

let push: (rows: LiveRow[]) => void = () => undefined;
const stop = vi.fn();
vi.mock("./lib/live", () => ({
  watchRun: (_url: string, _seal: unknown, onRows: (rows: LiveRow[]) => void) => {
    push = onRows;
    return stop;
  },
}));

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
const calls: { path: string; auth: string | null }[] = [];
let runState = "running";

beforeEach(() => {
  calls.length = 0;
  runState = "running";
  session.token.mockResolvedValue("tok");
  vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const path = String(input);
    calls.push({ path, auth: new Headers(init?.headers).get("Authorization") });
    if (path === "/api/health")
      return json({ status: "ok", provider: "g", model: "m", accepts_uploads: true, auth_url: "https://a", realtime_url: "wss://r" });
    if (path === "/api/samples") return json([{ name: "edge_harborpoint", has_report: true }]);
    if (path === "/api/policy") return json([]);
    if (path === "/api/runs") return json([{ run_id: "r1", state: "running" }]);
    if (path === "/api/runs/r1")
      return json({ run_id: "r1", state: runState, error: null, progress: [], report: runState === "done" ? fixture : null });
    return json({ detail: "not found" }, 404);
  });
});
afterEach(() => {
  vi.restoreAllMocks();
  setTokenSource(async () => null);
});

describe("with sign-in set up", () => {
  it("asks a visitor to sign in before uploading, and keeps the samples open", async () => {
    session.current.mockResolvedValue(null);
    render(<App />);
    expect(await screen.findByText("Sign in to upload a deal.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start review" })).not.toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Harbor Point/i })).toBeEnabled();
    expect(calls.some((c) => c.path === "/api/runs")).toBe(false);
  });

  it("shows why a sign-in failed, then signs in and sends the token with run calls only", async () => {
    session.current.mockResolvedValue(null);
    session.signIn.mockRejectedValueOnce(new Error("Invalid email or password")).mockResolvedValueOnce("in");
    const user = userEvent.setup();
    render(<App />);
    await user.type(await screen.findByLabelText("Email"), "ann@example.com");
    await user.type(screen.getByLabelText("Password"), "long-enough");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("ann@example.com")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Start review" })).toBeInTheDocument();
    await waitFor(() => expect(calls.find((c) => c.path === "/api/runs")?.auth).toBe("Bearer tok"));
    expect(calls.find((c) => c.path === "/api/samples")?.auth).toBeNull();
  });

  it("asks a new person for the emailed code before letting them in", async () => {
    session.current.mockResolvedValue(null);
    session.signUp.mockResolvedValue("verify");
    session.sendCode.mockResolvedValue();
    session.confirm.mockRejectedValueOnce(new Error("Invalid OTP")).mockResolvedValueOnce(true);
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: "I need an account" }));
    await user.type(screen.getByLabelText("Email"), "ann@example.com");
    await user.type(screen.getByLabelText(/Password/), "long-enough");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    await user.type(await screen.findByLabelText("Code"), "000000");
    expect(screen.queryByRole("button", { name: "Start review" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Confirm email" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid OTP");
    await user.click(screen.getByRole("button", { name: "Send a new code" }));
    expect(await screen.findByText("A new code is on its way.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Confirm email" }));
    expect(await screen.findByRole("button", { name: "Start review" })).toBeInTheDocument();
  });

  it("sends a code when someone signs in before confirming their email", async () => {
    session.current.mockResolvedValue(null);
    session.signIn.mockReset().mockResolvedValue("verify");
    session.sendCode.mockReset().mockResolvedValue();
    const user = userEvent.setup();
    render(<App />);
    await user.type(await screen.findByLabelText("Email"), "ann@example.com");
    await user.type(screen.getByLabelText("Password"), "long-enough");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Confirm your email")).toBeInTheDocument();
    expect(session.sendCode).toHaveBeenCalledWith("ann@example.com");
  });

  it("shows steps as they arrive live, then opens the report", async () => {
    session.current.mockResolvedValue("ann@example.com");
    const user = userEvent.setup();
    render(<App />);
    await user.click(await screen.findByRole("button", { name: /r1/ }));
    await screen.findByText("Reviewing the deal");
    const line = { ts: "", run_id: "r1", node: "ingestion", status: "ok" as const, seconds: 2, llm_calls: 0, input_tokens: 0, output_tokens: 0 };
    await waitFor(() => expect(push).not.toBe(undefined));
    await act(async () => push([{ run_id: "r1", state: "running", step: 1, line }]));
    expect(await screen.findByText(/^Done in/)).toBeInTheDocument();
    runState = "done";
    await act(async () => push([{ run_id: "r1", state: "done", step: 1, line }]));
    expect(await screen.findByRole("heading", { level: 2, name: "Decline" })).toBeInTheDocument();
    expect(stop).toHaveBeenCalled();
  });
});

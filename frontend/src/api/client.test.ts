import { api, ApiError } from "./client";

afterEach(() => vi.restoreAllMocks());

const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });

describe("api client", () => {
  it("sends the file and the failure switch as a multipart form", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockResolvedValue(reply(200, { run_id: "r1" }));
    await api.startRun(new File(["x"], "deal.pdf"), "extraction");
    const [url, init] = spy.mock.calls[0]!;
    expect(url).toBe("/api/runs");
    const form = (init as RequestInit).body as FormData;
    expect((form.get("file") as File).name).toBe("deal.pdf");
    expect(form.get("fail_inject")).toBe("extraction");
  });

  it("sends the rule set only when one was picked", async () => {
    const spy = vi.spyOn(globalThis, "fetch").mockImplementation(async () => reply(200, { run_id: "r1" }));
    await api.startRun(new File(["x"], "deal.pdf"), "", new File(["y"], "rules.yaml"));
    await api.startRun(new File(["x"], "deal.pdf"), "");
    const sent = spy.mock.calls.map(([, init]) => ((init as RequestInit).body as FormData).has("rules"));
    expect(sent).toEqual([true, false]);
  });

  it("turns an API error into the server's message", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(reply(400, { detail: "Upload a .docx, .md, .pdf file." }));
    await expect(api.startRun(new File(["x"], "a.txt"), "")).rejects.toMatchObject({
      message: "Upload a .docx, .md, .pdf file.",
      status: 400,
    });
  });

  it("explains how to start the API when it is unreachable", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("fetch failed"));
    const err = await api.health().catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).message).toMatch(/uvicorn backend.main:app/);
  });
});

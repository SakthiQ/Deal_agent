import { cleanChunkId, formatSeconds, groupBy, sortRules, tally } from "./format";
import { fixture } from "../test/fixture";

describe("format helpers", () => {
  it("strips the brackets a model sometimes wraps around a chunk id", () => {
    expect(cleanChunkId("[[p15-s9.1-c(h)]]")).toBe("p15-s9.1-c(h)");
    expect(cleanChunkId("p05-s2.1-p01")).toBe("p05-s2.1-p01");
  });

  it("counts verdicts and sorts fails first", () => {
    const t = tally(fixture.compliance_matrix);
    expect(t.pass + t.fail + t.needs_human_review).toBe(fixture.compliance_matrix.length);
    const order = sortRules(fixture.compliance_matrix).map((r) => r.verdict);
    const rank = { fail: 0, needs_human_review: 1, pass: 2 } as const;
    expect(order.map((v) => rank[v])).toEqual([...order.map((v) => rank[v])].sort());
  });

  it("groups by key in a stable order", () => {
    expect(groupBy([{ g: "G2" }, { g: "G1" }, { g: "G2" }], (x) => x.g).map(([k, v]) => [k, v.length])).toEqual([
      ["G1", 1],
      ["G2", 2],
    ]);
  });

  it("formats durations", () => {
    expect(formatSeconds(64.6)).toBe("65 s");
    expect(formatSeconds(125)).toBe("2 min 5 s");
    expect(formatSeconds(undefined)).toBe("n/a");
  });
});

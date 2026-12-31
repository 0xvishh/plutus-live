import { parseChartSpec } from "../chart-spec";

const VALID = '{"type":"line","title":"AAPL close","x":["a","b"],"series":[{"name":"close","data":[1,2]}]}';

describe("parseChartSpec", () => {
  it("parses a complete spec", () => {
    expect(parseChartSpec(VALID)).toEqual({
      type: "line",
      title: "AAPL close",
      x: ["a", "b"],
      series: [{ name: "close", data: [1, 2] }],
    });
  });

  it.each(["line", "bar", "area"])("accepts the %s form", (type) => {
    expect(parseChartSpec(VALID.replace("line", type))?.type).toBe(type);
  });

  it("carries y_label through as yLabel", () => {
    const spec = parseChartSpec(VALID.replace("}]}", '}],"y_label":"USD"}'));
    expect(spec?.yLabel).toBe("USD");
  });

  it("keeps nulls as gaps rather than coercing them to zero", () => {
    const spec = parseChartSpec(VALID.replace("[1,2]", "[null,2]"));
    expect(spec?.series[0].data).toEqual([null, 2]);
  });

  it("rejects a series shorter than x instead of truncating the axis", () => {
    expect(parseChartSpec(VALID.replace("[1,2]", "[1]"))).toBeNull();
  });

  it("rejects a series longer than x", () => {
    expect(parseChartSpec(VALID.replace("[1,2]", "[1,2,3]"))).toBeNull();
  });

  it.each([
    ["empty", ""],
    ["a mid-stream partial object", '{"type":"line","title":"AAPL","x":["a","b'],
    ["a mid-stream partial array", '{"type":"line","title":"A","x":["a"],"series":[{"name":"c","data":[1'],
    ["prose", "here is a chart"],
    ["an unsupported type", VALID.replace('"line"', '"pie"')],
    ["a missing title", VALID.replace('"title":"AAPL close",', "")],
    ["a blank title", VALID.replace('"AAPL close"', '"   "')],
    ["an empty axis", VALID.replace('["a","b"]', "[]")],
    ["no series", VALID.replace('[{"name":"close","data":[1,2]}]', "[]")],
    ["a non-numeric point", VALID.replace("[1,2]", '["1","2"]')],
    ["a JSON array at the root", "[1,2,3]"],
  ])("returns null for %s", (_label, source) => {
    expect(parseChartSpec(source)).toBeNull();
  });

  it("returns null for an axis longer than the cap", () => {
    const n = 1001;
    const x = JSON.stringify(Array.from({ length: n }, (_, i) => i));
    const data = JSON.stringify(Array.from({ length: n }, () => 1));
    expect(parseChartSpec(`{"type":"line","title":"t","x":${x},"series":[{"name":"s","data":${data}}]}`)).toBeNull();
  });

  it("returns null for a spec that never closes, at every prefix length", () => {
    // Every mid-stream prefix of a real spec must be rejected, not just the
    // obviously broken ones — a prefix that happens to be valid JSON would
    // otherwise flash a chart with partial data.
    for (let i = 1; i < VALID.length; i++) {
      expect(parseChartSpec(VALID.slice(0, i))).toBeNull();
    }
  });
});

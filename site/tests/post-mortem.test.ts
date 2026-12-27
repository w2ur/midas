import { describe, it, expect } from "vitest";
import * as fs from "node:fs";
import * as path from "node:path";
import { SRC, sourceFiles } from "./helpers/source-files";
import {
  POST_MORTEM_DRAFT, curves, incidents, months, signed, skill, sourceLink, spread, spreadChart, timeline, words, Words,
} from "@/lib/post-mortem";
import { DAY_ONE } from "@/lib/session";

const PAGE = fs.readFileSync(path.join(SRC, "pages/post-mortem.astro"), "utf-8");
const CONFIG = fs.readFileSync(path.join(SRC, "../astro.config.mjs"), "utf-8");

/** The page's prose: no front matter, style, comment, tag or {expression}. */
function prose(source: string): string {
  let text = source.replace(/^---[\s\S]*?\n---/, "").replace(/<style>[\s\S]*<\/style>/, "").replace(/\{\/\*[\s\S]*?\*\/\}/g, "");
  let out = "";
  let depth = 0;
  let tag = false;
  for (const c of text) {
    if (c === "{") depth += 1;
    else if (c === "}") depth -= 1;
    else if (depth === 0 && c === "<") tag = true;
    else if (depth === 0 && c === ">") tag = false;
    else if (depth === 0 && !tag) out += c;
  }
  return out;
}

describe("the closing page", () => {
  it("types no figure: every number in its prose comes from a result file", () => {
    const allowed = [/\b2026\b/g, /\(5%\)/g, /\(95%\)/g, /\b90%/g, /\b95%/g];
    let text = prose(PAGE);
    expect(text).toContain("How far can luck go?");
    for (const a of allowed) text = text.replace(a, "");
    expect(text.match(/\d+/g) ?? []).toEqual([]);
    // Control: the same reading does find a typed figure.
    expect(prose("---\n---\n<p class=\"x9\">They lost {n} and 12 points</p>")).toMatch(/12/);
  });

  it("stays out of search engines, the sitemap and the site's own links while it is a draft", () => {
    const linking = sourceFiles(SRC).filter((f) => !f.endsWith("post-mortem.astro") && /["'`(]\/post-mortem/.test(fs.readFileSync(f, "utf-8")));
    const excluded = CONFIG.includes('!page.includes("/post-mortem")');
    expect(PAGE).toContain("noindex={POST_MORTEM_DRAFT}");
    expect(excluded).toBe(POST_MORTEM_DRAFT);
    if (POST_MORTEM_DRAFT) expect(linking).toEqual([]);
    else expect(linking.length).toBeGreaterThan(0);
  });

  it("says the orders were simulated and that nothing is advice", () => {
    expect(PAGE).toMatch(/orders were simulated/i);
    expect(PAGE).toMatch(/not(hing here is)? investment advice/i);
  });

  it("starts where the experiment started and stops before the reveal", () => {
    expect(skill.first).toBe(DAY_ONE);
    expect(skill.last).toBe("2026-12-16");
  });
});

describe("its charts", () => {
  it("places every book, its band and zero on one axis", () => {
    const chart = spreadChart(spread.books);
    expect(chart.rows).toHaveLength(spread.books.length);
    for (const r of chart.rows) {
      expect(r.left).toBeGreaterThanOrEqual(0);
      expect(r.left + r.width).toBeLessThanOrEqual(100);
      expect(r.mid).toBeGreaterThan(r.left);
      expect(r.dot > r.left && r.dot < r.left + r.width).toBe(r.place === "inside");
    }
    expect(chart.rows.filter((r) => r.place === "above").map((r) => r.book)).toEqual(spread.books_above_p95);
    expect(chart.ticks.find((t) => t.value === 0)?.at).toBeCloseTo(chart.zero, 9);
  });

  it("draws every fault once, inside the period", () => {
    const bars = timeline(incidents.table, skill.first, skill.last).flatMap((l) => l.bars);
    expect(bars).toHaveLength(incidents.incidents);
    expect(bars.filter((b) => b.open).map((b) => b.id).sort()).toEqual([...incidents.still_open_at_the_end].sort());
    for (const b of bars) expect(b.left).toBeGreaterThanOrEqual(0);
    expect(() => timeline([{ ...incidents.table[0], class: "unheard-of" }], skill.first, skill.last)).toThrow(/no label/);
    expect(months("2026-04-17", "2026-06-10").map((m) => m.label)).toEqual(["May", "Jun"]);
  });
});

describe("its wording helpers", () => {
  it("signs, spells and links", () => {
    expect([signed(3.01), signed(-12.9), signed(-0.04)]).toEqual(["+3.0", "−12.9", "0.0"]);
    expect([words(3), Words(9), words(46)]).toEqual(["three", "Nine", "46"]);
    expect(sourceLink("METHODOLOGY.md#lost-fill-2026-05-21")).toBe("/methodology/changelog#lost-fill-2026-05-21");
    expect(sourceLink("issue:145")).toMatch(/\/issues\/145$/);
    expect(() => sourceLink("rumour:x")).toThrow(/unknown source/);
    for (const i of incidents.table) expect(sourceLink(i.source)).toMatch(/^(\/|https:\/\/github\.com\/)/);
  });
});

describe("the coin-flip curves", () => {
  it("end on the figures quoted beside them, and stay inside their own scale", () => {
    const drawn = curves();
    expect(drawn.map((c) => c.book).sort()).toEqual(spread.books.map((b) => b.book).sort());
    for (const c of drawn) {
      const saved = spread.books.find((b) => b.book === c.book)!;
      expect(c.agent.at(-1)).toBeCloseTo(saved.return_pct, 1);
      expect(c.p95.at(-1)).toBeCloseTo(saved.p95_pct, 1);
      for (const row of [c.p5, c.median, c.p95, c.agent]) expect(row).toHaveLength(c.dates.length);
      expect(Math.min(...c.p5, ...c.agent)).toBeGreaterThanOrEqual(c.low);
      expect(Math.max(...c.p95, ...c.agent)).toBeLessThanOrEqual(c.high);
    }
  });
});

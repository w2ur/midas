import * as fs from "node:fs";
import * as path from "node:path";
import { describe, expect, it } from "vitest";
import { REPO_ROOT } from "@/lib/paths";
import { BIO, CHARACTERS, COMPANIES, DUELS, MACHINES, RULE, SHORT, nameOf, type Lang } from "@/season2/people";
import { REASONS, reason, span, ty, pct } from "@/season2/words";
import { DATA, bioBefore, build, calendar, ending, exchange, inLang, lineOf, load, moods, pickOf, tally, winners } from "@/season2/data";
import { edition, movers } from "@/season2/news";
import { asked, forced, happened } from "@/season2/tell";
import { axis, mean } from "@/season2/chart";
import { figure } from "@/season2/figures.mjs";
import { PATHS, link } from "@/season2/links";
import { contrast } from "./helpers/contrast";

const read = (p: string) => fs.readFileSync(path.join(REPO_ROOT, p), "utf-8");
const LANGS: Lang[] = ["en", "fr"];
const cast = read("v2/duel/cast.py");
/** `"key": "value"` pairs of one dictionary of cast.py. */
const dict = (name: string) => Object.fromEntries([...cast.slice(cast.indexOf(`${name}`)).split("\n}")[0].matchAll(/"([^"]+)": "([^"]+)"/g)].map((m) => [m[1], m[2]]));
const trial = load("trial");

describe("the cast shown is the cast that plays", () => {
  it("has the same characters, machines and duels as v2/duel/cast.py", () => {
    const people = dict("CHARACTERS: dict"), machines = dict("MACHINES: dict");
    expect(Object.keys(people)).toEqual([...CHARACTERS]);
    expect(dict("DUELS: dict")).toEqual(DUELS);
    for (const [id, name] of [...Object.entries(people), ...Object.entries(machines)]) expect(nameOf(id, "en")).toBe(name);
  });
  it("names every company of the lists", () => {
    const names = Object.assign({}, ...["YOLO", "EDDIE", "SATOSHI", "GOLD", "SHARP"].map((n) => dict(`${n} = {`)));
    expect(Object.keys(names).length).toBeGreaterThan(60);
    expect(Object.keys(COMPANIES).sort()).toEqual(Object.keys(names).sort());
  });
  it("has a drawing, a line and a biography for each, in both languages", () => {
    for (const c of CHARACTERS) {
      for (const mood of ["calm", "win", "lose"]) expect(figure(c, { mood })).toMatch(/^<svg/);
      for (const l of LANGS) { expect(SHORT[c][l]).toBeTruthy(); expect(BIO[c][l]).toBeTruthy(); }
    }
    for (const m of MACHINES) { expect(figure(m)).toMatch(/^<svg/); for (const l of LANGS) expect(RULE[m][l]).toBeTruthy(); }
    const voices = JSON.stringify(JSON.parse(read("v2/voices.json")));
    for (const c of CHARACTERS) expect(voices).toContain(JSON.stringify(BIO[c][c === "frenchie" ? "fr" : "en"]).slice(1, -1));
  });
});

describe("every refusal has words a visitor understands", () => {
  const engine = read("v2/duel/engine.py"), checks = read("v2/duel/textcheck.py"), play = read("v2/duel/play.py");
  const found = [
    ...[...engine.matchAll(/return None, "([^"]+)"/g)].map((m) => m[1]),
    ...[...engine.matchAll(/\.refuse\([^"]*"([^"]+)"/g)].map((m) => m[1]),
    ...[...checks.matchAll(/reasons\.append\(f?"([^":]+)/g)].map((m) => m[1]),
    ...[...play.matchAll(/"status": "(?:removed|none|absent)", "why": "([^"]+)"/g)].map((m) => m[1]),
  ];
  it("knows each reason the program can save", () => {
    expect(found.length).toBeGreaterThan(20);
    for (const why of found) expect(reason(why, "en"), why).not.toBe("a technical fault");
  });
  it("keeps no reason the program no longer has", () => {
    const all = ["v2", "v2/duel"].flatMap((d) => fs.readdirSync(path.join(REPO_ROOT, d)).filter((f) => f.endsWith(".py")).map((f) => read(`${d}/${f}`))).join("");
    const flat = all.replace(/"\s*\n\s*f?"/g, "");
    for (const key of Object.keys(REASONS)) expect(flat.includes(key), key).toBe(true);
  });
  it("calls an unknown one a technical fault and never prints it", () => {
    expect(reason("Traceback /home/x", "fr")).toBe("une panne technique");
  });
});

describe("the trial week", () => {
  it("replays to the scores the ledger saved", () => {
    expect(trial.sound).toBe(true);
    expect(trial.weeks[0].score!.week_score.yolo).toBeCloseTo(7.24, 2);
    expect(tally(winners(trial.weeks[0].score!.week_score, trial.weeks[0].score!.duels))).toEqual({ ai: 1, machines: 4 });
  });
  it("notices books that do not match the saved scores", () => {
    const raw = fs.readFileSync(path.join(REPO_ROOT, "site/src/season2/trial/ledger.jsonl"), "utf-8").trim().split("\n").map((x) => JSON.parse(x));
    const records = [14, 16, 18].map((d) => JSON.parse(read(`site/src/season2/trial/sessions/2026-12-${d}.json`)));
    expect(build("trial", raw, records).sound).toBe(true);
    const fill = raw.find((e) => e.kind === "fill");
    fill.shares *= 1.5;
    expect(build("trial", raw, records).sound).toBe(false);
  });
  it("shows every text in both languages", () => {
    for (const s of trial.sessions) for (const p of s.posts.filter((p) => p.status === "published")) for (const l of LANGS) expect(inLang(s, p.id, p.text, p.lang, l)!.lang, p.id).toBe(l);
  });
  it("finds the hand-picked words in the texts they name", () => {
    for (const l of LANGS) expect(lineOf(trial, trial.weeks[0], l)!.by).toBe("satoshi");
    for (const s of trial.sessions) { expect(pickOf(trial, trial.weeks[0]).exchanges?.[s.day]).toBeTruthy(); expect(exchange(trial, trial.weeks[0], s)).toHaveLength(2); }
  });
});

// Regression: 9285bb1ce — found by the review of the first version of these pages.
describe("what the trial week never showed", () => {
  const raw = () => fs.readFileSync(path.join(REPO_ROOT, "site/src/season2/trial/ledger.jsonl"), "utf-8").trim().split("\n").map((x) => JSON.parse(x));
  const records = [14, 16, 18].map((d) => JSON.parse(read(`site/src/season2/trial/sessions/2026-12-${d}.json`)));
  it("an order whose fields are not words breaks nothing", () => {
    for (const bad of [5, true, [], {}, null, "<b>x</b>", "see evil.com/now", "a".repeat(50), ""]) {
      const events = raw(), refusal = events.find((e) => e.kind === "refuse" && e.stage === "saving");
      refusal.order = { action: "MOVE_STOP", ticker: bad, why: bad, stop: bad };
      const s = build("trial", events, records), a = s.weeks[0].acts.find((x) => x.id === refusal.id)!;
      for (const l of LANGS) {
        expect(asked(a, l)).toMatch(/unreadable|illisible/);
        expect(JSON.stringify(edition(s, s.weeks[0], l))).not.toMatch(/undefined|NaN|<b>|function/);
      }
    }
  });
  it("prints a name it does not know as it was written", () => {
    const events = raw(), refusal = events.find((e) => e.kind === "refuse" && e.stage === "saving");
    for (const t of ["Nvidia", "$TSLA", "BRK.B", "constructor", "Procter & Gamble"]) {
      refusal.order = { action: "SELL", ticker: t };
      expect(asked(build("trial", events, records).weeks[0].acts.find((x) => x.id === refusal.id)!, "en")).toBe(`Sells all its ${t}`);
    }
  });
  it("prints the same issue once the next week has begun", () => {
    const events = raw(), more = [...events, { kind: "freeze", day: "2026-12-18", ticker: "SOL-USD", why: "x" }, { kind: "close", day: "2026-12-18", closes: { "BTC-USD": 1 } }];
    const [a, b] = [events, more].map((x) => { const s = build("season-2", x, []); return edition(s, s.weeks[0], "en"); });
    expect(b).toEqual(a);
    expect(build("season-2", more, []).weeks[0].points).toEqual(build("season-2", events, []).weeks[0].points);
    expect([...a.up, ...a.down].some((m) => m.owners.length > 0)).toBe(true);
  });
  it("counts what follows a week’s score in the next week", () => {
    const events = raw(), last = events.findLast((e) => e.kind === "score"), some = events.find((e) => e.kind === "expire" || e.kind === "fill");
    const late = { ...some, kind: "expire", day: last.day, id: "late" };
    const s = build("season-2", [...events, late], []);
    expect(s.weeks[0].acts.map((a) => a.id)).not.toContain("late");
    expect(s.weeks[1].acts.map((a) => a.id)).toContain("late");
  });
  it("starts week 1 from each name’s first price", () => {
    const events = raw(), i = events.findIndex((e) => e.kind === "close"), whole = events[i].closes;
    const crypto = Object.fromEntries(Object.entries(whole).filter(([t]) => t.endsWith("-USD")));
    events[i] = { ...events[i], closes: crypto };
    expect(Object.keys(build("trial", events, records).weeks[0].closes.before).length).toBe(Object.keys(whole).length);
  });
  it("tells both kinds of forced sale", () => {
    for (const cause of ["protective", "protective-opening"]) {
      const a = { kind: "fill", side: "SELL", cause, account: "yolo", id: "x", day: "2027-02-02", ticker: "NVDA", price: 85, gain: -5 } as never;
      expect(forced(a)).toBe(true);
      expect(happened(a, "en")).toContain("sold automatically");
    }
  });
  it("lists only rises as rises, and only falls as falls", () => {
    const w = trial.weeks[0], after = Object.fromEntries(Object.entries(w.closes.before).map(([t, p], i) => [t, p * (i < 2 ? 0.9 : 1.1)]));
    const e = edition(trial, { ...w, closes: { ...w.closes, after } }, "en");
    expect(e.down).toHaveLength(2);
    expect(e.up.every((m) => m.change > 0)).toBe(true);
  });
  it("never says a winner lost, whoever wins", () => {
    const w = trial.weeks[0], week_score = Object.fromEntries([...CHARACTERS.map((c) => [c, 3]), ...MACHINES.map((m) => [m, 1])]);
    for (const [duels, not] of [[Object.fromEntries(Object.keys(DUELS).map((c) => [c, c])), /loses to|heaviest/], [Object.fromEntries(Object.keys(DUELS).map((c) => [c, null])), /loses to|saves|dominates|heaviest/]] as const)
      expect(edition(trial, { ...w, score: { ...w.score!, week_score, duels } }, "en").standfirst).not.toMatch(not);
  });
  it("shows the biography a character really carried", () => {
    const s = trial.sessions[2];
    expect(bioBefore(trial, s, s.bios[0], "en")).toBe(BIO.satoshi.en);
    const lost = { ...s.bios[0], status: "removed" }, later = { ...s, bios: [lost] }, twice = { ...s, bios: [s.bios[0], lost] };
    expect(bioBefore({ ...trial, sessions: [twice] }, twice, lost, "en")).toBe(s.bios[0].text);
    expect(bioBefore({ ...trial, sessions: [...trial.sessions, later] }, later, lost, "en")).toBe(s.bios[0].text);
  });
});

describe("the seasons on disk", () => {
  it("load and replay, whatever happened in them", () => {
    const ids = fs.readdirSync(DATA).filter((d) => fs.existsSync(path.join(DATA, d, "sessions")));
    expect(ids.length).toBeGreaterThan(0);
    for (const id of ids) { const s = load(id); expect(s.sound, id).toBe(true); expect(s.sessions.length, id).toBeGreaterThan(0); }
  });
  it("counts ten weeks", () => expect(calendar("season-2").weeks).toBe(10));
});

describe("words", () => {
  it("nobody loses a tie", () => expect(Object.values(moods({ yolo: 1, "momentum-3": 1 }))).not.toContain("lose"));
  it("cuts the line of the week at a sentence, short enough for a phone", () => {
    const text = "One is long enough to be left out of the whole thing, surely, since it goes on and on and on. Two. Three is the end.";
    expect(ending(text, 40)).toBe(2);
    expect(ending("I am down 2.76% today. It hurts.", 12)).toBe(1); // a decimal point ends nothing
    expect(ending("Down 2.76% today.", 5)).toBe(1);
  });
  it("writes signs, spaces and spans the way each language does", () => {
    expect(pct(-0.001, "en")).toBe("0.00%");
    expect(pct(-2.5, "fr")).toBe("−2,50\u00a0%");
    expect(ty("l'or : 10 000 $ ?", "fr")).toBe("l’or\u00a0: 10\u202f000\u00a0$\u00a0?");
    expect(ty("à -1.90% et -2.5 %", "fr")).toBe("à −1,90\u00a0% et −2,5\u00a0%");
    // Seen on 1 January 2027: a translation kept the English way of writing an amount.
    expect(ty("Pour $14.00, $3,900 et $1,234.50.", "fr")).toBe("Pour 14,00\u00a0$, 3\u202f900\u00a0$ et 1\u202f234,50\u00a0$.");
    expect(ty("For $14.00.", "en")).toBe("For $14.00.");
    expect(span("2027-02-01", "2027-02-05", "fr")).toBe("du 1er au 5 février");
    expect(span("2027-03-29", "2027-04-02", "en")).toBe("29 March to 2 April");
  });
  it("tells an absurd order without breaking", () => {
    for (const l of LANGS) for (const a of [{ account: "yolo", kind: "refuse" }, { account: "yolo", kind: "refuse", action: "HOLD", ticker: "???" }, { account: "yolo", kind: "refuse", action: "BUY", ticker: "ZZZ" }]) expect(asked(a as never, l)).not.toMatch(/undefined|NaN/);
  });
});

describe("the charts of the newspaper", () => {
  it("run from zero to the judged figures, one point per weekday", () => {
    const w = trial.weeks[0], days = w.points.map((p) => p.day);
    expect(days).toEqual(["2026-12-11", "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]);
    for (const id of [...CHARACTERS, ...MACHINES]) {
      expect(w.points[0].values[id], id).toBeCloseTo(0, 6);
      expect(w.points.at(-1)!.values[id], id).toBeCloseTo(w.score!.season_score[id], 6);
    }
  });
  it("agree with the board each episode shows", () => {
    // The trial's sessions sat before the open: Wednesday's shows Tuesday evening's figures.
    // The season's sit after the close, on the evening's own (see the live test below).
    const s = trial.sessions[1], p = trial.weeks[0].points.find((x) => x.day === "2026-12-15")!;
    const stocks = CHARACTERS.filter((c) => !s.board!.holdings[c].some((h) => h.ticker.endsWith("-USD")));
    expect(stocks.length).toBeGreaterThan(3);
    for (const c of stocks) expect(p.values[c]).toBeCloseTo(s.board!.score[c], 6);
  });
  it("keep the evening’s figure when the night’s cryptocurrencies arrive", () => {
    const open = { kind: "open", capital: 10_000, accounts: ["satoshi"] };
    const events = [open, { kind: "close", day: "2027-02-01", part: "crypto", closes: { "BTC-USD": 100 } },
      { kind: "fill", account: "satoshi", id: "a", day: "2027-02-02", side: "BUY", ticker: "BTC-USD", shares: 50, price: 100, amount: 5000, fee: 0 },
      { kind: "close", day: "2027-02-02", part: "crypto", closes: { "BTC-USD": 110 } }, { kind: "close", day: "2027-02-03", part: "stocks", closes: {} }, { kind: "close", day: "2027-02-03", part: "crypto", closes: { "BTC-USD": 200 } },
      { kind: "score", week: 1, day: "2027-02-05", values: { satoshi: 15_000 }, week_score: {}, season_score: { satoshi: 50 }, duels: {}, ranking: [], forfeit: {} }];
    expect(build("season-2", events, []).weeks[0].points.map((p) => [p.day, p.values.satoshi])).toEqual([["2027-01-29", 0], ["2027-02-01", 0], ["2027-02-02", 5], ["2027-02-03", 5], ["2027-02-05", 50]]);
  });
  it("keep every figure and zero inside the scale, with few round marks", () => {
    for (const v of [[0], [7.24, -5.7], [0.03, 0.01], [-40, -2], [310, -80], [5, -5], [1e-9]]) {
      const { lo, hi, ticks } = axis(v);
      expect(lo).toBeLessThanOrEqual(Math.min(0, ...v)); expect(hi).toBeGreaterThanOrEqual(Math.max(...v) - 1e-6);
      expect(hi).toBeGreaterThan(lo); expect(ticks).toContain(0); expect(ticks.length).toBeLessThanOrEqual(6);
    }
    expect(mean([1, 2, 6])).toBe(3);
  });
});

describe("The Fictional Times", () => {
  it("says who is level with the first, and which evening was missed", () => {
    const w = trial.weeks[0], score = { ...w.score!, first: ["frenchie", "pincher"], last: ["sharp"], forfeit: { first: "frenchie", last: "sharp" } };
    const sessions = [{ ...w.sessions[0], status: "missed" as const }, ...w.sessions.slice(1)];
    const e = edition(trial, { ...w, score, sessions }, "fr");
    expect(e.lead[0]).toContain("à égalité avec La Pince, que le règlement départage");
    expect(e.lead[0].match(/égalité/g)).toHaveLength(1);
    expect(e.notices.join(" ")).toContain("Séance du 14 décembre manquée");
    expect(edition(trial, w, "fr").lead[0]).not.toContain("égalité");
  });
  it("prints the ledger’s figures, in both languages, whatever the result", () => {
    const w = trial.weeks[0];
    for (const l of LANGS) {
      const e = edition(trial, w, l);
      expect(e.rows).toHaveLength(12);
      expect(e.rows[0].week).toBeCloseTo(7.24, 2);
      expect(JSON.stringify(e)).not.toMatch(/undefined|NaN|null/);
    }
    for (const ai of [0, 1, 2, 3, 5]) for (const l of LANGS) {
      const duels = Object.fromEntries(Object.entries(DUELS).map(([c, m], i) => [c, i < ai ? c : ai === 2 && i === 4 ? null : m]));
      const e = edition(trial, { ...w, n: ai + 1, score: { ...w.score!, duels } }, l);
      expect(e.headline).not.toMatch(/undefined|NaN/);
    }
  });
  it("leaves out a name whose shares were divided in the week", () => {
    const w = trial.weeks[0], t = movers(w)[0].t;
    expect(movers({ ...w, divided: [t] }).map((m) => m.t)).not.toContain(t);
  });
});

describe("the rules in French", () => {
  const en = read("v2/RULES.md"), fr = read("site/src/season2/rules.fr.md");
  const count = (s: string, re: RegExp) => (s.match(re) ?? []).length;
  it("has the same headings, items and table rows", () => {
    for (const re of [/^#+ /gm, /^\s*(?:[-*]|\d+\.) /gm, /^\|/gm]) expect(count(fr, re)).toBe(count(en, re));
  });
  it("carries the same figures and tickers", () => {
    // 10,000 / 10 000, 0.05 / 0,05: one form. Dates and times are written differently, so the day numbers stay.
    const nums = (s: string, l: Lang) => [...(l === "fr" ? s.replace(/(\d)[\u00a0\u202f ](?=\d{3}(?!\d))/g, "$1").replace(/(\d),(?=\d)/g, "$1.") : s.replace(/(\d),(?=\d{3})/g, "$1")).matchAll(/\d+(?:\.\d+)?/g)].map((m) => m[0]);
    const a = new Set(nums(en, "en")), b = new Set(nums(fr, "fr"));
    expect([...a].filter((x) => !b.has(x))).toEqual([]);
    expect([...b].filter((x) => !a.has(x))).toEqual([]);
    for (const t of Object.keys(COMPANIES)) expect(count(fr, new RegExp(`\\b${t}\\b`, "g")), t).toBeGreaterThan(0);
  });
});

describe("the pages", () => {
  it("have an address in each language, and French under /fr", () => {
    for (const p of Object.values(PATHS)) { expect(p.fr.startsWith("/fr")).toBe(true); expect(p.en.startsWith("/fr")).toBe(false); }
    expect(link("episode", "fr", "2027-02-01")).toBe("/fr/episode/2027-02-01");
  });
  it("say on every page that the money is pretend, and count visits without the query string", () => {
    const layout = read("site/src/season2/ui/Layout.astro");
    expect(layout).toContain("Pretend money. Not investment advice.");
    expect(layout).toContain("Argent fictif. Aucun conseil en investissement.");
    expect(layout).toMatch(/data-exclude-search="true" data-exclude-hash="true"/);
  });
  it("keep text readable on their grounds, light and dark", () => {
    const full = (h: string) => (h.length === 4 ? `#${[...h.slice(1)].map((c) => c + c).join("")}` : h);
    const pairs = (file: string, names: [string, string][]) => {
      const css = read(`site/src/season2/ui/${file}`);
      const sets = [...css.matchAll(/\{(--g:[^}]+)\}/g)].map((m) => Object.fromEntries(m[1].split(";").filter((x) => x.startsWith("--")).map((x) => x.split(":"))));
      expect(sets).toHaveLength(2);
      for (const s of sets) for (const [a, b] of names) expect(contrast(full(a.startsWith("--") ? s[a] ?? sets[0][a] : a), full(s[b] ?? sets[0][b])), `${file} ${a} on ${b}`).toBeGreaterThanOrEqual(4.5);
    };
    pairs("comic.css", [["--t", "--g"], ["#111111", "--p"], ["--m", "--p"], ["#a3210f", "--p"]]);
    pairs("paper.css", [["--i", "--g"], ["--m", "--g"], ["--b", "--g"]]);
  });
});

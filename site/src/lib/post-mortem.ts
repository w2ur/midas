// The closing page's figures. Every number the page prints is read here from
// docs/post-mortem/results/*.json, which scripts/post_mortem/write_results.py
// writes and tests/test_post_mortem_results.py re-derives. Nothing is typed.
import * as fs from "node:fs";
import * as path from "node:path";
import { REPO_ROOT } from "./paths";
import { TRADING_AGENTS } from "./roster";

/** While true the page is kept out of the sitemap and out of search engines, and says so. */
export const POST_MORTEM_DRAFT = false;

/** Orders carry a fee from this day on (METHODOLOGY changelog, "Fee model introduced"). */
export const FEES_FROM = "2026-06-13";

const FOLDER = path.join(REPO_ROOT, "docs", "post-mortem", "results");

function read<T>(name: string): T {
  return JSON.parse(fs.readFileSync(path.join(FOLDER, `${name}.json`), "utf-8")) as T;
}

export interface Interval { blocks: number; lead_pp: number; low_pp: number; high_pp: number; t: number; visible_pp: number }
export interface SkillBook {
  book: string; return_pct: number; benchmark_quoted_in: string | null;
  lead_published_pp: number; lead_pp: number; lead_coinflip_pp: number;
  mean_exposure_pct: number; cash_effect_pp: number; market_adjusted: { slope: number; lead_pp: number; t: number; visible_pp: number }; vs_benchmark: Interval; vs_coinflip: Interval;
}
export interface SpreadBook {
  book: string; return_pct: number; p5_pct: number; median_pct: number; p95_pct: number;
  beaten_share_pct: number; published_toss_rank_pct: number;
}
export interface Incident {
  id: string; class: string; caught_by: string; start: string; end: string; what: string; source: string;
  days: number; rows_moved: number;
}
export interface Share { n: number; of: number; pct: number; low_pct: number; high_pct: number }

export const skill = read<{
  first: string; last: string; weeks: number; dollar_vs_euro_pct: number; books: SkillBook[];
  ahead_of_benchmark: number; ahead_of_benchmark_published: number; ahead_of_coinflip: number; ahead_of_both: number;
  books_whose_interval_excludes_zero: string[]; smallest_visible_pp: number; largest_visible_pp: number;
  mean_lead_pp: number; desk: { vs_benchmark: Interval };
  market_adjusted: { smallest_visible_pp: number; largest_visible_pp: number; best_book: { book: string; familywise_p: number; single_book_as_good_p: number; familywise_as_good_p: number; flips: number } }; best_book_vs_coinflip: { familywise_p: number; book: string };
}>("skill");
export const spread = read<{ tosses: number; books: SpreadBook[]; books_above_p95: string[]; books_below_p5: string[]; books_above_median: number }>("coinflip_spread");
export const euro = read<{
  manager_minus_baseline_pp: number;
  window_as_published: { market_return_pct: number; exposure_leg_pp: number };
  window_in_euros: { market_return_pct: number; exposure_leg_pp: number };
}>("euro_reference");
export const mandates = read<{
  sessions: number; orders: number; fills: number; own_cancels_pct: number; years_to_see_5pp_min: number; years_to_see_5pp_max: number;
  forex: { euro_first_fills: number }; books: { book: string; tracking_error_pp: number; ir_needed_for_5pp: number; invested_pct: number }[];
}>("mandates");
export const incidents = read<{
  incidents: number; changes: number; median_days: number; present_by: string; present_early: number; within_two_weeks: number; six_weeks_or_more: number; detector_known: number; published_rows_moved: number;
  incidents_that_moved_rows: number; by_class: Record<string, number>; by_detector: Record<string, number>;
  sessions_lost: string[]; sessions_lost_not_disclosed: string[]; still_open_at_the_end: string[];
  session_concerns: { filed: number; open_without_answer: number }; table: Incident[];
}>("incidents");
export const reasoning = read<{
  orders: number;
  all: { figures: number; judged: number; wrong: number; inherited: number; wrong_pct: number; wrong_low_pct: number; wrong_high_pct: number };
  fee: { state_the_old_rate: number; state_the_charged_rate: number };
  outside: { buys_before: number; with_figure_before: number; buys_after: number; with_figure_after: number };
}>("reasoning");
export const judgement = read<{
  decisions: number; trader_orders: number; manager_notes: number; read_twice: number;
  agreement_on_random_sample: Record<string, Share>; ground: Record<string, Share>; buy_ground: Record<string, Share>;
  buys_with_exit: Share; with_exit: Share; losses: Record<string, Share>; loss_answers_upheld: Share;
  stops_sold_at_once: string[];
  conflicts: {
    flagged: number; upheld: number; missed_in_random_sample: number; upheld_share: Share;
    by_fault: { agent: number; platform: number }; cases: { id: string; fault: string; why: string }[];
  };
}>("judgement");
export const cost = read<{
  actions: { runs: number; hours: number; billed_usd: number; at_public_rate_usd: number };
  prompts: { sessions: number; sessions_counted: number; median_tokens_per_session: number };
  changes: { by_kind: Record<string, number> };
}>("cost");
export const readers = read<{ week_from: string; week_to: string; visitors_that_week: number; github_stars: number; visits_counted_since: string }>("readers");

const NAMES = new Map<string, string>(TRADING_AGENTS.map((a) => [a.id, a.display_name]));

export function bookName(id: string): string {
  const name = NAMES.get(id);
  if (!name) throw new Error(`post-mortem: no display name for ${id}`);
  return name;
}

export function find<T extends { book: string }>(rows: T[], book: string): T {
  const row = rows.find((r) => r.book === book);
  if (!row) throw new Error(`post-mortem: ${book} is missing from a result file`);
  return row;
}

/** A signed figure with a true minus sign: +3.0, −12.9, 0.0. */
export function signed(x: number, digits = 1): string {
  const text = Math.abs(x).toFixed(digits);
  if (Number(text) === 0) return text;
  return `${x > 0 ? "+" : "−"}${text}`;
}

export function plain(x: number, digits = 0): string {
  return x.toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: digits });
}

const SMALL = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve"];
/** A small whole number in words, any other in figures. */
export function words(x: number): string {
  return Number.isInteger(x) && x >= 0 && x < SMALL.length ? SMALL[x] : plain(x);
}
/** The same, to open a sentence. */
export function Words(x: number): string {
  const w = words(x);
  return w.charAt(0).toUpperCase() + w.slice(1);
}

export function day(iso: string): string {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "long", timeZone: "UTC" });
}

export interface SpreadRow extends SpreadBook { name: string; left: number; width: number; mid: number; dot: number; place: "inside" | "above" | "below" }
export interface SpreadChart { rows: SpreadRow[]; ticks: { value: number; at: number }[]; zero: number }

/** Positions, in percent of the plot width, on one axis shared by every book. */
export function spreadChart(books: SpreadBook[]): SpreadChart {
  const all = books.flatMap((b) => [b.p5_pct, b.p95_pct, b.return_pct]);
  const step = 10;
  const low = Math.floor(Math.min(...all) / step) * step;
  const high = Math.ceil(Math.max(...all) / step) * step;
  const at = (v: number) => ((v - low) / (high - low)) * 100;
  const rows = books.map((b) => ({
    ...b,
    name: bookName(b.book),
    left: at(b.p5_pct),
    width: at(b.p95_pct) - at(b.p5_pct),
    mid: at(b.median_pct),
    dot: at(b.return_pct),
    place: b.return_pct > b.p95_pct ? ("above" as const) : b.return_pct < b.p5_pct ? ("below" as const) : ("inside" as const),
  }));
  const ticks = [];
  for (let v = Math.ceil(low / (step * 2)) * step * 2; v <= high; v += step * 2) ticks.push({ value: v, at: at(v) });
  return { rows, ticks, zero: at(0) };
}

export const CLASS_LABEL: Record<string, string> = {
  calculation: "Wrong arithmetic",
  data: "Bad or missing prices",
  code: "Lost or overwritten records",
  schedule: "Late or missing runs",
  instruction: "Agents told something false",
  process: "Habits",
  design: "Design",
};
export const DETECTOR_LABEL: Record<string, string> = {
  guard: "an automatic check",
  alarm_unread: "an alarm nobody read",
  review: "a deliberate review",
  chance: "chance",
  post_mortem: "this post-mortem",
  unrecorded: "not recorded",
};

export interface Bar extends Incident { left: number; width: number; open: boolean }

export function timeline(rows: Incident[], first: string, last: string): { label: string; bars: Bar[] }[] {
  const t = (d: string) => Date.parse(`${d}T00:00:00Z`);
  const span = t(last) - t(first) + 86_400_000;
  const known = new Set(Object.keys(CLASS_LABEL));
  const stray = rows.find((r) => !known.has(r.class) || !(r.caught_by in DETECTOR_LABEL));
  if (stray) throw new Error(`post-mortem: ${stray.id} has a class or detector with no label`);
  return Object.entries(CLASS_LABEL)
    .map(([key, label]) => ({
      label,
      bars: rows
        .filter((r) => r.class === key)
        .sort((a, b) => a.start.localeCompare(b.start) || b.days - a.days)
        .map((r) => ({ ...r, open: !r.end, left: ((t(r.start) - t(first)) / span) * 100, width: Math.max((r.days * 86_400_000 * 100) / span, 0.6) })),
    }))
    .filter((g) => g.bars.length > 0);
}

export function months(first: string, last: string): { label: string; at: number }[] {
  const from = Date.parse(`${first}T00:00:00Z`);
  const span = Date.parse(`${last}T00:00:00Z`) - from + 86_400_000;
  const out = [];
  const d = new Date(`${first.slice(0, 7)}-01T00:00:00Z`);
  for (d.setUTCMonth(d.getUTCMonth() + 1); d.getTime() <= from + span; d.setUTCMonth(d.getUTCMonth() + 1)) {
    out.push({ label: d.toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" }), at: ((d.getTime() - from) / span) * 100 });
  }
  return out;
}

const REPO = "https://github.com/w2ur/midas";
/** Where a reader can check an incident: a changelog entry, a commit, an issue or a file. */
export function sourceLink(source: string): string {
  const [kind, ref] = source.startsWith("METHODOLOGY.md#") ? ["entry", source.slice(15)] : [source.slice(0, source.indexOf(":")), source.slice(source.indexOf(":") + 1)];
  if (kind === "entry") return /^[a-z0-9-]+$/.test(ref) ? `/methodology/changelog#${ref}` : "/methodology/changelog";
  if (kind === "commit") return `${REPO}/commit/${ref}`;
  if (kind === "issue") return `${REPO}/issues/${ref}`;
  if (kind === "file") return `${REPO}/blob/main/${ref}`;
  throw new Error(`post-mortem: unknown source ${source}`);
}

interface PathBook { book: string; dates: string[]; p5_pct: number[]; median_pct: number[]; p95_pct: number[]; agent: [string, number][] }
export interface Curve {
  book: string; dates: string[]; p5: number[]; median: number[]; p95: number[]; agent: number[];
  low: number; high: number; ticks: number[]; months: { i: number; label: string }[]; place: "inside" | "above" | "below";
}

/** Each agent's daily return beside the daily range of its coin flips, best against its flips first. */
export function curves(): Curve[] {
  const { books } = read<{ books: PathBook[] }>("coinflip_paths");
  const rank = (b: PathBook) => find(spread.books, b.book).beaten_share_pct;
  return [...books].sort((a, b) => rank(b) - rank(a)).map((b) => {
    // A day with no valuation of the agent (a weekend, a lost session) keeps the last one.
    const own = new Map(b.agent);
    let last = b.agent[0][1];
    const agent = b.dates.map((d) => (last = own.get(d) ?? last));
    const all = [...b.p5_pct, ...b.p95_pct, ...agent, 0];
    const min = Math.min(...all), max = Math.max(...all);
    const step = [1, 2, 5, 10, 20, 50].find((s) => (max - min) / s <= 5) ?? 100;
    const low = Math.floor(min / step) * step, high = Math.ceil(max / step) * step;
    const ticks = [];
    for (let v = low; v <= high; v += step) ticks.push(v);
    const labels = b.dates.flatMap((d, i) => (d.endsWith("-01") ? [{ i, label: new Date(`${d}T00:00:00Z`).toLocaleDateString("en-GB", { month: "short", timeZone: "UTC" }) }] : []));
    const end = agent.at(-1)!;
    return {
      book: b.book, dates: b.dates, p5: b.p5_pct, median: b.median_pct, p95: b.p95_pct, agent, low, high, ticks, months: labels,
      place: end > b.p95_pct.at(-1)! ? "above" : end < b.p5_pct.at(-1)! ? "below" : "inside",
    };
  });
}

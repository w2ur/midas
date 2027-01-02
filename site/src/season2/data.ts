/**
 * What the program published, read at build time: `v2/data/<season>/ledger.jsonl` and
 * `sessions/<date>.json`. Nothing here decides a score: scores are the ledger's own `score`
 * lines. Books are followed only to show the days between two scores, and `sound` says
 * whether they agree with every score the program saved.
 */
import fs from "node:fs";
import path from "node:path";
import { REPO_ROOT } from "@/lib/paths";
import { BIO, CHARACTERS, DUELS, type Lang } from "./people";
import picksFile from "./picks.json";

export interface Model { service?: string; model?: string }
export interface Post {
  id: string; by: string; kind: "post" | "reply"; lang: Lang; to: string[]; model?: Model;
  status: "published" | "removed" | "none"; text?: string; why?: string;
}
export interface Bio { by: string; of: string; week: number; status: string; text?: string; lang?: Lang; why?: string }
export interface Text { text: string; lang: Lang; /** why it could not be translated */ untranslated?: string }
export interface Act {
  kind: "order" | "refuse" | "fill" | "expire" | "stop"; account: string; id: string; day: string; ticker?: string;
  action?: string; usd?: number; stop?: number; limit?: number; why?: string; reason?: string; stage?: string;
  side?: "BUY" | "SELL"; cause?: string; price?: number; amount?: number; fee?: number; gain?: number;
}
export interface Holding { ticker: string; value: number; gain: number }
export interface Board { score: Record<string, number>; since: Record<string, number>; fees: Record<string, number>; holdings: Record<string, Holding[]>; cash: Record<string, number> }
export interface Session {
  day: string; week: number; status: "played" | "missed"; why?: string; order: string[];
  characters: Record<string, { status: string; why?: string; by?: Model; private_thought?: string; withheld?: string[] }>;
  posts: Post[]; bios: Bio[]; translations: Record<string, { lang?: Lang; text?: string; original?: true; why?: string }>;
  /** what each account ordered that evening, and what happened to it since the session before */
  orders: Act[]; since: Act[]; board: Board | null;
}
export interface Score { week: number; day: string; week_score: Record<string, number>; season_score: Record<string, number>; duels: Record<string, string | null>; ranking: string[]; /** everyone level on that place, before the rules choose one */ first?: string[]; last?: string[]; forfeit: { first: string; last: string } }
export interface Week { n: number; slug: string; days: string[]; sessions: Session[]; score: Score | null; acts: Act[]; /** the books when the week was judged */ board: Board | null; /** day by day, from the start to the day it was judged */ points: Point[]; closes: { before: Record<string, number>; after: Record<string, number> }; /** divided this week: their two closes are not in the same unit */ divided: string[]; fees: Record<string, number>; bio: Bio | null }
/** What each account has gained since the start, in percent, at the end of a weekday. */
export interface Point { day: string; values: Record<string, number> }
export interface Season { id: string; trial: boolean; start: string; end: string; weeks: Week[]; sessions: Session[]; board: Board | null; sound: boolean; freezes: { ticker: string; day: string; week: number }[] }

type Event = Record<string, any>;
export const DATA = path.join(REPO_ROOT, "v2", "data");
const TRIAL = path.join(REPO_ROOT, "site", "src", "season2", "trial");
export const LIVE = "season-2";
export const START = "2027-02-01";
export const END = "2027-04-09";

export const addDays = (day: string, n: number): string => new Date(Date.parse(`${day}T12:00:00Z`) + n * 864e5).toISOString().slice(0, 10);
const pc = (now: number, before: number): number => Math.round((now / before - 1) * 1e4) / 100 + 0;

/** The calendar a season's name says: Monday, Wednesday and Friday of each week. */
export function calendar(id: string): { start: string; weeks: number } {
  if (id === LIVE) return { start: START, weeks: 10 };
  if (id === "trial") return { start: "2026-12-14", weeks: 1 };
  const m = /^rehearsal-(\d{4}-\d\d-\d\d)-([1-9])w$/.exec(id);
  if (!m) throw new Error(`${id} is not a season`);
  return { start: m[1], weeks: Number(m[2]) };
}

export function load(id: string, dir = id === "trial" ? TRIAL : path.join(DATA, id)): Season {
  const read = (f: string) => fs.readFileSync(path.join(dir, f), "utf-8");
  const events: Event[] = fs.existsSync(path.join(dir, "ledger.jsonl"))
    ? read("ledger.jsonl").split("\n").filter(Boolean).map((l) => JSON.parse(l)) : [];
  const folder = path.join(dir, "sessions");
  const records: Event[] = fs.existsSync(folder)
    ? fs.readdirSync(folder).filter((f) => f.endsWith(".json")).sort().map((f) => JSON.parse(read(`sessions/${f}`))) : [];
  return build(id, events, records);
}

export function build(id: string, events: Event[], records: Event[]): Season {
  const { start, weeks: count } = calendar(id);
  const weekOf = (day: string) => Math.max(1, Math.floor((Date.parse(day) - Date.parse(start)) / 6048e5) + 1);
  const capital = events.find((e) => e.kind === "open")?.capital ?? 10_000;
  const accounts: string[] = events.find((e) => e.kind === "open")?.accounts ?? [];
  const book = Object.fromEntries(accounts.map((a) => [a, { cash: capital, counted: capital, fees: 0, held: {} as Record<string, { n: number; cost: number }> }]));
  let closes: Record<string, number> = {}, sound = true;
  const points: Point[] = [];
  // One point per weekday: the evening's, the one its episode shows. The cryptocurrencies of
  // that day, settled in the night, count in the next point. The judged figure replaces Friday's.
  const mark = (day: string, values: Record<string, number>, judged = false): void => {
    if (accounts.length === 0 || [0, 6].includes(new Date(`${day}T12:00:00Z`).getUTCDay())) return;
    if (points.at(-1)?.day === day) { if (!judged) return; points.pop(); }
    points.push({ day, values });
  };
  const boards: Record<number, Board | null> = {};
  const closesAt: Record<number, Record<string, number>> = {};
  const freezes: Season["freezes"] = [], divided: { t: string; week: number }[] = [], scores: Score[] = [], acts: (Act & { week: number })[] = [];
  const worth = (a: string) => book[a].cash + Object.entries(book[a].held).reduce((s, [t, p]) => s + p.n * (closes[t] ?? 0), 0);
  const board = (): Board | null => accounts.length === 0 ? null : {
    score: Object.fromEntries(accounts.map((a) => [a, pc(worth(a), capital)])),
    since: Object.fromEntries(accounts.map((a) => [a, pc(worth(a), book[a].counted)])),
    fees: Object.fromEntries(accounts.map((a) => [a, book[a].fees])),
    cash: Object.fromEntries(accounts.map((a) => [a, book[a].cash])),
    holdings: Object.fromEntries(accounts.map((a) => [a, Object.entries(book[a].held)
      .map(([ticker, p]) => ({ ticker, value: p.n * (closes[ticker] ?? 0), gain: pc(closes[ticker] ?? 0, p.cost) })).sort((x, y) => y.value - x.value)])),
  };

  const sessions: Session[] = records.map((r) => ({
    day: r.session, week: weekOf(r.session), status: r.status, why: r.why, order: r.order ?? [...CHARACTERS],
    characters: r.characters ?? {}, posts: (r.posts ?? []).map((p: Event) => ({ to: [], ...p, id: p.id ?? `${p.kind}:${p.by}` })),
    bios: r.bios ?? [], translations: r.translations ?? {}, orders: [], since: [], board: null,
  }));
  // A session's own lines end where the ledger it was published with ended.
  const ends = records.map((r) => (r.status === "played" ? r.ledger.lines as number : -1));

  // The score of a week closes it: what is settled afterwards, from Friday's crypto to the
  // next Friday, counts in the next one. An issue of the paper never changes once printed.
  const counted = () => Math.min(scores.length + 1, count);
  // An order is saved as the model gave it, whatever its type: only words stay words.
  const word = (x: unknown): string | undefined => (typeof x === "string" && x ? x : undefined);
  // A refused name is printed as written ("Nvidia"), as long as it can only be a name.
  const name = (x: unknown): string | undefined => (word(x) && /^[\p{L}\p{N}$][\p{L}\p{N} $&'’-]{0,29}(\.[A-Z]{1,2})?$/u.test(x as string) ? (x as string) : undefined);
  let from = 0;
  events.forEach((e, i) => {
    const act = (more: Partial<Act> = {}): void => {
      const o = typeof e.order === "object" && e.order ? e.order : {};
      acts.push({ kind: e.kind, account: e.account, id: e.id, day: e.day, ticker: name(e.ticker ?? o.ticker), action: word(e.action ?? o.action),
        usd: num(e.usd ?? o.usd), stop: num(e.stop ?? o.stop ?? o.new_stop), limit: num(e.limit ?? o.limit), why: word(e.why ?? o.why), reason: e.reason, stage: e.stage,
        side: e.side, cause: e.cause, price: e.price, amount: e.amount, fee: e.fee, week: e.kind === "order" || e.stage === "saving" ? weekOf(e.day) : counted(), ...more });
    };
    if (e.kind === "fill") {
      const b = book[e.account], had = b.held[e.ticker];
      b.fees += e.fee;
      if (e.side === "BUY") {
        b.cash -= e.amount + e.fee;
        const n = (had?.n ?? 0) + e.shares;
        b.held[e.ticker] = { n, cost: ((had?.n ?? 0) * (had?.cost ?? 0) + e.amount) / n };
        act();
      } else {
        b.cash += e.amount - e.fee;
        act({ gain: pc(e.price, had?.cost ?? e.price) });
        if (e.partial) had.n -= e.shares; else delete b.held[e.ticker];
      }
    } else if (e.kind === "split") {
      divided.push({ t: e.ticker, week: counted() });
      if (closes[e.ticker]) closes = { ...closes, [e.ticker]: closes[e.ticker] / e.ratio };
      for (const b of Object.values(book)) if (b.held[e.ticker]) { b.held[e.ticker].n *= e.ratio; b.held[e.ticker].cost /= e.ratio; }
    } else if (e.kind === "spin-off") {
      for (const [a, credit] of Object.entries(e.credits as Record<string, number>)) book[a].cash += credit;
    } else if (e.kind === "close") {
      closes = { ...closes, ...e.closes };
      // Week 1 starts from the first price each name has: stocks have none the day before.
      if (scores.length === 0) closesAt[0] = { ...e.closes, ...closesAt[0] };
      mark(e.day, board()?.score ?? {});
    }
    else if (e.kind === "release") { if ("price" in e) closes = { ...closes, [e.ticker]: e.price }; }
    else if (e.kind === "freeze") freezes.push({ ticker: e.ticker, day: e.day, week: counted() });
    else if (e.kind === "score") {
      for (const a of accounts) {
        if (Math.abs(worth(a) - e.values[a]) > 0.005) sound = false;
        book[a].counted = e.values[a];
      }
      closesAt[e.week] = closes;
      boards[e.week] = board();
      mark(e.day, e.season_score, true);
      scores.push(e as unknown as Score);
    } else if (["order", "refuse", "expire", "stop"].includes(e.kind)) act();

    const s = ends.indexOf(i + 1);
    if (s >= 0) {
      const lines = acts.slice(from);
      from = acts.length;
      // Orders of that evening carry the session's own date in their id.
      const tonight = (a: Act) => a.id?.startsWith(sessions[s].day) && (a.kind === "order" || (a.kind === "refuse" && a.stage === "saving"));
      sessions[s].orders = lines.filter(tonight);
      sessions[s].since = lines.filter((a) => !tonight(a));
      sessions[s].board = board();
    }
  });

  // Everyone leaves from zero, on the last weekday before the first session.
  if (points.length > 0 && points[0].day >= start) points.unshift({ day: addDays(start, -3), values: Object.fromEntries(accounts.map((a) => [a, 0])) });
  const weeks: Week[] = Array.from({ length: count }, (_, k) => {
    const n = k + 1, mine = scores.find((s) => s.week === n) ?? null, monday = addDays(start, 7 * k);
    const inWeek = acts.filter((a) => a.week === n);
    return {
      n, slug: id === "trial" ? "trial" : `week-${n}`, days: [monday, addDays(monday, 2), addDays(monday, 4)],
      sessions: sessions.filter((s) => s.week === n), score: mine, acts: inWeek, board: boards[n] ?? null, points: mine ? points.filter((p) => p.day <= mine.day) : [],
      closes: { before: closesAt[k] ?? {}, after: closesAt[n] ?? {} },
      divided: divided.filter((d) => d.week === n).map((d) => d.t),
      fees: Object.fromEntries(accounts.map((a) => [a, inWeek.reduce((t, x) => t + (x.kind === "fill" && x.account === a ? x.fee ?? 0 : 0), 0)])),
      bio: sessions.flatMap((s) => s.bios).filter((b) => b.week === n).at(-1) ?? null,
    };
  });
  return { id, trial: id === "trial", start, end: addDays(start, 7 * (count - 1) + 4), weeks, sessions, board: board(), sound, freezes };
}
/** The biography a character carried when this one was due: the last one published before it. */
export function bioBefore(s: Season, on: Session, due: Bio, l: Lang): string {
  const c = due.of;
  for (const x of s.sessions.slice(0, s.sessions.indexOf(on) + 1).reverse()) for (const b of (x === on ? x.bios.slice(0, x.bios.indexOf(due)) : [...x.bios]).reverse())
    if (b.of === c && b.status === "published") return inLang(x, `bio:${b.week}`, b.text, b.lang ?? "en", l)!.text;
  return BIO[c][l];
}
const num = (x: unknown): number | undefined => (x === null || x === undefined || x === "" || !Number.isFinite(Number(x)) ? undefined : Number(x));

/** The season on the pages: Season 2 once a session of it is published, the trial week before. */
export function shownSeason(): Season {
  const asked = process.env.MIDAS_SEASON;
  if (asked) return load(asked);
  return fs.existsSync(path.join(DATA, LIVE, "sessions")) ? load(LIVE) : load("trial");
}
let cached: Season | undefined;
export const season = (): Season => (cached ??= shownSeason());
/** Every season with pages: links already shared to the trial week never break. */
export const seasons = (): Season[] => (season().trial ? [season()] : [season(), load("trial")]);

// --- what a page shows of it ---

/** A text in the page's language, or as written, with the reason, when it was not translated. */
export function inLang(s: Session, id: string, original: string | undefined, lang: Lang, l: Lang): Text | null {
  if (!original) return null;
  if (lang === l) return { text: original, lang };
  const t = s.translations[id];
  return t?.text ? { text: t.text, lang: l } : { text: original, lang, untranslated: t?.why ?? "no answer" };
}
export const languageOf = (c: string): Lang => (c === "frenchie" ? "fr" : "en");
export const postText = (s: Session, p: Post, l: Lang): Text | null => inLang(s, p.id, p.text, p.lang, l);
export const thought = (s: Session, c: string, l: Lang): Text | null => inLang(s, `trade:${c}`, s.characters[c]?.private_thought, languageOf(c), l);
export const why = (s: Session, a: Act, l: Lang): Text | null => inLang(s, `order:${a.id}`, a.why, languageOf(a.account), l);
export const published = (s: Session): Post[] => s.posts.filter((p) => p.status === "published");

/** Posts, each followed by the replies it drew. A reply to several posts goes under the last one. */
export function threads(s: Session): Post[][] {
  const posts = s.posts.filter((p) => p.kind === "post"), replies = s.posts.filter((p) => p.kind === "reply");
  const under = new Map<string, Post[]>(posts.map((p) => [p.id, []]));
  for (const r of replies) {
    const drew = posts.filter((p) => p.status === "published" && p.to.includes(r.by) && r.to.includes(p.by)).at(-1) ?? posts.filter((p) => r.to.includes(p.by)).at(-1) ?? posts.at(-1);
    if (drew) under.get(drew.id)!.push(r);
  }
  return posts.map((p) => [p, ...under.get(p.id)!]);
}

export type Mood = "calm" | "win" | "lose";
/** Ahead of its machine or behind it; the troublemakers have none, so their own gain decides. */
export function moods(score: Record<string, number> | undefined): Record<string, Mood> {
  return Object.fromEntries(CHARACTERS.map((c) => {
    const d = score ? score[c] - (DUELS[c] ? score[DUELS[c]] : 0) : 0;
    return [c, !DUELS[c] && Math.abs(d) < 1 ? "calm" : d > 0 ? "win" : d < 0 ? "lose" : "calm"];
  }));
}
export const winners = (score: Record<string, number>, duels?: Record<string, string | null>): Record<string, string | null> =>
  duels ?? Object.fromEntries(Object.entries(DUELS).map(([c, m]) => [c, score[c] === score[m] ? null : score[c] > score[m] ? c : m]));
export function tally(w: Record<string, string | null>): { ai: number; machines: number } {
  const ai = Object.entries(w).filter(([c, x]) => x === c).length;
  return { ai, machines: Object.values(w).filter(Boolean).length - ai };
}

// --- the line of the week and the exchanges: a person's choice first, a rule otherwise ---

type Pick = { line?: { session: string; post: string; en?: string; fr?: string }; exchanges?: Record<string, { posts: string[]; title?: Record<Lang, string>; intro?: Record<Lang, string> }> };
const picks = picksFile as Record<string, Record<string, Pick>>;
export const pickOf = (s: Season, w: Week, all = picks): Pick => all[s.id]?.[w.n] ?? {};

const sentences = (t: string): string[] => t.split(/(?<=[.!?…]["»”]?)\s+(?=[\p{Lu}«“"\d])/u).filter(Boolean);
/** How many of the last sentences fit in a big bubble. */
export function ending(text: string, most = 120): number {
  const all = sentences(text);
  let n = 1;
  while (n < all.length && all.slice(-n - 1).join(" ").length <= most) n++;
  return n;
}
const tail = (t: string, n: number): string => { const all = sentences(t); return n >= all.length ? t : `… ${all.slice(-n).join(" ")}`; };

/** By default the week's last speaks: the end of its latest published message. */
export function lineOf(s: Season, w: Week, l: Lang, all = picks): { by: string; day: string; text: Text } | null {
  const pick = pickOf(s, w, all).line;
  if (pick) {
    const on = w.sessions.find((x) => x.day === pick.session), p = on && published(on).find((x) => x.id === pick.post);
    if (on && p) {
      const cut = pick[l], full = postText(on, p, l)!;
      return { by: p.by, day: on.day, text: cut ? { text: cut, lang: l } : { ...full, text: tail(full.text, ending(p.text!)) } };
    }
  }
  const rank = w.score ? [w.score.forfeit.last, ...[...w.score.ranking].reverse()] : [...CHARACTERS].reverse();
  for (const c of rank) for (const on of [...w.sessions].reverse()) {
    const mine = published(on).filter((p) => p.by === c), p = mine.find((x) => x.kind === "post") ?? mine[0];
    if (p) { const full = postText(on, p, l)!; return { by: c, day: on.day, text: { ...full, text: tail(full.text, ending(p.text!)) } }; }
  }
  return null;
}
/** One quarrel of an evening: a message and the answer it drew. */
export function exchange(s: Season, w: Week, on: Session, all = picks): Post[] {
  const wanted = pickOf(s, w, all).exchanges?.[on.day]?.posts.map((i) => published(on).find((p) => p.id === i)).filter(Boolean) as Post[] | undefined;
  if (wanted?.length) return wanted;
  const alive = threads(on).map((t) => t.filter((p) => p.status === "published")).filter((t) => t.length > 0);
  // Not the same quarrellers every evening: start from the one who spoke first that day.
  return (alive.find((t) => t.length > 1) ?? alive[0] ?? []).slice(0, 2);
}

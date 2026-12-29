import { company, type Lang } from "./people";
import type { Act, Session, Week } from "./data";
import { pct, price, reason, usd } from "./words";

const cap = (s: string): string => s[0].toUpperCase() + s.slice(1);
/** The engine sells by itself at the protective price, or at the opening when it is already below. */
export const forced = (a: Act): boolean => a.kind === "fill" && a.side === "SELL" && !!a.cause?.startsWith("protective");
/** What an order asks for, in one plain sentence. */
export function asked(a: Act, l: Lang): string {
  const fr = l === "fr", name = a.ticker ? company(a.ticker, l) : fr ? "un nom illisible" : "an unreadable name";
  if (a.action === "SELL") return fr ? `Vente : ${name}, en totalité` : `Sells all its ${name}`;
  if (a.action === "MOVE_STOP") return a.stop ? (fr ? `${cap(name)} : sera vendu d’office à ${price(a.stop, l)}` : `${cap(name)}: now sold automatically at ${price(a.stop, l)}`) : fr ? `${cap(name)} : nouveau prix de vente illisible` : `${cap(name)}: unreadable new price`;
  if (a.action !== "BUY") return fr ? "Quelque chose qui n’est pas un ordre" : "Something that is not an order";
  const sum = a.usd === undefined ? "" : fr ? `, ${usd(a.usd, l)}` : `${usd(a.usd, l)} of `;
  const wait = a.limit ? (fr ? `, si le prix descend à ${price(a.limit, l)}` : `, if the price falls to ${price(a.limit, l)}`) : "";
  const stop = a.stop ? (fr ? ` (vendu d’office à ${price(a.stop, l)})` : ` (sold automatically at ${price(a.stop, l)})`) : "";
  return fr ? `Achat : ${name}${sum}${wait}${stop}` : `Buys ${sum}${name}${wait}${stop}`;
}
/** What happened by itself since the last session. Purchases that simply went through are not news. */
export function happened(a: Act, l: Lang): string | null {
  const fr = l === "fr", name = a.ticker ? cap(company(a.ticker, l)) : "";
  if (forced(a)) return fr ? `${name} : vendu d’office à ${price(a.price!, l)}, ${pct(a.gain ?? 0, l)}` : `${name}: sold automatically at ${price(a.price!, l)}, ${pct(a.gain ?? 0, l)}`;
  if (a.kind === "expire") return fr ? `${name} : le délai pour acheter à ${price(a.limit!, l)} est passé, achat oublié` : `${name}: time ran out to buy at ${price(a.limit!, l)}, purchase forgotten`;
  if (a.kind === "refuse") return fr ? `${name} : annulé à l’ouverture, ${reason(a.reason, l)}` : `${name}: cancelled at the opening, ${reason(a.reason, l)}`;
  return null;
}
/** The scores an evening shows: the week's own count on its last day, the running one before. */
export function boardOn(s: Session, w: Week): { score: Record<string, number>; duels?: Record<string, string | null> } | null {
  if (w.score && w.score.day === s.day) return { score: w.score.week_score, duels: w.score.duels };
  return s.board ? { score: s.board.since } : null;
}

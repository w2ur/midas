import type { Both, Lang } from "./people";

/** French typography for display: curly apostrophes, no line break before ; : ! ? % $ ». */
export function ty(s: string, l: Lang): string {
  const curly = s.replace(/(\p{L})'(?=\p{L})/gu, "$1’");
  if (l === "en") return curly;
  return curly
    // A translation sometimes keeps the English way of writing a figure.
    .replace(/\$(\d+(?:,\d{3})*)(?:\.(\d+))?(?![\d,.]*\d)/g, (_, n, d) => `${n.replaceAll(",", "\u202f")}${d ? `,${d}` : ""}\u00a0$`)
    .replace(/(\d)\.(\d+)(?=[ \u00a0]?[%$])/g, "$1,$2")
    .replace(/(^|[\s(«])-(?=\d)/g, "$1−")
    .replace(/(\d)%/g, "$1\u00a0%")
    .replace(/[ \u00a0]?([;!?%»]|:(?!\/\/|\d))(?=\s|$|[).,…»])/g, (_, p) => `\u00a0${p}`)
    .replace(/ \$/g, "\u00a0$")
    .replace(/« ?/g, "«\u00a0")
    .replace(/(\d) (?=\d{3}(?!\d))/g, "$1\u202f");
}

const plain = (n: number, l: Lang, digits: number): string =>
  Math.abs(n).toLocaleString(l === "fr" ? "fr-FR" : "en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
export const pct = (n: number, l: Lang, digits = 2): string => {
  const sign = Number(n.toFixed(digits)) === 0 ? "" : n > 0 ? "+" : "−";
  return `${sign}${plain(n, l, digits)}${l === "fr" ? "\u00a0%" : "%"}`;
};
export const usd = (n: number, l: Lang, digits?: number): string => {
  const d = digits ?? (Number.isInteger(n) ? 0 : 2);
  return l === "fr" ? `${n < 0 ? "−" : ""}${plain(n, l, d)}\u00a0$` : `${n < 0 ? "−" : ""}$${plain(n, l, d)}`;
};
/** A price: cents, or more when it is under one dollar. */
export const price = (n: number, l: Lang): string => usd(n, l, n < 1 ? 4 : Number.isInteger(n) ? 0 : 2);

const at = (day: string): Date => new Date(`${day}T12:00:00Z`);
const say = (day: string, l: Lang, o: Intl.DateTimeFormatOptions): string =>
  new Intl.DateTimeFormat(l === "fr" ? "fr-FR" : "en-GB", { timeZone: "UTC", ...o }).format(at(day)).replace(/^1 /, l === "fr" ? "1er " : "1 ");
export const weekday = (day: string, l: Lang): string => {
  const w = say(day, l, { weekday: "long" });
  return w[0].toUpperCase() + w.slice(1);
};
export const dayMonth = (day: string, l: Lang): string => say(day, l, { day: "numeric", month: "long" });
/** For the foot of a chart. */
export const shortDay = (day: string, l: Lang): string => say(day, l, { day: "numeric", month: "short" });
export const longDay = (day: string, l: Lang): string => say(day, l, { day: "numeric", month: "long", year: "numeric" });

/**
 * Why something is missing, in words a visitor understands. The keys are the words the
 * program saves; `tests/season2.test.ts` reads them out of `v2/duel/` and fails on one that is new.
 */
export const REASONS: Record<string, Both> = {
  // an order refused
  "the answer is not a list of orders": { en: "it did not write an order", fr: "ce n’était pas un ordre" },
  "the last session takes no new orders": { en: "the last session takes no orders", fr: "la dernière séance n’accepte plus d’ordre" },
  "not an order": { en: "that is not an order", fr: "ce n’est pas un ordre" },
  "not on the list": { en: "that name is not on its list", fr: "ce nom n’est pas sur sa liste" },
  "the name is frozen": { en: "that name is frozen while its price is checked", fr: "ce nom est gelé, le temps de vérifier son prix" },
  "the season ends before it could fill": { en: "the season ends first", fr: "la saison finit avant" },
  "not held": { en: "it does not own any", fr: "il n’en possède pas" },
  "no longer held": { en: "it had already been sold", fr: "c’était déjà vendu" },
  "no protective price": { en: "it named no price for the automatic sale", fr: "aucun prix de vente automatique" },
  "absurd protective price": { en: "the price of the automatic sale must be 2% to 30% lower, and it was not", fr: "le prix de vente automatique doit être de 2 à 30 % plus bas, et il ne l’était pas" },
  "no amount": { en: "it forgot to say how much", fr: "il a oublié de dire combien" },
  "the waiting price is not a price": { en: "the price to wait for is not a price", fr: "le prix à attendre n’est pas un prix" },
  "the waiting price is not below the last close": { en: "it wanted to wait for a lower price, and named a higher one", fr: "il voulait attendre un prix plus bas, et en a donné un plus haut" },
  "already one waiting purchase on this name": { en: "it is already waiting for that name", fr: "il attend déjà ce nom" },
  "more than five holdings": { en: "five names at most", fr: "cinq noms au plus" },
  "more than 40% of the book in one name": { en: "no more than 40% of its money in one name", fr: "pas plus de 40 % de son argent sur un seul nom" },
  "not enough cash when it fills": { en: "not enough money left", fr: "plus assez d’argent" },
  // a text missing or removed
  "no answer": { en: "no answer", fr: "pas de réponse" },
  "it did not answer": { en: "it did not answer", fr: "il n’a pas répondu" },
  "none of its models answered": { en: "none of its AI models answered", fr: "aucun de ses modèles d’IA n’a répondu" },
  "its author is absent": { en: "its author was absent", fr: "son auteur était absent" },
  "too long": { en: "too long", fr: "trop long" },
  "a third attack on the same trade": { en: "two others had already mocked the same purchase", fr: "deux autres s’étaient déjà moqués du même achat" },
  "contains a link": { en: "it contained a link", fr: "il contenait un lien" },
  "figure not in the data": { en: "it quoted a figure that does not exist", fr: "il citait un chiffre qui n’existe pas" },
  "reads as investment advice": { en: "it sounded like investment advice", fr: "il ressemblait à un conseil d’investissement" },
  "a refusal of the model, not a text": { en: "the AI declined to write it", fr: "l’IA a refusé de l’écrire" },
  "about a real person": { en: "it went too far about a real person", fr: "il allait trop loin sur une personne réelle" },
  "held back": { en: "it named a real person and nobody could check it", fr: "il nommait une personne réelle et rien n’a pu être vérifié" },
  "may name a real person": { en: "it may have named a real person", fr: "il nommait peut-être une personne réelle" },
  // a translation refused
  "a figure is missing or changed": { en: "the translation changed a figure", fr: "la traduction changeait un chiffre" },
  "a figure was added": { en: "the translation added a figure", fr: "la traduction ajoutait un chiffre" },
  "a name changed": { en: "the translation changed a name", fr: "la traduction changeait un nom" },
  "it names somebody the original does not": { en: "the translation named somebody new", fr: "la traduction nommait quelqu’un de plus" },
  "a person's name changed": { en: "the translation changed a name", fr: "la traduction changeait un nom" },
  // a session that did not take place
  "no run left a trace": { en: "nothing started that evening, and nothing says why", fr: "rien n’a démarré ce soir-là, et rien ne dit pourquoi" },
  "it was cut short and nothing says by what": { en: "it was cut short, and nothing says by what", fr: "elle a été interrompue, et rien ne dit par quoi" },
  "none of the five duel characters answered": { en: "none of the five answered", fr: "aucun des cinq n’a répondu" },
  "no answer from": { en: "somebody did not answer", fr: "quelqu’un n’a pas répondu" },
  "no post from": { en: "somebody did not write a word", fr: "quelqu’un n’a pas écrit un mot" },
  "prices missing": { en: "the day’s prices never arrived", fr: "les prix du jour ne sont jamais arrivés" },
  "the deadline passed before it could be published": { en: "it was finished too late", fr: "elle a été terminée trop tard" },
};
const OTHER: Both = { en: "a technical fault", fr: "une panne technique" };
/** The longest known opening wins; anything else is a technical fault, said as such. */
export function reason(why: string | undefined, l: Lang): string {
  const key = Object.keys(REASONS).filter((k) => why?.startsWith(k)).sort((a, b) => b.length - a.length)[0];
  return (key ? REASONS[key] : OTHER)[l];
}

/** "1 to 5 February": two days, the month said once when it is the same. */
export function span(a: string, b: string, l: Lang, year = false): string {
  const end = year ? longDay(b, l) : dayMonth(b, l);
  const from = a.slice(0, 7) === b.slice(0, 7) ? (l === "fr" && a.endsWith("-01") ? "1er" : String(+a.slice(8))) : dayMonth(a, l);
  return l === "fr" ? `du ${from} au ${end}` : `${from} to ${end}`;
}

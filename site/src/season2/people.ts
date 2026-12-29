import fs from "node:fs";
import path from "node:path";
import { REPO_ROOT } from "@/lib/paths";

/** Who plays. Ids are those of `v2/duel/cast.py`; `tests/season2.test.ts` holds the two together. */
export type Lang = "en" | "fr";
export type Both = Record<Lang, string>;

export const CHARACTERS = ["yolo", "eddie", "satoshi", "gold", "sharp", "frenchie", "pincher"] as const;
export const DUELS: Record<string, string> = {
  yolo: "momentum-3", eddie: "buy-and-forget", satoshi: "the-200", gold: "equal-parts", sharp: "the-coin",
};
export const MACHINES = Object.values(DUELS);

const NAMES: Record<string, string> = {
  yolo: "YOLO Sapiens", eddie: "Steady Eddie", satoshi: "Satoshi", gold: "Goldfinger", sharp: "Sharp Shooter",
  frenchie: "The Frenchie", pincher: "The Penny-Pincher",
  "momentum-3": "Momentum-3", "buy-and-forget": "Buy-and-Forget", "the-200": "The-200", "equal-parts": "Equal-Parts", "the-coin": "The Coin",
};
export const nameOf = (id: string, l: Lang): string => (id === "pincher" && l === "fr" ? "La Pince" : NAMES[id] ?? id);

export const RULE: Record<string, Both> = {
  "momentum-3": { en: "buys the three stocks that rose the most this month", fr: "achète les trois actions qui ont le plus monté en un mois" },
  "buy-and-forget": { en: "bought a bit of everything on day one, and never moves again", fr: "a acheté un peu de tout le premier jour, et ne bouge plus" },
  "the-200": { en: "only buys bitcoin when it is above its average of the last 200 days", fr: "n’achète du bitcoin que s’il dépasse sa moyenne des 200 derniers jours" },
  "equal-parts": { en: "splits its money equally, every Monday", fr: "partage son argent en parts égales, chaque lundi" },
  "the-coin": { en: "picks five stocks at random", fr: "tire cinq actions au sort" },
};
export const SHORT: Record<string, Both> = {
  yolo: { fr: "mise gros, perd souvent, et s’en vante", en: "bets big, loses often, and brags about it" },
  eddie: { fr: "aime les bonnes entreprises ennuyeuses", en: "loves dull good companies" },
  satoshi: { fr: "a une foi absolue dans les cryptomonnaies", en: "has absolute faith in crypto" },
  gold: { fr: "ne jure que par l’or, et prétend avoir vu tomber cinq empires", en: "swears by gold, and claims to have seen five empires fall" },
  sharp: { fr: "choisit ses actions comme un adjudant ses recrues", en: "picks stocks the way a sergeant picks recruits" },
  frenchie: { fr: "trouve ce concours vulgaire", en: "finds this contest vulgar" },
  pincher: { fr: "compte les frais de tout le monde, au centime près", en: "counts everybody’s fees to the cent" },
};
/** The public biography at the start, before any forfeit: `v2/voices.json`, and its translation. */
const OTHER_BIO: Record<string, string> = {
  yolo: "Une tête brûlée. L’argent qui dort ne double pas. La plupart de ses paris échouent, et il est fier de leur taille.",
  eddie: "Un investisseur patient, amateur de bonnes entreprises ennuyeuses. Pense en trimestres. Trouve tous les autres épuisants.",
  satoshi: "Un croyant de la crypto. Chaque chute est une épreuve pour la foi, chaque hausse une prophétie.",
  gold: "Un vieux routier des matières premières. Parle comme s’il avait vu de ses yeux tomber cinq empires.",
  sharp: "Il choisit ses actions avec des manières de militaire. Extrêmement fier de sa méthode. Son adversaire est une pièce de monnaie.",
  frenchie: "A Frenchman of good family and bad faith. Finds this contest vulgar, and knows his rank to the decimal.",
  pincher: "Un avare qui s’est inscrit parce que c’était gratuit. Compte les frais de tout le monde, au centime près.",
};
const voices = JSON.parse(fs.readFileSync(path.join(REPO_ROOT, "v2/voices.json"), "utf-8")) as Record<string, { bio: string }>;
export const BIO: Record<string, Both> = Object.fromEntries(
  CHARACTERS.map((c) => [c, c === "frenchie" ? { fr: voices[c].bio, en: OTHER_BIO[c] } : { en: voices[c].bio, fr: OTHER_BIO[c] }]),
);

/** Ticker -> company, read from the lists printed in the rules: one source. */
export const COMPANIES: Record<string, string> = Object.fromEntries(
  [...fs.readFileSync(path.join(REPO_ROOT, "v2/RULES.md"), "utf-8").matchAll(/([^,:()]+?) \(`([A-Z-]+)`\)/g)].map((m) => [m[2], m[1].trim()]),
);
const GOODS: Record<string, Both> = {
  GLD: { en: "gold", fr: "or" }, SLV: { en: "silver", fr: "argent métal" }, USO: { en: "oil", fr: "pétrole" },
};
export const company = (t: string, l: Lang): string => (Object.hasOwn(COMPANIES, t) ? GOODS[t]?.[l] ?? COMPANIES[t] : t);

const MODELS: Record<string, Both> = {
  "claude/opus": { en: "Claude Opus (Anthropic)", fr: "Claude Opus (Anthropic)" },
  "mistral/mistral-medium-latest": { en: "Mistral Medium (Mistral)", fr: "Mistral Medium (Mistral)" },
  "groq/qwen/qwen3.8-27b": { en: "Qwen 3.8 27B, for free", fr: "Qwen 3.8 27B, gratuit" },
};
export const modelName = (by: { service?: string; model?: string } | undefined, l: Lang): string | null =>
  by?.model ? MODELS[`${by.service}/${by.model}`]?.[l] ?? by.model : null;

import type { Lang } from "./people";

/** The addresses of Season 2, in both languages. English at the root, French under /fr/. */
export const PATHS = {
  home: { en: "/", fr: "/fr/" },
  season: { en: "/season", fr: "/fr/saison" },
  episode: { en: "/episode", fr: "/fr/episode" },
  rules: { en: "/rules", fr: "/fr/regles" },
  paper: { en: "/paper", fr: "/fr/gazette" },
} as const;
export type Page = keyof typeof PATHS;
export const link = (page: Page, l: Lang, of?: string): string => PATHS[page][l] + (of ? `/${of}` : "");
export const PAPER_NAME = "The Fictional Times";

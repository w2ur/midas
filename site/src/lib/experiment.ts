// The experiment is over. ONE source for the date and links every page quotes.
//
// METHODOLOGY.md registered 2026-12-31 as the end; the owner closed the desk
// after the 2026-12-25 session, and `desk-closed-2026-12-26` discloses it.
import { listDates } from "./output";

export const END_DATE = "2026-12-25";
export const END_ENTRY = "/methodology/changelog#desk-closed-2026-12-26";
export const GATE_C_OUTCOME_ENTRY = "/methodology/changelog#gate-c-outcome-2026-12-16";
/** Last session the post-mortem scores; later ones are a tail. */
export const SCORED_UNTIL = "2026-12-16";

export function hasEnded(latestSession: string | undefined): boolean {
  return latestSession !== undefined && latestSession >= END_DATE;
}

/** Read from the published sessions, so a checkout of an earlier commit renders the desk as it was. */
export function experimentEnded(): boolean {
  return hasEnded(listDates().at(-1));
}

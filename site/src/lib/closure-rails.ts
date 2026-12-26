// Apart from rails.ts on purpose: tests/test_reason_codes.py, mirrored to
// midas-core, holds that file to the engine's own codes, and this one is not.
import type { Rail } from "./rails";

/** Written once by scripts/close_desk.py, for the orders still pending when the desk closed. */
export const CLOSURE_RAILS: Rail[] = [
  { code: "DESK_CLOSED", blurb: "The desk closed while this conditional order was still pending. Nobody judged the order; there was no next session for it." },
];

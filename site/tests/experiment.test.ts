import { describe, it, expect } from "vitest";
import { END_DATE, END_ENTRY, GATE_C_OUTCOME_ENTRY, hasEnded } from "../src/lib/experiment";
import { experimentFacts } from "../src/lib/facts";
import { preRegistrationStatus } from "../src/lib/cadence";
import { renderChangelog } from "../src/lib/methodology";

describe("hasEnded", () => {
  it("turns on with the last session, not before", () => {
    expect(hasEnded(undefined)).toBe(false);
    expect(hasEnded("2026-12-24")).toBe(false);
    expect(hasEnded(END_DATE)).toBe(true);
    expect(hasEnded("2026-12-28")).toBe(true);
  });
});

describe("closing links", () => {
  it("resolve to anchors the changelog renders", () => {
    const { html } = renderChangelog();
    for (const href of [END_ENTRY, GATE_C_OUTCOME_ENTRY]) {
      expect(html).toContain(`id="${href.split("#")[1]}"`);
    }
  });
});

describe("the skill fact once the desk is closed", () => {
  it("says no claim was made and derives the shortfall", () => {
    const { minAgent, fillsPerAgentRequired } = preRegistrationStatus();
    const skill = experimentFacts(true).find((f) => f.key === "skill")!;
    // If every agent had reached the bar this sentence would be false.
    expect(minAgent.fills).toBeLessThan(fillsPerAgentRequired);
    expect(skill.value).toBe("None");
    expect(skill.note).toContain(`${minAgent.fills} of the ${fillsPerAgentRequired}`);
  });
});

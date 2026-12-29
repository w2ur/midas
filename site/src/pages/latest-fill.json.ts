import type { APIRoute } from "astro";
import { jsonResponse } from "@/lib/json-response";
import { loadAllOrders } from "@/lib/orders";
import { latestFill, toHubFill } from "@/lib/latest-fill";
import { getAgent, isTradingAgent } from "@/lib/roster";

export const prerender = true;

// For william.revah.paris: the newest broker-confirmed fill by a trader, read by
// the hub at ITS build time for the Midas story page. This endpoint deliberately
// keeps the fill-only contract (latestFill); the front page's card uses
// latestDecision, which takes the newest record of any status.
// Like /latest.json and /oracle-latest.json, a loader failure answers with an
// empty payload rather than a 500, so a bad ledger read hides the hub's card
// instead of breaking a page in another repo.
export const GET: APIRoute = ({ site }) => {
  try {
    // astro.config sets `site`; without it there is no canonical host to link.
    if (!site) throw new Error("astro.config has no `site`");
    const o = latestFill(loadAllOrders(), isTradingAgent);
    const fill = o ? toHubFill(o, getAgent(o.agent_id).display_name, site) : null;
    return jsonResponse({ season: "Season 1", generated_at: new Date().toISOString(), fill });
  } catch {
    return jsonResponse({ generated_at: null, fill: null });
  }
};

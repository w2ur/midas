import type { APIRoute } from "astro";
import { jsonResponse } from "@/lib/json-response";
import { flattenChronological, latestPostsDate, loadPostsLatest } from "@/lib/posts";
import { toHubItems } from "@/lib/hub-feed";

export const prerender = true;

// Companion to /oracle-latest.json: the agent posts of the most recent session,
// consumed by william.revah.paris at build time for its "live today" strip.
// The empty-items payload on failure is deliberate — it is exactly the fallback
// the consumer already writes for itself, so a bad session hides the strip
// rather than breaking the page that embeds it.
export const GET: APIRoute = () => {
  try {
    const date = latestPostsDate();
    const payload = {
      // Season 1 ended in December 2026: whoever prints this must say so.
      season: "Season 1",
      generated_at: new Date().toISOString(),
      date,
      items: toHubItems(flattenChronological(loadPostsLatest())),
    };
    return jsonResponse(payload);
  } catch {
    return jsonResponse({ generated_at: null, date: null, items: [] });
  }
};

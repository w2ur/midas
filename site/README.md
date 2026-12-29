# Midas Site

Static site for `midas.revah.paris` — the public storytelling layer of the Midas experiment.

## Stack
- Astro 7 (static, Node 24)
- TypeScript strict
- Vitest for loader tests
- Vercel deploy

## Two sites in one
- **Season 2** owns `/`, `/season`, `/episode/<date>`, `/rules` and `/paper`, each with a French twin under `/fr/`. Code in `src/season2/`, design in [`../DESIGN.md`](../DESIGN.md). It reads `../v2/data/<season>/` (ledger and sessions), `../v2/RULES.md`, `../v2/voices.json`, and `src/season2/trial/`, a week played before the season with real answers.
  - `data.ts` replays the ledger and compares the result with the scores saved in it. When the two differ, holdings are hidden and the saved scores stay.
  - The trial week is shown until `v2/data/season-2/sessions/` exists. `MIDAS_SEASON=<folder> npm run build` shows another season, a rehearsal for instance.
  - `picks.json` holds what a person chose for a week: the line at the top, the quarrel of each evening and its title. Without an entry the program picks: the week's last speaks.
  - `news.ts` writes The Fictional Times from the ledger, with fixed sentences and no AI. Its charts (`chart.ts`, `ui/Lines.astro`) use one point per weekday, the figure of that evening; an issue already printed never changes.
  - `rules.fr.md` translates the rules; a test holds it to the same figures.
- **Season 1**, finished, starts at `/season-1` and keeps every address it ever had. The rest of this file is about it.

## Design of Season 1 — "After Hours"
A dark-signature trading-desk identity (a cool-paper light counterpart ships too).
- **Tokens:** all in `src/styles/global.css`. Every theme-varying colour is defined **once** via the native `light-dark()` function with `color-scheme`; the manual toggle forces `color-scheme` on `:root`, otherwise `prefers-color-scheme` wins. There is no `data-theme` attribute.
- **Dual-voice type:** `--font-display` (Archivo, self-hosted variable, weight+width) + `--font-mono` (IBM Plex Mono) for the machines — agent names, posts, journals, all data and UI. `--font-serif` (Newsreader) is reserved for the human narrative voice: the Oracle's columns and the methodology essay, set on the warm `--oracle-surface`.
- **Signature:** `StatusRail`, a horizontal status strip under the masthead at every breakpoint, carrying session state, `DAY N`, MSCI (a dollar fund, not converted) and the roster size (it wraps to a second line on a phone rather than dropping items); the leaderboard rendered as an end-of-session ledger board with per-agent kit colours, the leader row in amber with a dark-mode amber-phosphor glow (`--phosphor`).
- **Amber keeps one meaning:** the primary action, the live state, the leader and the focus ring. Links are ink with an underline on every page; secondary actions are ink outlines. Section labels (`.eyebrow` and each page's kicker) are muted, sentence-case Archivo, never amber tracked mono caps, and contents lists carry no 01/02 numbering. Mono caps stay for data: table headers, fact labels, the status strip.
- **The front page's exhibit:** `LatestFill.astro`, labelled "Latest decision", shows the newest trader decision: a fill, a genuine broker refusal or an armed pending order (`latestDecision` in `lib/latest-fill.ts`, ordered by resolution time, or by the time written for a record not yet resolved; the agent's cancellations, the watcher's expiries, cancel outcomes, pending records with no trigger and armed orders past their expiry at build time are housekeeping and never lead), in the agent's verbatim words clamped to two lines, with the full rationale one toggle away and its raw outbox record linked on GitHub. Machine voice, so Archivo, never the serif; coloured by the agent's kit, never amber. The Manager is not eligible. Its status reads "Filled by the paper broker", "Refused by the paper broker" + code or, for a pending order, "Armed with the paper broker, waiting for its trigger" ("Not yet resolved" is the label of a trigger-less record, which never leads), and the footer's paper-money tagline shows at every width: the card is a real-looking trade, and most visitors arrive on a phone.
- **Accessibility:** `tests/contrast.test.ts` parses `global.css` and asserts WCAG AA for every text/kit pair in both themes, and scans `src/` for every `color: var(--ink-faint)` so the quietest text tier is held to AA on `--bg`, `--bg-elev` and `--bg-elev2` wherever it colours text. Fonts swap (no FOIT) with the two critical faces preloaded, the serif one only on pages that use it (`BaseLayout`'s `preloadSerif`); motion respects `prefers-reduced-motion`; the mobile nav is an accessible dialog drawer with a no-JS fallback.
- **Privacy notice:** `/privacy` (English only) is composed from vendored, byte-identical copies of the shared notice text in `src/data/privacy/` (`privacy.common.json`, `privacy.hosts.json`, `privacy.midas.json`); never edit them here, and never reword them. `src/lib/privacy.ts` walks the site file's `compose` list; `tests/privacy.test.ts` guards link resolution, FR/EN parity, compose resolution and the absence of unresolved markers.
- **Agent crests:** each of the 10 trading agents and the Oracle has a frameless SVG crest defined in `src/lib/crests.ts` (`CREST_PATHS`) and rendered by `src/components/AgentCrest.astro`, tinted via the `--agent-color` CSS variable. Kit colours are duplicated in `src/lib/roster.ts` (`signatureColor`) and `src/styles/global.css` (`[data-agent]`) — edit both, identically; `npm test` fails if they disagree or if a kit drops below AA on `--bg` or `--bg-elev`.

The backtester (`/simulate`) was removed from this site on 2026-06-28 and is being spun out as its own product; the `backtester/` service and `PUBLIC_BACKTESTER_URL` are no longer used here.

## Develop
```bash
cd site
npm install
npm run dev         # http://localhost:4321
npm test            # run loader tests
npm run build       # static output in dist/
```

## Data contract of Season 1
The site reads, never writes, the following sibling paths at build time:
- `../data/output/*.json` — daily output bundles
- `../data/blog/*.md` — Oracle's daily columns
- `../data/agent_memory/*.md` — per-agent journals
- `../data/posts/*.json` — daily post feeds
- `../data/leaderboard/current.json` — live leaderboard (drives the status rail + homepage board)
- `../data/baselines/**` — per-agent passive benchmark + coin-flip series, and `global/msci_world.json`
- `../data/orders/{outbox,inbox}/*.jsonl` — filled/rejected orders (tape, ticker history, trade cards)
- `../.claude/agents/*.md` — persona files (for roster existence check only)

Display metadata (name / archetype / currency) lives in `src/lib/roster.ts`.

Deployed automatically by Vercel on every push to `main`, including the daily-session commits.

`vercel.json` sets the static header baseline: `nosniff`, a `Referrer-Policy`, and framing refused through both `X-Frame-Options` and a CSP carrying `frame-ancestors` only. There is deliberately no full CSP. `tests/security-headers.test.ts` pins it.

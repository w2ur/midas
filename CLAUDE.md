# Midas — AI Fund Manager

## Project Overview
**The desk is closed; its last session was 2026-12-25** (METHODOLOGY `#desk-closed-2026-12-26`). Its RemoteTrigger and the workflows `check-triggers`, `check-triggers-crypto` and `refresh-leaderboard` are disabled: never re-enable them. **Price collection must keep running: another of the owner's projects checks out `data/market/ohlcv/` and `data/universes/` from this repo every week.** Never archive the repo, disable `fetch-ohlcv`, `refresh-universes`, `resweep-held-tickers` or `session-watchdog` (only its missing-close-run alert still runs), or retire the `trigger-gate` Worker (it fires the two close runs) or its PAT, until that project has another source. What follows on sessions, agents and orders describes how the desk ran.

**Season 2 is allowed, and lives apart in `v2/`** (approved 2026-12-27: five duels and two troublemakers, 1 February to 9 April 2027). It is not a reopening of the desk: the RemoteTrigger and the three workflows above stay off, and price collection stays on, now for Season 2 as well. Its rules:
- `v2/RULES.md` is frozen: change it only on the owner's word, in its own commit. Where code and rules differ, the code is wrong.
- `v2/duel/` never imports `engine/` or `scripts/`, never reads `roster.yaml` or `data/portfolios/`, and outside `v2/` only reads `data/market/ohlcv/`. Season 1's agents, rails, currencies and cadence do not apply to it.
- `v2/duel/engine.py` turns orders and prices into saved events; `apply` is the only function that changes a book, and it reads no price file. Everything Season 2 publishes goes under `v2/data/`; `v2/data/<season>/ledger.jsonl` is the record, written only through `v2/duel/ledger.py`. Books and scores are rebuilt from it, never stored beside it.
- A session calls `settle_for_session`, never `settle`: a retry after midnight UTC then plays on the evening's state. `PricesNotReady` means try again later in the night, up to the deadline, not once. Pass every known share split, future ones included (`known_splits()`, from `v2/splits.json`, kept by hand; give it to `Prices` too, for the machines' histories); a name whose unit is in doubt is frozen. Pass the splits to `release` too: while one is ahead for that name it must state `"already divided"` or `"real move"`, or give the checked price.
- The price check is inside `settle`: a name whose price is missing, contradicts itself or is `far_off` the last sound close is frozen alone. Only a person releases it, with `v2/frozen.py release`, which shows what each reading of the price does to the books and saves nothing until the price it will count at is typed (`--counts-as`). It states facts and never says which reading is likely: a program that guessed here ordered the wrong answer. No code and no session may do it for him. `.venv/bin/python v2/frozen.py` lists what is frozen (0 none, 1 some, 2 could not look), and `session-integrity`'s `frozen-prices` job turns that into one issue about the tip of `main`, open until nothing is. No second price source: it was looked for and rejected.
- A spin-off is credited in cash by a person, with `v2/frozen.py spin-off TICKER --day --amount`: a look, then the total typed back. It is one ledger line, worked out from the shares held at that day's opening (`Season.nights`) and recomputed on replay; one per name and day, never corrected. It is refused while the name still counts at a price from before that day, which would count the part twice. No code and no session credits one by itself.
- What is under `v2/data/` never changes: `.jsonl` files only grow, others are final. `v2/check_published.py` enforces it in `session-integrity`, and `[restate]` does not apply there. A push is checked commit by commit; a run dispatched by a bot checks only the commit it names, so a bot publishes Season 2 in one commit per push. Rehearsals go in their own season folder.
- An absurd or refused order is part of the show: recorded with its reason, never corrected, retried or coached.
- Outside models (`v2/duel/brains.py`, `v2/config.json`): no key and no Authorization header in this repository, the cloud proxy adds it. The Penny-Pincher may only use free models.
- A session is `v2/session.py next`, run in a loop by a Claude cloud session that follows `v2/CONDUCTOR.md` and only launches the subagents it names (`duel-voice`, `duel-reader`). The program decides, checks, saves and publishes; the conductor never reads or writes a character's words. The steps are in `v2/duel/play.py`, each saved on the branch `claude/midas-v2-progress`: an answer found there is never asked again. The ledger and `v2/data/<season>/sessions/<date>.json` land in one commit, or nothing does. When no session is due and the season's last one was lost, the same command settles the last days and saves the final score, alone.
- Every figure, fee, limit, date and enemy a character reads is built in `v2/duel/prompts.py` from the engine's values. Portraits (`v2/voices.json`) hold none, and an empty fact is stated as empty. A figure a joke may need (a rank, a count) is printed there too, since any other removes the text; `tests/v2/test_prompts_by_hand.py` holds these facts to lines worked out by hand. A character's text reaches another only through `quoted()`, and never a path, a shell or a program's message.
- `v2/watch.py` is the only judge of whether a session took place. `v2-watch.yml` and `v2-collect.yml` are in service since 29 December 2026; the times of the sessions are in `v2/config.json`. Issues whose title starts with `season 2: ` are read by a program: keep the prefix, one title per cause.
- `v2/FAULTS.md` holds season 1's 46 faults against Season 2, and what the first trial and the pages still owe. A test compares it with `docs/post-mortem/incidents.csv`; `python -m tests.v2.prove_faults` checks that each named test fails without its protection. Rerun it after moving a line it names.
- Tests are in `tests/v2/`, which `sync_core.py` does not send to midas-core.

Personal AI fund manager that autonomously analyzes markets, makes investment decisions, and manages portfolios. Two execution engines: bt (Python) for deterministic strategies, Claude agents for analytical ones. Public narrative at `midas.revah.paris` (Astro site, Ring 3a). Streamlit dashboard for local exploration. Backtester API on Google Cloud Run.

## Tech Stack
- Python 3.12+ (live CI runs 3.12; the midas-core matrix runs 3.12–3.14), bt (backtesting), yfinance (market data), indicators in plain pandas (`engine/indicators.py` — RSI was inlined to drop pandas-ta and its numba pin)
- Streamlit + Plotly (dashboard), pytest (testing)
- Claude Code agents for analytical trading strategies

## User-Facing Language
English

## Development
```bash
uv venv --python 3.12
uv pip install -r requirements.txt
```

**Deliberately `uv venv` + `uv pip install`, not `uv sync`.** `requirements.txt`
below is the resolved lockfile every consumer installs, and adding `uv.lock`
would give the project two answers to what it depends on. The `python
scripts/...` lines elsewhere in this file assume an activated venv (the case in
CI and in the cloud sandbox); locally, prefer `.venv/bin/python`.

**Dependencies are pinned.** `requirements.in` holds the human-editable loose
constraints; `requirements.txt` is the fully-resolved **lockfile** that every
consumer installs (the GitHub workflows — `grep -l requirements.txt
.github/workflows/*` lists them — the backtester Dockerfile, local dev, the
sandbox). Pinning the full transitive closure makes CI reproducible — a
freshly-published wheel can't break a previously-green run without an explicit
lock bump (origin: the 2026-06-28 pandas 3.0.4 segfault that an unpinned `>=`
let in). To add/change a dep: edit `requirements.in`, then regenerate with
`uv pip compile requirements.in --python-version 3.12 --python-platform linux --no-header --no-annotate --strip-extras -o requirements.txt` (keeps the existing pins, then restore the header comment; or seed from
the `Successfully installed …` line of a green CI run), and commit both files.

## Testing
```bash
pytest -q            # tests/ AND backtester/tests — both are in `testpaths`
cd site && npm test  # the vitest suite; `npm test` is the authority on the count
```

`.github/workflows/tests.yml` runs each suite as its own job behind a final
`gate` job, which is the one a branch protection rule would require. **`gate`
asserts a NAMED list**, held in the workflow's own `EXPECTED` — the roster is
that list and is never restated here — rather than "did anything in `needs`
fail?". Actions reports a skipped job as `skipped` and an absent one as nothing,
and `jq 'all(.[]; .result=="success")'` over an empty set returns `true` — so
the short form reports success on zero coverage. **Add a suite and you must add
its job id to `EXPECTED`**; `tests/test_ci_guards.py` makes that mechanical.
`gate` is the only check a branch protection rule should require — requiring the
individual jobs reintroduces the hole.

**A required status check on `main` breaks the desk** (measured 2026-08-24..09-04):
`github-actions[bot]` is not exempt from it, every scheduled writer's push is
refused with `GH006`, and the watcher's `triggers/*` fallback cannot merge either
— it pushes with the same token — so fills stay durable and visible, not landed.
`gate` is advisory **by decision**; never add a required check, never add a PAT.
Dates and the removal command are in the **`midas-ci-guards`** skill.

Warnings are errors, with the third-party exceptions named and justified in `pyproject.toml`. Hypothesis settings live in one profile (`tests/conftest.py`, `midas`): `deadline=None` **by measurement** — write no per-test `@settings`.

**Every guard must be able to fail, and must have a consumer.** A check nobody reads and a check that cannot go red are the same thing. The rest of the CI discipline — path filtering, push-with-retry, attestation dating, `sync_core.check()`'s two tiers, failure-issue alerting — is in the **`midas-ci-guards`** skill.
**Published data is guarded in CI, not only in application code** —
`session-integrity.yml` runs ledger-integrity, ledger cash-replay, baseline
freshness (one-sided, reads the published *state*, never the diff), the
daily bundle's leaderboard equal to `data/leaderboard/current.json` on a
commit carrying both (`scripts/check_leaderboard_consistency.py`, #116: a
session that follows the prompt refreshes the baselines before it builds the board and
publishes one list; the check fails when they differ, and holds only bundles the
baselines-first prompt stamped, so sessions on the old prompt are skipped) and
append-only on every commit that reaches main: a direct push triggers it, and
every workflow that pushes main with GITHUB_TOKEN (which triggers nothing)
dispatches it on the sha it pushed through `.github/actions/dispatch-session-integrity`.
**A new bot writer of main must end with that step** — `tests/test_ci_guards.py`
derives the writer list from `contents: write` and fails on one that does not.
Commits pushed before 2026-09-25 by a bot (weekend refreshes, fallback merges)
were never checked. **A dated row in `data/portfolios/*/snapshots.json`
or `data/baselines/**` that already exists at `HEAD^` must be byte-identical at
`HEAD`, or a human declares a restatement** — `[restate]` opening the subject of a
commit a person authored. **An automated writer can never declare one** (the
session, the bot): the check ignores their commits' declarations. That includes a
human-directed commit from a cloud Claude Code session, which is authored
`noreply@anthropic.com` — refused on purpose, since a false red is the safe side.
**To declare, commit under your own identity**: locally, or as a squash-merged PR
titled `[restate] …` (GitHub authors it as you). Mechanics and
calibration are in the **`midas-ci-guards`** skill.

**Restatement requires disclosure up front** (`engine/disclosure.py`).
`restate_valuations.py --apply` and `restate_bundles.py --apply` refuse to run
without `--changelog-entry <anchor>`, and verify the anchor resolves to a real
`<a id>` in METHODOLOGY.md. Dry runs are ungated — you cannot write the
disclosure before you know what would move. Origin: the 2026-08-02 ledger
rewrite that moved a book's published return from +3.30% to +0.19% with no
changelog entry, found five days later by an unrelated cross-check. A
precondition, not an audit: an audit tells you afterwards that you forgot.

**Restatement scope is a set, not a bool.** `build_all_baselines(restate_series=…)`
takes `{"benchmark"}`, `{"<agent>/<kind>"}` or one date of one series, `{"<agent>/<kind>@<YYYY-MM-DD>"}`. **A restatement is restate-only**: every
entry is validated before any write, and the call rewrites only the scoped rows
— no appends, no coin-flip advance. The bool it
replaced could only say "everything", which on 2026-08-07 moved eight passive
benchmarks that should not have moved (on fresher *prices*, not units) and they
had to be restored by hand. **A coin-flip scope is refused**: since 2026-10-05
each coin flip advances from `data/baselines/<agent>/state/coinflip.json` over
new dates only, and a recompute over history would splice a new path under the
published one and give it look-ahead. The one restatement of that history
(2026-10-06) went through `scripts/restate_coinflip.py`, gated and point-in-time;
never loosen the refusal to restate a coin flip.

**One missing-price policy** (`engine.valuation.value_position`). Snapshots used
to fall back to `avg_cost`, the leaderboard valued at **zero**, and restatement
raised — same book, same missing row, three published answers, two of them
numbers. All three now refuse and name the condition in the broker's own
vocabulary (`NO_PRICE_DATA` / `NO_FX_RATE` / `CURRENCY_UNRESOLVED`).

**`attest_ledger.py --verify` must compare against the previous `attest/*` tag's
own tree** — a digest computed and not compared was 55 green days of nothing.

`fetch_ohlcv.py`'s deliberate non-zero exits, and why its 10% threshold is measured against store coverage rather than the requested universe, are in the **`midas-market-data`** skill.
## Dashboard
```bash
streamlit run app/main.py
```

## Project Structure

Paths whose purpose is not obvious from the name. Everything under `engine/` that
is not listed is ordinary code; read it rather than a description of it.

- `engine/orders.py` — Order/Fill types + outbox/inbox JSONL serde (the Brain/Hands primitive)
- `engine/paper_broker.py` — Hands side: the rejection/cancel reason codes (`REJECTION_REASON_CODES` is the list), fill logic, portfolio update. **It refuses implausible numbers, not just ill-formed ones** — `PRICE_IMPLAUSIBLE`, `TRIGGER_LEVEL_IMPLAUSIBLE` (refused *at intake*, so it never arms), `CURRENCY_UNRESOLVED`, `VALUATION_UNAVAILABLE`. **An unevaluated rail is not a passed rail.** The bands are deliberately loose: they target unit/basis errors, which arrive as a factor of 100, not market moves — and `tests/test_rails_live_coverage.py` replays the committed ledger so a tightened band cannot start refusing real trades unnoticed.
- `engine/market_data.py` — **store first, per ticker; yfinance only for what the store cannot cover**
- `engine/quotes.py` — ticker → currency in three ordered layers (override map, vendor's captured answer, suffix heuristic), then price reads. **The heuristic returns `None` for a suffix it does not enumerate rather than defaulting to USD** — a wrong currency still prices, so that failure has no symptom. **`GBp` is a unit, not a currency: the store is ISO-denominated and the pence→pounds division happens ONCE, at ingest. Read paths must never scale**, or every LSE price is divided by 100 twice.
- `engine/corporate_actions.py` — split detection, keyed on a transition-anchored constant ratio
- `data/market/instrument_status.json` — committed registry of symbols the store must not be trusted for (`engine/instrument_status.py`): a tripwire refusal writes `suspended`, only adjudication clears it, and **an unreadable registry fails closed** (every lookup answers `suspended`). Details in the **`midas-market-data`** skill.
- `engine/agent_memory.py` — Ring 2 per-agent journal I/O
- `engine/persona_dispatch.py` — loads `.claude/agents/{id}.md` and wraps a task prompt with the persona body, and injects any in-window desk notice between the two
- `engine/config.py` — `MidasConfig`, the single source of truth for paths, roster and safety rails, loaded from `roster.yaml`; `MIDAS_DATA_DIR`-aware
- `engine/output_bundle.py` — assembles `data/output/YYYY-MM-DD.json`, the single source of truth for API + retries
- `engine/universes/` — universe resolvers. **Read from committed `data/universes/*.json`; no network at runtime.**
- `roster.yaml` — the cast: agents, voices, schedule, universes, benchmarks, per-agent safety rails. **`max_order_notional_pct` is a percentage of current book value and takes precedence over the absolute `max_order_notional`**, re-scaling as the book moves; they were once `1_000_000 / 100 / -95` on €10,000 books, a per-order cap 100x the whole portfolio.
- `scripts/session_state.py` — resumable step markers, **scoped to the session anchor's `base_sha`, not just the UTC date**
- `scripts/prompt_hash.py` — hashes the fenced prompt block in `docs/triggers/weekday-session.md`, excluding the self-referential `PROMPT_SHA256:` line
- `scripts/audit_universe_reliability.py` — read-only: per symbol since a date, store gaps, quarantines, corporate actions and late rows against median traded value, with the incident count of a top-N cut that always keeps held, ever-ordered and benchmark symbols. Writes nothing; exit 2 is unknown, never clean.
- `scripts/post_mortem/power.py`, `scripts/post_mortem/design_power.py` — read-only, `uv run --script`, take the repo root (run them on a `git archive` extract) and `--until` (default 2026-12-16; later dated rows are ignored). They re-derive the design-power figures the post-mortem quotes: the desk's tracking error and years-to-detect, and the simulated power of a ranked-forecast design on the price store. Exit 2 is unknown, never healthy.
- `scripts/bootstrap_venv.sh` — builds the Python 3.12 venv at image-build time, or verifies it (`--check`) in Step 0
- `data/portfolios/`, `data/orders/`, `data/agent_memory/`, `data/baselines/`, `data/universes/` — **all committed**, because the remote agent runs sandboxed and cannot fetch
- `data/research/<date>/<agent>.json` — an agent's self-reported web searches (`engine/research.py`), written only when it reported one; provenance for a human, not a harness capture
- `data/orders/dropped/` — Brain-side audit ledger for agent trades that were not valid orders
- `data/orders/{manager-pending,manager-cancels,manager-inbox}/` — the Manager channel, isolated from the trader channel
- `data/agent_config/` — `live_switch.json` only; per-agent rails moved to `roster.yaml`
- `data/desk_notices.json` — dated desk-wide notices (`{id, from, until, audience, text}`), read by `engine/desk_notices.py` and injected into every persona prompt at dispatch. **The only channel that tells the agents a fact about the desk's own machinery without the owner re-pasting the live RemoteTrigger prompt** — `docs/triggers/weekday-session.md` is hashed, so a two-week fact does not belong there. Windows are inclusive and self-retiring; `audience: "traders"` is `role: trader` only, `"all"` is everyone. Missing or malformed → no block and a logged warning, never an exception: losing a session over desk prose is worse than an agent missing the notice.
- `data/cache/` — query-hash cached price data (gitignored)
- `.claude/agents/` — one persona file per `roster.yaml` entry: the traders, `the-manager.md` (isolated channel, unranked) and `the-oracle.md`, which narrates and does not trade. `roster.yaml` is the cast list; it is not restated here.
- `site/` — Astro static site (Ring 3a), `midas.revah.paris`; reads `data/` and `.claude/agents/` at build time. See the **`midas-site`** skill.
- `backtester/` — FastAPI service on Cloud Run wrapping `engine.backtest.run_backtest`; being spun out as its own product
- `app/` — Streamlit dashboard pages

Full rail bands, the currency-resolution layers and the unit migration are in the **`midas-rails-and-currency`** skill.

## Repo Split (midas-core mirror)

- **`w2ur/midas-core` (PUBLIC, MIT) is a MIRROR of this repo's engine, reusable orchestration and `examples/demo-desk`**, produced by `scripts/sync_core.py`.
- **Edit here, then `uv run python scripts/sync_core.py apply --core <checkout>`. Never hand-edit midas-core.** `core-drift-guard` enforces it. This is also why midas-core carries no `CLAUDE.md`: guidance placed there would invite the one mistake the mirror discipline forbids.
- **`CLAUDE.md` is not in the manifest** — `sync_core.py` never mentions it, and midas-core has no copy. Editing this file needs no mirrored counterpart.
- `check()` runs over the full `apply_manifest`, in two tiers, because some manifest files are rescraped or rewritten on a schedule. Details in the **`midas-ci-guards`** skill.
## Infrastructure
- **Cloud Run exception (backtester).** When deployed, the backtester service runs on Google Cloud Run — a deliberate exception to this project's zero-cost hosting default. Rationale: it is a heavyweight Python container (`bt` + pandas + `engine/`) that edge runtimes (Cloudflare/Vercel/Netlify) cannot host; Cloud Run scales to zero (`min-instances=0`, `max-instances=3` = $0 idle, capped abuse) with 2–5s cold start. Secured with an app-layer shared-secret gate (`BACKTESTER_SECRET`, checked by the FastAPI app) plus `--max-instances=3`; IAM stays open (`--allow-unauthenticated`), so a caller needs no GCP credentials. The service was deleted on 2026-12-28, having had no consumer since 2026-10-11; `backtester/README.md` says how to deploy it again.


## Architecture Principle — Brain / Hands

All external-world integrations in Midas follow a **Brain / Hands split**:

- **Brain** — the Claude Code sandbox (daily trigger cron). Reads from disk, authors decisions (trades, posts, journal entries), writes to an outbox on disk. Holds no external credentials.
- **Hands** — separate workers (paper broker for simulation, future real-broker worker for live execution). Read outbox, validate against safety rails, execute, write confirmations to inbox on disk. Pure executors.

First application (Ring 1): trade execution.
- Agents write orders to `data/orders/outbox/YYYY-MM-DD.jsonl`.
- `engine/paper_broker.py` enforces the rejection/cancel reason codes (safety checks), fills at end-of-day close from the OHLCV store, writes to `data/orders/inbox/YYYY-MM-DD.jsonl`.
- Fills with `status="filled"` mutate portfolios via `PortfolioManager.apply_trade`; rejections carry a reason code.
- Every fill (filled or rejected) is stamped with `executed_sha` — the git HEAD commit the broker executed against. Tamper-evident provenance: `git checkout <executed_sha>` re-derives the exact outbox order and price store the broker saw. Resolved by `engine.paper_broker._current_commit_sha`, degrades to `null` (omitted from JSONL) outside a git repo. Covers both `fill_day` and watcher trigger-fires.
- Paper fills carry a realistic per-asset-class fee model (`engine/fees.py`, IBIE/Kraken/FX rates). **The equity commission floor is a EUR amount and is converted into the book's currency** (2026-08-07, W7.4) — it was charged as a bare 1.25 on the USD books, ~8% light on every order small enough for the floor to bind. Rates are percentages of an already-converted notional and are not touched; an unavailable FX rate falls back to the unconverted floor rather than raising (bounded to cents, and on the broker path the rate is necessarily present already). An after-tax shadow ledger (`engine/tax_shadow.py` → `data/tax_shadow/`) estimates PFU drag as a reporting signal — it does not alter portfolio cash.

**Safety rails live in the Hands, not agent prompts.** The agent persona is aspirational; the broker is enforcing.

Real-money transition is a broker swap: replace `paper_broker.py` with an `ibie_broker.py` that talks to Interactive Brokers — same outbox/inbox contract, credentials held outside the sandbox.


### Conditional Triggers (extension of Brain/Hands)

Agents may author conditional orders that defer execution until a price condition fires. Authoring is Brain; evaluation and firing are Hands. Mechanics — the watcher, the Cloudflare crypto gate, the cancellation channel, the ops table — are in the **`midas-session-cadence`** skill. These rules outrank any change to them:

- **Expiry is mandatory** (`TRIGGER_NO_EXPIRY`) and inclusive, and **the daily 13:00 UTC sweep is its SOLE owner.** The crypto pass filters non-crypto orders out in `run()`, never in `_process_channel`, precisely so an hourly pass cannot retire an equity order early.
- **A triggered fire applies the order-level rails and DELIBERATELY SKIPS the two batch-level ones** — `MAX_ORDERS_PER_DAY` and `DAILY_DRAWDOWN_HALT`. A fire the drawdown halt would have stopped still fills, and the agent reacts next session. Changing that is a money-path decision, not a cleanup.
- **`SESSION_START` is the one constant; both windows are functions of it — move it and move them, in the same change.** The blackout end has now been wrong in both directions (20:30 too early, then 21:30 after a session move and back). **The watcher's evaluation blackout and the auto-merge deferral are DIFFERENT functions of it**: `in_blackout` opens five minutes early for the watcher's multi-minute fire path, `merge_deferred` opens at the session start because a merge is one fetch-merge-push — and deferring the merge over those five minutes was itself enough to trap a fallback branch permanently. **The merge has a hard deadline of that session**: past it the branch is stale by construction and becomes a human decision, not a self-heal. A blackout only narrows the race; `session_guard` is the correctness mechanism.
- **The crypto gate may only over-dispatch, never under-dispatch**, and **its PAT is a dead-man switch**: when the token dies the Worker fails *and* cannot report it, because the failure issue uses the same dead credential. The renewal date belongs in a calendar.
- **Gate C**: before the Manager's track record gates real money, record the commit SHA the window was scored at, the ledger basis by name, and that the decision prompt was rendering currency-labelled position values — none is reconstructable afterwards, and all three go in the METHODOLOGY changelog, not a working note.
- **Manager channel isolation.** Manager orders route to `manager-pending`/`manager-inbox`, never the public channels; Manager fills stay out of the ranked leaderboard by design. Its public dossier at `/arena/the-manager` is **unranked** and never enters `current.json`.
- **A fire that `main` refuses goes to a per-run `triggers/*` branch that `auto-merge-session.yml` merges** — a warning (exit 0), not a failure; only a commit that reaches neither is lost with the runner, and **a run that finds an unmerged `triggers/*` branch refuses to evaluate** rather than re-fire the same order at a new price against a `main` that lacks the fill. Once a run has fallen back it **stays on the branch — no rebase after a sha has reached origin** (the fills' `executed_sha` provenance). The merge **defers over the session window** (it is the push), **refuses a fill whose order or whose BOOK `main` has since touched** — per book, not per file, because a session writes `snapshots.json` and not the `portfolio.json` a fill writes, so a file-level test let a branch merge behind a snapshot valued without it, and snapshots are immutable — and resolves a conflict on `current.json` alone to main's copy. **Every check binds the `origin/main` sha it was computed on**: the merge refuses any other tip and never retries, because a rejected push means main moved, which is exactly the state nothing has checked. **The merge is dispatched before the watcher evaluates, not only after**, or a branch waiting from yesterday costs that run its fires and its expiries too; the checkout is re-anchored between the two, and **a run whose `origin/main` is not its own `HEAD` refuses to evaluate** — a merge landing between checkout and evaluation is how the same order gets fired twice. **A merge that fails transiently is retried by `retry-fallback-merges.yml`, not by "the next watcher run"** — no watcher runs between the 13:00 sweep and the session, and past the session the branch is stale by construction.

Same Brain/Hands invariant: safety rails live in the broker, at market-fill time and at trigger-fire time, not in the persona.

## Real-Money Tax & Regulatory Context
- Operator is a **French tax resident**. All broker choices must serve France and expose a trading API.
- Approved brokers: **Interactive Brokers Ireland (IBIE)** for equities/ETFs/forex; **Kraken** (PSAN-registered in France) for crypto; **OANDA Europe (Ireland)** for dedicated forex.
- Never assume Alpaca, Robinhood, Schwab, Fidelity, or any US-residents-only broker — they're closed to this operator.
- PRIIPs KID requirement blocks many US-domiciled leveraged/inverse ETFs for EU retail. Verify availability in IBKR's product search before assuming a ticker is tradable.
- See **TAX.md** for PFU 30%, form 3916/3916-bis declarations, and broker-specific tax notes.

## Project-Specific Rules
- All strategy specs live in `data/strategies/` as JSON files
- Portfolio state is committed (needed by the sandboxed remote agent)
- Query-hash cached price data goes in `data/cache/` (gitignored)
- Every trade must have a `reasoning` field — no silent trades
- **Share comparisons use a 1e-9 epsilon, not `==`** (`engine.portfolio._DUST_SHARES`, matching `engine.restatement`). Fractional shares are routine in the committed ledger, and `0.3 - 0.1 - 0.2` is 5.55e-17, not zero — so exact comparison left phantom dust positions open forever *and* refused an agent selling the full 0.2 it genuinely held. Both sides of that comparison were wrong; the second was found by the test written for the first.
- **A sale may not drive cash negative.** The equity fee has a floor, so a tiny disposal can cost more than it raises; `apply_trade` now refuses, symmetric with the BUY-side insufficient-cash guard. The broker's rails normally prevent this, but restatement and baseline paths call `apply_trade` directly.
- **A malformed line in the inbox raises.** `inbox_order_ids` is the only thing between an order and a second fill; it used to skip unparseable lines silently, reasoning that a corrupt line "cannot retroactively cause a double-fill if the original write succeeded" — which confuses the write succeeding with the record being readable. A corrupt override map or ticker registry still degrades to `{}` (fail-closed: unresolvable tickers are refused at the broker) but now logs an error, because that degradation silently demotes ~1,000 tickers to the suffix heuristic.
- **Long-only, no short selling.** Express bearish views as long positions in inverse ETFs. For real-money execution use the **`bearish-etfs-ucits`** universe (`DSP5.PA`, `BX4.PA`, `XDEB.DE`, `DXSN.DE`); the US-domiciled `bearish-etfs` names (SH, PSQ, SQQQ, SPXS) are blocked for EU retail by PRIIPs and are paper-only. True shorts require borrow data we don't have.


## Market Data Pipeline

- **Source of truth**: `data/market/ohlcv/{SYMBOL}.jsonl`, one row per trading day, **committed to git** — the sandboxed session has no outbound HTTP.
- **Every read path takes the raw `close`; nothing reads `adj_close`.** This is a money-path invariant, not a preference.
- **Restating a baseline series requires a changelog anchor too** — a restatement without disclosure is the failure mode the append-only gate exists to catch.
- **`end` is YESTERDAY, never today, on the scheduled runs.** A mid-day manual run writes no partial bar at all. **The two same-evening close runs are the one exception** (`--close-run eu|us`, 2026-09-28): today's bar, for one cash-equity bucket whose markets have all closed, because the vendor publishes a day's close the same evening and withdraws it overnight — the measured cause of the store's one-day holes. Dispatch-only, from the Cloudflare Worker; no GitHub cron may select one.
- **`merge_rows` is the only place holding the ingest anomaly tripwire.** A quarantined row is adjudicated against the vendor's own action calendar, never waved through.
- **Not to be confused**: `scripts/fetch_market_data.py` writes a single benchmark snapshot; `scripts/fetch_ohlcv.py` populates the store.

Schedules, the revision window, corporate actions and split detection, the unit-migration stamp, Yahoo's holes and the exit-code contract are in the **`midas-market-data`** skill.

## Session Cadence (RemoteTriggers + Workflows)

- **Snapshots are keyed on the market date and are immutable across sessions.** Since 2026-09-28 the session runs at 22:00 UTC behind the close runs and prices the day it runs on; crypto, FX and futures inside the row mark at the previous completed UTC bar.
- **Cross-currency positions must be converted before summing, on EVERY pricing path.** A book holding more than one currency is silently wrong otherwise.
- **The session refuses to price against a store that stopped advancing** (`assert_session_fresh`). A stale store is unknown, never healthy.
- **The session's code makes no network call; prices and benchmarks come only from the committed store.** Anything that adds a network call to the session path breaks the sandbox contract. **Agents' WebSearch/WebFetch are not that**: they run on Anthropic's side as model tools, are not reproducible, and are recorded *self-reported* under `data/research/` (METHODOLOGY `#web-research-2026-10-09`) — the agent's own account, never an audit trail and never an input to a decision.
- **Bundle is cadence-invariant** — `assemble_output_bundle` always emits every roster agent, whatever ran.

Which cadence runs when, the watchdog, the web-research contract and its start date, persona dispatch, model assignment and the push path are in the **`midas-session-cadence`** skill.

## Site (Ring 3a)

Astro static site at `midas.revah.paris`, built from `data/` and `.claude/agents/`. Season 2 owns `/` and `/fr/` (`site/src/season2/`): follow **`DESIGN.md`** for anything it draws. Season 1 starts at `/season-1`, and none of its addresses may disappear. See the **`midas-site`** skill before touching anything under `site/`.

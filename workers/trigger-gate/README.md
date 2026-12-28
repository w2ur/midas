# trigger-gate

**The hourly gate is unscheduled since 2026-12-28: the desk is closed. Only the two
close runs below still fire.** The gate sections describe code that is kept, not run.

A Cloudflare Worker that decides, hourly, whether `check-triggers-crypto.yml` is
worth a GitHub Actions run. It reads every pending conditional order in one
GraphQL call, prices the crypto ones off Coinbase's public spot endpoint, and
`workflow_dispatch`es the workflow **only when a trigger is at or near its
level**. It never fills, retires or rails anything — the dispatched workflow
runs the real `scripts/check_triggers.py` with every rail intact.

## Why

The workflow's own hourly cron billed ~2 minutes per run — 23 runs/day, jobs
measured 58–71s astride GitHub's round-up-to-the-whole-minute billing edge — to
do ~5 seconds of work, projecting ~1,150–1,200 of the account's 2,000 monthly
minutes (measured 2026-08-18). Reading and comparing are cheap; only *firing*
needs a runner.

## Close runs (since 2026-09-28)

The same Worker carries two more crons, `15 19 * * MON-FRI` and `20 21 * * MON-FRI`,
which `workflow_dispatch` `fetch-ohlcv.yml` with `close_run=eu` and
`close_run=us`: the same-evening collection of each day's cash-equity closes,
one bucket per pass, after that bucket's markets have closed. They are here
because a GitHub cron has no deadline (fetch-ohlcv's 06:00 cron started 4-7 h
late on every run in late September 2026) and a close run has one, the 22:00
UTC session. `src/index.js` keys the job on the literal `event.cron` that
fired; `wrangler.toml` says why those hours; `tests/test_trigger_gate_parity.py`
pins both against the session start. Nothing is decided here — the dispatched
workflow runs the real `scripts/fetch_ohlcv.py` with every guard, and files its
own issue when it goes red.

## Deploy

```bash
cd workers/trigger-gate
npx wrangler@4 deploy
npx wrangler@4 secret put GITHUB_PAT   # paste at the prompt — never into a file
```

**Deploy from an up-to-date `main`.** From 2026-09-29 the deployed Worker held
the pre-move cron list while `wrangler.toml` was correct, so neither close-run
cron ever fired, and no repo test can see a deployed schedule. The `close-runs`
job of `session-watchdog.yml` checks the effect instead: it goes red on a
weekday missing either the `(eu close)` or the `(us close)` OHLCV commit on `main`.

`GITHUB_PAT` is a fine-grained token scoped to `w2ur/midas` only, with
**Contents: read**, **Actions: read and write**, **Issues: read and write**.
Contents reads the pending orders, Actions posts the dispatch, Issues is how the
Worker reports its own failures.

**The PAT's expiry is a dead-man switch.** When it dies the Worker fails *and
cannot self-report*, because the failure issue is filed with the same dead
credential. Keep the renewal date in a calendar.

## Degradation

If the Worker is dead, misconfigured, or simply never dispatches, crypto
conditional orders fall back to the daily 13:00 UTC `check-triggers` sweep —
which evaluates every asset class and is the sole owner of expiry. Nothing is
lost; only intraday granularity is. That is why an isolate-level death, where
no handler code runs and nothing can self-report, is an accepted risk.

The gate is deliberately allowed to **over**-dispatch and never to
**under**-dispatch: `TOLERANCE` widens the trigger band on the loose side only,
because Coinbase spot and the workflow's ccxt `last` are two different numbers.
A false positive costs one ~1-minute run that finds nothing; a false negative
delays a fill by up to a day.

## Alerting

On any failure the Worker files — or comments on — a GitHub issue titled
`trigger-gate worker failing` in `w2ur/midas`, then rethrows so the invocation
also shows as failed under Workers → midas-trigger-gate → Settings → Trigger
Events. One issue per cause, not one per occurrence.

## Tests

```bash
node --test 'workers/trigger-gate/test/*.test.mjs'   # gate logic, zero deps
pytest tests/test_trigger_gate_parity.py             # the Python↔JS parity guard
```

`src/gate.js` deliberately duplicates rules that live in `engine/triggers.py`
(the crypto allowlist, the expiry comparison). A JS copy of a Python rule is how
this repo's quote-currency defect happened, so the copy is pinned:
`tests/test_trigger_gate_parity.py` fails if the two drift. Change both in the
same commit.

# scripts/sync_core.py
"""Sync the midas-core manifest from midas-live (source of truth) into a
midas-core checkout. A dev/CI tool ONLY — it is never imported on the live
runtime path.

    uv run python scripts/sync_core.py apply --core /path/to/midas-core
    uv run python scripts/sync_core.py check --core /path/to/midas-core   # exit 1 on drift
"""

from __future__ import annotations

import argparse
import filecmp
import shutil
import sys
from pathlib import Path

LIVE_ROOT = Path(__file__).resolve().parents[1]

CORE_SCRIPTS = [
    "__init__.py",
    "daily_session.py",
    "check_triggers.py",
    # Imported by check_triggers: the landed-commit record the session-integrity
    # dispatch reads.
    "landed_on_main.py",
    "session_state.py",
    "fetch_market_data.py",
    # Price-data bootstrap for forks: config-driven (no live-cast coupling), it
    # populates data/market/ohlcv from yfinance. Shipping it also un-breaks the
    # `midas fetch-ohlcv` subcommand, which maps to scripts.fetch_ohlcv.
    "fetch_ohlcv.py",
    # Required by daily_session's module-level import, so it ships whether or
    # not a fork wants it — omitting it makes core's daily_session unimportable.
    # The staleness logic it enforces is cadence-generic, not live-cast-coupled.
    "session_guard.py",
    "resolve_manager_outcomes.py",
    "backfill_baselines.py",
    # The coin flip's state initialiser. engine.baselines'
    # COINFLIP_REINIT_REMEDY names it as the recovery for a coin flip that
    # cannot be advanced, so a fork must have it; it imports only engine/,
    # backfill_baselines (above) and stdlib.
    "init_coinflip_state.py",
    "build_tax_shadow.py",
    # Restatement tooling: reusable by any fork that later corrects a price-
    # store defect and needs to re-derive published valuations from it. Both
    # are config-driven (engine.config.get_config()) with no live-cast
    # coupling. restate_bundles.py imports restate_valuations.py directly, so
    # the two ship together; tests/test_restate_bundles.py already syncs
    # unconditionally (the tests glob is independent of CORE_SCRIPTS) and
    # would otherwise fail to import on the mirror.
    "restate_valuations.py",
    "restate_bundles.py",
    # Same rationale one layer down: restate_* re-derive *valuations* from a
    # corrected store, this one corrects the *fills* underneath when the defect
    # reached execution — a notional converted at the wrong quote currency.
    # Config-driven, no live-cast coupling, and it imports restate_valuations
    # for the inception-capital back-solve so the two must ship together.
    "reconcile_quote_currency.py",
    # One-shot store migration, shipped for the same reason as the restatement
    # tooling: a fork whose store predates the ISO-at-ingest contract needs it
    # to convert, and it is config-driven with no live-cast coupling. Marker-
    # guarded, so shipping it cannot cause a double-division downstream.
    "normalise_store_units.py",
    "run_backtest.py",
    "run_all_combos.py",
    "refresh_universes.py",
]

LIVE_ONLY_TESTS = {
    # Holds METHODOLOGY.md prose to the live price store at a pinned commit;
    # core ships neither the document nor the store history.
    "test_ucits_day_late_disclosure.py",
    # Drives scripts/audit_stale_marks.py, the read-only audit behind this
    # desk's METHODOLOGY disclosure; not in CORE_SCRIPTS.
    "test_audit_stale_marks.py",
    # Drives scripts/gate_c_outcome.py, which prints the figures of this desk's
    # Gate C outcome entry; not in CORE_SCRIPTS.
    "test_gate_c_outcome.py",
    # Drives scripts/benchmark_currency.py, which prints the figures of this
    # desk's benchmark-currency correction; not in CORE_SCRIPTS.
    "test_benchmark_currency.py",
    # Drives scripts/close_desk.py, the one-off cancellation at this desk's
    # closure; not in CORE_SCRIPTS.
    "test_close_desk.py",
    # Drives scripts/post_mortem/*.py, the read-only re-derivations of the
    # design-power figures this desk's post-mortem quotes; not in CORE_SCRIPTS.
    "test_post_mortem_power.py",
    "test_post_mortem_questions.py",
    "test_post_mortem_results.py",
    # Holds the METHODOLOGY store-gap entry to the counts the backfill commit
    # inserted; core ships neither the document nor the store history.
    "test_store_gap_disclosure.py",
    # Holds the METHODOLOGY close-runs entry to the live ledger and store.
    "test_close_runs_disclosure.py",
    # Holds the session-cadence skill to METHODOLOGY; core ships neither.
    "test_cadence_skill_dates.py",
    # Imports scripts.compare_settlement_shadow, a live-only measurement tool
    # for the nightly shadow job in fetch-ohlcv.yml, which core does not ship.
    "test_settlement_shadow.py",
    # Import a live-only script that core does not ship.
    "test_attest_ledger.py",
    "test_attest_verify.py",
    "test_backfill_snapshots.py",
    "test_refresh_leaderboard.py",
    "test_baselines_window.py",
    # Reads docs/triggers/weekday-session.md, which stays live-only.
    "test_trading_prompt.py",
    # Drives normalise_store_order.py / verify_store_canonical.py, live-store
    # tooling over the committed OHLCV store that core does not ship.
    "test_normalise_store_order.py",
    # Read the committed OHLCV store (data/market/ohlcv), not shipped to core.
    "test_fetch_market_data.py",
    "test_manager_session.py",
    # Imports test_manager_session's fixtures (above), so it cannot ship either.
    "test_research_manager.py",
    # Drives scripts/audit_universe_reliability.py, a read-only live-store
    # audit (git history of data/market/ohlcv) that core does not ship.
    "test_audit_universe_reliability.py",
    # Imports scripts.sync_core, the dev-only tool not in core.
    "test_sync_core.py",
    # Drives scripts/prompt_hash.py against docs/triggers/weekday-session.md.
    # Both are live-desk RemoteTrigger infrastructure: core has no trigger doc
    # and prompt_hash.py is not in CORE_SCRIPTS.
    "test_prompt_hash.py",
    # Drives scripts/bootstrap_venv.sh, live sandbox infrastructure. CORE_SCRIPTS
    # ships .py modules only, so the shell script has no route into core.
    "test_bootstrap_venv.py",
    # Reads this repo's .github/workflows/ and backtester/, neither of which
    # exists in core (core ships its own .github/ as a core-native file).
    "test_ci_guards.py",
    # Reads the committed portfolios, pending orders, inbox ledger and
    # universes — live desk state, none of which core ships.
    "test_rails_live_coverage.py",
    # Holds the committed instrument status registry to the committed
    # quarantine, corporate-action ledger and price store; core ships none.
    "test_instrument_status_live.py",
    # Drives scripts/check_append_only.py, live-repo CI infrastructure that is
    # not in CORE_SCRIPTS.
    "test_append_only_gate.py",
    # Same shape: drives scripts/check_session_freshness.py, the session-integrity
    # guard. Live CI infrastructure, not in CORE_SCRIPTS.
    "test_session_freshness.py",
    # Same shape: drives scripts/check_leaderboard_consistency.py (and reads this
    # repo's .github/), the session-integrity guard that the bundle and
    # current.json carry one leaderboard. Not in CORE_SCRIPTS.
    "test_check_leaderboard_consistency.py",
    # Imports app/, the Streamlit dashboard. Core ships the engine and the
    # orchestration, not this desk's local UI.
    "test_app_formatting.py",
    # Drives scripts/derive_legacy_benchmark_marks.py, a one-off read over
    # this repo's git history that core does not ship.
    "test_derive_legacy_benchmark_marks.py",
    # Holds the committed benchmark marks sidecars to the committed baseline
    # series; core ships neither.
    "test_benchmark_marks_live.py",
    # Drives scripts/audit_coinflip_seams.py (a read over this repo's git
    # history), which core does not ship. test_init_coinflip_state.py is not
    # here: init_coinflip_state.py ships, and its test reads only fixtures.
    "test_audit_coinflip_seams.py",
    # Drives scripts/restate_coinflip.py, the one-off restatement of this
    # desk's published coin flips from its own git history; not in CORE_SCRIPTS.
    # It also tests scripts/_coinflip_history.py, the git helpers those two
    # scripts share, which ships nowhere either (not in CORE_SCRIPTS).
    "test_restate_coinflip.py",
    # Reads workers/trigger-gate/, the Cloudflare dispatch-gate. That Worker is
    # live-desk quota infrastructure keyed to this repo's own workflow file and
    # allocator channels; core ships neither.
    "test_trigger_gate_parity.py",
    # NOTE: the 21 formerly-live-only cast-coupled tests were reclaimed into
    # core in SP5. They ship to core byte-identical; the ones that assert on the
    # live cast carry @pytest.mark.live_cast and skip on the demo desk (see
    # tests/conftest.py). The rest run against the demo desk too.
}

# `ticker_currencies.json` is the HAND-MAINTAINED override map — currency
# resolution layer 1, where a human decision is recorded — and stays
# byte-guarded. `tickers.json` is layer 2, the machine-populated vendor
# registry, and lives in the regenerated tier below.
GENERIC_DATA_FILES = ["data/ticker_currencies.json"]
# Universes stay here so `apply` copies ALL of them and `check` byte-compares
# every one it is not told to exempt — see REGENERATED_DATA_GLOBS, which names
# the seven scraped indexes plus `data/tickers.json` (eight entries). The two
# lists overlap deliberately; apply_manifest dedupes.
GENERIC_DATA_GLOBS = ["data/strategies/*.json", "data/universes/*.json"]

#: Generic data that live REGENERATES on a schedule. `apply` seeds it into core
#: so a fresh fork starts with a working ticker registry and universe lists;
#: `check` verifies each is present, not that it is byte-identical.
#:
#: Byte-equality here is an invariant a cron legitimately breaks. Live's
#: `refresh-universes.yml` (cron `15 03 * * 1`, Mondays 03:15 UTC) rescrapes
#: these from their upstream sources (Wikipedia, Slickcharts, and for the
#: STOXX 600 the DWS export resolved through Yahoo) and commits whatever they
#: say that week; nothing
#: propagates that to core; `core-drift-guard` (cron `17 6 * * 1`, Mondays
#: 06:17 UTC) then runs the same morning and goes red. It did exactly that on
#: 2026-08-10 on `sp500.json` and `nasdaq100.json`. A guard a scheduled job is
#: guaranteed to trip weekly teaches everyone to ignore it — the failure
#: `.github/actions/failure-issue` was built to end, reintroduced one layer up.
#: (Those are the declared crons. The observed starts that Monday were 04:55
#: and 08:05 UTC — GitHub's scheduler typically runs 40 min to 2 h 45 late with
#: a tail past 5 h, which is why the
#: schedule is cited here and a single observed pair is not.)
#:
#: NAMED INDIVIDUALLY, not globbed. `data/universes/*.json` would also exempt
#: congressional/insider/high-short, and those are NOT scraped: they are
#: regenerated deterministically from constants in `engine/universes/
#: alternative.py` (e.g. `refresh_congressional` is
#: `sorted(_CONGRESSIONAL_FALLBACK)`), and that module is itself byte-synced to
#: core via `code_manifest`. So live and core produce identical bytes for them
#: by construction, they can never legitimately drift, and exempting them would
#: hide a genuinely stale or hand-edited copy behind a green guard.
#:
#: This does NOT weaken W2.9. Its point was that `apply` and `check` must agree
#: about what the mirror contains, and its real target was
#: `data/ticker_currencies.json` (currency-resolution layer 1), which stays
#: byte-guarded along with the strategy specs. Layer 2 (`data/tickers.json`)
#: was byte-guarded too when W2.9 landed, but joined THIS presence-only tier
#: itself on 2026-08-11 — `save_registry` rewrites it every `fetch-ohlcv` run
#: (nightly) because Yahoo's vendor name strings are unstable, so byte-guarding
#: it would have gone red permanently, not just weekly. Here the two halves are
#: brought back into agreement by correcting what `apply` PROMISES — a seed,
#: not a mirror — rather than by letting `check` look away. Core ships
#: `refresh_universes.py` and `fetch_ohlcv.py` (both in CORE_SCRIPTS), so a
#: fork regenerates these itself; index composition and a vendor name registry
#: are not correctness surfaces the way a currency map is.
REGENERATED_DATA_GLOBS = [
    # The vendor ticker registry, rewritten by `save_registry` on EVERY
    # fetch-ohlcv run and staged since 2026-08-11. Yahoo returns unstable name
    # strings ("Crédit Agricole S.A." vs "CREDIT AGRICOLE", "adidas AG" vs
    # "adidas AG    N"), so the first staged run churned 111 lines and the next
    # will churn more — nightly, not weekly. Byte-guarding it would put
    # core-drift-guard permanently red, which is the failure this tier exists
    # to prevent. Core ships fetch_ohlcv.py, so a fork regenerates its own on
    # first fetch; the seeded copy is a bootstrap, and a stale registry is
    # strictly better than an absent one. NOT the same call as layer 1 above.
    "data/tickers.json",
    "data/universes/cac40.json",
    "data/universes/dax.json",
    "data/universes/dow30.json",
    "data/universes/ftse100.json",
    "data/universes/nasdaq100.json",
    "data/universes/sp500.json",
    "data/universes/stoxx600.json",
]

TOP_LEVEL = ["pyproject.toml", "requirements.in", "requirements.txt"]

#: Documentation that is part of the framework contract rather than of this
#: desk's operation. `docs/triggers/` deliberately stays live-only: it is the
#: Claude-Code/RemoteTrigger harness wrapper, and its prompt block is hashed
#: against a config that lives outside any repository.
CORE_DOCS = ["docs/session-protocol.md"]


def _rel_sorted(paths):
    return sorted(set(paths), key=str)


def code_manifest(root: Path = LIVE_ROOT) -> list[Path]:
    """Code + config that must never diverge between live and core."""
    files: list[Path] = []
    for p in (root / "engine").rglob("*.py"):
        if "__pycache__" not in p.parts:
            files.append(p.relative_to(root))
    for name in CORE_SCRIPTS:
        files.append(Path("scripts") / name)
    for p in (root / "examples" / "demo-desk").rglob("*"):
        if p.is_file() and "__pycache__" not in p.parts:
            files.append(p.relative_to(root))
    files.append(Path("tests") / "__init__.py")
    files.append(Path("tests") / "conftest.py")
    for p in sorted((root / "tests").glob("test_*.py")):
        if p.name not in LIVE_ONLY_TESTS:
            files.append(p.relative_to(root))
    for name in TOP_LEVEL:
        files.append(Path(name))
    for name in CORE_DOCS:
        files.append(Path(name))
    return _rel_sorted(files)


def _expand(patterns: list[str], root: Path) -> list[Path]:
    files: list[Path] = []
    for pattern in patterns:
        base, glob = pattern.rsplit("/", 1)
        for p in sorted((root / base).glob(glob)):
            files.append(p.relative_to(root))
    return files


def regenerated_manifest(root: Path = LIVE_ROOT) -> list[Path]:
    """Generic data seeded into core but not held byte-identical.

    See REGENERATED_DATA_GLOBS for why these are presence-checked only.
    """
    return _rel_sorted(_expand(REGENERATED_DATA_GLOBS, root))


def apply_manifest(root: Path = LIVE_ROOT) -> list[Path]:
    """Everything copied to core: code_manifest() + generic (non-moat) data.

    Includes the regenerated data — `apply` really does copy it, as a seed.
    `check` is where the two tiers diverge.
    """
    files = list(code_manifest(root))
    for rel in GENERIC_DATA_FILES:
        files.append(Path(rel))
    files.extend(_expand(GENERIC_DATA_GLOBS, root))
    files.extend(regenerated_manifest(root))
    return _rel_sorted(files)


#: The demo desk's own copy of the universe files, DERIVED from
#: `data/universes/*.json` at apply time rather than listed in the manifest —
#: live has no `examples/demo-desk/data/`, so there is nothing to mirror from
#: and a second live copy would just move the drift upstream.
#:
#: It exists because core's CI runs the whole suite with
#: `MIDAS_DATA_DIR=examples/demo-desk`, which proves the engine works against a
#: minimal desk directory rather than silently reading live's. The resolvers
#: then read THESE files, so a stale copy means core's suite tests against
#: universe data live does not have — and a green suite here stops predicting a
#: green one there. That is not hypothetical: the copy was frozen at the SP4
#: extraction and by 2026-09-10 had drifted on three of ten files (stoxx600 at
#: 463 names against live's 597, from before the ISIN resolver landed), and
#: carried a "BT.A.L" that live had already corrected. `check` did not look,
#: because these paths were in no manifest.
DEMO_DESK_DATA = Path("examples/demo-desk/data")


def demo_desk_universes(root: Path = LIVE_ROOT) -> dict[Path, Path]:
    """Map each derived demo-desk universe file to its `data/universes/` source.

    Keys and values are both root-relative; `apply` copies value -> key and
    `check` compares core's two copies against EACH OTHER.

    Comparing the pair rather than comparing the demo copy against live is the
    whole point. Live's `refresh-universes.yml` rescrapes seven of these every
    Monday and nothing propagates that to core, which is exactly why the seven
    are presence-checked in REGENERATED_DATA_GLOBS — a guard a cron is
    guaranteed to trip weekly teaches everyone to ignore it. Core has no
    scheduled writer at all, so its two copies are written by the same `apply`
    from the same source and can only diverge through a hand-edit or a skipped
    sync. That makes byte-equality between them an invariant rather than a
    weekly false alarm.
    """
    return {
        DEMO_DESK_DATA / "universes" / src.name: src
        for src in _expand(["data/universes/*.json"], root)
    }


#: Lines core's `.gitignore` must contain. The file itself is core-native
#: (it also names core-only paths such as `uv.lock`), so it is not mirrored;
#: `apply` appends a missing line and `check` reports one. Each is a path the
#: MIRRORED code writes at runtime that must never be committed:
#: `data/session_state/` holds the orchestrator's dispatch ledger, anchor and
#: step markers, and the mirrored `step_git_commit_push` stages `data/` — so
#: until 2026-09-25 a fork running the mirrored session committed them (J6
#: money review round 1, M3). tests/test_sync_core.py checks each line is
#: ignored in live too. `data/market/settlement_shadow/` is where the mirrored
#: `fetch_ohlcv.py --settlement-shadow` writes its report (a live-only
#: measurement job, but the flag ships with the mirrored script).
CORE_REQUIRED_IGNORES = ("data/session_state/", "data/market/settlement_shadow/")

_GITIGNORE = Path(".gitignore")
_REQUIRED_IGNORES_HEADER = "# Required by the mirrored engine (scripts/sync_core.py CORE_REQUIRED_IGNORES)"


def _missing_ignores(core: Path) -> list[str]:
    path = core / _GITIGNORE
    present = (
        set(path.read_text(encoding="utf-8").splitlines()) if path.exists() else set()
    )
    return [line for line in CORE_REQUIRED_IGNORES if line not in present]


def ensure_required_ignores(core: Path) -> None:
    """Append any missing CORE_REQUIRED_IGNORES line to core's `.gitignore`,
    leaving every core-native line where it is."""
    missing = _missing_ignores(core)
    if not missing:
        return
    path = core / _GITIGNORE
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    block = [_REQUIRED_IGNORES_HEADER] if _REQUIRED_IGNORES_HEADER not in text else []
    text += ("\n" if text else "") + "\n".join(block + missing) + "\n"
    path.write_text(text, encoding="utf-8")


# Trees whose contents the manifest fully owns in core. Pruning deletes files
# HERE that are not in the current apply_manifest(). Core-native files
# (roster.yaml, README.md, LICENSE, DISCLAIMER.md, .github/, .gitignore) live
# OUTSIDE these trees and are never pruned (`.gitignore` only gains the
# CORE_REQUIRED_IGNORES lines, never loses one).
_OWNED_TREES = ("engine", "scripts", "tests", "examples/demo-desk")


def _is_owned(rel: Path) -> bool:
    """True if rel is a prune candidate — a file in manifest-owned territory."""
    parts = rel.parts
    if parts[0] == "engine":
        return rel.suffix == ".py"
    if parts[0] == "scripts":
        return rel.suffix == ".py"  # core scripts/ holds only CORE_SCRIPTS
    if parts[0] == "tests":
        return rel.name == "conftest.py" or (
            rel.name.startswith(("test_", "__init__")) and rel.suffix == ".py"
        )
    if parts[:2] == ("examples", "demo-desk"):
        # Demo-desk source (roster, personas) is synced from live and prunable.
        # Its data/universes/ subtree is DERIVED (see demo_desk_universes) and
        # owned too, so a universe live stops publishing does not linger on the
        # demo desk. Anything else under its data/ stays core-managed.
        #
        # This branch used to exempt the whole data/ subtree on the reasoning
        # that "universe resolvers regenerate it on the demo desk". They do not:
        # get_*_tickers() returns the cached file whenever one exists and only
        # rescrapes when it is absent, so nothing ever rewrote it. The snapshot
        # taken at the SP4 extraction sat there unchanged and unguarded until
        # 2026-09-10, when core CI went red on a "BT.A.L" that live had already
        # fixed — see demo_desk_universes.
        if len(parts) > 2 and parts[2] == "data":
            return parts[3:4] == ("universes",) and rel.suffix == ".json"
        return len(parts) > 2
    if (
        parts[0] == "data"
        and len(parts) == 3
        and parts[1] in ("strategies", "universes")
    ):
        return rel.suffix == ".json"
    return False


def _assert_not_live_root(core: Path, root: Path) -> None:
    """Refuse any destructive op when `core` resolves to the live source tree.

    prune() unlinks owned-tree files absent from the manifest; on the live root
    that would delete the live-only scripts/tests and sync_core.py itself. Guard
    against `apply --core <live-checkout>` typos.
    """
    if core.resolve() == root.resolve():
        raise ValueError(
            f"refusing to operate: --core path {core} is the live source root"
        )


def prune(
    core: Path, root: Path = LIVE_ROOT, keep: set[Path] | None = None
) -> list[Path]:
    """Delete core files in owned trees that are no longer in apply_manifest()."""
    _assert_not_live_root(core, root)
    if keep is None:
        # The derived demo-desk universes are owned but deliberately absent
        # from `apply_manifest` (live has no source for them), so they must be
        # named here or a standalone `prune` deletes everything `apply` just
        # wrote — leaving core CI with no universe files at all.
        keep = set(apply_manifest(root)) | set(demo_desk_universes(root))
    removed: list[Path] = []
    scan_dirs = list(_OWNED_TREES) + ["data/strategies", "data/universes"]
    for tree in scan_dirs:
        base = core / tree
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if not p.is_file() or "__pycache__" in p.parts:
                continue
            rel = p.relative_to(core)
            if _is_owned(rel) and rel not in keep:
                p.unlink()
                removed.append(rel)
    return _rel_sorted(removed)


def apply(core: Path, root: Path = LIVE_ROOT) -> None:
    _assert_not_live_root(core, root)
    manifest = apply_manifest(root)
    for rel in manifest:
        src, dst = root / rel, core / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    derived = demo_desk_universes(root)
    for dst_rel, src_rel in derived.items():
        dst = core / dst_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / src_rel, dst)

    ensure_required_ignores(core)

    removed = prune(core, root)
    if removed:
        print(f"[sync_core] pruned {len(removed)} stale file(s)")


def check(core: Path, root: Path = LIVE_ROOT) -> list[Path]:
    """Files that differ between live and core, over the FULL apply manifest.

    Iterates `apply_manifest`, not `code_manifest` (2026-08-07 review, W2.9).
    `apply` copies the generic data files — `data/ticker_currencies.json`,
    `data/tickers.json`, the strategy and universe JSON — and `check` did not
    look at them, so the two halves of the mirror contract disagreed about
    what the mirror contains. Those two ticker maps are currency-resolution
    **layers 1 and 2**: a fork resolving a ticker through a stale copy of them
    prices it in the wrong currency, which is the 2026-08-07 defect exactly.
    They were the least-guarded files in the manifest and the most consequential.

    Two tiers. Most of the manifest must be byte-identical. The regenerated
    data (REGENERATED_DATA_GLOBS) is checked for PRESENCE only — live rewrites
    it on a schedule and core has its own copy of the tool that produces it, so
    requiring equality would go red every Monday by design. A *missing* seed is
    still drift: `apply` promised to put it there.
    """
    regenerated = set(regenerated_manifest(root))
    drift: list[Path] = []
    for rel in apply_manifest(root):
        src, dst = root / rel, core / rel
        if not src.exists():
            continue  # a glob that matched nothing here is not core's drift
        if not dst.exists():
            drift.append(rel)
        elif rel not in regenerated and not filecmp.cmp(src, dst, shallow=False):
            drift.append(rel)

    # The derived demo-desk copies, compared against core's OWN
    # `data/universes/` rather than against live — see demo_desk_universes for
    # why that is the comparison that can fail honestly. Byte-guarded in both
    # tiers: a scraped index is presence-only against live because a cron
    # rewrites it there, but nothing rewrites either copy inside core.
    for dst_rel, src_rel in demo_desk_universes(root).items():
        if not (root / src_rel).exists():
            continue
        core_src, core_dst = core / src_rel, core / dst_rel
        if not core_src.exists():
            # The root copy is already reported by the loop above; one cause,
            # one finding. Reporting the twin as well doubles every such row.
            continue
        if not core_dst.exists() or not filecmp.cmp(core_src, core_dst, shallow=False):
            drift.append(dst_rel)

    # Not byte-compared (the file is core-native); only the required lines.
    if _missing_ignores(core):
        drift.append(_GITIGNORE)
    return _rel_sorted(drift)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sync_core")
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("apply", "check"):
        sp = sub.add_parser(name)
        sp.add_argument("--core", required=True, type=Path)
    ns = parser.parse_args(argv)
    core = ns.core.resolve()
    if ns.cmd == "apply":
        apply(core)
        print(f"[sync_core] applied {len(apply_manifest())} files (+prune) -> {core}")
        return 0
    drift = check(core)
    if drift:
        print(
            f"[sync_core] DRIFT: {len(drift)} manifest file(s) differ:",
            file=sys.stderr,
        )
        for rel in drift:
            print(f"  {rel}", file=sys.stderr)
        return 1
    print("[sync_core] in sync (apply manifest matches)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

from __future__ import annotations
from pathlib import Path
import pytest
from scripts import sync_core

REL = lambda p: Path(p)


def test_manifest_includes_whole_engine_package():
    m = set(sync_core.apply_manifest())
    for f in (
        "engine/config.py",
        "engine/paper_broker.py",
        "engine/universes/index.py",
        "engine/managers/__init__.py",
        "engine/selectors/__init__.py",
    ):
        assert REL(f) in m, f"{f} missing from manifest"


def test_manifest_core_scripts_only():
    m = set(sync_core.apply_manifest())
    assert REL("scripts/daily_session.py") in m
    assert REL("scripts/fetch_market_data.py") in m  # in daily_session's closure
    # fetch_ohlcv ships: it is the config-driven price-data bootstrap for forks
    # and the target of the `midas fetch-ohlcv` subcommand.
    assert REL("scripts/fetch_ohlcv.py") in m
    for live_only in (
        "attest_ledger",
        "refresh_leaderboard",
        "backfill_snapshots",
    ):
        assert REL(f"scripts/{live_only}.py") not in m


def test_manifest_excludes_live_only_tests():
    m = set(sync_core.apply_manifest())
    assert REL("tests/test_orders.py") in m  # a hermetic engine test stays in core
    for t in (
        # import a live-only script
        "test_attest_ledger",
        "test_backfill_snapshots",
        "test_refresh_leaderboard",
        # read the committed OHLCV store
        "test_fetch_market_data",
        "test_manager_session",
        # imports the dev-only sync_core tool
        "test_sync_core",
    ):
        assert REL(f"tests/{t}.py") not in m


def test_manifest_ships_generic_data_not_track_record():
    m = set(sync_core.apply_manifest())
    assert REL("data/universes/sp500.json") in m
    assert any(str(p).startswith("data/strategies/") for p in m)
    assert REL("data/tickers.json") in m
    for moat in (
        "data/market",
        "data/portfolios",
        "data/baselines",
        "data/output",
        "data/agent_memory",
        "data/orders",
        "data/posts",
        "data/blog",
    ):
        assert not any(str(p).startswith(moat) for p in m), f"{moat} must not ship"


def test_code_manifest_is_data_free_subset():
    apply_m, code_m = set(sync_core.apply_manifest()), set(sync_core.code_manifest())
    assert code_m <= apply_m
    assert not any(str(p).startswith("data/") for p in code_m)
    assert REL("engine/config.py") in code_m
    assert REL("pyproject.toml") in code_m


def test_apply_then_check_is_clean(tmp_path):
    sync_core.apply(tmp_path)
    assert (tmp_path / "engine" / "config.py").is_file()
    assert sync_core.check(tmp_path) == []


def test_check_detects_code_drift(tmp_path):
    sync_core.apply(tmp_path)
    (tmp_path / "engine" / "config.py").write_text("# tampered\n", encoding="utf-8")
    assert REL("engine/config.py") in sync_core.check(tmp_path)


def test_check_catches_generic_data_drift(tmp_path):
    """This test asserted the opposite until 2026-08-07 (W2.9) — that data was
    "synced but not guarded". It was pinning the gap, not a decision: `apply`
    copies these files, so `check` claiming the mirror is in sync while they
    differ is the two halves of one contract disagreeing. The two ticker maps
    are currency-resolution layers 1 and 2 — the consequential case, and the
    one W2.9 was actually aimed at."""
    sync_core.apply(tmp_path)
    assert sync_core.check(tmp_path) == []
    (tmp_path / "data" / "ticker_currencies.json").write_text("{}", encoding="utf-8")
    assert sync_core.check(tmp_path) == [Path("data/ticker_currencies.json")]


def test_check_catches_drift_in_a_glob_matched_generic_file(tmp_path):
    """The GENERIC_DATA_GLOBS path needs its own case, not just the named files.

    The test above covers a `GENERIC_DATA_FILES` entry. Without this one,
    moving `data/strategies/*.json` into the presence-only tier would leave the
    whole suite green — verified: making exactly that edit passed 22 + 32 tests
    before this was added.
    """
    sync_core.apply(tmp_path)
    specs = sorted((tmp_path / "data" / "strategies").glob("*.json"))
    assert specs, "no strategy specs were applied"

    specs[0].write_text("{}", encoding="utf-8")

    assert sync_core.check(tmp_path) == [Path("data/strategies") / specs[0].name]


def test_the_alternative_universes_stay_byte_guarded(tmp_path):
    """Only the SCRAPED indexes are exempt.

    congressional/insider/high-short regenerate deterministically from
    constants in engine/universes/alternative.py, which is itself byte-synced
    to core — so live and core produce identical bytes by construction and a
    divergence there is a real defect, not a weekly refresh.
    """
    sync_core.apply(tmp_path)
    exempt = {str(p) for p in sync_core.regenerated_manifest()}
    for name in ("congressional", "insider", "high-short"):
        assert f"data/universes/{name}.json" not in exempt

    (tmp_path / "data" / "universes" / "congressional.json").write_text(
        "[]", encoding="utf-8"
    )

    # Both copies are reported: the root one drifted from live, and the demo
    # desk's derived twin now disagrees with the root one it is written from.
    assert sync_core.check(tmp_path) == [
        Path("data/universes/congressional.json"),
        Path("examples/demo-desk/data/universes/congressional.json"),
    ]


def test_regenerated_data_is_seeded_but_not_held_byte_identical(tmp_path):
    """Regression: 5599e64f6 — a guard a cron was guaranteed to trip weekly.

    `refresh-universes.yml` rewrites `data/universes/*.json` in live every
    Monday 04:53 UTC; `core-drift-guard` runs 08:05 UTC the same morning and
    went red on `sp500.json` + `nasdaq100.json` on 2026-08-10. Nothing
    propagates live's refresh to core and nothing should — core ships
    `refresh_universes.py` and regenerates its own.
    """
    sync_core.apply(tmp_path)
    universes = tmp_path / "data" / "universes"
    assert (universes / "sp500.json").is_file(), "apply must still seed them"

    # Staleness is written to BOTH core copies, because that is the only shape
    # `apply` can produce: it writes the root copy and the demo desk's derived
    # twin from the same source in the same pass. Editing one alone is a state
    # a Monday refresh cannot create, and the twin's guard would rightly flag
    # it — see test_demo_desk_drift_is_measured_against_core_not_live.
    (universes / "sp500.json").write_text("[]", encoding="utf-8")
    (tmp_path / sync_core.DEMO_DESK_DATA / "universes" / "sp500.json").write_text(
        "[]", encoding="utf-8"
    )

    assert sync_core.check(tmp_path) == []


def test_a_missing_regenerated_seed_is_still_drift(tmp_path):
    """Presence-only is not no-check: `apply` promised to put the file there.

    Without this, dropping universes from the manifest entirely would be
    indistinguishable from seeding them correctly.
    """
    sync_core.apply(tmp_path)
    (tmp_path / "data" / "universes" / "sp500.json").unlink()

    assert sync_core.check(tmp_path) == [Path("data/universes/sp500.json")]


def test_regenerated_data_is_a_strict_subset_of_what_apply_copies(tmp_path):
    """The two halves of the contract must still name the same files.

    W2.9's principle, kept: a path exempted from byte-equality must still be
    one `apply` actually writes, or `check` is exempting something that was
    never there.
    """
    assert set(sync_core.regenerated_manifest()) <= set(sync_core.apply_manifest())
    assert sync_core.regenerated_manifest(), "the exemption list matched nothing"


def test_main_check_exits_nonzero_on_drift(tmp_path):
    sync_core.apply(tmp_path)
    (tmp_path / "engine" / "config.py").write_text("# tampered\n", encoding="utf-8")
    assert sync_core.main(["check", "--core", str(tmp_path)]) == 1


def test_manifest_excludes_its_own_test():
    # tests/test_sync_core.py imports scripts.sync_core, which is a dev/CI-only
    # tool never shipped to core; its test must not enter the manifest either.
    apply_m, code_m = set(sync_core.apply_manifest()), set(sync_core.code_manifest())
    assert REL("tests/test_sync_core.py") not in apply_m
    assert REL("tests/test_sync_core.py") not in code_m


def test_prune_removes_stale_owned_files_only(tmp_path):
    core = tmp_path / "core"
    # Seed a stale engine module, a stale test, and core-native files.
    (core / "engine").mkdir(parents=True)
    (core / "engine" / "obsolete.py").write_text("# gone\n")
    (core / "tests").mkdir(parents=True)
    (core / "tests" / "test_obsolete.py").write_text("def test_x(): pass\n")
    (core / "roster.yaml").write_text("globals: {}\nagents: {}\n")  # core-native
    (core / "LICENSE").write_text("MIT\n")  # core-native

    sync_core.apply(core)  # copies the real manifest AND prunes stale owned files

    assert not (core / "engine" / "obsolete.py").exists()  # pruned
    assert not (core / "tests" / "test_obsolete.py").exists()  # pruned
    assert (core / "roster.yaml").read_text() == "globals: {}\nagents: {}\n"  # kept
    assert (core / "LICENSE").exists()  # kept
    assert (core / "engine" / "config.py").exists()  # real manifest copied


def test_prune_leaves_synced_manifest_files(tmp_path):
    core = tmp_path / "core"
    sync_core.apply(core)
    # A second prune with no drift removes nothing.
    assert sync_core.prune(core) == []


def test_prune_owns_demo_desk_universes_and_spares_the_rest_of_its_data(tmp_path):
    """The universes are derived, so a stale one goes; other data/ is spared.

    This test used to assert the whole `examples/demo-desk/data/` subtree was
    spared, on the reasoning that live never populates it and its resolvers
    regenerate it on the demo desk. The second half was false — see
    `sync_core.demo_desk_universes` — and the exemption is what let the copy
    freeze at the SP4 extraction. The universes are now written by `apply`, so
    prune owns them; anything else under that data/ is still core-managed.
    """
    core = tmp_path / "core"
    demo_data = core / "examples" / "demo-desk" / "data"
    # A universe live no longer publishes must not linger on the demo desk.
    stale_universe = demo_data / "universes" / "gone.json"
    stale_universe.parent.mkdir(parents=True)
    stale_universe.write_text('["AAPL", "MSFT"]')
    # Non-universe demo-desk data stays core-managed.
    other_fixture = demo_data / "notes.json"
    other_fixture.write_text("{}")
    # A stale demo-desk *source* file (not under data/) is still pruned.
    stale_persona = core / "examples" / "demo-desk" / ".claude" / "agents" / "gone.md"
    stale_persona.parent.mkdir(parents=True)
    stale_persona.write_text("# stale\n")

    sync_core.apply(core)

    assert not stale_universe.exists()  # derived and owned
    assert other_fixture.exists()  # still core-managed
    assert not stale_persona.exists()  # stale demo-desk source pruned


def test_apply_seeds_every_demo_desk_universe_from_its_live_source(tmp_path):
    """Core CI runs the suite with MIDAS_DATA_DIR=examples/demo-desk.

    So the resolvers read the demo copy, not core's root `data/universes/`.
    Before this, `apply` wrote only the root copy and the demo one was a
    snapshot frozen at the SP4 extraction — which is how a green suite in live
    stopped predicting a green one in core.
    """
    sync_core.apply(tmp_path)

    derived = sync_core.demo_desk_universes()
    assert derived, "the mapping must not be empty"
    for dst_rel, src_rel in derived.items():
        assert (tmp_path / dst_rel).is_file(), f"{dst_rel} not seeded"
        assert (tmp_path / dst_rel).read_bytes() == (tmp_path / src_rel).read_bytes()


def test_check_catches_a_hand_edited_demo_desk_universe(tmp_path):
    """Regression: core CI red on a "BT.A.L" live had already corrected.

    The demo copy was in no manifest, so `check` reported "in sync" over a
    fixture carrying a symbol that resolves to nothing.
    """
    sync_core.apply(tmp_path)
    assert sync_core.check(tmp_path) == []  # control: the seed is clean

    demo = tmp_path / sync_core.DEMO_DESK_DATA / "universes" / "sp500.json"
    demo.write_text('["BT.A.L"]', encoding="utf-8")

    assert sync_core.check(tmp_path) == [
        Path("examples/demo-desk/data/universes/sp500.json")
    ]


def test_a_missing_demo_desk_universe_is_drift(tmp_path):
    sync_core.apply(tmp_path)
    (tmp_path / sync_core.DEMO_DESK_DATA / "universes" / "sp500.json").unlink()

    assert sync_core.check(tmp_path) == [
        Path("examples/demo-desk/data/universes/sp500.json")
    ]


def test_demo_desk_drift_is_measured_against_core_not_live(tmp_path):
    """The guard must not be the weekly false alarm `check`'s tiers exist to avoid.

    `refresh-universes.yml` rewrites live's scraped indexes every Monday and
    nothing propagates that to core — which is exactly why those files are
    presence-only in REGENERATED_DATA_GLOBS. Comparing the demo copy against
    LIVE would reintroduce that alarm one path deeper. Comparing core's two
    copies against each other cannot: core has no scheduled writer, so both are
    written by the same `apply` from the same source.

    Simulated here by moving live's copy after the sync, which is what a Monday
    refresh does to a core checked out on Sunday.
    """
    sync_core.apply(tmp_path)
    root_copy = tmp_path / "data" / "universes" / "sp500.json"
    demo_copy = tmp_path / sync_core.DEMO_DESK_DATA / "universes" / "sp500.json"
    assert root_copy.read_bytes() == demo_copy.read_bytes()

    live = sync_core.LIVE_ROOT / "data" / "universes" / "sp500.json"
    original = live.read_bytes()
    try:
        live.write_text('["NEWLY-SCRAPED"]', encoding="utf-8")
        assert sync_core.check(tmp_path) == []
    finally:
        live.write_bytes(original)


def test_apply_refuses_live_source_root():
    # A `apply --core <live-root>` typo would let prune() delete the live-only
    # scripts/tests and sync_core.py itself. Guard must reject it before copying.
    with pytest.raises(ValueError, match="live source root"):
        sync_core.apply(sync_core.LIVE_ROOT)


def test_prune_refuses_live_source_root():
    with pytest.raises(ValueError, match="live source root"):
        sync_core.prune(sync_core.LIVE_ROOT)


def test_cast_tests_reclaimed_into_manifest():
    reclaimed = {
        "test_allocator_config.py",
        "test_backward_compat.py",
        "test_baseline_manager.py",
        "test_baselines.py",
        "test_blog.py",
        "test_check_triggers.py",
        "test_daily_log.py",
        "test_jurisdiction_drivers.py",
        "test_laboratory_pipeline.py",
        "test_live_switch.py",
        "test_manager_context.py",
        "test_manager_context_golden.py",
        "test_manager_report.py",
        "test_output_bundle.py",
        "test_paper_broker.py",
        "test_persona_dispatch.py",
        "test_portfolio_summaries.py",
        "test_posts.py",
        "test_roster_parity.py",
        "test_tax_shadow.py",
        "test_universe_drift.py",
    }
    # None of the reclaimed tests remain live-only.
    assert reclaimed & sync_core.LIVE_ONLY_TESTS == set()
    # The genuinely un-runnable tests stay live-only. (This comment said "12"
    # against a 13-entry set; the count is asserted by the literal below, so
    # restating it in prose only ever adds something else to keep in step.)
    assert sync_core.LIVE_ONLY_TESTS == {
        # Imports app/, the Streamlit dashboard, which core does not ship.
        "test_app_formatting.py",
        "test_audit_universe_reliability.py",
        "test_post_mortem_power.py",
        "test_post_mortem_questions.py",
        "test_post_mortem_results.py",
        "test_attest_ledger.py",
        "test_attest_verify.py",
        "test_backfill_snapshots.py",
        "test_refresh_leaderboard.py",
        "test_baselines_window.py",
        # Reads docs/triggers/weekday-session.md, which stays live-only.
        "test_trading_prompt.py",
        # Drives the live-store order tooling (normalise_store_order,
        # verify_store_canonical), which core does not ship.
        "test_normalise_store_order.py",
        "test_fetch_market_data.py",
        "test_manager_session.py",
        "test_research_manager.py",
        "test_sync_core.py",
        "test_bootstrap_venv.py",
        # Holds METHODOLOGY.md prose to the live store at a pinned commit.
        "test_ucits_day_late_disclosure.py",
        "test_store_gap_disclosure.py",
        "test_close_runs_disclosure.py",
        "test_cadence_skill_dates.py",
        # Drives scripts/audit_stale_marks.py, the live desk's disclosure audit.
        "test_audit_stale_marks.py",
        "test_gate_c_outcome.py",
        "test_benchmark_currency.py",
        "test_close_desk.py",
        # Asserts on this repo's .github/ and backtester/, neither of which
        # core has (core ships its own .github/ as a core-native file).
        "test_ci_guards.py",
        # Asserts on the live desk's committed holdings, pending orders and
        # inbox ledger — core ships none of that state.
        "test_rails_live_coverage.py",
        # Holds the committed instrument status registry to the committed
        # quarantine, ledger and store — core ships none of them.
        "test_instrument_status_live.py",
        # Drives scripts/check_append_only.py, a live-repo CI tool.
        "test_append_only_gate.py",
        # Drives scripts/check_session_freshness.py, the same shape: a
        # live-repo CI tool backing session-integrity, absent from CORE_SCRIPTS.
        "test_session_freshness.py",
        # Drives scripts/check_leaderboard_consistency.py, the same shape.
        "test_check_leaderboard_consistency.py",
        # Drives scripts/derive_legacy_benchmark_marks.py, a one-off read of
        # this repo's git history, and holds its committed sidecars to the
        # committed baselines; core ships neither.
        "test_derive_legacy_benchmark_marks.py",
        "test_benchmark_marks_live.py",
        # Drives the coin-flip seam audit over this repo's history; core does
        # not ship that script.
        "test_audit_coinflip_seams.py",
        # Drives the one-off coin-flip restatement over this repo's history;
        # core does not ship that script either.
        "test_restate_coinflip.py",
        # Drives scripts/prompt_hash.py against docs/triggers/, both live-desk
        # RemoteTrigger infrastructure that core does not carry.
        "test_prompt_hash.py",
        # Reads workers/trigger-gate/, the Cloudflare dispatch-gate: live-desk
        # quota infrastructure keyed to this repo's workflow file and allocator
        # channels, neither of which core has.
        "test_trigger_gate_parity.py",
        # Imports scripts.compare_settlement_shadow, the live-only tool that
        # reads the nightly shadow artifact; core ships neither.
        "test_settlement_shadow.py",
    }
    # All reclaimed tests now ship in the code manifest.
    manifest_names = {p.name for p in sync_core.code_manifest()}
    assert reclaimed <= manifest_names


def test_the_coinflip_reinit_remedy_ships_with_its_test():
    """COINFLIP_REINIT_REMEDY names scripts/init_coinflip_state.py as the
    recovery; a core that did not ship it would point a fork at nothing."""
    from engine.baselines import COINFLIP_REINIT_REMEDY

    assert "scripts/init_coinflip_state.py" in COINFLIP_REINIT_REMEDY
    shipped = {p.as_posix() for p in sync_core.code_manifest()}
    assert any(s.endswith("scripts/init_coinflip_state.py") for s in shipped)
    assert any(s.endswith("tests/test_init_coinflip_state.py") for s in shipped)


def test_manifest_is_closed_under_scripts_imports():
    """Every scripts.* module a shipped file imports must itself ship.

    Origin: 2026-08-02. The session-guard fix added a module-level
    `from scripts.session_guard import ...` to scripts/daily_session.py.
    daily_session.py was in CORE_SCRIPTS, session_guard.py was not, so the next
    `sync_core.py apply` would have published a midas-core whose daily_session
    raised ImportError on import — in the PUBLIC repo. The manifest recorded
    closure only as a hand-written comment ("in daily_session's closure"), which
    no test enforced. This enforces it.
    """
    import ast

    manifest = set(sync_core.apply_manifest())
    shipped_py = sorted(
        p for p in manifest if p.suffix == ".py" and p.parts[0] in ("scripts", "engine")
    )
    assert shipped_py, "expected the manifest to ship python files"

    missing: list[str] = []
    for rel in shipped_py:
        tree = ast.parse((sync_core.LIVE_ROOT / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            targets: list[str] = []
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "scripts"
            ):
                parts = node.module.split(".")
                if len(parts) > 1:
                    targets.append(parts[1])
                else:
                    # `from scripts import x` — each alias is a module.
                    targets.extend(a.name for a in node.names)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    parts = alias.name.split(".")
                    if parts[0] == "scripts" and len(parts) > 1:
                        targets.append(parts[1])
            for mod in targets:
                if REL(f"scripts/{mod}.py") not in manifest:
                    missing.append(f"{rel} imports scripts.{mod}, which is not shipped")

    assert not missing, "manifest not closed under imports:\n  " + "\n  ".join(
        sorted(set(missing))
    )


# ---------------------------------------------------------------------------
# check() covers the data files too (2026-08-07 review, W2.9)
# ---------------------------------------------------------------------------


def test_check_iterates_the_full_apply_manifest(tmp_path):
    """`apply` copies the generic data files and `check` did not look at
    them, so the two halves of the mirror contract disagreed about what the
    mirror contains.

    The probe is `data/ticker_currencies.json` — currency-resolution layer 1,
    the HAND-MAINTAINED override map, where a human decision is recorded. It
    was `data/tickers.json` (layer 2) until 2026-08-11, when that file moved to
    the presence-only tier: `fetch-ohlcv` started staging the registry it
    rewrites on every run, and Yahoo's unstable name strings churn ~110 lines a
    night. Byte-guarding it would have put core-drift-guard permanently red.
    The gap W2.9 closed is unchanged — a data file in `apply_manifest` but not
    `code_manifest` is still byte-checked; see the companion test for the other
    tier."""
    core = tmp_path / "core"
    # Built by `apply`, not by hand-copying the manifest: the demo desk's
    # universe files are derived rather than listed, so a hand-rolled core is
    # missing them and every one reports as drift.
    sync_core.apply(core)

    assert sync_core.check(core) == []

    doctored = Path("data/ticker_currencies.json")
    assert doctored in sync_core.apply_manifest()
    assert doctored not in sync_core.code_manifest()  # the gap this closes
    (core / doctored).write_text('{"PROBE": "XXX"}', encoding="utf-8")

    assert sync_core.check(core) == [doctored]


def test_the_vendor_registry_is_seeded_but_not_byte_guarded(tmp_path):
    """`data/tickers.json` is regenerated nightly, so it gets the seed contract.

    Layer 2 of currency resolution, but machine-populated: `save_registry` runs
    on every `fetch_ohlcv` invocation and the vendor's name strings are not
    stable ("Crédit Agricole S.A." → "CREDIT AGRICOLE"). Core ships
    `fetch_ohlcv.py`, so a fork regenerates its own on first fetch and the
    seeded copy is a bootstrap, not a contract. A MISSING seed is still drift —
    an absent registry is worse than a stale one.
    """
    core = tmp_path / "core"
    sync_core.apply(core)  # derived demo-desk files; see the companion test

    registry = Path("data/tickers.json")
    assert registry in sync_core.apply_manifest(), "apply must still seed it"
    assert registry in sync_core.regenerated_manifest()

    (core / registry).write_text('{"PROBE": {"currency": "XXX"}}', encoding="utf-8")
    assert sync_core.check(core) == [], "content drift must not fail the guard"

    (core / registry).unlink()
    assert sync_core.check(core) == [registry], "a missing seed is still drift"


def test_the_session_protocol_ships_to_core():
    """Core's whole gap was the orchestration contract; it must be mirrored.

    In code_manifest (not the regenerated tier) so core-drift-guard byte-compares
    it — a doc that drifts from live's is worse than no doc, because a forker
    would implement a contract we no longer honour.
    """
    doc = Path("docs/session-protocol.md")
    assert doc in sync_core.code_manifest()
    assert doc not in sync_core.regenerated_manifest()


def test_no_synced_test_imports_a_live_only_script():
    """A test that ships to core must not import a script that does not.

    `LIVE_ONLY_TESTS` is hand-maintained, so the coupling it encodes — "this
    test drives a script core has no copy of" — is only as good as whoever last
    edited the set remembered to be. Every entry is discoverable from the
    imports instead, so discover it: a synced test importing `scripts.foo`
    where `foo.py` is absent from `CORE_SCRIPTS` is an ImportError in the
    public repo's suite, and the live suite is structurally unable to see it.

    Found the real thing on its first run: `test_session_freshness.py` shipped
    while `check_session_freshness.py` (live CI infrastructure, like
    `check_append_only.py`) did not.
    """
    import ast

    synced = {p.name for p in sync_core.code_manifest() if p.parts[0] == "tests"}
    offenders: list[str] = []

    for name in sorted(synced):
        path = sync_core.LIVE_ROOT / "tests" / name
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        modules: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "scripts":
                # `from scripts import x` — each alias is a module.
                modules.update(a.name for a in node.names)
            elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith(
                "scripts."
            ):
                modules.add(node.module.split(".")[1])
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("scripts."):
                        modules.add(alias.name.split(".")[1])
        for module in sorted(modules):
            if f"{module}.py" not in sync_core.CORE_SCRIPTS:
                offenders.append(
                    f"{name} imports scripts.{module}, not in CORE_SCRIPTS"
                )

    assert offenders == [], (
        "these tests would ImportError in midas-core — add them to "
        "LIVE_ONLY_TESTS, or add the script to CORE_SCRIPTS:\n  "
        + "\n  ".join(offenders)
    )


# --------------------------------------------------------------------------
# Ignores core must carry (J6 money review round 1, M3)
# --------------------------------------------------------------------------


def test_apply_makes_core_ignore_the_session_state(tmp_path):
    """Regression: f6a6307b1 — J6 money review round 1, M3. The mirrored orchestrator
    persists its dispatch ledger, anchor and step state under
    `data/session_state/`, and `step_git_commit_push` stages `data/`. Core's
    `.gitignore` is core-native and did not ignore that directory, so a fork
    running the mirrored session committed its session state. `.gitignore`
    is outside the owned trees, so `apply` now ensures the required lines."""
    import subprocess

    sync_core.apply(tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    probe = subprocess.run(
        ["git", "check-ignore", "-q", "data/session_state/dispatch_ledger.jsonl"],
        cwd=tmp_path,
    )
    assert probe.returncode == 0


def test_apply_keeps_core_native_ignore_lines(tmp_path):
    (tmp_path / ".gitignore").write_text("__pycache__/\n.venv/\n", encoding="utf-8")
    sync_core.apply(tmp_path)
    lines = (tmp_path / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert lines[:2] == ["__pycache__/", ".venv/"]
    assert lines.count("data/session_state/") == 1
    sync_core.apply(tmp_path)  # idempotent: a second apply adds nothing
    again = (tmp_path / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert again == lines


def test_check_reports_a_missing_required_ignore(tmp_path):
    sync_core.apply(tmp_path)
    (tmp_path / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    assert sync_core.check(tmp_path) == [Path(".gitignore")]


def test_the_required_ignores_are_what_live_ignores_and_the_engine_writes():
    """Derived, not typed twice: each required line is ignored in live too,
    and the session-state one is the directory the engine resolves."""
    import subprocess

    from engine.config import get_config

    for pattern in sync_core.CORE_REQUIRED_IGNORES:
        probe = subprocess.run(
            ["git", "check-ignore", "-q", "--no-index", pattern.rstrip("/") + "/x"],
            cwd=sync_core.LIVE_ROOT,
        )
        assert probe.returncode == 0, f"live does not ignore {pattern}"
    state = get_config().session_state_dir.resolve().relative_to(sync_core.LIVE_ROOT)
    assert f"{state.as_posix()}/" in sync_core.CORE_REQUIRED_IGNORES


def test_the_settlement_shadow_output_dir_is_a_required_core_ignore():
    """The mirrored fetch_ohlcv carries --settlement-shadow; its report dir must
    be ignored in core too, or a fork's session commit would stage it. Derived
    from the directory the code writes, so a move of it goes red here."""
    import sys

    import scripts.fetch_ohlcv as fo
    from engine.config import get_config

    captured = {}
    mp = pytest.MonkeyPatch()
    try:
        mp.setattr(fo, "_all_symbols", lambda: ["AAA"])
        mp.setattr(fo, "run_settlement_shadow", lambda symbols, end, out_dir: captured.update(out=out_dir) or 0)
        mp.setattr(sys, "argv", ["fetch_ohlcv.py", "--settlement-shadow"])
        assert fo.main() == 0
    finally:
        mp.undo()
    written = captured["out"].resolve().relative_to(get_config().data_dir.resolve())
    assert f"{written.as_posix()}/" in sync_core.CORE_REQUIRED_IGNORES

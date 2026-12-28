#!/usr/bin/env python3
"""Remove each protection in turn, and check that its test then fails.

    .venv/bin/python -m tests.v2.prove_faults [name ...]

A test that never failed proves nothing. For each fault marked "tested" in
`v2/FAULTS.md`, and for each part of the price check, this copies the code, breaks the
one line that protects, and runs the one test that should see it. Not collected by
pytest: it takes about three minutes. Exit 0: every test failed when it had to, and
passes on the code as it is. 1: one did not. 2: could not run.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINE, PRICES, LEDGER = "v2/duel/engine.py", "v2/duel/prices.py", "v2/duel/ledger.py"
GATE, FROZEN, ALERT = "v2/check_published.py", "v2/frozen.py", ".github/workflows/session-integrity.yml"
HAND, REVIEW = "tests/v2/test_engine_by_hand.py", "tests/v2/test_review_engine.py"
CHECK, OLD = "tests/v2/test_price_check.py", "tests/v2/test_old_faults.py"

Proof = tuple[str, str, str, str]  # file, line that protects, what replaces it, test

#: fault id -> the protections it relies on.
PROOFS: dict[str, list[Proof]] = {
    "ledger-rewrite-undisclosed": [
        (GATE, "elif not new.startswith(old):", "elif False:",
         "tests/v2/test_published.py::test_an_altered_fill_price_is_refused"),
    ],
    "snapshot-overwrite": [
        (ENGINE, "if last and (day < last.day or (day == last.day and not second_half)):", "if False:",
         "tests/v2/test_published.py::test_a_day_settled_by_two_programs_is_saved_once"),
    ],
    "stale-capture": [
        (ENGINE, "if len(absent) > max(1, MOST_ABSENT * len(trading)):", "if False:",
         f"{HAND}::test_a_day_whose_prices_have_not_arrived_is_not_a_day_of_frozen_names"),
    ],
    "frozen-partial-bars": [
        (ENGINE, "if cal.complete_at(step) > now:", "if False:",
         f"{OLD}::test_a_day_still_trading_is_never_settled"),
        ("scripts/fetch_ohlcv.py", "        end = date.today() - timedelta(days=1)\n\n    # Universal",
         "        end = date.today()\n\n    # Universal",
         "tests/test_fetch_ohlcv_branches.py::test_the_run_never_asks_the_vendor_for_todays_bar"),
    ],
    "dividend-adjusted-basis": [
        (PRICES, 'd: float(r["close"]) for d, r', 'd: float(r["adj_close"]) for d, r',
         f"{CHECK}::test_only_the_close_is_read_never_the_one_with_dividends"),
    ],
    "limits-that-could-not-bind": [
        (ENGINE, "MAX_WEIGHT = 0.40", "MAX_WEIGHT = 40.0",
         f"{HAND}::test_forty_percent_counts_what_is_held_and_ordered_and_never_cuts"),
        (ENGINE, "MAX_HOLDINGS = 5", "MAX_HOLDINGS = 500",
         f"{HAND}::test_five_holdings_counting_the_waiting_ones"),
        (ENGINE, "STOP_NEAREST, STOP_FARTHEST = 0.98, 0.70", "STOP_NEAREST, STOP_FARTHEST = 98.0, 0.0",
         f"{HAND}::test_a_bad_order_is_dropped_with_its_reason_and_the_rest_stand"),
    ],
    "still-forming-bars": [
        ("v2/duel/calendar.py", "return datetime.combine(step.day + ONE_DAY, time(0), UTC)",
         "return datetime.combine(step.day, time(22), UTC)",
         f"{OLD}::test_a_day_still_trading_is_never_settled"),
    ],
    "watcher-outage": [
        (ENGINE, "    for step in pending_steps(season, cal):\n        if cal",
         "    for step in [s for s in pending_steps(season, cal) if cal.complete_at(s) <= now][-1:]:\n        if cal",
         f"{OLD}::test_waiting_orders_are_checked_on_every_day_however_late_the_program_runs"),
    ],
    "untradable-names": [
        ("v2/duel/cast.py", '"UBER": "Uber",', '"UBERR": "Uber",',
         f"{CHECK}::test_every_name_has_the_prices_the_machines_need"),
    ],
    "manager-exits-dropped": [
        (ENGINE, "        if reason:\n            work.emit(", "        if reason:\n            (lambda *a, **k: None)(",
         f"{OLD}::test_every_order_given_is_saved_or_refused_never_lost"),
    ],
    "late-funds": [
        (ENGINE, '                work.emit("freeze", day=str(day), ticker=t, why=why)', "                pass",
         f"{HAND}::test_a_missing_price_freezes_that_name_alone_until_released"),
    ],
    "prices-a-day-old-by-design": [
        (ENGINE, "if not season.settled or season.settled.day < session:", "if False:",
         f"{HAND}::test_a_character_plays_a_session_once_and_only_on_settled_prices"),
    ],
    "spin-off-price": [
        (ENGINE, "                why = far_off(t, bar, last)", "                why = None",
         f"{CHECK}::test_an_odd_price_freezes_that_name_alone_and_moves_no_money"),
    ],
    "stale-marks": [
        (FROZEN, "return 1 if text else 0", "return 0",
         f"{CHECK}::test_the_alert_says_what_who_and_what_to_type"),
        (ALERT, 'then echo "outcome=failure"', 'then echo "outcome=success"',
         "tests/v2/test_price_alert.py::test_a_frozen_price_files_an_issue_with_its_name"),
    ],
    "coinflip-spliced": [
        (ENGINE, "random.Random(seed.format(week=week))", "random.Random()",
         f"{HAND}::test_the_coin_s_draw_is_the_printed_formula"),
        (ENGINE, 'if machine != "the-200" and book.acted_week == week:', "if False:",
         f"{HAND}::test_after_a_monday_holiday_or_a_lost_monday_the_machines_act_on_wednesday"),
    ],
    "provisional-benchmark-bars": [
        (ENGINE, "steps[steps.index(season.settled) + 1 :] if season.settled else steps", "steps",
         f"{HAND}::test_a_price_corrected_later_changes_nothing_already_saved"),
    ],
    "session-under-wrong-date": [
        (ENGINE, 'if saved_at < cal.complete_at(Step(session, "stocks")):', "if False:",
         f"{OLD}::test_a_session_at_dawn_keeps_the_date_of_the_evening_before"),
    ],
    "fills-without-fees": [
        (ENGINE, "return amount * 0.004 if is_crypto(ticker) else max(1.0, amount * 0.0005)", "return 0.0",
         f"{HAND}::test_the_smallest_stock_fee_is_one_dollar_and_a_cryptocurrency_pays_0_4_percent"),
    ],
}

#: The rest of the price check: what no fault of season 1 asked for.
PRICE_CHECK: dict[str, list[Proof]] = {
    "the lowest price is looked at": [
        (ENGINE, 'for name in ("open", "high", "low", "close") if last', 'for name in ("close",) if last',
         f"{CHECK}::test_one_false_extreme_is_enough"),
    ],
    "the distance": [
        (ENGINE, "LIMIT_STOCK, LIMIT_CRYPTO = 1.4, 2.0", "LIMIT_STOCK, LIMIT_CRYPTO = 1.6, 2.2",
         f"{CHECK}::test_the_distance_from_which_a_price_looks_wrong"),
    ],
    "the first day": [
        (ENGINE, "last = season.closes.get(t) or close_before(bars, t, day)", "last = season.closes.get(t)",
         f"{CHECK}::test_the_first_day_is_compared_with_the_supplier_s_own_day_before"),
    ],
    "small disagreements are let through": [
        (ENGINE, "SLIGHT = 0.01", "SLIGHT = 1e-6",
         f"{CHECK}::test_a_supplier_s_small_disagreement_with_itself_is_not_a_wrong_price"),
    ],
    "larger ones are not": [
        (ENGINE, "SLIGHT = 0.01", "SLIGHT = 0.02", f"{CHECK}::test_a_larger_disagreement_is"),
    ],
    "the opening counts as a price of the day": [
        (ENGINE, 'bar["low"], bar["high"] = min(bar.values()), max(bar.values())', "pass",
         f"{CHECK}::test_a_supplier_s_small_disagreement_with_itself_is_not_a_wrong_price"),
    ],
    "a checked price replaces the old one": [
        (ENGINE, '        if "price" in event:', "        if False:",
         f"{CHECK}::test_a_release_with_the_checked_price_makes_the_loss_real"),
    ],
    "a split found late is counted": [
        (ENGINE, "    for d, ratio in missed_splits(season, ticker, day, splits or {}):", "    for d, ratio in []:",
         f"{CHECK}::test_a_split_nobody_announced_is_frozen_then_counted_once"),
    ],
    "never twice": [
        (ENGINE, "        if done in season.splits:", "        if False:",
         f"{CHECK}::test_a_split_is_never_counted_twice"),
    ],
    "a history in one unit": [
        (PRICES, "return self._one_unit(ticker, whole)", "return list(whole.values())",
         f"{CHECK}::test_momentum_is_not_fooled_by_a_file_in_two_units"),
    ],
    "a real fall is not a split": [
        (PRICES, "< abs(math.log(ratio)) / 2:", "< 99:",
         f"{CHECK}::test_a_real_fall_near_a_split_is_not_taken_for_it"),
    ],
    "a price that does not agree is refused": [
        (FROZEN, "if not abs(price / close - 1) <= AGREES:", "if False:",
         f"{CHECK}::test_a_release_that_would_be_a_mistake_is_refused_and_saves_nothing"),
    ],
    "a fall that may be a split must be named": [
        (FROZEN, "if unit is None and (moved or nearer_divided):", "if False:",
         f"{CHECK}::test_a_release_that_would_be_a_mistake_is_refused_and_saves_nothing"),
    ],
    "a dry run saves nothing": [
        (FROZEN, "if not args.dry_run:", "if True:", f"{CHECK}::test_a_dry_run_saves_nothing"),
    ],
    "what cannot be read does not close the alert": [
        (ALERT, 'if [ "$code" -gt 1 ]; then', "if false; then",
         "tests/v2/test_price_alert.py::test_a_record_that_cannot_be_read_neither_files_nor_closes"),
    ],
    "a missing day in a history": [
        (PRICES, "for d in sorted({*days, *closes}):", "for d in sorted(closes):",
         f"{CHECK}::test_twenty_one_days_are_twenty_one_days_even_when_the_file_skips_some"),
    ],
    "a price that has not moved is not a divided one": [
        (FROZEN, "if unit == DIVIDED and moved_if_divided and not moved:", "if False:",
         f"{CHECK}::test_a_price_that_has_not_moved_is_never_taken_for_a_divided_one"),
    ],
    "a split that did not happen, not counted yet": [
        (FROZEN, "if missed and not _far(ticker, close, last * late):", "if False:",
         f"{CHECK}::test_a_split_typed_on_a_day_it_did_not_happen_multiplies_nothing"),
    ],
    "a split that did not happen, already counted": [
        (FROZEN, "if not _far(ticker, close, last * ratio):", "if False:",
         f"{CHECK}::test_a_split_already_counted_that_did_not_happen_is_cancelled_by_its_inverse"),
    ],
    "a date written twice": [
        (PRICES, "if len(found := dict(pairs)) != len(pairs):", "if len(found := dict(pairs)) < 0:",
         f"{CHECK}::test_a_split_that_would_be_lost_in_silence_is_an_error"),
    ],
    "a split on a closed day, in the file": [
        (PRICES, "if not SEASON_2.trades(date.fromisoformat(day)):", "if False:",
         f"{CHECK}::test_a_split_that_would_be_lost_in_silence_is_an_error"),
    ],
    "a split on a closed day, in the engine": [
        (ENGINE, "if lost := [t for t in splits if not is_crypto(t)]:", "if lost := []:",
         f"{CHECK}::test_the_engine_refuses_a_split_on_a_closed_day"),
    ],
    "a damaged line": [
        (PRICES, "    return row if sound else None", "    return row",
         f"{CHECK}::test_a_damaged_file_costs_its_own_name_only"),
    ],
    "a day worked out before a release": [
        (ENGINE, "if odd := names ^ {t for t in event[\"closes\"] if is_crypto(t) == crypto}:", "if odd := set():",
         f"{CHECK}::test_a_day_worked_out_before_a_freeze_or_a_release_is_not_saved_after"),
    ],
    "a failing import": [
        (FROZEN, '    print(f"could not run: {exc!r}")\n    sys.exit(2)\n', "    raise\n",
         f"{CHECK}::test_a_failing_import_is_could_not_run"),
    ],
    "a crash is not a frozen price": [
        (ALERT, """if [ "$code" -eq 1 ] && ! grep -q '^- ' "$RUNNER_TEMP/frozen.md"; then code=2; fi""", "true",
         "tests/v2/test_price_alert.py::test_a_program_that_crashed_is_not_a_frozen_price"),
    ],
    "one comment per state": [
        (".github/actions/failure-issue/action.yml", 'if [[ "$said" == *"$mark"* ]]; then', "if false; then",
         "tests/v2/test_price_alert.py::test_a_comment_only_when_the_state_changed"),
    ],
}


def copy(to: Path) -> None:
    for name in ("v2", "tests", "scripts", "engine", ".github"):
        shutil.copytree(ROOT / name, to / name, ignore=shutil.ignore_patterns("__pycache__"))
    for path in ROOT.iterdir():
        if not (to / path.name).exists() and path.name not in (".git", "site", "workers"):
            (to / path.name).symlink_to(path)


def passes(where: Path, test: str) -> bool:
    done = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", test],
        cwd=where, capture_output=True, text=True, timeout=300,
    )
    if done.returncode not in (0, 1):  # not collected, or the broken code does not even load
        raise RuntimeError(f"{test} did not run:\n{done.stdout[-1500:]}")
    return done.returncode == 0


def main(names: list[str]) -> int:
    everything = PROOFS | PRICE_CHECK
    if unknown := set(names) - set(everything):
        print(f"unknown: {sorted(unknown)}")
        return 2
    wrong = 0
    with tempfile.TemporaryDirectory() as folder:
        where = Path(folder)
        copy(where)
        for name in names or everything:
            for file, line, broken, test in everything[name]:
                path = where / file
                sound = path.read_text("utf-8")
                if sound.count(line) != 1:
                    print(f"{name}: {file} holds {line!r} {sound.count(line)} times, not once")
                    return 2
                with_it = passes(where, test)
                path.write_text(sound.replace(line, broken), "utf-8")
                without = passes(where, test)
                path.write_text(sound, "utf-8")
                good = with_it and not without
                wrong += not good
                print(f"{'ok   ' if good else 'WRONG'} {name}: {test.split('::')[1]}", flush=True)
    print(f"{wrong} wrong" if wrong else "every test fails without its protection")
    return 1 if wrong else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"could not run: {exc}")
        sys.exit(2)

#!/usr/bin/env python3
"""Remove each protection in turn, and check that its test then fails.

    .venv/bin/python -m tests.v2.prove_faults [name ...]

A test that never failed proves nothing. For each fault marked "tested" in
`v2/FAULTS.md`, and for each part of a session and of the price check, this copies the code, breaks the
one line that protects, and runs the one test that should see it. Not collected by
pytest: it takes about six minutes. Exit 0: every test failed when it had to, and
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
SPIN = "tests/v2/test_spin_off.py"
CHECK, OLD = "tests/v2/test_price_check.py", "tests/v2/test_old_faults.py"
PLAY, PROMPTS, ORIGIN = "v2/duel/play.py", "v2/duel/prompts.py", "v2/duel/origin.py"
WATCH, WATCHED = "v2/watch.py", "tests/v2/test_watch.py"
TEXTS, TEXT = "v2/duel/textcheck.py", "tests/v2/test_textcheck.py"
SESSIONS, ORIGINS = "tests/v2/test_sessions.py", "tests/v2/test_origin.py"
REVIEWS, BY_HAND = "tests/v2/test_session_reviews.py", "tests/v2/test_prompts_by_hand.py"

Proof = tuple[str, str, str, str]  # file, line that protects, what replaces it, test

#: fault id -> the protections it relies on.
PROOFS: dict[str, list[Proof]] = {
    "lost-fill": [
        (GATE, "for problem in disagreements(ledger, told)]", "for problem in ()]",
         "tests/v2/test_published.py::test_orders_without_their_session_are_refused"),
        (PLAY, "files = {record.ledger_path(self.season_name): ledger, **told}", "files = {**told}",
         f"{SESSIONS}::test_a_season_of_ten_weeks_played_end_to_end"),
        (ORIGIN, 'raise Offline("main refused the session")', "return",
         f"{ORIGINS}::test_a_refused_push_is_a_failure_never_a_silence"),
    ],
    "narrator-fabrication": [
        (PROMPTS, "if not f.season.settled or f.season.settled.day != f.session:", "if False:",
         f"{SESSIONS}::test_nobody_is_asked_to_write_on_facts_that_were_not_loaded"),
        (PROMPTS, 'happened(f, f.since, "Nothing was bought or sold.")', 'happened(f, f.since, " ")',
         f"{SESSIONS}::test_empty_facts_are_stated_as_empty"),
    ],
    "missing-session-09-09": [
        (PLAY, 'if data is None and c in DUELS and self._held("trade"):', "if False:",
         f"{SESSIONS}::test_a_duel_character_down_is_asked_again_later"),
        (PLAY, 'raise Stop("none of the five duel characters answered")', "pass",
         f"{SESSIONS}::test_five_silent_characters_are_a_missed_session_not_a_published_one"),
    ],
    "missing-session-10-06": [
        (PLAY, "self.progress = there if mine else fresh", "self.progress = fresh",
         f"{SESSIONS}::test_cut_at_every_step_then_resumed_gives_the_same_session"),
    ],
    "store-gaps": [
        (WATCH, '("prices", prices_late)', '("prices", [])',
         f"{WATCHED}::test_a_day_of_prices_that_never_came_is_named"),
        (PLAY, 'self.origin.ask_prices("us close" if', 'str("us close" if',
         f"{SESSIONS}::test_prices_late_then_arriving_the_same_evening"),
    ],
    "journal-shows-cash": [
        (PROMPTS, "YOUR BOOK: worth ${value(b, s.closes):,.2f} in all", "YOUR BOOK: worth ${b.cash:,.2f} in all",
         f"{SESSIONS}::test_cash_is_told_beside_the_value_never_as_the_value"),
    ],
    "crypto-fee-in-personas": [
        (PROMPTS, "{rate(engine.FEE_CRYPTO)} for cryptocurrencies", "0.05% for cryptocurrencies",
         f"{SESSIONS}::test_every_figure_of_the_rules_comes_from_the_engine"),
    ],
    "benchmark-in-personas": [
        (PROMPTS, "    machine = DUELS[character]\n", '    machine = "momentum-3"\n',
         f"{SESSIONS}::test_every_figure_of_the_rules_comes_from_the_engine"),
    ],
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
        (ENGINE, "return amount * FEE_CRYPTO if is_crypto(ticker) else max(FEE_LEAST, amount * FEE_STOCK)", "return 0.0",
         f"{HAND}::test_the_smallest_stock_fee_is_one_dollar_and_a_cryptocurrency_pays_0_4_percent"),
    ],
}

#: A session's other protections, and the faults that are watched, not prevented.
SESSION: dict[str, list[Proof]] = {
    "a missed session is said": [
        (WATCH, "for s in record.lost(cal, records, now)}", "for s in ()}",
         f"{WATCHED}::test_a_missed_session_alerts_once_and_closes_when_one_is_played"),
        (WATCH, 'if last and last["status"] == "missed" and pending_steps(state, cal):', "if lost:",
         f"{WATCHED}::test_a_missed_session_alerts_once_and_closes_when_one_is_played"),
    ],
    "the timers": [
        ("v2/config.json", '"50 21 * * 1,3,5"', '"50 21 * * 0,2,4"',
         f"{WATCHED}::test_the_timers_start_each_of_the_30_sessions_in_time"),
    ],
    "a session is played once": [
        (PLAY, "if self.origin.read(mine) is not None:", "if False:",
         f"{SESSIONS}::test_a_session_published_while_this_one_was_ending"),
        (PLAY, 'if tip not in (self.local["tip"], *self.local["sent"]):', "if False:",
         f"{SESSIONS}::test_a_run_that_lost_the_session_does_not_ask_anybody_else"),
        (ORIGIN, "if there != tip and there not in sent:", "if False:",
         f"{ORIGINS}::test_progress_passes_from_one_machine_to_the_next"),
        (PLAY, "if key in self.answers:\n                return", "if False:\n                return",
         f"{SESSIONS}::test_cut_at_every_step_then_resumed_gives_the_same_session"),
    ],
    "each fact of a prompt": [
        (PROMPTS, "{percent(s.closes[t], p.cost):+.2f}% since", "{percent(p.cost, s.closes[t]):+.2f}% since",
         f"{BY_HAND}::test_a_holding_and_its_gain"),
        (PLAY, 'gains[e["id"]] = percent(e["price"], paid)', 'gains[e["id"]] = -percent(e["price"], paid)',
         f"{BY_HAND}::test_each_reads_its_own_orders_and_their_gain"),
        (PLAY, 'cost[a, t] = n * e["ratio"], paid / e["ratio"]', "pass",
         f"{BY_HAND}::test_each_reads_its_own_orders_and_their_gain"),
        (PROMPTS, 'happened(f, f.since, "", [me])', 'happened(f, f.since, "")',
         f"{BY_HAND}::test_each_reads_its_own_orders_and_their_gain"),
        (PROMPTS, "{MACHINES[DUELS[c]]} {_score(f, DUELS[c]):+.2f}%", "{MACHINES[DUELS[c]]} {_score(f, c):+.2f}%",
         f"{BY_HAND}::test_each_score_is_beside_the_one_of_its_own_machine"),
        (PROMPTS, "near, far = 1 - engine.STOP_NEAREST, 1 - engine.STOP_FARTHEST",
         "far, near = 1 - engine.STOP_NEAREST, 1 - engine.STOP_FARTHEST",
         f"{BY_HAND}::test_the_distances_of_a_protective_sale"),
        (PLAY, "(30, 90) if is_crypto(ticker) else (21, 63)", "(21, 63) if is_crypto(ticker) else (30, 90)",
         f"{BY_HAND}::test_the_changes_over_one_and_three_months"),
        (PROMPTS, "quoted(f.notebooks[me]) if f.notebooks.get(me)", 'quoted(f.notebooks["yolo"]) if f.notebooks.get("yolo")',
         f"{BY_HAND}::test_each_reads_its_own_notebook_and_no_other"),
        (PLAY, "if text and (problem :=", "if (problem := None) and (problem :=",
         f"{BY_HAND}::test_a_private_text_is_checked_like_a_post"),
        (PLAY, "loser, week, self._bio_of(loser))", "loser, week, self._bio_of(writer))",
         f"{BY_HAND}::test_the_winner_rewrites_the_loser_s_own_biography"),
        (PROMPTS, "{said(attacks, 'Nobody.')}", "{said([], 'Nobody.')}",
         f"{BY_HAND}::test_a_reply_answers_the_attack_and_sees_no_reply_of_today"),
        (PLAY, '"to": sorted({p["by"] for p in attacks})}', '"to": []}',
         f"{BY_HAND}::test_a_reply_answers_the_attack_and_sees_no_reply_of_today"),
        (PLAY, """facts.posts = [p for p in facts.posts if p["kind"] == "post"]""", "pass",
         f"{BY_HAND}::test_a_reply_answers_the_attack_and_sees_no_reply_of_today"),
        (PROMPTS, "happened(f, f.refused, \"\", [me], counted=False)", '""',
         f"{REVIEWS}::test_a_character_is_told_its_own_refusals_at_the_next_session"),
        (PROMPTS, "[me], counted=False)", "[me])",
         f"{REVIEWS}::test_a_character_is_told_its_own_refusals_at_the_next_session"),
        (PROMPTS, "if len(set(scores.values())) > 1 else", "if True else",
         f"{REVIEWS}::test_equal_scores_share_a_rank_and_there_is_none_on_the_first_evening"),
        (PROMPTS, "quoted(one_line(str(ticker))[:40])", "one_line(str(ticker))[:40]",
         f"{REVIEWS}::test_a_refused_name_reaches_the_others_as_a_quotation"),
        (PROMPTS, "if (rows := to_my_names(f, me)) else []", "if (rows := []) else []",
         f"{REVIEWS}::test_a_split_is_explained_before_the_post_too"),
        (PROMPTS, "*to_my_names(f, me)", "", f"{REVIEWS}::test_a_split_and_a_freeze_are_explained_to_their_holder_only"),
    ],
    "no text without a limit": [
        (PLAY, 'if problem := "too long" if len(text) > LONGEST else plain_problem(text, known):',
         "if problem := plain_problem(text, known):",
         f"{REVIEWS}::test_no_text_of_a_model_is_saved_without_a_limit"),
        (PLAY, "[:SHORT]\n    if depth", "\n    if depth", f"{REVIEWS}::test_no_text_of_a_model_is_saved_without_a_limit"),
        (PLAY, 'data["orders"][:MOST_ORDERS]]', 'data["orders"]]',
         f"{REVIEWS}::test_no_text_of_a_model_is_saved_without_a_limit"),
        (PLAY, "if len(text) > 2 * LONGEST:", "if False:",
         f"{REVIEWS}::test_no_text_of_a_model_is_saved_without_a_limit"),
    ],
    "one trade under several spellings": [
        (PLAY, "        ticker = _ticker(data.get(\"ticker\"))", "        ticker = data.get(\"ticker\")",
         f"{REVIEWS}::test_the_same_trade_under_three_spellings"),
        (PLAY, ", _asked(e)]}", "]}", f"{REVIEWS}::test_coins_and_refused_orders_count_as_trades_too"),
    ],
    "the pace of a free service": [
        ("v2/config.json", '"gap_seconds": 40', '"gap_seconds": 0', f"{REVIEWS}::test_calls_to_one_service_are_spaced"),
    ],
    "the second reader": [
        (TEXTS, "elif openings and opens and capital and not _ordinary_opening(low):", "elif False:",
         f"{TEXT}::test_a_name_that_opens_a_sentence_goes_to_the_second_reader"),
        (TEXTS, "    if all(p.search(straight) for p in _DECLINES):", "    if False:",
         f"{TEXT}::test_the_refusal_of_a_model_is_not_a_joke"),
    ],
    "a session without posts is said": [
        (PLAY, "                if c in DUELS and self._left() > FIRST_RETRY:\n                    raise Stop(why)",
         "                if False:\n                    raise Stop(why)",
         f"{REVIEWS}::test_a_duel_character_without_a_post_is_asked_again_by_the_next_run"),
        (PLAY, "yet\n                    continue\n                self._note(why)", "yet\n                    continue",
         f"{REVIEWS}::test_posts_missing_until_the_last_try_are_a_failure_on_record"),
        (PLAY, 'self._note("no translation was accepted")', "pass",
         f"{REVIEWS}::test_translations_that_all_fail_are_a_failure_on_record"),
        (WATCH, '("mute", mute)', '("mute", [])',
         f"{WATCHED}::test_a_session_played_without_a_single_post_is_reported"),
    ],
    "one silent character holds one retry": [
        (PLAY, "(FIRST_RETRY if some else LAST_TRY)", "LAST_TRY",
         f"{SESSIONS}::test_a_duel_character_down_all_night_is_absent_on_record"),
        (PLAY, "(FIRST_RETRY if some else LAST_TRY)", "LAST_TRY",
         f"{REVIEWS}::test_a_silent_poster_holds_the_session_for_one_retry_only"),
        (PLAY, "(FIRST_RETRY if some else LAST_TRY)", "FIRST_RETRY",
         f"{REVIEWS}::test_five_silent_at_0350_wait_for_the_last_run"),
        (PLAY, "if writer in DUELS and self._left() > FIRST_RETRY:", "if False:",
         f"{REVIEWS}::test_a_forfeit_whose_writer_is_silent_is_asked_again_at_the_next_session"),
        (PLAY, ' if b["status"] != "none"}', "}",
         f"{REVIEWS}::test_a_forfeit_whose_writer_is_silent_is_asked_again_at_the_next_session"),
    ],
    "the reason of an order, whatever its key": [
        (PLAY, 'if k.lower() == "why" and v', 'if k == "why" and v',
         f"{REVIEWS}::test_a_key_that_only_looks_different_is_the_reason_too"),
    ],
    "a moment without GitHub": [
        (PLAY, "if tries >= MOST_OFFLINE or late:", "if True:",
         f"{REVIEWS}::test_a_moment_without_github_does_not_end_the_last_run"),
        (PLAY, "if tries >= MOST_OFFLINE or late:", "if False:",
         f"{REVIEWS}::test_no_github_at_all_ends_the_run_in_time"),
        (ORIGIN, "                self.sleep(5 * 2 ** (n - 1))", "                pass",
         f"{ORIGINS}::test_publication_waits_between_two_tries"),
    ],
    "a run knows its own push": [
        (PLAY, 'if tip not in (self.local["tip"], *self.local["sent"]):', 'if tip != self.local["tip"]:',
         f"{REVIEWS}::test_killed_just_after_a_push_the_same_machine_goes_on"),
        (ORIGIN, "            sent.append(commit)\n            keep()\n", "            keep()\n            sent.append(commit)\n",
         f"{ORIGINS}::test_the_id_is_on_disk_before_the_push"),
        (ORIGIN, "if there != tip and there not in sent:", "if there != tip:",
         f"{ORIGINS}::test_a_push_whose_answer_was_lost_is_built_upon"),
    ],
    "the last session lost": [
        (PLAY, "return self._final_score(now)", 'return ["DONE: no session is due."]',
         f"{REVIEWS}::test_the_last_session_lost_still_gives_a_final_score"),
        (PLAY, '                self.origin.ask_prices("everything")\n', "",
         f"{REVIEWS}::test_the_final_score_waits_for_its_prices"),
        (WATCH, ' and pending_steps(state, cal):', ":",
         f"{WATCHED}::test_the_final_score_closes_the_alert_of_the_last_session"),
    ],
    "the branches of season 2 stay out of main": [
        (".github/workflows/auto-merge-session.yml", "      - '!claude/midas-v2-*'\n", "",
         f"{WATCHED}::test_the_sessions_own_branches_are_never_merged_into_main"),
    ],
    "no network is not no branch": [
        (ORIGIN, "        if not self._git(\"ls-remote\", \"origin\", f\"refs/heads/{branch}\").strip():\n            return None\n"
         "        self._git(\"fetch\", \"-q\", \"--no-tags\", \"origin\", f\"+refs/heads/{branch}:{ref}\")\n",
         "        try:\n            self._git(\"fetch\", \"-q\", \"--no-tags\", \"origin\", f\"+refs/heads/{branch}:{ref}\")\n"
         "        except Offline:\n            return None\n",
         f"{ORIGINS}::test_no_network_is_not_mistaken_for_no_branch"),
    ],
    "prices": [
        (PLAY, "or self._left() <= HURRY:\n            raise Stop(why)", "and False:\n            raise Stop(why)",
         f"{SESSIONS}::test_prices_that_never_come"),
        (PLAY, 'if tonight else "everything")', 'if True else "everything")',
         f"{SESSIONS}::test_prices_that_come_in_the_night"),
    ],
    "a side character down": [
        (PLAY, "if data is None and c in DUELS and", "if data is None and",
         f"{SESSIONS}::test_a_side_character_down_sits_out_and_blocks_nothing"),
        (PLAY, '"result": _outcome(a)}', '"result": str(a)}',
         f"{SESSIONS}::test_a_side_character_down_sits_out_and_blocks_nothing"),
    ],
    "texts": [
        (PLAY, "        if not verdict.publish:", "        if False:",
         f"{SESSIONS}::test_a_bad_post_is_dropped_and_the_session_goes_on"),
        (PLAY, "problem = translation_problem(original, text) if text", "problem = None if text",
         f"{SESSIONS}::test_a_translation_with_a_changed_number_or_name_is_refused"),
        (PLAY, "if (target, ticker) in closed:", "if False:",
         f"{SESSIONS}::test_a_third_attack_on_the_same_trade_is_dropped"),
        (PROMPTS, '    return " ".join(text.replace("«", \'"\').replace("»", \'"\').split())', "    return text",
         f"{SESSIONS}::test_a_characters_words_are_only_ever_a_quotation"),
    ],
    "holidays": [
        (PROMPTS, 'rest = "" if f.cal.trades(f.session) else " US markets were closed today."', 'rest = ""',
         f"{SESSIONS}::test_a_session_on_a_us_holiday"),
        ("v2/duel/calendar.py", "date(2027, 2, 15)", "date(2027, 2, 16)",
         f"{SESSIONS}::test_a_session_on_a_us_holiday"),
    ],
    "a frozen name is told": [
        (PROMPTS, "        if t in s.frozen:\n", "        if False:\n",
         f"{SESSIONS}::test_a_frozen_name_is_told_to_its_holder"),
    ],
    "the deadline": [
        (PLAY, "if self._left() <= timedelta(0):", "if False:",
         f"{SESSIONS}::test_nothing_is_published_after_the_deadline"),
    ],
    "the ledger moved": [
        (PLAY, '            if self.progress["base"] != record.fingerprint(self.base):\n                raise',
         "            if False:\n                raise",
         f"{SESSIONS}::test_a_ledger_changed_meanwhile_is_never_written_over"),
        (FROZEN, "            not_during_a_session(path, datetime.now(UTC))", "            pass",
         f"{SESSIONS}::test_the_release_command_asks_first"),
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
    "what cannot be read does not close the alert": [
        (ALERT, 'if [ "$code" -gt 1 ]; then', "if false; then",
         "tests/v2/test_price_alert.py::test_a_record_that_cannot_be_read_neither_files_nor_closes"),
    ],
    "a missing day in a history": [
        (PRICES, "for d in sorted({*days, *closes}):", "for d in sorted(closes):",
         f"{CHECK}::test_twenty_one_days_are_twenty_one_days_even_when_the_file_skips_some"),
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
        (PRICES, "    return row if numbers else None", "    return row",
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
    "a price that does not agree is refused": [
        (FROZEN, "if new and not abs(price / new[1] - 1) <= AGREES:", "if False:",
         f"{CHECK}::test_a_release_that_does_not_agree_is_refused_and_saves_nothing"),
    ],
    "the price it will count at must be typed": [
        (FROZEN, "if math.isclose(counts, reading.counts, rel_tol=ROUNDING):", "if True:",
         f"{CHECK}::test_with_a_split_ahead_both_readings_are_shown_and_either_can_be_confirmed"),
    ],
    "the unit must be said": [
        (FROZEN, "if unit is None and len(found) > 1:", "if False:",
         f"{CHECK}::test_with_a_split_ahead_the_unit_must_be_said"),
    ],
    "a price is in the unit of its own day": [
        (FROZEN, "    close /= math.prod(r for d, r in after if d <= today)\n", "",
         f"{CHECK}::test_a_price_is_in_the_unit_of_its_own_day"),
    ],
    "a look saves nothing": [
        (FROZEN, "        if args.counts_as is None:\n",
         "        if args.counts_as is None:\n            path.write_text('')\n",
         f"{CHECK}::test_a_look_changes_no_file"),
    ],
    "spin-off credit": [
        (ENGINE, "season.books[account].cash += credit", "pass",
         f"{SPIN}::test_the_credit_and_the_fall_leave_the_book_where_it_was"),
        (ENGINE, "if done in season.spun_off:", "if False:",
         f"{SPIN}::test_it_is_never_counted_twice"),
        (ENGINE, "if season.close_day[ticker] < day:", "if False:",
         f"{SPIN}::test_the_part_that_left_is_never_counted_twice_while_the_name_is_frozen"),
        (ENGINE, "night = season.nights.get(day - timedelta(days=1), {})",
         "night = {a: {t: p.shares for t, p in b.positions.items()} for a, b in season.books.items()}",
         f"{SPIN}::test_whoever_held_it_at_the_opening_is_paid_even_if_it_was_sold_since"),
        (ENGINE, 'if event != _spin_off(season, done[0], on, event["amount"], event["why"]):', "if False:",
         f"{SPIN}::test_replaying_the_record_gives_the_same_books_and_checks_the_credit"),
        (ENGINE, 'shares[event["ticker"]] *= event["ratio"]', "pass",
         f"{SPIN}::test_a_split_that_day_or_found_late_is_in_the_shares"),
        (ENGINE, 'if season.settled.part != "stocks":', "if True:",
         f"{SPIN}::test_the_credit_can_buy_from_the_next_day_and_not_before"),
        (FROZEN, "if not abs(total - float(due)) < 0.005:", "if False:",
         f"{SPIN}::test_a_number_that_does_not_agree_saves_nothing"),
    ],
    "no choice from a damaged file": [
        (PRICES, "if lost := self._file(ticker).unreadable:", "if lost := 0:",
         f"{CHECK}::test_a_machine_does_not_choose_from_a_damaged_file"),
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
    everything = PROOFS | SESSION | PRICE_CHECK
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

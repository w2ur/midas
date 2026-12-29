# The 46 faults of season 1, and season 2

Season 1's post-mortem counts 46 faults. They are the rows marked `incident` in
[`docs/post-mortem/incidents.csv`](../docs/post-mortem/incidents.csv), where each has its
dates, its source and a quotation. This page says what became of each in season 2.

- **12 impossible**: what caused it does not exist any more.
- **26 tested**: a protection exists, and the test named fails when it is removed.
- **7 watched**: it can happen again, and a check reports it.
- **1 to put in service**: the program exists, and what makes it useful is not running yet.

The program that plays the sessions was written on 29 December 2026. It has only played
fake characters on a fake clock. Its timer, the triggers of `v2-watch.yml` and
`v2-collect.yml` and the reader of alerts are not in service. Until they are, a "tested"
that names a session is a promise about the program, not about the season.

`tests/v2/test_old_faults.py` holds this table to the list of faults and to the tests it
names. `python -m tests.v2.prove_faults` removes each protection, one at a time, and
checks that its test then fails; it was last run on 29 December 2026, and all of them did.

## The table

| Fault | What happened in season 1 | Status | Proof, or what is still required |
|---|---|---|---|
| `lost-fill` | An order was confirmed and its effect on the book was never saved. | tested | A trade and its effect are one line: `test_the_saved_events_alone_rebuild_the_season`. The ledger and the session's file go in one commit, `test_a_season_of_ten_weeks_played_end_to_end`, `main` is read back and compared, `test_a_refused_push_is_a_failure_never_a_silence`, and one published without the other is refused: `test_orders_without_their_session_are_refused`. |
| `ledger-rewrite-undisclosed` | A book was corrected without telling anyone. | tested | What is published can only grow: `test_an_altered_fill_price_is_refused`. Every commit of a push is checked, but a run started for a bot checks only the commit it names, so a bot must publish one commit per push. |
| `snapshot-overwrite` | A session rewrote values published the day before. | tested | A day is settled once: `test_a_day_settled_by_two_programs_is_saved_once`. |
| `stale-capture` | Half the sessions used prices two days old. | tested | Without that very day's prices the engine stops and waits: `test_a_day_whose_prices_have_not_arrived_is_not_a_day_of_frozen_names`. |
| `frozen-partial-bars` | Prices were saved while the day was still trading. | tested | The engine waits for the close: `test_a_day_still_trading_is_never_settled`. The morning collection never asks for the day in progress, `test_the_run_never_asks_the_vendor_for_todays_bar`. The evening one does ask for that day, for the US names alone and after their close: `test_a_close_run_fetches_only_its_own_bucket`. If it started early, nothing would show it. |
| `foreign-positions-unconverted` | Foreign holdings were added up without conversion. | impossible | One currency: `test_every_name_is_priced_in_dollars`. |
| `currency-guessed-from-suffix` | The currency was guessed from the ticker. | impossible | One currency, and no code that looks for one: `test_every_name_is_priced_in_dollars`. |
| `store-in-pence` | Prices in pence stood beside books in pounds. | impossible | No London listing: `test_every_name_is_priced_in_dollars`. |
| `dividend-adjusted-basis` | Prices adjusted for dividends flattered some results. | tested | The adjusted price is never read: `test_only_the_close_is_read_never_the_one_with_dividends`. |
| `limits-that-could-not-bind` | Limits were set a hundred times too high. | tested | Each limit refuses something: `test_forty_percent_counts_what_is_held_and_ordered_and_never_cuts`, `test_five_holdings_counting_the_waiting_ones`, `test_a_bad_order_is_dropped_with_its_reason_and_the_rest_stand`. |
| `narrator-fabrication` | Given empty facts, the narrator invented a week. | tested | Nobody is asked to write before the day is settled and prices are known: `test_nobody_is_asked_to_write_on_facts_that_were_not_loaded`. What is empty is said to be empty: `test_empty_facts_are_stated_as_empty`. A story invented without a figure is still seen by nothing. |
| `sentiment-one-day-late` | The news was a day old. | impossible | No news: rules, "Orders". |
| `sentiment-hour-moved` | Moving the news collection changed the experiment. | impossible | No news, and the rules do not change during the season. |
| `still-forming-bars` | Cryptocurrencies were valued on prices minutes old. | tested | A cryptocurrency's day counts after midnight UTC: `test_a_day_still_trading_is_never_settled`. |
| `inert-currency-pairs` | A currency pair could neither gain nor lose. | impossible | No currency on the lists: `test_every_name_is_priced_in_dollars`. |
| `watcher-outage` | The program watching orders was blocked; ten were lost. | tested | Nothing watches. Each complete day is looked at once, even late, with the same result: `test_waiting_orders_are_checked_on_every_day_however_late_the_program_runs`. |
| `untradable-names` | 118 names did not exist at the supplier. | tested | On the real files, each name has the history the machines need and a price less than a week behind the others: `test_every_name_has_the_prices_the_machines_need`. |
| `manager-exits-dropped` | Some orders to close were dropped in silence. | tested | Every order given is saved, or refused with its reason: `test_every_order_given_is_saved_or_refused_never_lost`. |
| `missing-session-09-09` | The model account was at its limit. | tested | A silent character stops the evening's run and is asked again in the night: `test_a_duel_character_down_is_asked_again_later`. If it stays silent the session goes on without it, on record: `test_a_duel_character_down_all_night_is_absent_on_record`. A night without any of the five is a missed session, not five absences: `test_five_silent_characters_are_a_missed_session_not_a_published_one`. Each failure is on record with its cause. If the account stays at its limit until the last try, the session is lost. |
| `late-funds` | Eighteen funds were always a day behind. | tested | None is on the lists, and a price that is not there freezes the name: `test_a_missing_price_freezes_that_name_alone_until_released`. |
| `store-gaps` | Whole days of prices were missing and the alert closed itself. | tested | A session without its prices starts the collection again: `test_prices_late_then_arriving_the_same_evening`. An alert names the day and stays until that very day is in: `test_a_day_of_prices_that_never_came_is_named`. For one name missing, see `late-funds`. |
| `prices-a-day-old-by-design` | Each session used the day before's prices. | tested | No session without that day's US close: `test_a_character_plays_a_session_once_and_only_on_settled_prices`. |
| `missing-session-10-02` | The timer was set to the wrong days. | watched | The times written in `v2/config.json` are held to the 30 sessions, in UTC: `test_the_timers_start_each_of_the_30_sessions_in_time`. The timer really set cannot be read from here. If it is wrong, the first session missed says so the next day: `test_a_missed_session_alerts_once_and_closes_when_one_is_played`. |
| `close-runs-never-deployed` | The evening price runs were never put in service. | watched | `session-watchdog` looks each night for the day's two price commits: `test_close_run_check_is_red_on_a_day_without_close_commits`. It opens a GitHub issue. |
| `spin-off-price` | A company split its business and its price fell by five sixths. | tested | The name is frozen and a person decides: `test_an_odd_price_freezes_that_name_alone_and_moves_no_money`. Whoever held the name that morning is then paid the part that left, once: `test_the_credit_and_the_fall_leave_the_book_where_it_was`, `test_it_is_never_counted_twice`. |
| `stale-marks` | A holding was valued at an old price and nothing said so. | tested | The freeze is in the public record, and an issue stays open: `test_the_alert_says_what_who_and_what_to_type`, `test_a_frozen_price_files_an_issue_with_its_name`. Step 7 must show it on the page. |
| `coinflip-unconverted` | The random control added kronor and pounds as euros. | impossible | One currency: `test_every_name_is_priced_in_dollars`. |
| `coinflip-spliced` | The random control was a patchwork of random paths. | tested | The draw is a printed formula, `test_the_coin_s_draw_is_the_printed_formula`, made once a week and saved, `test_after_a_monday_holiday_or_a_lost_monday_the_machines_act_on_wednesday`. |
| `provisional-benchmark-bars` | Values came from prices the supplier later changed. | tested | By rule, a saved price stays: `test_a_price_corrected_later_changes_nothing_already_saved`. |
| `exchange-rates-one-way` | Orders were refused for want of an exchange rate. | impossible | No exchange rate: `test_every_name_is_priced_in_dollars`. |
| `journal-shows-cash` | Each trader was told that its cash was its whole value. | tested | The value in the prompt is `engine.value`, with cash and each holding beside it: `test_cash_is_told_beside_the_value_never_as_the_value`. |
| `empty-news-feed` | The news feed was empty and reported success. | impossible | No news. An empty price file stops the session (see `stale-capture`). |
| `controls-ahead-of-books` | A refresh wrote the evening's controls in the morning. | impossible | Machines and characters are settled by the same step and saved in the same file: no other program writes there. |
| `missing-session-10-06` | The owner's own work had used up the account. | tested | As `missing-session-09-09`. The tries are six and seven hours apart, since a limit takes hours to lift, and a new one goes on from the last answer saved: `test_cut_at_every_step_then_resumed_gives_the_same_session`. |
| `close-runs-missed-october` | Three of four evening price runs did not start. | watched | As `close-runs-never-deployed`: `test_close_run_check_is_red_and_names_the_side_when_one_close_is_lost`. |
| `session-under-wrong-date` | A session at dawn took the next day's name. | tested | `test_a_session_at_dawn_keeps_the_date_of_the_evening_before`. |
| `missing-session-07-31` | No session, and nobody noticed for a day. | watched | `v2/watch.py` does not depend on the session. After 13:30 UTC it records the session as missed and opens an alert: `test_a_missed_session_alerts_once_and_closes_when_one_is_played`. Step 7 must show it on the page. |
| `missing-session-11-24` | No session; the alert is still unanswered. | watched | As `missing-session-07-31`, with the cause when a run left one: `test_the_cause_comes_from_what_the_runs_left`. That somebody reads it is `concerns-unread`. |
| `missing-session-11-27` | The same, three days later. | watched | As `missing-session-11-24`. |
| `close-run-missed-december` | One evening price run did not land. | watched | As `close-runs-never-deployed`. Its issue is still open and unanswered. |
| `crypto-fee-in-personas` | Four agents were told a fee that was not the one charged. | tested | Fees and limits in a prompt are the engine's own values: `test_every_figure_of_the_rules_comes_from_the_engine`. No portrait holds one: `test_the_prompts_hold_no_figure_or_enemy_of_their_own`. |
| `benchmark-in-personas` | Three agents were told to beat the wrong opponent. | tested | The enemy comes from `cast.DUELS`: `test_every_figure_of_the_rules_comes_from_the_engine`. |
| `benchmark-not-converted` | Euro books were compared with a fund in dollars. | impossible | Both sides of a duel buy from the same list, in dollars: `test_every_name_is_priced_in_dollars`. |
| `concerns-unread` | Sessions wrote down their problems and nobody answered. | to put in service | A session files no remarks: its failures are in the public record. What needs a person is an alert, one per cause, which closes by itself: `test_each_cause_has_its_own_issue_which_closes_by_itself`. The job that turns alerts into tasks for the owner is written and not installed. If its computer is off or the job breaks, the alert waits here unread. |
| `survivorship-bias` | Past results used today's index members. | impossible | Nothing is computed on the past: scores start on 1 February with lists already frozen. The lists were chosen with December's prices known, and the rules say so. |
| `fills-without-fees` | Orders cost nothing for two months. | tested | Fees are charged, and checked again when the record is read: `test_the_smallest_stock_fee_is_one_dollar_and_a_cryptocurrency_pays_0_4_percent`. |

## What the first trial must show

- The cloud accepts this program's pushes: to `claude/midas-v2-progress` after each step, to
  `claude/midas-v2-prices` when prices are late, and to `main` at the end. Season 1 pushed
  to `main` from there; the two branches have never been tried.
- The three free ways to answer for The Penny-Pincher, and a model that is really slow.
- That the timer set is the one written in `v2/config.json`.

## Known limits

- A spin-off credit typed wrong cannot be corrected: the record only grows, and a second
  credit for the same name and day is refused. The program shows each credit and asks for
  the total before it saves.
- A spin-off that takes less than 29% off the price freezes nothing and alerts nobody. It
  is paid only if someone notices it.
- When a spin-off froze the name, it is released first and paid second. If a score falls
  between the two, that week is published without the credit.
- A split under 1.4 for one freezes nothing. Written in `v2/splits.json` after its day, it
  can no longer be counted, and the shares stay wrong. Announced splits must be written
  before.
- Momentum-3's history: if the file is already divided and the name really moves by about
  the split's size within ten days of it, the move is taken for the split. That can invent
  a rise.
- Nothing here can tell a real fall from a price already divided for a split to come, nor
  see that a split written in the file did not happen. `v2/frozen.py release` shows what
  each reading does to the books, and a person chooses. A wrong choice, once typed, stays
  in the record.
- One unreadable line in a name's file keeps every machine that needs it out, on record,
  until the file is repaired. A row with a good close but no opening price counts as
  unreadable.
- A name released as already divided for a split to come can freeze again the next day, if
  the released day's bar contradicts itself. No figure is wrong; a second release holds.
- A rehearsal whose dates run later than the season's hides the season from the alert.
- One spin-off typed under two neighbouring dates is paid twice. The look lists the credits
  already saved for that name; nothing refuses the second.
- A character whose translation fails twice is shown in its own language only.
- The checks of a text know figures, links, advice and names. They do not know whether a
  joke is true to the facts. They miss advice phrased without the usual verbs, a link with
  a rare ending, a surname without its capital, and a refusal of the model in words other
  than the usual ones.
- A translation is held to its numbers and names. One that keeps them and says the opposite
  is published.
- A third attack on one trade is seen when the post declares its trade, under any spelling.
  A post that attacks it and declares none is not counted.
- What a character wrote in an order, apart from its reason, is published as given, on one
  line and shortened to 80 characters. It is data and may hold anything.
- If a run and its retries are all cut before they save anything, the missed session has no
  cause on record, only the three things it can be.
- A collection started again in the night probably finds nothing more: the supplier either
  had the US close by 21:20 UTC or publishes it in the morning.
- Up to six of our names can be missing on a day without a new collection: past that share
  the session waits, under it they are frozen one by one until a person looks.
- The watch and a session can both push to `main` just before 13:30 UTC. Each tries again
  after a pause; a session whose last tries all lose is missed.
- If 9 April is lost, the last days are settled and scored by the next timer (Monday 12
  April, 21:50 UTC), without any character: no post, and no biography rewritten for week
  10. The session timer must therefore stay on for a week after the season.
- Many posts go to the second reader because of the word that opens a sentence: 28 of 50 in
  a sample chosen to be hard. It costs calls, not posts. Count them in the rehearsal.
- A text of more than 600 characters is removed at once, without a second try.
- A release pushed while a session is being played loses that session. The command refuses
  then, and nothing stops a push made late.
- One git command that hangs takes up to 180 seconds before it counts as failed. Several in
  a row can end a command of the cloud session, which is then started again.
- From the 03:50 UTC run on, a single silent duel character is no longer waited for. If the
  evening's run never started, it has had one run to answer, not two.
- A split that did not happen, written for the very day of a spin-off, gives a wrong number of
  shares. The look shows that number before anything is saved.

## What step 7 owes

- Every text of the record is escaped for HTML: names, orders, posts, reasons. Nothing here
  does it, and an order may hold a tag or a link.
- A frozen price, a missed session and an absent character are shown on the page.
- The admission about the lists is on the page of the rules.

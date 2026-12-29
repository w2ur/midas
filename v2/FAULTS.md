# The 46 faults of season 1, and season 2

Season 1's post-mortem counts 46 faults. They are the rows marked `incident` in
[`docs/post-mortem/incidents.csv`](../docs/post-mortem/incidents.csv), where each has its
dates, its source and a quotation. This page says what became of each in season 2.

- **12 impossible**: what caused it does not exist any more.
- **18 tested**: a protection exists, and the test named fails when it is removed.
- **3 watched**: it can happen again, and a check reports it.
- **13 to do in step 6**: it depends on the program that will run the sessions, which is
  not written. These are open.

`tests/v2/test_old_faults.py` holds this table to the list of faults and to the tests it
names. `python -m tests.v2.prove_faults` removes each protection, one at a time, and
checks that its test then fails; it was last run on 29 December 2026, and all of them did.

## The table

| Fault | What happened in season 1 | Status | Proof, or what is still required |
|---|---|---|---|
| `lost-fill` | An order was confirmed and its effect on the book was never saved. | to do in step 6 | In the record the trade and its effect are one line, and the book is rebuilt from it: `test_the_saved_events_alone_rebuild_the_season`. But the program that publishes is not written, and that is where season 1 lost its trade. It must commit all of `v2/data/`, then read `main` back and compare it with what it saved. |
| `ledger-rewrite-undisclosed` | A book was corrected without telling anyone. | tested | What is published can only grow: `test_an_altered_fill_price_is_refused`. Every commit of a push is checked, but a run started for a bot checks only the commit it names, so a bot must publish one commit per push. |
| `snapshot-overwrite` | A session rewrote values published the day before. | tested | A day is settled once: `test_a_day_settled_by_two_programs_is_saved_once`. |
| `stale-capture` | Half the sessions used prices two days old. | tested | Without that very day's prices the engine stops and waits: `test_a_day_whose_prices_have_not_arrived_is_not_a_day_of_frozen_names`. |
| `frozen-partial-bars` | Prices were saved while the day was still trading. | tested | The engine waits for the close: `test_a_day_still_trading_is_never_settled`. The morning collection never asks for the day in progress, `test_the_run_never_asks_the_vendor_for_todays_bar`. The evening one does ask for that day, for the US names alone and after their close: `test_a_close_run_fetches_only_its_own_bucket`. If it started early, nothing would show it. |
| `foreign-positions-unconverted` | Foreign holdings were added up without conversion. | impossible | One currency: `test_every_name_is_priced_in_dollars`. |
| `currency-guessed-from-suffix` | The currency was guessed from the ticker. | impossible | One currency, and no code that looks for one: `test_every_name_is_priced_in_dollars`. |
| `store-in-pence` | Prices in pence stood beside books in pounds. | impossible | No London listing: `test_every_name_is_priced_in_dollars`. |
| `dividend-adjusted-basis` | Prices adjusted for dividends flattered some results. | tested | The adjusted price is never read: `test_only_the_close_is_read_never_the_one_with_dividends`. |
| `limits-that-could-not-bind` | Limits were set a hundred times too high. | tested | Each limit refuses something: `test_forty_percent_counts_what_is_held_and_ordered_and_never_cuts`, `test_five_holdings_counting_the_waiting_ones`, `test_a_bad_order_is_dropped_with_its_reason_and_the_rest_stand`. |
| `narrator-fabrication` | Given empty facts, the narrator invented a week. | to do in step 6 | A character is only asked to write if its own book, the prices and the day's events were loaded and are not empty. Otherwise it is recorded absent, with the reason. The check of figures in posts exists and does not see an invented story without figures. |
| `sentiment-one-day-late` | The news was a day old. | impossible | No news: rules, "Orders". |
| `sentiment-hour-moved` | Moving the news collection changed the experiment. | impossible | No news, and the rules do not change during the season. |
| `still-forming-bars` | Cryptocurrencies were valued on prices minutes old. | tested | A cryptocurrency's day counts after midnight UTC: `test_a_day_still_trading_is_never_settled`. |
| `inert-currency-pairs` | A currency pair could neither gain nor lose. | impossible | No currency on the lists: `test_every_name_is_priced_in_dollars`. |
| `watcher-outage` | The program watching orders was blocked; ten were lost. | tested | Nothing watches. Each complete day is looked at once, even late, with the same result: `test_waiting_orders_are_checked_on_every_day_however_late_the_program_runs`. |
| `untradable-names` | 118 names did not exist at the supplier. | tested | On the real files, each name has the history the machines need and a price less than a week behind the others: `test_every_name_has_the_prices_the_machines_need`. |
| `manager-exits-dropped` | Some orders to close were dropped in silence. | tested | Every order given is saved, or refused with its reason: `test_every_order_given_is_saved_or_refused_never_lost`. |
| `missing-session-09-09` | The model account was at its limit. | to do in step 6 | A session that fails is tried again until 13:30 UTC, and each failure is recorded with its cause. |
| `late-funds` | Eighteen funds were always a day behind. | tested | None is on the lists, and a price that is not there freezes the name: `test_a_missing_price_freezes_that_name_alone_until_released`. |
| `store-gaps` | Whole days of prices were missing and the alert closed itself. | to do in step 6 | A day missing for one name freezes it, with an alert, and no longer shifts "21 trading days ago": `test_twenty_one_days_are_twenty_one_days_even_when_the_file_skips_some`. But a whole day that never arrives stops the engine, and nobody is told. The session must say so, naming the day, if it is still missing at the deadline. |
| `prices-a-day-old-by-design` | Each session used the day before's prices. | tested | No session without that day's US close: `test_a_character_plays_a_session_once_and_only_on_settled_prices`. |
| `missing-session-10-02` | The timer was set to the wrong days. | to do in step 6 | A test compares the timer that is really installed with the 30 sessions of `v2/duel/calendar.py`, in UTC. |
| `close-runs-never-deployed` | The evening price runs were never put in service. | watched | `session-watchdog` looks each night for the day's two price commits: `test_close_run_check_is_red_on_a_day_without_close_commits`. It opens a GitHub issue. |
| `spin-off-price` | A company split its business and its price fell by five sixths. | tested | The name is frozen and a person decides: `test_an_odd_price_freezes_that_name_alone_and_moves_no_money`. Whoever held the name that morning is then paid the part that left, once: `test_the_credit_and_the_fall_leave_the_book_where_it_was`, `test_it_is_never_counted_twice`. |
| `stale-marks` | A holding was valued at an old price and nothing said so. | tested | The freeze is in the public record, and an issue stays open: `test_the_alert_says_what_who_and_what_to_type`, `test_a_frozen_price_files_an_issue_with_its_name`. Step 7 must show it on the page. |
| `coinflip-unconverted` | The random control added kronor and pounds as euros. | impossible | One currency: `test_every_name_is_priced_in_dollars`. |
| `coinflip-spliced` | The random control was a patchwork of random paths. | tested | The draw is a printed formula, `test_the_coin_s_draw_is_the_printed_formula`, made once a week and saved, `test_after_a_monday_holiday_or_a_lost_monday_the_machines_act_on_wednesday`. |
| `provisional-benchmark-bars` | Values came from prices the supplier later changed. | tested | By rule, a saved price stays: `test_a_price_corrected_later_changes_nothing_already_saved`. |
| `exchange-rates-one-way` | Orders were refused for want of an exchange rate. | impossible | No exchange rate: `test_every_name_is_priced_in_dollars`. |
| `journal-shows-cash` | Each trader was told that its cash was its whole value. | to do in step 6 | The value in the prompt comes from `engine.value`, with cash and each holding beside it. A test compares the text of a prompt with a book worked out by hand. |
| `empty-news-feed` | The news feed was empty and reported success. | impossible | No news. An empty price file stops the session (see `stale-capture`). |
| `controls-ahead-of-books` | A refresh wrote the evening's controls in the morning. | impossible | Machines and characters are settled by the same step and saved in the same file: no other program writes there. |
| `missing-session-10-06` | The owner's own work had used up the account. | to do in step 6 | As `missing-session-09-09`. The retries are spread over the night, since a limit takes hours to lift. |
| `close-runs-missed-october` | Three of four evening price runs did not start. | watched | As `close-runs-never-deployed`: `test_close_run_check_is_red_and_names_the_side_when_one_close_is_lost`. |
| `session-under-wrong-date` | A session at dawn took the next day's name. | tested | `test_a_session_at_dawn_keeps_the_date_of_the_evening_before`. |
| `missing-session-07-31` | No session, and nobody noticed for a day. | to do in step 6 | A check that does not depend on the session looks after 13:30 UTC for each of the 30 sessions, says that one is missing, and the page says so too. |
| `missing-session-11-24` | No session; the alert is still unanswered. | to do in step 6 | As `missing-session-07-31`, and the alert goes where it is read. A GitHub issue alone was not. |
| `missing-session-11-27` | The same, three days later. | to do in step 6 | As `missing-session-11-24`. |
| `close-run-missed-december` | One evening price run did not land. | watched | As `close-runs-never-deployed`. Its issue is still open and unanswered. |
| `crypto-fee-in-personas` | Four agents were told a fee that was not the one charged. | to do in step 6 | Fees, limits and calendar in a prompt are written from the engine's own numbers. A test changes the fee and looks for the change in the prompt. |
| `benchmark-in-personas` | Three agents were told to beat the wrong opponent. | to do in step 6 | The enemy named in a prompt comes from `cast.DUELS`. A test reads it in all five. |
| `benchmark-not-converted` | Euro books were compared with a fund in dollars. | impossible | Both sides of a duel buy from the same list, in dollars: `test_every_name_is_priced_in_dollars`. |
| `concerns-unread` | Sessions wrote down their problems and nobody answered. | to do in step 6 | A session does not file remarks. What needs a person is an alert, one per cause, sent where it is read. The rest goes in the public record. |
| `survivorship-bias` | Past results used today's index members. | impossible | Nothing is computed on the past: scores start on 1 February with lists already frozen. The lists were chosen with December's prices known, and the rules say so. |
| `fills-without-fees` | Orders cost nothing for two months. | tested | Fees are charged, and checked again when the record is read: `test_the_smallest_stock_fee_is_one_dollar_and_a_cryptocurrency_pays_0_4_percent`. |

## What step 6 also owes to these faults

- **Prices late in the evening.** The US close is collected at 21:20 UTC. The supplier was
  seen withdrawing it later that night and giving it back the next afternoon (August
  2026). A session without its prices must therefore start the collection again the same
  evening, not only wait.
- **One read by a person.** On 29 December 2026, 50 issues were open in this repository
  and 48 had no answer. The alert on a frozen price and the three watched faults
  end there. The owner decided that day how they reach him: as tasks in his own task
  list. A job on his Mac reads the open alerts, adds one task for each, and closes the
  task when the alert closes. While the Mac is off it says nothing, and the alert stays
  open here.
- **A frozen name is said in the prompt** of whoever holds it.
- **Known splits** (`v2/splits.json`) are given to `Prices`, `settle_for_session` and
  `release`.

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
- A split that did not happen, written for the very day of a spin-off, gives a wrong number of
  shares. The look shows that number before anything is saved.

## What step 7 owes

- A frozen price, a missed session and an absent character are shown on the page.
- The admission about the lists is on the page of the rules.

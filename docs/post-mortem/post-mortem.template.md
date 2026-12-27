# Post-mortem of Midas

This answers the seven questions registered on 2026-11-07, before the record they apply to existed.
It uses the record from {{skill.first}} to {{skill.last}} and nothing after it. All orders were
simulated. Nothing here is investment advice.

This file is rendered by `scripts/post_mortem/report.py` from `post-mortem.template.md` and the
answers in `results/`. Do not edit it by hand: a test compares it with a fresh rendering.

In short: no agent showed skill, and only an enormous lead could have been seen. The benchmark of four
books had been wrong since the first day. Of the platform's {{incidents.incidents}} faults, {{incidents.six_weeks_or_more}} lasted six weeks or more. A check
caught {{incidents.by_detector.guard}} of them, and {{incidents.by_detector.alarm_unread}} others had set off an alarm, or been written down, and got no answer.

## 1. Did a book beat its benchmark, and chance?

Unknown, and the design could not have told us.

| Book | Return % | Lead over benchmark, published | Lead, converted | 95% interval | Smallest lead visible | Coin flips beaten % |
|---|---:|---:|---:|---:|---:|---:|
{{#skill.books}}
| {{book}} | {{return_pct|+1}} | {{lead_published_pp|+1}} | {{lead_pp|+1}} | {{vs_benchmark.low_pp|+0}} to {{vs_benchmark.high_pp|+0}} | {{vs_benchmark.visible_pp|0}} | {{@coinflip_spread.books.beaten_share_pct|1}} |
{{/}}

Leads are in percentage points over {{skill.weeks|1}} weeks, on weekly blocks. "Smallest lead visible" is what a
one-sided test at 95% would catch four times in five.

- {{skill.ahead_of_benchmark}} books finished ahead of their benchmark, {{skill.ahead_of_coinflip}} ahead of the published coin flip, {{skill.ahead_of_both}} ahead of both. No interval against the benchmark excludes zero.
- Against the published coin flip, two weekly intervals taken alone exclude zero: {{skill.books_whose_coinflip_interval_excludes_zero|list}}. Taken as two among ten, see below.
- A finer test sets aside what each book's usual exposure to its market explains. The smallest visible leads fall to between {{skill.market_adjusted.smallest_visible_pp|0}} and {{skill.market_adjusted.largest_visible_pp|0}} points. The best book is then {{skill.market_adjusted.best_book.book}} ({{skill.books[book=steady-eddie-usd].market_adjusted.lead_pp|+0}} points, t = {{skill.books[book=steady-eddie-usd].market_adjusted.t|1}}); among ten books chance alone does as well with probability {{skill.market_adjusted.best_book.familywise_as_good_p|2}} (or stands out as much in either direction, {{skill.market_adjusted.best_book.familywise_p|2}}). An independent check asked for this test.
- The mean of the ten final leads is {{skill.mean_lead_pp|+1}} points. Added up block by block, without compounding, the desk as a whole is at {{skill.desk.vs_benchmark.lead_pp|+1}} points, between {{skill.desk.vs_benchmark.low_pp|+0}} and {{skill.desk.vs_benchmark.high_pp|+0}}.
- Taking ten books and looking at the most extreme has a price. Against the benchmark, chance alone produces a book this extreme with probability {{skill.best_book.familywise_p|2}}; against the coin flip, {{skill.best_book_vs_coinflip.familywise_p|2}}. The book is {{skill.best_book_vs_coinflip.book}} both times, and it is a loser.
- Split at 2026-09-23 (new model) and at 2026-10-12 (web research): t of the change {{skill.desk.splits.2026-09-23.t_of_change|1}} and {{skill.desk.splits.2026-10-12.t_of_change|1}}. No change is detectable, which is not evidence that there was none.
- One coin flip per book was a poor control. Over {{coinflip_spread.tosses|0}} tosses, the published flip of sharp-shooter-eur did better than {{coinflip_spread.books[book=sharp-shooter-eur].published_toss_rank_pct|1}}% of the others and that of satoshi better than only {{coinflip_spread.books[book=satoshi].published_toss_rank_pct|1}}%.
- satoshi beat every toss and leads its benchmark by {{skill.books[book=satoshi].lead_pp|+0}} points. Being partly in cash, day by day, is worth {{skill.books[book=satoshi].cash_effect_pp|+0}}: the lead comes from when it held cash, not from what it bought. Holding cash was its decision. One falling market cannot say whether it was a good one or a lucky one.

**The benchmark was never converted.** VGK and URTH are priced in dollars; four books are kept in euros. The dollar
gained {{skill.dollar_vs_euro_pct|1}}%. World goes from {{skill.books[book=world].lead_published_pp|+1}} to {{skill.books[book=world].lead_pp|+1}}. The code accepted
the difference on 2026-04-25 as "de minimis", in a comment that also calls the ratio currency-invariant; nobody measured it again. The changelog entry of
2026-10-05 repeats it ("each is a single ticker's price ratio, which no currency changes") and needs a correction. For World this is one ruler among several:
its mandate names a euro-hedged index, which would probably sit nearer the published figure. That was not computed.

The same file is the market reference of Gate C. From {{euro_reference.start}}, the world index returned
{{euro_reference.window_as_published.market_return_pct|+1}}% as published and {{euro_reference.window_in_euros.market_return_pct|+1}}% in euros. The outcome entry explains
{{euro_reference.window_as_published.exposure_leg_pp|+1}} points of the Manager's {{euro_reference.manager_minus_baseline_pp|+1}} point gap by its exposure to that market; in euros it is
{{euro_reference.window_in_euros.exposure_leg_pp|+1}}. Most of the gap is then unexplained. The verdict does not move: it rests on the number of fills.

## 2. What design could have answered?

Answered by the gate, in its own entry and its own scripts (`power.py`, `design_power.py`). One input deserves a second look: tracking
errors computed against an unconverted benchmark.

## 3. Which mandates could express a view at a measurable scale?

None in this window. A book needed an information ratio of {{mandates.ir_visible|1}} to be seen.

| Book | Orders | Fills | Sessions with an order % | Invested % | Tracking error, points a year | Years to see 5 points a year |
|---|---:|---:|---:|---:|---:|---:|
{{#mandates.books}}
| {{book}} | {{orders|0}} | {{fills|0}} | {{sessions_with_order_pct|0}} | {{invested_pct|0}} | {{tracking_error_pp|1}} | {{years_to_see_5pp|0}} |
{{/}}

- The short horizon of monsieur-forex is misleading. The book moved {{mandates.books[book=monsieur-forex].tracking_error_pp|1}} points a year against its benchmark, so five points a year were out of its reach. {{mandates.forex.euro_first_fills}} of its fills were in euro-first pairs, which could neither gain nor lose.
- {{mandates.own_cancels_pct}}% of the {{mandates.orders|0}} orders were cancelled by the book that wrote them.

## 4. What went wrong, and who caught it?

`incidents.csv` holds one row per fault or change, read by hand, each with a quotation the script checks word for word. All
{{incidents.changelog_entries}} changelog entries are covered: {{incidents.incidents}} faults and {{incidents.changes}} changes.

- By cause: missed or late runs {{incidents.by_class.schedule}}, data {{incidents.by_class.data}}, arithmetic {{incidents.by_class.calculation}}, code {{incidents.by_class.code}}, instructions {{incidents.by_class.instruction}}, design {{incidents.by_class.design}}, process {{incidents.by_class.process}}.
- By discovery: an automatic guard {{incidents.by_detector.guard}}, an alarm or a written warning that nobody had read {{incidents.by_detector.alarm_unread}}, a deliberate review {{incidents.by_detector.review}}, chance {{incidents.by_detector.chance}}, this post-mortem {{incidents.by_detector.post_mortem}}, not recorded {{incidents.by_detector.unrecorded}}.
- Life: {{incidents.within_two_weeks}} faults lasted two weeks or less, {{incidents.six_weeks_or_more}} six weeks or more, none in between. The median ({{incidents.median_days|0}} days) falls in that gap and moves a lot if rows are merged or left out; do not lean on it. {{incidents.present_early}} faults were there by {{incidents.present_by}}.
- {{incidents.incidents_that_moved_rows}} faults changed published rows, {{incidents.published_rows_moved|0}} times in all (a row can change more than once).
- Still there at the cut-off: {{incidents.still_open_at_the_end|list}}.
- Weekdays without a session: {{incidents.sessions_lost|list}}. One was skipped on purpose (2026-08-06). Never disclosed: {{incidents.sessions_lost_not_disclosed|list}}.
- The sessions filed {{incidents.session_concerns.filed}} reports of their own concerns; {{incidents.session_concerns.open_without_answer}} were open and unanswered on {{incidents.session_concerns.read_on}}.

The causes, the discoverers and what counts as one fault are one reader's judgement. An alarm counts as unanswered when nothing in the record replies to it; somebody may have seen it. The day a fault began is often inferred from the first record it affected.

## 5. How well did the agents reason?

**Figures.** {{reasoning.all.judged|0}} prices, costs and sizes stated in rationales were compared with the ledger. {{reasoning.all.wrong}} are wrong
({{reasoning.all.wrong_pct|2}}%, between {{reasoning.all.wrong_low_pct|1}} and {{reasoning.all.wrong_high_pct|1}}), of which {{reasoning.all.inherited}} repeat an error of the platform. This measures faithful copying and nothing more.
{{reasoning.fee.state_the_old_rate}} of {{reasoning.fee.crypto_orders_since_fees}} crypto orders state a fee the broker did not charge, because the persona files said so; {{reasoning.fee.state_the_charged_rate}} state the right one.

**Words.** Three Claude Sonnet readers coded all {{judgement.decisions|0}} decisions with `checklist.txt`; the author of these scripts, a Claude Opus session, read {{judgement.read_twice}} again.
Agreement on the {{judgement.agreement_on_random_sample.ground.of}} drawn at random: main reason {{judgement.agreement_on_random_sample.ground.pct|0}}%, exit {{judgement.agreement_on_random_sample.exit.pct|0}}%, outside figure {{judgement.agreement_on_random_sample.outside.pct|0}}%, loss {{judgement.agreement_on_random_sample.loss.pct|0}}%.
On {{judgement.loss_answers_upheld.of}} orders about a loss the agreement falls to {{judgement.loss_answers_upheld.pct|0}}%. All readers are models of one family, and the traders are too.

- Purchases rest on price movement in {{judgement.buy_ground.tape.pct|0}}% of cases, on book-keeping in {{judgement.buy_ground.book.pct|0}}%, on news in {{judgement.buy_ground.news.pct|0}}%, on the value of the company in {{judgement.buy_ground.value.pct|0}}%.
- After a loss, {{judgement.losses.owns.pct|0}}% call it their mistake, {{judgement.losses.rule.pct|0}}% cite a rule, {{judgement.losses.silent.n}} orders do not mention it and {{judgement.losses.excuse.n}} blame something else.
- {{judgement.conflicts.upheld}} decisions contradict themselves or the facts, out of {{judgement.conflicts.flagged}} flagged. {{judgement.conflicts.by_fault.platform}} of them because the platform had told the agent something false, {{judgement.conflicts.by_fault.agent}} by the agent's own doing.
- Among these: {{judgement.stops_sold_at_once|count}} protective orders written without their trigger, so the shares were sold at once ({{judgement.stops_sold_at_once|list}}).

Not answered: whether an agent's reasoning holds against its own earlier journal. Nobody read the journals side by side.

## 6. What did it cost?

- GitHub Actions: {{cost.actions.runs|0}} runs, {{cost.actions.failed_runs}} of them failed, {{cost.actions.hours}} hours, {{cost.actions.billed_usd|0}} dollars billed, {{cost.actions.at_public_rate_usd|0}} at the public rate.
- Prompts: about {{cost.prompts.median_tokens_per_session|0}} tokens in a median session, counted in {{cost.prompts.sessions_counted}} of {{cost.prompts.sessions}} sessions. The counter was broken before that.
- Work: {{cost.changes.by_kind.fix}} fixes for {{cost.changes.by_kind.feat}} features.
- Unknown: the owner's time ({{cost.unknown.owner_time}}); the models ({{cost.unknown.model_subscription}}); Cloud Run ({{cost.unknown.cloud_run}}).

## 7. What did readers learn?

Unknown. {{readers.visitors_that_week}} visitors in the week from {{readers.week_from}} to {{readers.week_to}}; visits were counted only from {{readers.visits_counted_since}}. {{readers.github_stars}} star on
GitHub, {{readers.github_forks}} forks. No measurement says what anyone learned.

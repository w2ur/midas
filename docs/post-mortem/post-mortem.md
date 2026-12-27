# Post-mortem of Midas

This answers the seven questions registered on 2026-11-07, before the record they apply to existed.
It uses the record from 2026-04-17 to 2026-12-16 and nothing after it. All orders were
simulated. Nothing here is investment advice.

This file is rendered by `scripts/post_mortem/report.py` from `post-mortem.template.md` and the
answers in `results/`. Do not edit it by hand: a test compares it with a fresh rendering.

In short: no agent showed skill, and only an enormous lead could have been seen. The benchmark of four
books had been wrong since the first day. Of the platform's 46 faults, 25 lasted six weeks or more. A check
caught 8 of them, and 8 others had set off an alarm, or been written down, and got no answer.

## 1. Did a book beat its benchmark, and chance?

Unknown, and the design could not have told us.

| Book | Return % | Lead over benchmark, published | Lead, converted | 95% interval | Smallest lead visible | Coin flips beaten % |
|---|---:|---:|---:|---:|---:|---:|
| steady-eddie-eur | +3.0 | +10.7 | +1.9 | −18 to +18 | 23 | 56.5 |
| steady-eddie-usd | +16.7 | +18.7 | +18.7 | −13 to +42 | 35 | 92.6 |
| sharp-shooter-eur | −11.8 | −4.1 | −12.9 | −38 to +5 | 27 | 4.6 |
| sharp-shooter-usd | +2.4 | +4.3 | +4.3 | −31 to +36 | 42 | 50.2 |
| yolo-sapiens-eur | −10.3 | −2.6 | −11.4 | −58 to +27 | 54 | 16.5 |
| yolo-sapiens-usd | −7.2 | −5.2 | −5.2 | −59 to +38 | 62 | 30.1 |
| world | +2.7 | +6.6 | −2.5 | −33 to +23 | 36 | 34.3 |
| goldfinger | −17.6 | +0.3 | +0.3 | −25 to +21 | 29 | 18.0 |
| satoshi | −3.7 | +33.6 | +33.6 | −16 to +78 | 60 | 100.0 |
| monsieur-forex | +0.6 | +0.6 | +0.6 | −1 to +2 | 2 | 0.1 |

Leads are in percentage points over 34.7 weeks, on weekly blocks. "Smallest lead visible" is what a
one-sided test at 95% would catch four times in five.

- 6 books finished ahead of their benchmark, 5 ahead of the published coin flip, 3 ahead of both. No interval against the benchmark excludes zero.
- Against the published coin flip, two weekly intervals taken alone exclude zero: sharp-shooter-eur, satoshi. Taken as two among ten, see below.
- A finer test sets aside what each book's usual exposure to its market explains. The smallest visible leads fall to between 15 and 49 points. The best book is then steady-eddie-usd (+15 points, t = 2.5); among ten books chance alone does as well with probability 0.07 (or stands out as much in either direction, 0.13). An independent check asked for this test.
- The mean of the ten final leads is +2.7 points. Added up block by block, without compounding, the desk as a whole is at −0.1 points, between −18 and +18.
- Taking ten books and looking at the most extreme has a price. Against the benchmark, chance alone produces a book this extreme with probability 0.69; against the coin flip, 0.14. The book is sharp-shooter-eur both times, and it is a loser.
- Split at 2026-09-23 (new model) and at 2026-10-12 (web research): t of the change 1.0 and 1.0. No change is detectable, which is not evidence that there was none.
- One coin flip per book was a poor control. Over 1,000 tosses, the published flip of sharp-shooter-eur did better than 94.5% of the others and that of satoshi better than only 3.0%.
- satoshi beat every toss and leads its benchmark by +34 points. Being partly in cash, day by day, is worth +40: the lead comes from when it held cash, not from what it bought. Holding cash was its decision. One falling market cannot say whether it was a good one or a lucky one.

**The benchmark was never converted.** VGK and URTH are priced in dollars; four books are kept in euros. The dollar
gained 9.5%. World goes from +6.6 to −2.5. The code accepted
the difference on 2026-04-25 as "de minimis", in a comment that also calls the ratio currency-invariant; nobody measured it again. The changelog entry of
2026-10-05 repeats it ("each is a single ticker's price ratio, which no currency changes") and needs a correction. For World this is one ruler among several:
its mandate names a euro-hedged index, which would probably sit nearer the published figure. That was not computed.

The same file is the market reference of Gate C. From 2026-06-16, the world index returned
−7.4% as published and −0.2% in euros. The outcome entry explains
−6.6 points of the Manager's −8.0 point gap by its exposure to that market; in euros it is
−1.8. Most of the gap is then unexplained. The verdict does not move: it rests on the number of fills.

## 2. What design could have answered?

Answered by the gate, in its own entry and its own scripts (`power.py`, `design_power.py`). One input deserves a second look: tracking
errors computed against an unconverted benchmark.

## 3. Which mandates could express a view at a measurable scale?

None in this window. A book needed an information ratio of 3.0 to be seen.

| Book | Orders | Fills | Sessions with an order % | Invested % | Tracking error, points a year | Years to see 5 points a year |
|---|---:|---:|---:|---:|---:|---:|
| steady-eddie-eur | 126 | 54 | 43 | 85 | 11.4 | 32 |
| steady-eddie-usd | 173 | 84 | 50 | 64 | 17.3 | 74 |
| sharp-shooter-eur | 224 | 71 | 70 | 46 | 13.5 | 45 |
| sharp-shooter-usd | 249 | 111 | 59 | 74 | 20.9 | 108 |
| yolo-sapiens-eur | 164 | 74 | 42 | 57 | 26.6 | 176 |
| yolo-sapiens-usd | 248 | 109 | 61 | 48 | 30.4 | 229 |
| world | 264 | 131 | 57 | 77 | 17.5 | 76 |
| goldfinger | 117 | 45 | 38 | 62 | 14.4 | 52 |
| satoshi | 109 | 46 | 32 | 65 | 29.5 | 216 |
| monsieur-forex | 183 | 36 | 57 | 23 | 0.8 | 0 |

- The short horizon of monsieur-forex is misleading. The book moved 0.8 points a year against its benchmark, so five points a year were out of its reach. 9 of its fills were in euro-first pairs, which could neither gain nor lose.
- 56% of the 1,857 orders were cancelled by the book that wrote them.

## 4. What went wrong, and who caught it?

`incidents.csv` holds one row per fault or change, read by hand, each with a quotation the script checks word for word. All
56 changelog entries are covered: 46 faults and 24 changes.

- By cause: missed or late runs 13, data 10, arithmetic 8, code 5, instructions 4, design 4, process 2.
- By discovery: an automatic guard 8, an alarm or a written warning that nobody had read 8, a deliberate review 10, chance 4, this post-mortem 1, not recorded 15.
- Life: 21 faults lasted two weeks or less, 25 six weeks or more, none in between. The median (56 days) falls in that gap and moves a lot if rows are merged or left out; do not lean on it. 19 faults were there by 2026-04-25.
- 8 faults changed published rows, 3,210 times in all (a row can change more than once).
- Still there at the cut-off: manager-exits-dropped, late-funds, crypto-fee-in-personas, benchmark-in-personas, benchmark-not-converted, concerns-unread.
- Weekdays without a session: 2026-07-22, 2026-07-31, 2026-08-06, 2026-09-09, 2026-10-02, 2026-10-05, 2026-10-06, 2026-11-24, 2026-11-27. One was skipped on purpose (2026-08-06). Never disclosed: 2026-07-22, 2026-07-31, 2026-11-24, 2026-11-27.
- The sessions filed 46 reports of their own concerns; 38 were open and unanswered on 2026-12-24.

The causes, the discoverers and what counts as one fault are one reader's judgement. An alarm counts as unanswered when nothing in the record replies to it; somebody may have seen it. The day a fault began is often inferred from the first record it affected.

## 5. How well did the agents reason?

**Figures.** 1,318 prices, costs and sizes stated in rationales were compared with the ledger. 9 are wrong
(0.68%, between 0.4 and 1.3), of which 5 repeat an error of the platform. This measures faithful copying and nothing more.
36 of 175 crypto orders state a fee the broker did not charge, because the persona files said so; 0 state the right one.

**Words.** Three Claude Sonnet readers coded all 1,981 decisions with `checklist.txt`; the author of these scripts, a Claude Opus session, read 153 again.
Agreement on the 60 drawn at random: main reason 90%, exit 97%, outside figure 100%, loss 97%.
On 30 orders about a loss the agreement falls to 77%. All readers are models of one family, and the traders are too.

- Purchases rest on price movement in 75% of cases, on book-keeping in 11%, on news in 8%, on the value of the company in 6%.
- After a loss, 66% call it their mistake, 28% cite a rule, 8 orders do not mention it and 3 blame something else.
- 59 decisions contradict themselves or the facts, out of 67 flagged. 14 of them because the platform had told the agent something false, 45 by the agent's own doing.
- Among these: 9 protective orders written without their trigger, so the shares were sold at once (2026-08-04_world_006, 2026-08-05_world_005, 2026-08-07_sharp-shooter-eur_003, 2026-08-07_sharp-shooter-usd_004, 2026-08-12_yolo-sapiens-usd_005, 2026-08-17_world_004, 2026-08-18_world_003, 2026-08-21_world_005, 2026-09-07_world_002).

Not answered: whether an agent's reasoning holds against its own earlier journal. Nobody read the journals side by side.

## 6. What did it cost?

- GitHub Actions: 4,014 runs, 386 of them failed, 260 hours, 0 dollars billed, 94 at the public rate.
- Prompts: about 140,126 tokens in a median session, counted in 54 of 165 sessions. The counter was broken before that.
- Work: 335 fixes for 209 features.
- Unknown: the owner's time (never logged; commits and prompts do not measure it); the models (the agents ran on a subscription shared with the owner's other work; no share was recorded); Cloud Run (the backtest service ran on a billing account whose export was not read).

## 7. What did readers learn?

Unknown. 127 visitors in the week from 2026-12-10 to 2026-12-17; visits were counted only from 2026-08-01. 1 star on
GitHub, 0 forks. No measurement says what anyone learned.

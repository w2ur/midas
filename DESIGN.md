# DESIGN.md — Midas

Season 2, the comic, chosen by the owner on 29 December 2026 out of three rendered homepages. The Season 1 archive (`/season-1` and every older page) keeps its own dark look, "After Hours", in `site/src/styles/global.css`: it is finished and is not redesigned.

## Read

Reading this as: an episodic comic for French and English visitors arriving from LinkedIn on a phone, knowing nothing, with a loud and funny language.

## Domain

- A duel between a talker and an object that never answers
- A speech bubble, a private thought, a printed insult
- A cash register, a safe, a pair of scales, a coin on its edge, a box with three arrows
- A forfeit: the loser's biography rewritten by the winner
- The pink financial newspaper that takes all of it seriously

## Colour world

Found in the subject: the black ink of a comic, the white of its page, the red helmet, the green jumper, the orange hood, the yellow hat, the khaki cap, the pink of the financial press.

| token | role | light | dark |
|---|---|---|---|
| `--g` | page ground | `#fff` | `#1b1e21` |
| `--t` | text on the ground | `#111` | `#eceff1` |
| `--p` | panel | `#fff` | `#d3d9dc` |
| `--l` | panel border | `#111` | `#000` |
| `--m` | secondary text, in panels only | `#474c50` | `#474c50` |

Colour belongs to the characters: the page has no accent. `#a3210f` says "refused" and nothing else. In the dark, panels stay lit, as a comic read under a lamp.

The Fictional Times: ground `#f7bfc8`, ink `#1f0d12`, secondary `#5a2f39`; in the dark `#23090f`, `#f7c9d0`, `#d197a2`.

`site/tests/season2.test.ts` holds these pairs to a contrast of 4.5.

Charts live in the newspaper only, the serious side of this world. Dark ink is always an AI character, blue (`#00616b`, in the dark `#3fa9b5`) always a machine; direction is shown by the side of the axis, never by a colour. One scale for charts side by side, zero always on it, the figures written above and the whole table one click away.

## Type

| role | family | why |
|---|---|---|
| comic, everything | Shantell Sans | drawn by hand, still readable in a long bubble |
| newspaper, everything | Schibsted Grotesk | made for a newspaper group |

Both are served by the site. Titles 800, text 500. The newspaper's titles are 900 and tight (−0.035em). Nothing under 14 px.

## Space & shape

Panels: 3 px border, square corners, 10 px apart on a phone, 14 px above 820 px, on a 12-column grid. Speech: 18 px radius with a tail. Thought: dashed border and two bubbles. A character stands on the bottom border of its panel.

The newspaper has rules between columns and no boxes, except the interview with a machine.

## Motion

None.

## Signature

The machines have no mouth and never get a bubble. The page says so once, in "And what do the machines say?".

## Drawings

`site/src/season2/figures.mjs` draws the whole cast: three moods per character (calm, leading, last or losing its duel) and one state per machine. `/cast/<id>-<mood>.svg` serves them. A mood follows the score, never an opinion. Nobody loses a tie.

## Refused defaults

- G1 — refused; white, because ink on paper is the subject
- A3 — refused; a heading says what happens in the panel
- B4 — refused; figures stand still
- B8 — refused; panel sizes follow what is said in them
- C16 — refused; no accent at all

## Differs from

| neighbour | axis |
|---|---|
| Season 1 archive (dark trading desk, amber) | ground, type family, structure |
| william-revah-paris (paper ground, serif, handwritten notes) | ground, structure: panels, not a page of prose |

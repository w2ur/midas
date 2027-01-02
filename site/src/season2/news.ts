/**
 * The Fictional Times: the financial press of this world. One edition per week judged.
 *
 * No AI writes it. Every sentence is a fixed one filled from the ledger, so the paper cannot
 * invent anything, and it takes itself very seriously, which is the joke. Several wordings
 * take turns from week to week.
 */
import { COMPANIES, DUELS, MACHINES, CHARACTERS, company, nameOf, type Both, type Lang } from "./people";
import { tally, winners, type Season, type Week } from "./data";
import { forced } from "./tell";
import { dayMonth, pct, price, reason, usd } from "./words";

export interface Story { title: string; text: string[]; /** followed by the chart of the week's fees */ fees?: true }
export interface Mover { name: string; change: number; owners: string[] }
export interface Edition { photo: { loser: string; sad: boolean; machine: string; caption: string }; headline: string; standfirst: string; lead: string[]; rows: { id: string; week: number; total: number; fees: number }[]; up: Mover[]; down: Mover[]; stories: Story[]; interview: Story; notices: string[] }

const list = (names: string[], l: Lang): string => names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} ${l === "fr" ? "et" : "and"} ${names.at(-1)}`;
const NUM: Record<Lang, string[]> = { fr: ["Aucune", "Une", "Deux", "Trois", "Quatre", "Cinq"], en: ["No", "One", "Two", "Three", "Four", "Five"] };

const QUESTIONS: { m: string; q: Both; a: Both }[] = [
  { m: "the-200", q: { en: "Are you afraid of missing a rise?", fr: "Craignez-vous de manquer une hausse ?" }, a: { en: "printed a blank receipt", fr: "a imprimé un ticket vierge" } },
  { m: "momentum-3", q: { en: "What is the secret of your method?", fr: "Quel est le secret de votre méthode ?" }, a: { en: "displayed three arrows pointing up", fr: "a affiché trois flèches vers le haut" } },
  { m: "buy-and-forget", q: { en: "What are your plans for the coming quarter?", fr: "Quels sont vos projets pour le trimestre ?" }, a: { en: "did not wake up", fr: "ne s’est pas réveillée" } },
  { m: "the-coin", q: { en: "How do you see the market?", fr: "Comment voyez-vous le marché ?" }, a: { en: "landed on its edge, which our analysts call prudent", fr: "est retombée sur la tranche, ce que nos analystes jugent prudent" } },
  { m: "equal-parts", q: { en: "Which of your holdings do you prefer?", fr: "Laquelle de vos lignes préférez-vous ?" }, a: { en: "gave each of them an equal share of an answer", fr: "a donné à chacune une part égale de réponse" } },
];

export function edition(season: Season, w: Week, l: Lang): Edition {
  if (!w.score) throw new Error(`week ${w.n} has no score yet`);
  const fr = l === "fr", say = (a: string, b: string) => (fr ? a : b), N = (id: string) => nameOf(id, l), k = w.n - 1;
  const score = w.score.week_score, total = w.score.season_score, won = winners(score, w.score.duels), n = tally(won), draws = 5 - n.ai - n.machines;
  const { first, last } = w.score.forfeit;
  const level = (place: string[] | undefined, who: string): string => {
    const others = (place ?? []).filter((c) => c !== who).map(N);
    return others.length ? say(`, à égalité avec ${list(others, l)}, que le règlement départage`, `, level with ${list(others, l)}, split by the rules`) : "";
  };
  const gaps = Object.entries(DUELS).map(([c, m]) => ({ c, m, gap: score[c] - score[m] })).sort((a, b) => a.gap - b.gap);
  const worst = gaps[0], best = gaps.at(-1)!;

  const headline = n.ai === n.machines ? say("Match nul entre la pensée et son absence", "Thought and its absence finish level")
    : n.ai === 0 ? say("Débâcle : aucune IA ne bat sa machine", "Rout: not one AI beats its machine")
    : n.machines === 0 ? say("Séisme : les machines n’ont rien gagné", "Shock: the machines won nothing")
    : n.machines > n.ai ? say(`${NUM.fr[n.machines]} IA ${n.machines === 1 ? "battue" : "battues"} par des machines sans cervelle`, `${NUM.en[n.machines]} ${n.machines === 1 ? "AI" : "AIs"} beaten by brainless machines`)
    : say(`L’intelligence l’emporte, ${n.ai}\u00a0à\u00a0${n.machines}. Les experts vérifient`, `Intelligence wins ${n.ai} to ${n.machines}. Experts are checking`);
  const beaten = won[worst.c] === worst.m;
  const standfirst = [
    n.ai === 0 ? "" : n.ai < n.machines ? say(`${N(best.c)} sauve l’honneur contre ${N(best.m)}.`, `${N(best.c)} saves face against ${N(best.m)}.`)
      : say(`${N(best.c)} domine ${N(best.m)}, qui ne s’est pas plainte.`, `${N(best.c)} dominates ${N(best.m)}, which filed no complaint.`),
    !beaten ? "" : n.ai > 0 ? say(`${N(worst.c)} s’incline devant ${N(worst.m)}, qui n’a pas fêté l’événement.`, `${N(worst.c)} loses to ${N(worst.m)}, which held no celebration.`)
      : say(`${N(worst.c)} subit la plus lourde défaite, devant ${N(worst.m)}, qui n’a pas fêté l’événement.`, `${N(worst.c)} suffers the heaviest defeat, to ${N(worst.m)}, which held no celebration.`),
    n.ai + n.machines === 0 ? say("Cinq duels, aucun vainqueur.", "Five duels, no winner.") : "",
  ].filter(Boolean).join(" ");

  const fills = w.acts.filter((a) => a.kind === "fill"), bought = fills.filter((a) => a.side === "BUY" && !DUELS_BY_MACHINE.has(a.account));
  const lead = [
    say(`Des sept personnages, ${N(first)} finit la semaine en tête, à ${pct(score[first], l)}${level(w.score.first, first)}. ${N(last)} ferme la marche, à ${pct(score[last], l)}${level(w.score.last, last)}${w.bio?.status === "published" ? ", et perd le droit d’écrire sa propre biographie" : ""}.`, `Of the seven characters, ${N(first)} ends the week in front, at ${pct(score[first], l)}${level(w.score.first, first)}. ${N(last)} brings up the rear at ${pct(score[last], l)}${level(w.score.last, last)}${w.bio?.status === "published" ? ", and loses the right to write its own biography" : ""}.`),
    worst.gap < 0 ? say(`L’écart le plus cruel sépare ${N(worst.c)} de ${N(worst.m)} : ${pct(score[worst.c], l)} contre ${pct(score[worst.m], l)}.`, `The cruellest gap lies between ${N(worst.c)} and ${N(worst.m)}: ${pct(score[worst.c], l)} against ${pct(score[worst.m], l)}.`) : "",
    draws > 0 ? say(`${draws === 1 ? "Un duel finit" : `${draws} duels finissent`} à égalité.`, `${draws === 1 ? "One duel ends" : `${draws} duels end`} level.`) : "",
  ].filter(Boolean);

  const rows = [...CHARACTERS, ...MACHINES].map((id) => ({ id, week: score[id], total: total[id], fees: w.fees[id] ?? 0 })).sort((a, b) => b.week - a.week);

  // The market of this world: its 69 names, from the closes the ledger saved.
  const owners = (t: string) => Object.entries(w.board?.holdings ?? {}).filter(([a, h]) => !DUELS_BY_MACHINE.has(a) && h.some((x) => x.ticker === t)).map(([a]) => N(a));
  const moves: Mover[] = movers(w).map((m) => ({ name: company(m.t, l), change: m.change, owners: owners(m.t) }));

  const stories: Story[] = [];
  const paid = [...CHARACTERS, ...MACHINES].map((id) => ({ id, fee: w.fees[id] ?? 0 })).sort((a, b) => b.fee - a.fee), sum = paid.reduce((s, x) => s + x.fee, 0);
  if (sum > 0) stories.push({
    fees: true,
    title: say(["Les frais, seul secteur en croissance", "Les frais ne connaissent pas la crise", "Les frais se portent bien, merci"][k % 3], ["Fees, the only growing industry", "Fees know no crisis", "Fees are doing well, thank you"][k % 3]),
    text: [say(`Les douze participants ont versé ${usd(sum, l, 2)} de frais cette semaine. ${N(paid[0].id)} en a payé ${usd(paid[0].fee, l, 2)} à lui seul. ${paid.at(-1)!.fee === 0 ? `${list(paid.filter((x) => x.fee === 0).map((x) => N(x.id)), l)} n’${paid.filter((x) => x.fee === 0).length > 1 ? "ont" : "a"} rien payé, faute d’avoir rien acheté ni vendu.` : "La Pince a été prévenue."}`, `The twelve players paid ${usd(sum, l, 2)} in fees this week. ${N(paid[0].id)} alone paid ${usd(paid[0].fee, l, 2)}. ${paid.at(-1)!.fee === 0 ? `${list(paid.filter((x) => x.fee === 0).map((x) => N(x.id)), l)} paid nothing, having bought and sold nothing.` : "The Penny-Pincher has been informed."}`)],
  });
  const falls = fills.filter(forced).sort((a, b) => (a.gain ?? 0) - (b.gain ?? 0));
  if (falls.length) stories.push({
    title: say(falls.length === 1 ? "Une vente d’office" : `${NUM.fr[falls.length] ?? falls.length} ventes d’office`, falls.length === 1 ? "One forced sale" : `${NUM.en[falls.length] ?? falls.length} forced sales`),
    text: [falls.map((a) => say(`${N(a.account)} : ${company(a.ticker!, l)}, vendu à ${price(a.price!, l)} (${pct(a.gain ?? 0, l)}).`, `${N(a.account)}: ${company(a.ticker!, l)}, sold at ${price(a.price!, l)} (${pct(a.gain ?? 0, l)}).`)).join(" "), say("Tout titre acheté est revendu automatiquement si son prix tombe trop bas. C’est la règle, et la seule chose ici qui agisse sans discuter, avec les machines.", "Every purchase is sold automatically if its price falls too low. That is the rule, and, machines aside, the only thing here that acts without arguing.")],
  });
  if (bought.length) {
    const big = [...bought].sort((a, b) => b.amount! - a.amount!)[0];
    stories.push({
      title: say(["Le pari de la semaine", "L’achat de la semaine", "La folie de la semaine"][k % 3], ["Bet of the week", "Purchase of the week", "Folly of the week"][k % 3]),
      text: [say(`${usd(Math.round(big.amount!), l)} sur ${company(big.ticker!, l)}, signé ${N(big.account)}. Aucune IA n’a misé plus gros en un seul achat.`, `${usd(Math.round(big.amount!), l)} on ${company(big.ticker!, l)}, signed ${N(big.account)}. No AI bet more on a single purchase.`)],
    });
  }
  const same = (a: { account: string; ticker?: string; reason?: string }) => `${a.account} ${a.ticker} ${a.reason}`;
  const every = w.acts.filter((a) => a.kind === "refuse"), refused = every.filter((a, i) => every.findIndex((b) => same(a) === same(b)) === i);
  const times = (a: (typeof every)[number]) => { const x = every.filter((b) => same(a) === same(b)).length; return x < 2 ? "" : x === 2 ? say(", deux fois", ", twice") : say(`, ${x} fois`, `, ${x} times`); };
  if (refused.length) stories.push({
    title: say(["La commission de discipline a siégé", "Le guichet reste fermé", "Refusé, tampon à l’appui"][k % 3], ["The disciplinary committee met", "The counter stays closed", "Refused, and stamped"][k % 3]),
    text: refused.slice(0, 4).map((a) => say(`${N(a.account)}${a.ticker ? `, pour ${company(a.ticker, l)}` : ""}${times(a)} : ${reason(a.reason, l)}.`, `${N(a.account)}${a.ticker ? `, over ${company(a.ticker, l)}` : ""}${times(a)}: ${reason(a.reason, l)}.`)),
  });

  const turn = QUESTIONS[k % QUESTIONS.length];
  const interview = {
    title: say(`Notre grand entretien : ${N(turn.m)}`, `The big interview: ${N(turn.m)}`),
    text: [say(`« ${turn.q.fr} » À cette question, la machine ${turn.a.fr}. Sa semaine : ${pct(score[turn.m], l)}. Nous la remercions de sa disponibilité.`, `“${turn.q.en}” To this question, the machine ${turn.a.en}. Its week: ${pct(score[turn.m], l)}. We thank it for its time.`)],
  };

  const notices: string[] = [];
  for (const s of w.sessions) {
    if (s.status === "missed") notices.push(say(`Séance du ${dayMonth(s.day, l)} manquée : ${reason(s.why, l)}.`, `Session of ${dayMonth(s.day, l)} missed: ${reason(s.why, l)}.`));
    for (const [c, x] of Object.entries(s.characters)) if (x.status === "absent") notices.push(say(`${N(c)} était absent : ${reason(x.why, l)}.`, `${N(c)} was absent: ${reason(x.why, l)}.`));
    for (const p of s.posts) if (p.status === "removed") notices.push(say(`Un message de ${N(p.by)} n’a pas paru : ${reason(p.why, l)}.`, `A message by ${N(p.by)} was not printed: ${reason(p.why, l)}.`));
  }
  for (const f of season.freezes) if (f.week === w.n) notices.push(say(`${company(f.ticker, l)} : prix gelé, en cours de vérification.`, `${company(f.ticker, l)}: price frozen while it is checked.`));
  const photo = { loser: worst.c, sad: beaten, machine: worst.m, caption: say(`${N(worst.c)} et ${N(worst.m)}, vendredi, après la clôture. L’un des deux a refusé de commenter. L’autre ne sait pas parler.`, `${N(worst.c)} and ${N(worst.m)} on Friday, after the close. One declined to comment. The other cannot speak.`) };
  return { photo, headline, standfirst, lead, rows, up: moves.filter((m) => m.change > 0).slice(0, 5), down: moves.filter((m) => m.change < 0).slice(-5).reverse(), stories, interview, notices };
}
const DUELS_BY_MACHINE = new Set(MACHINES);
/** Every name of the lists, by its change over the week. A split in the week is left out. */
export function movers(w: Week): { t: string; change: number }[] {
  return Object.keys(COMPANIES).filter((t) => !w.divided.includes(t) && w.closes.before[t] && w.closes.after[t])
    .map((t) => ({ t, change: Math.round((w.closes.after[t] / w.closes.before[t] - 1) * 1e4) / 100 }))
    .sort((a, b) => b.change - a.change);
}

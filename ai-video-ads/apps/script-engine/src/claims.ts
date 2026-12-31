// The claims firewall. Plain rules, no model: the same storyboard always gets the same answer.
import { TIMES, type Product, type Storyboard } from "./schemas.ts";

const VERBS = /\b(cur(?:e|es|ed|ing)|treat(?:s|ed|ing|ments?)?|prevent(?:s|ed|ing|ion|ive)?|heal(?:s|ed|ing)?|diagnos(?:e|es|ed|ing|is|tic)|mitigat(?:e|es|ed|ing|ion)|remed(?:y|ies)|eradicat(?:e|es|ed|ing)|reliev(?:e|es|ed|ing)|relief|revers(?:e|es|ed|ing))\b/gi;
const DISEASES = /\b(insomnia|depress(?:ion|ed)|anxiety|arthritis|diabet(?:es|ic)|hypertension|high blood pressure|alzheimer(?:'?s)?|dementia|cancers?|obes(?:e|ity)|adhd|infections?|covid(?:-19)?|flu|inflammation|chronic pain|migraines?|osteoporosis|asthma|heart disease|stroke|sleep disorders?|restless legs?)\b/gi;
// Claims that need proof we do not hold for any product.
const UNPROVEN = /\b(clinically (?:proven|tested)|doctor[- ]recommended|guarantee[ds]?|miracle|instant(?:ly)?|(?:better|superior|greater|higher|faster|more) absor\w+|absorbs? (?:better|faster|more)|best|safest|#1|number one|risk[- ]free|no side effects|\d+ ?% off|discount|free shipping)\b/gi;
export const WORDS_PER_SECOND = 3;

const plain = (s: string) => s.toLowerCase().replace(/[^a-z0-9.% ]+/g, " ").replace(/\s+/g, " ").trim();

/** Every number a viewer sees or hears must be a fact from the product record. */
function facts(p: Product): Set<string> {
  const { formMg, nutrientMg } = p.ingredient;
  return new Set([formMg, nutrientMg, p.capsules, 1, (p.priceCents / 100).toFixed(2)].map(String));
}

/** Check the product record itself: a claim has to be a part of the source it names. */
export function checkProduct(p: Product): string[] {
  return p.approvedClaims.flatMap((c) => {
    const source = p.evidence.find((e) => e.id === c.evidenceId);
    if (!source) return [`Claim "${c.id}" names evidence that is not on file.`];
    return plain(source.quote).includes(plain(c.text)) ? [] : [`Claim "${c.id}" is not in the words of ${source.label}.`];
  });
}

export function checkStoryboard(board: Storyboard, p: Product): string[] {
  const out: string[] = checkProduct(p);
  if (board.scenes.length !== 4) return [...out, `There must be 4 scenes, not ${board.scenes.length}.`];
  const known = facts(p);
  board.scenes.forEach((s, i) => {
    const at = `Scene ${i + 1}`;
    if (s.sceneNumber !== i + 1) out.push(`${at} is numbered ${s.sceneNumber}.`);
    const lines = [s.voiceover, ...(i === 3 ? [board.phoneCallToAction] : [])];
    const all = [...lines, s.headline, s.subheadline].join(" . ");
    for (const [rule, name] of [[VERBS, "a treatment word"], [DISEASES, "a disease"], [UNPROVEN, "a claim we can't prove"]] as const)
      for (const hit of new Set((all.match(rule) ?? []).map((x) => x.toLowerCase()))) out.push(`${at} uses ${name}: "${hit}".`);
    for (const n of new Set(all.replace(/(\d),(?=\d{3})/g, "$1").match(/\d+(?:\.\d+)?/g) ?? []))
      if (!known.has(n)) out.push(`${at} says ${n}, which is not in the product record.`);

    const said = plain(all);
    for (const id of s.claimIds) {
      const claim = p.approvedClaims.find((c) => c.id === id);
      if (!claim) out.push(`${at} uses "${id}", which is not an approved claim.`);
      else if (!said.includes(plain(claim.text))) out.push(`${at} rewords the approved claim "${claim.text}".`);
      else if (s.evidenceId !== claim.evidenceId) out.push(`${at} states a claim without showing its source.`);
    }
    // Words that say what a product does to a body belong only to an approved claim.
    const rest = p.approvedClaims.filter((c) => s.claimIds.includes(c.id)).reduce((t, c) => t.replaceAll(plain(c.text), " "), said);
    const loose = rest.match(/\b(supports?|promotes?|helps?|maintains?|boosts?|improves?|enhances?|optimizes?|restores?|strengthens?|calms?|relax\w*|sleep\w*|energy|recover\w*)\b/);
    if (loose) out.push(`${at} makes a health claim that is not on the approved list: "${loose[0]}".`);
    if (s.evidenceId && !p.evidence.some((e) => e.id === s.evidenceId)) out.push(`${at} cites "${s.evidenceId}", which is not on file.`);

    const [from, to] = TIMES[i]!;
    for (const line of lines) {
      const words = line.trim().split(/\s+/).length;
      if (words > (to - from) * WORDS_PER_SECOND) out.push(`${at} has ${words} words for ${to - from} seconds.`);
    }
    if (s.headline.length > 34) out.push(`${at}: the headline is longer than 34 characters.`);
    if (s.subheadline.length > 90) out.push(`${at}: the subheadline is longer than 90 characters.`);
  });
  if (/^(hey|hi|hello)\b/i.test(board.scenes[0]!.voiceover)) out.push("Scene 1 opens with a greeting.");
  if (!board.scenes[1]!.evidenceId) out.push("Scene 2 shows no evidence.");
  if (!board.scenes[2]!.claimIds.length) out.push("Scene 3 states no approved benefit.");
  return out;
}

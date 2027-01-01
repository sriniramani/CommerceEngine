// fdaFtcGuard: what a product page may not say. Plain rules, no model, run on every page before it
// is saved and again before a person's approval counts.
import type { Claim, EnhancedProductPage } from "../schemas/enhanced-page.ts";
import type { Sku } from "../schemas/sku.ts";

export const DSHEA = "These statements have not been evaluated by the Food and Drug Administration. This product is not intended to diagnose, treat, cure, or prevent any disease.";

const RULES: [RegExp, string][] = [
  [/\b(cur(?:e|es|ed|ing)|treat(?:s|ed|ing|ments?)?|prevent(?:s|ed|ing|ion|ive)?|heal(?:s|ed|ing)?|diagnos\w+|mitigat\w+|remed(?:y|ies)|eradicat\w+|reliev(?:e|es|ed|ing)|relief|revers(?:e|es|ed|ing)|alleviat\w+|fight(?:s|ing)?|combat(?:s|ing)?)\b/gi, "a treatment word"],
  [/\b(insomnia|sleep disorders?|depress(?:ion|ed)|anxiety|arthrit\w+|osteoarthrit\w+|diabet\w+|hypertension|high blood pressure|high cholesterol|alzheimer\S*|dementia|parkinson\S*|cancers?|tumou?rs?|obes(?:e|ity)|adhd|autism|infections?|covid\S*|flu|influenza|(?:common )?colds|inflammation|chronic pain|migraines?|osteoporosis|asthma|allerg(?:y|ies)|eczema|heart (?:disease|attack|failure)|strokes?|an[ae]?emia|gout|lupus|hepatitis|(?:kidney|liver) disease|ibs|irritable bowel|diseases?|illness(?:es)?|virus(?:es)?)\b/gi, "a disease"],
  [/\b(clinically (?:proven|tested)|doctor[- ]recommended|fda[- ](?:approved|certified|cleared)|guarantee[ds]?|miracle|instant(?:ly)?|best|safest|number one|risk[- ]free|no side effects?|completely safe|100% safe|replaces? (?:your|a) (?:medicine|medication|prescription)|\d+ ?% off|free shipping)\b|#1\b/gi, "a claim we can't prove"],
];

const plain = (s: string) => s.replace(/[’‘]/g, "'").normalize("NFKC");

/** Every problem in a text. `names` are product names and the like, which aren't claims. */
export function fdaFtcGuard(text: string, names: string[] = []): { rule: string; words: string }[] {
  let t = plain(text);
  for (const n of names) if (n) t = t.replaceAll(plain(n), " ");
  return RULES.flatMap(([rule, name]) => [...new Set((t.match(rule) ?? []).map((w) => w.toLowerCase()))].map((words) => ({ rule: name, words })));
}

export interface Change { where: string; text: string; why: string; action: "removed" | "rewritten" }

/** Take out every line that breaks a rule. The headline can't be missing, so it gets the product's name. */
export function guardPage(page: EnhancedProductPage, sku: Sku): { page: EnhancedProductPage; changes: Change[] } {
  const names = [sku.title, sku.brand, ...sku.ingredients.map((i) => i.name)];
  const changes: Change[] = [];
  const bad = (where: string, text: string, action: Change["action"] = "removed"): boolean => {
    const hits = fdaFtcGuard(text, names);
    if (hits.length) changes.push({ where, text, action, why: hits.map((h) => `${h.rule}: "${h.words}"`).join(", ") });
    return hits.length > 0;
  };
  const keep = (where: string, list: Claim[]) => list.filter((c) => !bad(where, c.text));
  const h = page.hero;
  return {
    changes,
    page: {
      ...page,
      hero: {
        headline: bad("Headline", h.headline, "rewritten") ? sku.title : h.headline,
        subheadline: bad("Line under the headline", h.subheadline, "rewritten") ? sku.size : h.subheadline,
        whyBuy: keep("Why buy", h.whyBuy), keyBenefits: keep("Benefits", h.keyBenefits),
        howYouWin: keep("How you win", h.howYouWin), trustBadges: keep("Badges", h.trustBadges),
      },
      facts: { ...page.facts, rows: page.facts.rows.map((r) => (r.note && bad(`Note on ${r.name}`, r.note.text) ? { ...r, note: null } : r)) },
      timeline: page.timeline.filter((t) => !bad("Timeline", t.text)),
      stack: { pairs: keep("Goes with", page.stack.pairs), cautions: page.stack.cautions },
      faq: page.faq.filter((f) => !bad("Questions", `${f.question} ${f.answer}`)),
    },
  };
}

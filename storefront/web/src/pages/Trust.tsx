import { Out } from "../ui";

const CHECKS = [
  ["Recalls", "A product an FDA recall may cover is never shown."],
  ["Daily limits", "We add up one serving of each item in your cart and compare it with the adult daily limit."],
  ["The same thing twice", "Two products with the same herb, hormone or medicine are flagged."],
  ["Your medicines", "We compare each ingredient with NIH warnings and the iDISK interaction list."],
  ["Medicines we don't know", "We say so, and ask you to see a pharmacist. We don't guess."],
  ["Children and pregnancy", "We don't suggest products. Please ask a doctor."],
] as const;
const PICKS = [
  ["Lowest cost", "The least money for each serving, worked out from the label."],
  ["Best rated", "The highest rating with at least 20 reviews. More reviews count for more."],
  ["Contents tested", "The label carries a USP Verified or NSF Contents Certified seal. If none does, we tell you."],
] as const;
const Table = ({ rows }: { rows: readonly (readonly [string, string])[] }) => <dl className="mt-4 divide-y divide-line border-y border-line">{rows.map(([t, d]) => <div key={t} className="grid gap-x-8 gap-y-1 py-4 sm:grid-cols-[13rem_1fr]"><dt className="font-semibold">{t}</dt><dd>{d}</dd></div>)}</dl>;

export default function Trust() {
  return (
    <div className="wrap max-w-4xl space-y-12 py-10">
      <header><h1 className="text-[clamp(2.4rem,5vw,3.8rem)] text-navy">Fixed rules choose. No one can pay for a place.</h1><p className="mt-4 text-lg text-soft">There are no sponsored results here. The same question gets the same picks.</p></header>
      <section><h2 className="text-3xl">What we check</h2><Table rows={CHECKS} /><p className="mt-4">These checks can miss things. They can't count your food, or amounts a label leaves out.</p></section>
      <section><h2 className="text-3xl">How we pick</h2><Table rows={PICKS} /></section>
      <section><h2 className="text-3xl">Where the facts come from</h2><ul className="mt-4 list-disc space-y-2 pl-5"><li>Labels: <Out href="https://dsld.od.nih.gov/">NIH Dietary Supplement Label Database</Out></li><li>What ingredients do: <Out href="https://ods.od.nih.gov/">NIH Office of Dietary Supplements</Out>, <Out href="https://medlineplus.gov/">MedlinePlus</Out> and <Out href="https://www.nccih.nih.gov/">NCCIH</Out></li><li>Recalls and warnings: <Out href="https://www.fda.gov/">FDA</Out></li><li>FSA and HSA rules: <Out href="https://www.irs.gov/">IRS</Out></li><li>Prices, photos and ratings: each brand's own shop page, read on the date shown on the product</li><li>Medicines and health items: the HealthSpring 2026 OTC catalog</li></ul></section>
      <section><h2 className="text-3xl">Your privacy</h2><ul className="mt-4 list-disc space-y-2 pl-5"><li>Your health notes stay in this browser tab, and go when you close it.</li><li>We send them to our own server only to check products, and don't store them.</li><li>When you talk, our own server turns the sound into text, and doesn't keep it.</li><li>To match a need such as “restless nights”, the words of your search may go to OpenAI. Your health notes don't.</li></ul></section>
    </div>
  );
}

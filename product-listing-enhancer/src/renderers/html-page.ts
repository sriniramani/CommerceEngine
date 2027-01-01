// One product page as one HTML file with its pictures beside it. Tailwind runs here, at build time,
// so the page loads no scripts or styles from anywhere else.
import { readFileSync } from "node:fs";
import { createRequire, stripTypeScriptTypes } from "node:module";
import { compile, optimize } from "@tailwindcss/node";
import { Scanner } from "@tailwindcss/oxide";
import { APP } from "../config.ts";
import type { Claim, EnhancedProductPage } from "../schemas/enhanced-page.ts";
import { servingUnit, type Goal, type Sku } from "../schemas/sku.ts";
import { dollars, servingsText } from "../services/gemini-content.ts";
import type { DoseFacts } from "../services/dosage-engine.ts";
import { jsonLd } from "./jsonld.ts";

export const FONT = createRequire(import.meta.url).resolve("@fontsource-variable/inter/files/inter-latin-wght-normal.woff2");

const esc = (s: string) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
/** JSON that is safe inside a script element. */
const json = (v: unknown) => JSON.stringify(v).replace(/[<>&\u2028\u2029]/g, (c) => `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`);
const browserCode = (file: string) => stripTypeScriptTypes(readFileSync(new URL(file, import.meta.url), "utf8")).replace(/^export /gm, "").replace(/^import .*$/gm, "").replaceAll("</", "<\\/");

const CSS = `@layer theme, base, components, utilities;
@import "tailwindcss/theme.css" layer(theme);
@import "tailwindcss/preflight.css" layer(base);
@import "tailwindcss/utilities.css" layer(utilities) source(none);
@font-face { font-family: Inter; src: url(inter.woff2) format("woff2"); font-weight: 100 900; font-display: swap; }
@theme { --font-sans: Inter, system-ui, "Segoe UI", sans-serif; --color-ink: #15211a; --color-dim: #55645b; --color-line: #dbe3dc; --color-brand: #1f4a33; --color-soft: #eef4ee; --color-alert: #a5300f; }
@layer base { :focus-visible { outline: 3px solid #5fa777; outline-offset: 2px; } [hidden] { display: none !important; } h1, h2, h3 { text-wrap: balance; } html { scroll-behavior: smooth; } @media (prefers-reduced-motion: reduce) { html { scroll-behavior: auto; } } }`;

export const GOAL_LABELS: Record<Goal, string> = { general_wellness: "General wellness", targeted_support: "Targeted support", recovery: "Recovery", performance: "Performance" };
export const goalsFor = (sku: Sku): Goal[] => (sku.weightRule ? ["general_wellness", "performance", "recovery"] : ["general_wellness", "targeted_support"]);
export const doseFacts = (sku: Sku): DoseFacts => ({
  priceCents: sku.priceCents, servingsPerContainer: sku.servingsPerContainer, servingRules: sku.servingRules, weightRule: sku.weightRule,
  limits: sku.limits, forChildren: sku.forChildren, blocked: sku.blocked, askFirst: sku.askFirst, unit: servingUnit(sku.servingSize),
});

export async function htmlPage(p: EnhancedProductPage, sku: Sku): Promise<string> {
  const no = new Map(p.sources.map((s, i) => [s.id, i + 1]));
  const ref = (id: string | null) => (id && no.has(id) ? `<a class="ml-1 whitespace-nowrap text-sm font-semibold text-brand underline underline-offset-2" href="#source-${no.get(id)}" aria-label="Source ${no.get(id)}">[${no.get(id)}]</a>` : "");
  const bullets = (title: string, rows: Claim[]) => (rows.length ? `<div><h2 class="text-xl font-semibold tracking-tight">${title}</h2><ul class="mt-4 space-y-3">${rows.map((c) => `<li class="flex gap-3"><span aria-hidden="true" class="mt-2.5 size-1.5 shrink-0 rounded-full bg-brand"></span><span>${esc(c.text)}${ref(c.sourceId)}</span></li>`).join("")}</ul></div>` : "");
  const calculator = p.kind === "supplement" && !!sku.servingRules && !sku.forChildren;
  const field = "mt-1 block h-12 w-full rounded-lg border border-[#93a398] bg-white px-3 text-base";
  const hero = p.images[0]!;

  const facts = `<table class="w-full text-left"><caption class="pb-3 text-left text-dim">${[p.facts.servingSize && `Serving size: ${esc(p.facts.servingSize)}`, p.facts.servingsPerContainer && `${servingsText(p.facts.servingsPerContainer)} servings in the package`].filter(Boolean).join(" · ")}</caption>
    <thead><tr class="border-b-2 border-ink"><th scope="col" class="py-2 pr-4 font-semibold">Ingredient</th><th scope="col" class="py-2 pr-4 font-semibold">One serving</th><th scope="col" class="py-2 font-semibold">Daily value</th></tr></thead>
    <tbody>${p.facts.rows.map((r) => `<tr class="border-b border-line align-top"><th scope="row" class="py-3 pr-4 font-medium">${esc(r.name)}${r.note ? `<p class="mt-1 text-sm font-normal text-dim">${esc(r.note.text)}${ref(r.note.sourceId)}</p>` : ""}</th><td class="py-3 pr-4 tabular-nums">${esc(r.amount)}</td><td class="py-3 tabular-nums">${esc(r.dailyValue) || "Not set"}</td></tr>`).join("")}</tbody></table>
    ${p.facts.otherIngredients ? `<p class="mt-4 text-dim">Other ingredients: ${esc(p.facts.otherIngredients)}</p>` : ""}`;
  const timeline = `${p.directions ? `<p class="mb-6 max-w-prose text-lg">${esc(p.directions)}</p>` : ""}<dl class="grid gap-6 md:grid-cols-3">${p.timeline.map((t) => `<div class="border-t-2 border-brand pt-3"><dt class="font-semibold">${esc(t.when)}</dt><dd class="mt-1">${esc(t.text)}${ref(t.sourceId)}</dd></div>`).join("")}</dl>`;
  const compare = `<div class="overflow-x-auto" tabindex="0" role="region" aria-label="Comparison table"><table class="w-full min-w-[640px] text-left"><thead><tr class="border-b-2 border-ink align-bottom"><td class="w-44"></td>${p.comparison.columns.map((c, i) => `<th scope="col" class="p-3 font-semibold ${i ? "" : "bg-soft"}">${esc(c)}${i ? "" : '<span class="block text-sm font-normal text-dim">This product</span>'}</th>`).join("")}</tr></thead><tbody>${p.comparison.rows.map((r) => `<tr class="border-b border-line align-top"><th scope="row" class="py-3 pr-3 font-medium">${esc(r.label)}</th>${r.cells.map((c, i) => `<td class="p-3 tabular-nums ${i ? "" : "bg-soft"}">${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
    <p class="mt-3 text-sm text-dim">Labels and store prices we hold. Prices change.</p>`;
  const stack = `<div class="grid gap-8 md:grid-cols-2">${p.stack.pairs.length ? bullets("Goes well with", p.stack.pairs) : '<div><h2 class="text-xl font-semibold tracking-tight">Goes well with</h2><p class="mt-4">We found no sourced reason to take it with something else.</p></div>'}${bullets("Ask first", p.stack.cautions)}</div>`;
  const tabs = [
    p.facts.rows.length && { id: "inside", name: "What's inside", body: facts },
    { id: "use", name: "How to use it", body: timeline },
    p.comparison.columns.length > 1 && { id: "compare", name: "Compare", body: compare },
    p.kind === "supplement" && { id: "together", name: "Take together", body: stack },
  ].filter((t) => !!t);

  const body = `<div class="mx-auto max-w-6xl px-4 pb-20 sm:px-6">
  ${p.simulated ? '<p class="mt-4 rounded-lg bg-[#fdf0d2] px-4 py-3 font-medium text-[#5c4000]">Sample product. It does not exist and is not for sale.</p>' : ""}
  <main>
  <section class="grid gap-8 pt-6 md:grid-cols-2 md:gap-14 md:pt-12">
    <div><div class="overflow-hidden rounded-2xl bg-soft"><img id="picture" src="${hero.file.replace(".png", ".webp")}" alt="${esc(hero.alt)}" width="${hero.width}" height="${hero.height}" class="aspect-square w-full object-cover"></div>
      <div class="mt-3 grid grid-cols-3 gap-3">${p.images.map((i, n) => `<button type="button" data-picture="${i.file.replace(".png", ".webp")}" aria-pressed="${n === 0}" class="overflow-hidden rounded-xl border-2 border-transparent aria-pressed:border-brand"><img src="${i.file.replace(".png", ".webp")}" alt="${esc(i.alt)}" width="${i.width}" height="${i.height}" loading="lazy" class="aspect-square w-full object-cover"></button>`).join("")}</div></div>
    <div class="self-center">
      ${p.brand ? `<p class="text-dim">${esc(p.brand)}</p>` : ""}
      <h1 class="mt-1 text-3xl font-bold tracking-tight sm:text-4xl">${esc(p.hero.headline.replace(/(\d) (?=(?:mg|mcg|g|IU|ct)\b)/g, "$1\u00a0"))}</h1>
      ${p.hero.subheadline ? `<p class="mt-4 text-lg text-dim">${esc(p.hero.subheadline)}</p>` : ""}
      <p class="mt-6 text-3xl font-semibold tabular-nums">${dollars(p.price.cents)}${p.price.perServingCents ? `<span class="ml-3 text-base font-normal text-dim">${dollars(p.price.perServingCents)} a serving</span>` : ""}</p>
      <p class="mt-1 text-sm text-dim">Price from ${esc(p.price.source || "the product record")}</p>
      <a href="${calculator ? "#order-for-you" : "#details"}" class="mt-6 flex h-13 w-full items-center justify-center rounded-xl bg-brand px-6 text-lg font-semibold text-white hover:bg-[#163726] sm:w-auto sm:max-w-sm">${calculator ? "Work out my order" : "See the details"}</a>
      ${p.hero.trustBadges.length ? `<ul class="mt-6 flex flex-wrap gap-x-5 gap-y-2 text-sm font-medium">${p.hero.trustBadges.map((b) => `<li>✓ ${esc(b.text)}, says the label${ref(b.sourceId)}</li>`).join("")}</ul>` : ""}
    </div>
  </section>
  <section class="mt-14 grid gap-10 border-t border-line pt-10 md:grid-cols-3">${bullets("Why buy it", p.hero.whyBuy)}${bullets("Key benefits", p.hero.keyBenefits)}${bullets("How you win", p.hero.howYouWin)}</section>
  ${calculator ? `<section id="order-for-you" class="mt-16 rounded-3xl bg-soft p-5 sm:p-10">
    <h2 class="text-2xl font-bold tracking-tight sm:text-3xl">How much, and how many to order</h2>
    <p class="mt-2 max-w-prose text-dim">Never more than the label or the adult daily limit. Your answers stay on this page.</p>
    <div class="mt-8 grid gap-8 lg:grid-cols-2">
      <form id="calculator" class="grid content-start gap-5 sm:grid-cols-2" novalidate>
        <label class="font-medium">Age<input class="${field}" name="age" type="number" inputmode="numeric" min="0" max="120" autocomplete="off"></label>
        <div><label class="font-medium" for="weight">Weight</label><div class="mt-1 flex gap-2"><input id="weight" class="${field} mt-0! min-w-0" name="weight" type="number" inputmode="decimal" min="1" autocomplete="off"><select name="weightUnit" aria-label="Weight unit" class="h-12 rounded-lg border border-[#93a398] bg-white px-2"><option value="lbs">lb</option><option value="kg">kg</option></select></div></div>
        <label class="font-medium">Goal<select class="${field}" name="goal">${goalsFor(sku).map((g) => `<option value="${g}">${GOAL_LABELS[g]}</option>`).join("")}</select></label>
        <label class="font-medium">Days a week<select class="${field}" name="days">${[7, 6, 5, 4, 3, 2, 1].map((d) => `<option value="${d}">${d === 7 ? "Every day" : d}</option>`).join("")}</select></label>
        <fieldset class="sm:col-span-2"><legend class="font-medium">How long should it last?</legend><div class="mt-1 grid grid-cols-3 gap-2">${[30, 60, 90].map((d) => `<label class="flex h-12 cursor-pointer items-center justify-center rounded-lg border border-[#93a398] bg-white font-medium has-checked:border-brand has-checked:bg-brand has-checked:text-white has-focus-visible:outline-3 has-focus-visible:outline-offset-2 has-focus-visible:outline-[#5fa777]"><input class="sr-only" type="radio" name="horizon" value="${d}"${d === 30 ? " checked" : ""}>${d} days</label>`).join("")}</div></fieldset>
        <fieldset class="space-y-1 sm:col-span-2"><legend class="mb-1 font-medium">Is any of this true for you?</legend>${[["pregnant", "I am pregnant or nursing"], ["medicine", "I take prescription medicine"], ["condition", "I have a health condition"]].map(([n, t]) => `<label class="flex min-h-11 items-center gap-3"><input type="checkbox" name="${n}" class="size-5 accent-brand">${t}</label>`).join("")}</fieldset>
      </form>
      <div class="rounded-2xl bg-white p-6 sm:p-8" aria-live="polite">
        <p id="empty" class="text-lg text-dim">Enter your age and weight to see your amount.</p>
        <div id="result" class="group" hidden>
          <p id="message" class="text-2xl font-bold tracking-tight group-data-[status=ask_first]:text-alert group-data-[status=not_for_you]:text-alert"></p>
          <ul id="flags" class="mt-4 space-y-1 rounded-lg bg-[#fbe9e3] px-4 py-3 font-medium text-alert"></ul>
          <div id="order"><p class="mt-6 border-t border-line pt-6 text-lg">Order <strong id="units" class="text-4xl font-bold tabular-nums"></strong></p>
            <dl class="mt-4 grid grid-cols-3 gap-4"><div><dt class="text-sm text-dim">Total</dt><dd id="total" class="text-lg font-semibold tabular-nums"></dd></div><div><dt class="text-sm text-dim">One serving</dt><dd id="each" class="text-lg font-semibold tabular-nums"></dd></div><div><dt class="text-sm text-dim">Lasts about</dt><dd id="lasts" class="text-lg font-semibold tabular-nums"></dd></div></dl>
            <p id="tip" class="mt-4"></p></div>
          <ul id="reasons" class="mt-6 space-y-2 border-t border-line pt-4 text-dim"></ul>
        </div>
        <p class="mt-6 text-sm text-dim">Not medical advice. If you are pregnant or nursing, take medicine or have a health condition, ask a doctor or pharmacist first.</p>
      </div>
    </div></section>` : p.kind === "supplement" ? `<section id="order-for-you" class="mt-16 rounded-3xl bg-soft p-6 sm:p-10"><h2 class="text-2xl font-bold tracking-tight">How much to take</h2><p class="mt-2 max-w-prose">${sku.forChildren ? "This product is for children. Ask a pediatrician or pharmacist for the amount." : "The label doesn't give one clear daily amount, so we don't work one out. Follow the package, or ask a pharmacist."}</p></section>` : ""}
  <section id="details" class="mt-16">
    <div role="tablist" aria-label="Product details" class="flex gap-6 overflow-x-auto border-b border-line">${tabs.map((t) => `<button type="button" role="tab" id="tab-${t.id}" aria-controls="panel-${t.id}" class="h-12 shrink-0 border-b-2 border-transparent font-medium text-dim aria-selected:border-brand aria-selected:text-ink">${t.name}</button>`).join("")}</div>
    ${tabs.map((t) => `<div role="tabpanel" id="panel-${t.id}" aria-labelledby="tab-${t.id}" class="pt-8">${t.body}</div>`).join("")}
  </section>
  ${p.warnings.length ? `<section class="mt-16 rounded-2xl border-2 border-alert p-6"><h2 class="text-xl font-semibold text-alert">Warnings</h2>${p.warnings.map((w) => `<p class="mt-3">${esc(w)}</p>`).join("")}</section>` : ""}
  <section class="mt-16 max-w-3xl"><h2 class="text-2xl font-bold tracking-tight">Questions</h2><div class="mt-4">${p.faq.map((f) => `<details class="border-b border-line"><summary class="cursor-pointer py-4 text-lg font-medium">${esc(f.question)}</summary><p class="pb-5">${esc(f.answer)}${ref(f.sourceId)}</p></details>`).join("")}</div></section>
  <section class="mt-16 max-w-3xl"><h2 class="text-2xl font-bold tracking-tight">Sources</h2><ol class="mt-4 list-decimal space-y-3 pl-5">${p.sources.map((s, i) => `<li id="source-${i + 1}">${s.url ? `<a class="font-medium text-brand underline underline-offset-2" href="${esc(s.url)}" rel="noopener">${esc(s.label)}</a>` : esc(s.label)}${s.quote ? `<p class="mt-1 text-dim">“${esc(s.quote)}”</p>` : ""}</li>`).join("")}</ol></section>
  </main>
  <footer class="mt-16 space-y-2 border-t border-line pt-6 text-sm text-dim">${p.disclaimers.map((d) => `<p>${esc(d)}</p>`).join("")}</footer>
</div>`;

  const compiler = await compile(CSS, { base: APP, onDependency() {} });
  const css = optimize(compiler.build(new Scanner({}).scanFiles([{ content: body, extension: "html" }])), { minify: true }).code;
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(p.hero.headline)}</title>
<meta name="description" content="${esc(p.hero.subheadline || p.title)}">
<meta property="og:title" content="${esc(p.hero.headline)}"><meta property="og:type" content="product"><meta property="og:image" content="${hero.file}">
<style>${css}</style>
<script type="application/ld+json">${json(jsonLd(p))}</script>
</head>
<body class="bg-white font-sans text-base leading-relaxed text-ink antialiased">
${body}
<script type="module">
const FACTS = ${json(doseFacts(sku))};
${browserCode("../services/dosage-engine.ts")}
${browserCode("./widget.ts")}
</script>
</body>
</html>
`;
}

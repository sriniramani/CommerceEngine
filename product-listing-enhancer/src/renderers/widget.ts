// Runs in the shopper's browser: the order calculator, the picture gallery and the tabs.
// html-page.ts puts dosage-engine.ts in front of this file, so `calculate` is that same code.
import type { DoseFacts, Shopper, calculate as Calculate } from "../services/dosage-engine.ts";

declare const calculate: typeof Calculate;
declare const FACTS: DoseFacts;

const $ = <T extends HTMLElement>(s: string) => document.querySelector<T>(s)!;
const $$ = <T extends HTMLElement>(s: string) => [...document.querySelectorAll<T>(s)];
const usd = (cents: number) => `$${(cents / 100).toFixed(2)}`;

for (const b of $$<HTMLButtonElement>("[data-picture]")) b.addEventListener("click", () => {
  const big = $<HTMLImageElement>("#picture"), small = b.querySelector("img")!;
  big.src = b.dataset.picture!; big.alt = small.alt; big.style.objectPosition = "center";
  for (const o of $$("[data-picture]")) o.setAttribute("aria-pressed", String(o === b));
});

const tabs = $$<HTMLButtonElement>("[role=tab]");
function open(tab: HTMLButtonElement, focus = false) {
  for (const t of tabs) {
    const on = t === tab;
    t.setAttribute("aria-selected", String(on)); t.tabIndex = on ? 0 : -1;
    document.getElementById(t.getAttribute("aria-controls")!)!.hidden = !on;
  }
  if (focus) tab.focus();
}
tabs.forEach((t, i) => {
  t.addEventListener("click", () => open(t));
  t.addEventListener("keydown", (e) => {
    const to = { ArrowRight: i + 1, ArrowLeft: i - 1 }[e.key];
    if (to !== undefined) open(tabs[(to + tabs.length) % tabs.length]!, true);
  });
});
if (tabs[0]) open(tabs[0]);

const form = document.querySelector<HTMLFormElement>("#calculator");
if (form) {
  const show = (id: string, text: string) => { const el = $(id); el.textContent = text; el.hidden = !text; };
  const list = (id: string, rows: string[]) => { const el = $(id); el.replaceChildren(...rows.map((r) => Object.assign(document.createElement("li"), { textContent: r }))); el.hidden = !rows.length; };
  const update = () => {
    const d = new FormData(form), age = Number(d.get("age")), weight = Number(d.get("weight"));
    const ready = d.get("age") !== "" && weight > 0;
    $("#empty").hidden = ready; $("#result").hidden = !ready;
    if (!ready) return;
    const shopper: Shopper = {
      age, weight, weightUnit: d.get("weightUnit") as "lbs" | "kg", goal: d.get("goal") as Shopper["goal"],
      frequencyDaysPerWeek: Number(d.get("days")), supplyHorizonDays: Number(d.get("horizon")),
      pregnantOrNursing: d.has("pregnant"), takesMedicine: d.has("medicine"), hasCondition: d.has("condition"),
    };
    const r = calculate(FACTS, shopper), o = r.order;
    $("#result").dataset.status = r.status;
    show("#message", r.message); list("#flags", r.redFlags); list("#reasons", r.reasons);
    $("#order").hidden = !o;
    if (o) {
      show("#units", String(o.unitsToOrder)); show("#total", usd(o.totalCents)); show("#each", usd(o.costPerServingCents));
      show("#lasts", `${o.daysOfSupply} days`); show("#tip", o.tip);
    }
  };
  form.addEventListener("input", update);
  form.addEventListener("submit", (e) => e.preventDefault());
  update();
}

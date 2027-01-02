import { type FormEvent, useState } from "react";
import { api } from "../lib";
import { Button, Choice, Field, Notice, card, input } from "../ui";

interface Serving {
  food: string;
  serving: string;
}
interface PlanMade {
  status: "ok" | "refer" | "emergency" | "blocked";
  text: string;
  who: string;
  watch: {
    key: string;
    name: string;
    amount: string;
    why: string;
    quote: string;
    page: number;
    foods: string[];
    where: string;
  }[];
  day: Serving[];
  fish_day: Serving[];
  cover: { key: string; nutrient: string; amount: string; share: number; share_fish: number | null }[];
  low: string[];
  tips: string[];
  options: {
    sku: string;
    title: string;
    nutrient: string;
    amount: string;
    price: string;
    monthly_cents: number;
    product_url: string;
    label_warning: string;
    california_warning: string;
  }[];
  monthly_cost: string;
  left_out: string[];
  ask: string[];
  notice: string;
}

const DIETS = { everything: "Everything", vegetarian: "Vegetarian", vegan: "Vegan" };
const GOALS = {
  bones: "Bones",
  immune: "Immune function",
  digestion: "Regular digestion",
  training: "Hard training",
};
const link = "font-medium text-emerald-800 underline underline-offset-4";

function Lines({ title, rows }: { title: string; rows: string[] }) {
  if (!rows.length) return null;
  return (
    <section>
      <h3 className="font-semibold">{title}</h3>
      <ul className="mt-3 list-disc space-y-1 pl-5 text-sm leading-6">
        {rows.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
    </section>
  );
}

function Day({ title, rows }: { title: string; rows: Serving[] }) {
  return (
    <section className={`${card} p-4`}>
      <h3 className="font-semibold">{title}</h3>
      <ul className="mt-2 space-y-1 text-sm leading-6">
        {rows.map((s) => (
          <li key={s.food} className="flex justify-between gap-4">
            <span>{s.food}</span>
            <span className="text-slate-600">{s.serving}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Made({ plan }: { plan: PlanMade }) {
  if (plan.status !== "ok")
    return <Notice tone={plan.status === "emergency" ? "stop" : "warn"}>{plan.text}</Notice>;
  return (
    <>
      <Notice tone="info">{plan.text}</Notice>
      {plan.watch.length > 0 && (
        <section>
          <h3 className="font-semibold">What to watch</h3>
          <ul className="mt-3 grid gap-3 sm:grid-cols-2">
            {plan.watch.map((w) => (
              <li key={w.key} className={`${card} p-4 text-sm leading-6`}>
                <p className="font-medium">
                  {w.name}
                  {w.amount && <span className="font-normal text-slate-600">, {w.amount} a day</span>}
                </p>
                <p>{w.why}.</p>
                {w.foods.length > 0 ? <p>Foods: {w.foods.join(", ")}.</p> : w.where && <q>{w.where}</q>}
                <details className="mt-1 text-slate-700">
                  <summary className="cursor-pointer">The book, page {w.page}</summary>
                  <q>{w.quote}</q>
                </details>
              </li>
            ))}
          </ul>
        </section>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Day title="A sample day" rows={plan.day} />
        {plan.fish_day.length > 0 && <Day title="With fish, twice a week" rows={plan.fish_day} />}
      </div>
      <section>
        <h3 className="font-semibold">{plan.fish_day.length ? "What the sample days give" : "What the sample day gives"}</h3>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="text-slate-600">
              <tr>
                <th className="py-1 pr-4 font-medium">Nutrient</th>
                <th className="py-1 pr-4 font-medium">Daily amount</th>
                <th className="py-1 pr-4 font-medium">{plan.fish_day.length ? "Without fish" : "Share"}</th>
                {plan.fish_day.length > 0 && <th className="py-1 font-medium">With fish</th>}
              </tr>
            </thead>
            <tbody>
              {plan.cover.map((c) => (
                <tr key={c.key} className="border-t border-slate-200">
                  <td className="py-1.5 pr-4">{c.nutrient}</td>
                  <td className="py-1.5 pr-4">{c.amount}</td>
                  <td className="py-1.5 pr-4">{c.share}%</td>
                  {plan.fish_day.length > 0 && <td className="py-1.5">{c.share_fish}%</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <Lines title={`${plan.fish_day.length ? "Both days are" : "This day is"} low in these. Foods that add more`} rows={plan.low} />
      <Lines title="Eat them together, or apart" rows={plan.tips} />
      {plan.options.length > 0 && (
        <section>
          <h3 className="font-semibold">Supplements that could fill a gap, {plan.monthly_cost} a month</h3>
          <ul className="mt-3 grid gap-3 sm:grid-cols-2">
            {plan.options.map((o) => (
              <li key={o.sku} className={`${card} p-4 text-sm leading-6`}>
                <p className="font-medium">{o.nutrient}</p>
                <a className={link} href={o.product_url} target="_blank" rel="noopener">
                  {o.title}
                </a>
                <p className="text-slate-600">
                  {o.amount} a serving. {o.price}, ${(o.monthly_cents / 100).toFixed(2)} a month.
                </p>
                {o.label_warning && <p>Label warning: {o.label_warning}</p>}
                {o.california_warning && (
                  <p className="text-rose-800">California: {o.california_warning}</p>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      <Lines title="Left out" rows={plan.left_out} />
      <Lines title="Ask first" rows={plan.ask} />
      <p className="text-sm text-slate-600">{plan.notice}</p>
    </>
  );
}

/** A food-first plan. What the member told us about medicines and allergies is added on the server. */
export default function Plan() {
  const [age, setAge] = useState("");
  const [sex, setSex] = useState<"woman" | "man">();
  const [diet, setDiet] = useState<keyof typeof DIETS>("everything");
  const [goals, setGoals] = useState<string[]>([]);
  const [budget, setBudget] = useState("");
  const [plan, setPlan] = useState<PlanMade>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function build(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    setPlan(undefined);
    try {
      const monthly_budget = budget ? Number(budget) : null;
      const body = { age: Number(age), sex, diet, goals, monthly_budget };
      setPlan(await api<PlanMade>("POST", "/api/supplements/plan", body));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <form className="space-y-5" onSubmit={build}>
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Age" hint="Plans are for adults of 19 or older.">
            <input
              className={input}
              type="number"
              min={19}
              max={120}
              required
              value={age}
              onChange={(e) => setAge(e.target.value)}
            />
          </Field>
          <Field label="Supplement budget a month" hint="In dollars. Leave it empty for no limit.">
            <input
              className={input}
              type="number"
              min={0}
              max={1000}
              value={budget}
              onChange={(e) => setBudget(e.target.value)}
            />
          </Field>
        </div>
        <div role="radiogroup" aria-label="Daily amounts for" className="flex flex-wrap items-center gap-2">
          <span className="w-full sm:w-36 text-sm font-medium">Daily amounts for</span>
          {(["woman", "man"] as const).map((s) => (
            <Choice key={s} selected={sex === s} onClick={() => setSex(s)}>
              {s === "woman" ? "A woman" : "A man"}
            </Choice>
          ))}
        </div>
        <div role="radiogroup" aria-label="What you eat" className="flex flex-wrap items-center gap-2">
          <span className="w-full sm:w-36 text-sm font-medium">What you eat</span>
          {Object.entries(DIETS).map(([k, name]) => (
            <Choice key={k} selected={diet === k} onClick={() => setDiet(k as keyof typeof DIETS)}>
              {name}
            </Choice>
          ))}
        </div>
        <div role="group" aria-label="Goals" className="flex flex-wrap items-center gap-2">
          <span className="w-full sm:w-36 text-sm font-medium">Goals, if any</span>
          {Object.entries(GOALS).map(([k, name]) => (
            <Choice
              key={k}
              multiple
              selected={goals.includes(k)}
              onClick={() => setGoals(goals.includes(k) ? goals.filter((g) => g !== k) : [...goals, k])}
            >
              {name}
            </Choice>
          ))}
        </div>
        <Button type="submit" disabled={busy || !age || !sex}>
          {busy ? "Building" : "Build my plan"}
        </Button>
      </form>
      <div aria-live="polite" className="space-y-6">
        {error && <Notice tone="stop">{error}</Notice>}
        {plan && <Made plan={plan} />}
      </div>
    </>
  );
}

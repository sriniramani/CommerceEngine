import { ArrowLeft, ArrowRight, X } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { type Intake, type Session, type SkillResult, api } from "../lib";
import { Button, Choice, Field, Notice, input } from "../ui";

const CONDITIONS = ["kidney disease", "liver disease", "high blood pressure", "bleeding disorder"];
const SELF_CHECK = [
  "Am I sick?",
  "Am I having trouble clearing my ears at ground level?",
  "Do I feel bad enough that I keep thinking about how I feel?",
  "Are others asking me if I am ok?",
  "Do I feel good enough to fly ONLY if I take medication?",
  "Am I getting worse?",
];
const TITLES = [
  "Who is this for?",
  "Do any of these apply?",
  "Any allergies?",
  "What do you need help with?",
  "Will you be flying an aircraft?",
  "Which plan do you have?",
];

function Group({ label, children }: { label: string; children: ReactNode }) {
  return (
    <fieldset>
      <legend className="text-sm font-medium text-slate-800">{label}</legend>
      <div className="mt-3 flex flex-wrap gap-3">{children}</div>
    </fieldset>
  );
}

function AllergyPicker({
  value,
  onChange,
}: {
  value: string[] | null;
  onChange: (value: string[] | null) => void;
}) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<{ name: string; unii: string | null; also: string[] }[]>([]);

  useEffect(() => {
    if (text.trim().length < 2) {
      setFound([]);
      return;
    }
    let stale = false;
    const timer = setTimeout(() => {
      api<typeof found>("GET", `/api/ingredients?q=${encodeURIComponent(text.trim())}`).then(
        (rows) => !stale && setFound(rows),
        () => !stale && setFound([]),
      );
    }, 200);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [text]);

  function add(name: string) {
    const clean = name.trim().toLowerCase();
    if (clean && !value?.includes(clean)) onChange([...(value ?? []), clean]);
    setText("");
  }

  return (
    <div className="space-y-5">
      <Choice selected={value?.length === 0} onClick={() => onChange(value?.length === 0 ? null : [])}>
        No allergies
      </Choice>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          add(found[0]?.name ?? text);
        }}
      >
        <Field label="Add an ingredient or brand" hint="For example aspirin, latex or Benadryl">
          <input
            className={input}
            value={text}
            onChange={(e) => setText(e.target.value)}
            autoComplete="off"
          />
        </Field>
      </form>
      {text.trim().length > 1 && (
        <ul className="max-h-64 divide-y divide-slate-100 overflow-auto rounded-xl border border-slate-200">
          {found.map((f) => (
            <li key={f.name}>
              <button
                type="button"
                onClick={() => add(f.name)}
                className="flex min-h-11 w-full items-center justify-between gap-4 px-4 py-2 text-left text-sm hover:bg-slate-50"
              >
                <span>
                  {f.name}
                  {f.also.length > 0 && (
                    <span className="text-slate-600"> ({f.also.join(", ")})</span>
                  )}
                </span>
                <span className="shrink-0 text-xs text-slate-600">
                  {f.unii ? `UNII ${f.unii}` : "No FDA code"}
                </span>
              </button>
            </li>
          ))}
          {!found.some((f) => f.name === text.trim().toLowerCase()) && (
            <li>
              <button
                type="button"
                onClick={() => add(text)}
                className="min-h-11 w-full px-4 py-2 text-left text-sm hover:bg-slate-50"
              >
                Add “{text.trim()}” as written
              </button>
            </li>
          )}
        </ul>
      )}
      {!!value?.length && (
        <ul className="flex flex-wrap gap-2">
          {value.map((name) => (
            <li key={name}>
              <button
                type="button"
                onClick={() => {
                  const left = value.filter((v) => v !== name);
                  onChange(left.length ? left : null);
                }}
                aria-label={`Remove ${name}`}
                className="inline-flex min-h-11 items-center gap-2 rounded-full bg-slate-800 px-4 text-sm font-medium text-white hover:bg-slate-700"
              >
                {name}
                <X aria-hidden className="size-4" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default function Questions({
  session,
  onChange,
  onDone,
}: {
  session: Session;
  onChange: (session: Session) => void;
  onDone: () => void;
}) {
  const [step, setStep] = useState(0);
  const [form, setForm] = useState<Intake>(session.intake);
  const [allowance, setAllowance] = useState(session.intake.allowance?.toString() ?? "");
  const [screening, setScreening] = useState<SkillResult>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const moved = useRef(false);

  useEffect(() => {
    if (moved.current) heading.current?.focus();
    moved.current = true;
  }, [step]);

  const set = (change: Partial<Intake>) => setForm((f) => ({ ...f, ...change }));
  const flying = form.is_pilot === true;
  const amount = allowance.trim() === "" ? null : Number(allowance);
  const ready = [
    form.age_group !== null,
    true,
    form.allergies !== null,
    form.problem.trim().length > 1 && form.medications !== null,
    form.is_pilot === false || (flying && form.self_check.length === 6),
    amount === null || (Number.isFinite(amount) && amount >= 0 && amount <= 5000),
  ][step];

  async function next() {
    setBusy(true);
    setError("");
    try {
      const saved = await api<{ session: Session; screening: SkillResult }>(
        "PUT",
        "/api/session/intake",
        { ...form, allowance: amount, self_check: flying ? form.self_check : [] },
      );
      onChange(saved.session);
      setScreening(saved.screening);
      if (saved.screening.data.emergency) return;
      if (step === 5) onDone();
      else setStep(step + 1);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-2xl py-8">
      <div
        role="progressbar"
        aria-label="Questions answered"
        aria-valuemin={1}
        aria-valuemax={6}
        aria-valuenow={step + 1}
        className="h-1.5 rounded-full bg-slate-200"
      >
        <div
          className="h-full rounded-full bg-emerald-600 transition-[width]"
          style={{ width: `${((step + 1) / 6) * 100}%` }}
        />
      </div>
      <p className="mt-3 text-sm text-slate-600">Question {step + 1} of 6</p>
      <h1
        ref={heading}
        tabIndex={-1}
        className="mt-2 text-2xl font-semibold tracking-tight outline-none sm:text-3xl"
      >
        {TITLES[step]}
      </h1>

      <div className="mt-8 space-y-8">
        {step === 0 && (
          <>
            <Group label="Age">
              {(
                [
                  ["under_18", "Under 18"],
                  ["18_to_64", "18 to 64"],
                  ["65_plus", "65 or older"],
                ] as const
              ).map(([key, label]) => (
                <Choice
                  key={key}
                  selected={form.age_group === key}
                  onClick={() => set({ age_group: key })}
                >
                  {label}
                </Choice>
              ))}
            </Group>
            <Group label="Pregnant?">
              <Choice selected={!form.pregnant} onClick={() => set({ pregnant: false })}>
                No
              </Choice>
              <Choice selected={form.pregnant} onClick={() => set({ pregnant: true })}>
                Yes
              </Choice>
            </Group>
            <Group label="Do you live in California?">
              <Choice selected={form.in_california} onClick={() => set({ in_california: true })}>
                Yes
              </Choice>
              <Choice selected={!form.in_california} onClick={() => set({ in_california: false })}>
                No
              </Choice>
            </Group>
          </>
        )}
        {step === 1 && (
          <Group label="Choose all that apply, or continue if none do.">
            {CONDITIONS.map((name) => (
              <Choice
                key={name}
                multiple
                selected={form.conditions.includes(name)}
                onClick={() =>
                  set({
                    conditions: form.conditions.includes(name)
                      ? form.conditions.filter((c) => c !== name)
                      : [...form.conditions, name],
                  })
                }
              >
                {name[0].toUpperCase() + name.slice(1)}
              </Choice>
            ))}
          </Group>
        )}
        {step === 2 && (
          <AllergyPicker value={form.allergies} onChange={(allergies) => set({ allergies })} />
        )}
        {step === 3 && (
          <>
            <Field label="Problem" hint="A few words, such as back pain or a cut finger">
              <input
                className={input}
                maxLength={300}
                value={form.problem}
                onChange={(e) => set({ problem: e.target.value })}
              />
            </Field>
            <Group label="How bad is it?">
              {(["mild", "moderate", "severe"] as const).map((level) => (
                <Choice
                  key={level}
                  selected={form.severity === level}
                  onClick={() => set({ severity: level })}
                >
                  {level[0].toUpperCase() + level.slice(1)}
                </Choice>
              ))}
            </Group>
            <div className="space-y-3">
              <Field
                label="Medicines you take now"
                hint="Include prescriptions, creams and patches. Separate them with commas."
              >
                <input
                  className={input}
                  maxLength={500}
                  value={form.medications ?? ""}
                  onChange={(e) => set({ medications: e.target.value || null })}
                />
              </Field>
              <Choice
                selected={form.medications === ""}
                onClick={() => set({ medications: form.medications === "" ? null : "" })}
              >
                I don't take any
              </Choice>
            </div>
          </>
        )}
        {step === 4 && (
          <>
            <Group label="As a pilot, not a passenger">
              <Choice selected={flying} onClick={() => set({ is_pilot: true })}>
                Yes, I fly
              </Choice>
              <Choice
                selected={form.is_pilot === false}
                onClick={() => set({ is_pilot: false, self_check: [] })}
              >
                No
              </Choice>
            </Group>
            {flying && (
              <fieldset className="space-y-1">
                <legend className="mb-2 text-sm font-medium text-slate-800">
                  FAA self-check (14 CFR 61.53). Tick any that are true today.
                </legend>
                {SELF_CHECK.map((question, n) => (
                  <label key={question} className="flex min-h-11 items-center gap-3 text-sm">
                    <input
                      type="checkbox"
                      className="size-5 accent-emerald-700"
                      checked={form.self_check[n] ?? false}
                      onChange={(e) =>
                        set({
                          self_check: SELF_CHECK.map((_, k) =>
                            k === n ? e.target.checked : (form.self_check[k] ?? false),
                          ),
                        })
                      }
                    />
                    {question}
                  </label>
                ))}
                <div className="pt-2">
                  <Choice
                    selected={form.self_check.length === 6 && !form.self_check.includes(true)}
                    onClick={() => set({ self_check: SELF_CHECK.map(() => false) })}
                  >
                    None of these
                  </Choice>
                </div>
                {form.self_check.includes(true) && (
                  <div className="pt-3">
                    <Notice tone="stop">Do not fly today. You can still shop.</Notice>
                  </div>
                )}
              </fieldset>
            )}
          </>
        )}
        {step === 5 && (
          <>
            <Group label="Plan">
              <Choice
                selected={form.plan === "HealthSpring_2026_Flex"}
                onClick={() => set({ plan: "HealthSpring_2026_Flex" })}
              >
                HealthSpring
              </Choice>
              <Choice
                selected={form.plan === "Aetna_Better_Health_OTC"}
                onClick={() => set({ plan: "Aetna_Better_Health_OTC" })}
              >
                Aetna Better Health (Illinois)
              </Choice>
            </Group>
            {form.plan === "HealthSpring_2026_Flex" ? (
              <Field
                label="Allowance left this quarter, in dollars"
                hint="Optional. We can't look this up for you."
              >
                <input
                  className={input}
                  inputMode="decimal"
                  value={allowance}
                  onChange={(e) => setAllowance(e.target.value)}
                />
              </Field>
            ) : (
              <Notice tone="info">
                Aetna Better Health requires a prescription for every over-the-counter product.
              </Notice>
            )}
          </>
        )}
      </div>

      <div className="mt-8 space-y-3" aria-live="polite">
        {error && <Notice tone="stop">{error}</Notice>}
        {screening?.findings.map((f) => (
          <Notice key={f} tone={screening.verdict === "BLOCK" ? "stop" : "warn"}>
            {f}
          </Notice>
        ))}
      </div>

      <div className="mt-8 flex justify-between">
        <Button
          kind="quiet"
          className={step === 0 ? "invisible" : ""}
          onClick={() => setStep(step - 1)}
        >
          <ArrowLeft aria-hidden className="size-4" />
          Back
        </Button>
        <Button disabled={!ready || busy} onClick={next}>
          {step === 5 ? "See products" : "Continue"}
          <ArrowRight aria-hidden className="size-4" />
        </Button>
      </div>
    </div>
  );
}

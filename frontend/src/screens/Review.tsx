import { useEffect, useState } from "react";
import { type Checked, type Option, type Session, type SkillRun, type Verdict, money, plain, skillName } from "../lib";
import { Badge, Button, Decide, Notice, Panel, type Tone } from "../ui";
import { FlyBadge, Quantity } from "./Products";

export const VERDICTS: Record<Verdict, [Tone, string]> = {
  PASS: ["go", "Passed"],
  ADVICE: ["info", "Read this"],
  NEEDS_CLINICIAN: ["warn", "Needs approval"],
  BLOCK: ["stop", "Blocked"],
  NOT_APPLICABLE: ["info", "Not needed"],
  ERROR: ["stop", "Couldn't run"],
};

function Meter({
  label,
  text,
  share,
  tone,
}: {
  label: string;
  text: string;
  share: number;
  tone: "go" | "stop";
}) {
  return (
    <div>
      <div className="flex justify-between text-sm">
        <span className="font-medium">{label}</span>
        <span className="tabular-nums">{text}</span>
      </div>
      <div className="mt-2 h-2 rounded-full bg-slate-200">
        <div
          className={`h-full rounded-full ${tone === "go" ? "bg-emerald-600" : "bg-rose-600"}`}
          style={{ width: `${Math.min(100, Math.max(0, share * 100))}%` }}
        />
      </div>
    </div>
  );
}

function Check({ run }: { run: SkillRun }) {
  const [tone, label] = VERDICTS[run.result.verdict];
  return (
    <li className="py-3">
      <div className="flex items-start justify-between gap-3">
        <h4 className="text-sm font-medium">{skillName(run.skill)}</h4>
        <Badge tone={tone}>{label}</Badge>
      </div>
      {[...run.result.findings, ...run.result.advice].map((line) => (
        <p key={line} className="mt-2 text-sm leading-6 text-slate-700">
          {plain(line)}
        </p>
      ))}
    </li>
  );
}

export default function Review({
  session,
  checked,
  error,
  onCart,
  onClose,
  onApproval,
  onCheckout,
  onChoose,
}: {
  session: Session;
  checked: Checked;
  error: string;
  onCart: (cart: Record<string, number>) => void;
  onClose: () => void;
  onApproval: () => void;
  onCheckout: () => void;
  onChoose: (kind: Option["kind"]) => void;
}) {
  const { report, quote, approval, cart, options } = checked;
  // The safest option is selected until the person picks another one.
  const [picked, setPicked] = useState<Option["kind"]>();
  const offered = JSON.stringify(options.map((o) => o.kind));
  useEffect(() => setPicked(undefined), [offered]);
  const choice = picked ?? options[0]?.kind;
  const find = (name: string) => report.runs.find((r) => r.skill === name)!.result;
  const grams = (find("acetaminophen-limit-check").data.grams as number) ?? 0;
  const allowance = session.intake.allowance;
  const aetna = session.intake.plan === "Aetna_Better_Health_OTC";
  const approved = approval?.status === "APPROVED";
  const shown = report.runs.filter((r) => r.result.verdict !== "NOT_APPLICABLE");
  const order: Verdict[] = ["ERROR", "BLOCK", "NEEDS_CLINICIAN", "ADVICE", "PASS"];
  shown.sort((a, b) => order.indexOf(a.result.verdict) - order.indexOf(b.result.verdict));

  return (
    <Panel side title="Safety and coverage" onClose={onClose}>
      {error && <Notice tone="stop">{error}</Notice>}
      {report.verdict === "BLOCK" && (
        <Notice tone="stop">Something here can't be ordered. Change your cart to continue.</Notice>
      )}
      {report.verdict === "NEEDS_CLINICIAN" &&
        (approved ? (
          <Notice tone="go">A clinician approved this exact order.</Notice>
        ) : (
          <Notice tone="warn">This order needs a clinician's approval before checkout.</Notice>
        ))}
      {report.verdict === "PASS" && (
        <Notice tone="go">
          {shown.some((r) => r.result.verdict === "ADVICE")
            ? "Nothing here stops this order. Read the notes under Checks."
            : "Every check passed."}
        </Notice>
      )}
      {session.unchecked.length > 0 && (
        <Notice tone="warn">
          We couldn't check this order against {session.unchecked.join(", ")}. Ask a pharmacist first.
        </Notice>
      )}
      {!approved && options.length > 0 && (
        <Decide
          legend="Choose how to continue"
          value={choice}
          onChange={setPicked}
          options={options.map((o) => ({ ...o, key: o.kind, safest: o.default }))}
        />
      )}

      <ul className="divide-y divide-slate-200 border-y border-slate-200">
        {cart.map((p) => (
          <li key={p.item_number} className="py-4">
            <div className="flex items-center justify-between gap-4">
            <div className="min-w-0">
              <p className="text-sm font-medium">{p.name}</p>
              <p className="mb-1.5 text-sm text-slate-600">
                Item {p.item_number}, {p.price}
              </p>
              <FlyBadge faa={p.faa} />
            </div>
            <Quantity
              name={p.name}
              value={p.quantity ?? 0}
              onChange={(n) => onCart({ ...session.cart, [p.item_number]: n })}
            />
            </div>
            {!!p.swaps?.length && !approved && (
              <details className="mt-3 rounded-xl bg-slate-100 p-3 text-sm">
                <summary className="cursor-pointer font-medium">
                  Alternatives without this problem
                </summary>
                {p.swaps.map((q) => (
                  <div key={q.item_number} className="mt-2 flex items-center justify-between gap-3">
                    <span>
                      {q.name}, {q.price}
                      <span className="block text-slate-600">Active: {q.ingredients}</span>
                    </span>
                    <Button
                      kind="quiet"
                      aria-label={`Swap for ${q.name}`}
                      onClick={() =>
                        onCart({ ...session.cart, [p.item_number]: 0, [q.item_number]: p.quantity ?? 1 })
                      }
                    >
                      Swap
                    </Button>
                  </div>
                ))}
              </details>
            )}
          </li>
        ))}
      </ul>

      <div className="space-y-5">
        <div className="flex justify-between font-semibold">
          <span>{aetna ? "Total at booklet prices" : "Total before tax"}</span>
          <span className="tabular-nums">{money(quote.subtotal_cents)}</span>
        </div>
        {!aetna && allowance !== null && (
          <Meter
            label="Allowance used"
            text={`${money(quote.flex_cents)} of ${money(allowance * 100)}`}
            share={allowance ? quote.subtotal_cents / (allowance * 100) : 1}
            tone={quote.subtotal_cents > allowance * 100 ? "stop" : "go"}
          />
        )}
        {grams > 0 && (
          <Meter
            label="Acetaminophen a day, at the label's most"
            text={`${grams} g of 4 g`}
            share={grams / 4}
            tone={grams > 4 ? "stop" : "go"}
          />
        )}
      </div>

      <section>
        <h3 className="font-semibold">Checks</h3>
        <ul className="mt-1 divide-y divide-slate-200">
          {shown.map((run) => (
            <Check key={run.skill} run={run} />
          ))}
        </ul>
      </section>

      <div className="sticky bottom-0 -mx-6 -mb-6 border-t border-slate-200 bg-white px-6 py-4">
        {!approved && options.length > 0 ? (
          <Button className="w-full" onClick={() => onChoose(choice)}>
            Use this choice
          </Button>
        ) : report.verdict === "NEEDS_CLINICIAN" && !approved ? (
          <Button className="w-full" onClick={onApproval}>
            {approval ? "See approval status" : "Ask for approval"}
          </Button>
        ) : (
          <Button
            className="w-full"
            disabled={report.verdict === "BLOCK" || cart.length === 0}
            onClick={onCheckout}
          >
            {aetna ? "Continue" : "Continue to checkout"}
          </Button>
        )}
      </div>
    </Panel>
  );
}

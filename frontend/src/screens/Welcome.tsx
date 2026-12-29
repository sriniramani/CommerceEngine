import { Lock } from "lucide-react";
import { useEffect, useState } from "react";
import { type Session, api, setToken } from "../lib";
import { Button, Notice, card } from "../ui";

interface About {
  consent_version: string;
  simulation: boolean;
  products: number;
}

export default function Welcome({ onStart }: { onStart: (session: Session) => void }) {
  const [about, setAbout] = useState<About>();
  const [agreed, setAgreed] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api<About>("GET", "/api/about").then(setAbout, (e: Error) => setError(e.message));
  }, []);

  async function start() {
    setError("");
    try {
      const made = await api<{ token: string; session: Session }>("POST", "/api/session", {
        accepted: true,
        version: about?.consent_version,
      });
      setToken(made.token);
      onStart(made.session);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="mx-auto max-w-2xl py-10 sm:py-16">
      <h1 className="text-3xl font-semibold tracking-tight text-balance sm:text-4xl">
        Over-the-counter items, checked before you buy
      </h1>
      <p className="mt-4 text-lg leading-8 text-slate-600">
        We check each item against your allergies, your medicines, FAA flying rules and your plan's
        limits. Every price comes from the 2026 HealthSpring booklet
        {about ? ` (${about.products} items)` : ""}.
      </p>

      <section aria-labelledby="privacy" className={`${card} mt-8 p-6`}>
        <h2 id="privacy" className="flex items-center gap-2 font-semibold">
          <Lock aria-hidden className="size-5 text-emerald-600" />
          Your privacy
        </h2>
        <ul className="mt-3 list-disc space-y-2 pl-5 text-sm leading-6 text-slate-700">
          <li>Your details are encrypted when stored (AES-256).</li>
          <li>The checks never see your name, birth date, address or member ID.</li>
          <li>Every decision is logged, and you can read the log at any time.</li>
        </ul>
        <label className="mt-5 flex min-h-11 items-start gap-3 text-sm leading-6">
          <input
            type="checkbox"
            checked={agreed}
            onChange={(e) => setAgreed(e.target.checked)}
            className="mt-0.5 size-5 accent-emerald-700"
          />
          <span>
            I agree to the use of my answers for these checks. I understand this isn't medical
            advice and doesn't replace my doctor, pharmacist or aviation medical examiner.
          </span>
        </label>
        <Button className="mt-5 w-full sm:w-auto" disabled={!agreed || !about} onClick={start}>
          Start
        </Button>
      </section>

      <div className="mt-6 space-y-3" aria-live="polite">
        {error && <Notice tone="stop">{error}</Notice>}
        {about?.simulation && (
          <Notice tone="warn">
            This is a demonstration. Payments, approvals and orders are simulated. Use made-up
            details only. It isn't run by HealthSpring, Aetna or the FAA.
          </Notice>
        )}
        <p className="text-sm text-slate-600">In an emergency, call 911.</p>
      </div>
    </div>
  );
}

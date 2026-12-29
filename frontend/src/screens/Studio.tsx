import { Download } from "lucide-react";
import { type FormEvent, useEffect, useRef, useState } from "react";
import { type Critic, api } from "../lib";
import { Badge, Button, Choice, Decide, Field, Notice, card, input } from "../ui";

interface Audience {
  name: string;
  needs: string[];
  avoid: string[];
  non_drowsy: boolean;
  pilots: boolean;
  max_price: number | null;
  picks_per_need: number;
}
interface Options {
  needs: Record<string, string>;
  presets: Audience[];
  rules: { id: string; title: string; law: string; source_read: string; control: string; limit: string }[];
  checked_on: string;
}
interface Made {
  status: "HELD" | "FAILED";
  approved: boolean;
  html: string;
  critic: Critic[];
  left_out: { item_number: string; name: string; reasons: string[] }[];
  empty_needs: string[];
  trace_id: string;
}

type Ruling = "hold" | "return" | "release";

/** A person in compliance decides. Holding it back is the default. `file` is the download's name. */
export function Release({ id, headers, file }: { id: string; headers: Record<string, string>; file: string }) {
  const [ruling, setRuling] = useState<Ruling>("hold");
  const [reviewer, setReviewer] = useState("");
  const [note, setNote] = useState("");
  const [done, setDone] = useState<{ status: string; file: string }>();
  const [error, setError] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const body = { release: ruling === "release", reviewer, note };
      setDone(await api("POST", `/api/studio/editions/${id}/decision`, body, headers));
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (done)
    return (
      <div className="flex flex-wrap items-center gap-4" role="status">
        <Badge tone={done.file ? "go" : "warn"}>
          {done.file ? `Released by ${reviewer}` : `Sent back by ${reviewer}`}
        </Badge>
        {done.file && (
          <a
            href={new URL(done.file).pathname + new URL(done.file).search}
            download={file}
            className="inline-flex min-h-11 items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 text-sm font-semibold hover:bg-slate-100"
          >
            <Download aria-hidden className="size-4" />
            Download {file.split(".").pop()?.toUpperCase()}
          </a>
        )}
      </div>
    );
  return (
    <form onSubmit={submit} className={`${card} space-y-5 p-5`}>
      <Decide
        legend="Compliance decision"
        value={ruling}
        onChange={setRuling}
        options={[
          { key: "hold", title: "Keep it on hold", detail: "Nobody can download it.", safest: true },
          { key: "return", title: "Send it back", detail: "It needs changes and can't be released." },
          { key: "release", title: "Release it", detail: "I read every item, and it may be used." },
        ]}
      />
      {ruling !== "hold" && (
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Your name">
            <input className={input} required minLength={2} maxLength={60} value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
          </Field>
          <Field label="Note (optional)">
            <input className={input} maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />
          </Field>
        </div>
      )}
      {error && <Notice tone="stop">{error}</Notice>}
      <Button type="submit" disabled={ruling === "hold"}>
        {ruling === "hold" ? "On hold" : "Save decision"}
      </Button>
    </form>
  );
}

const words = (list: string) =>
  list
    .split(",")
    .map((w) => w.trim())
    .filter(Boolean);

export default function Studio({ adminKey }: { adminKey: string }) {
  const [options, setOptions] = useState<Options>();
  const [form, setForm] = useState<Audience>();
  const [avoid, setAvoid] = useState("");
  const [price, setPrice] = useState("");
  const [made, setMade] = useState<Made>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [height, setHeight] = useState(900);
  const result = useRef<HTMLElement>(null);
  const headers = { "X-Admin-Key": adminKey };

  function use(audience: Audience) {
    setForm(audience);
    setAvoid(audience.avoid.join(", "));
    setPrice(audience.max_price?.toString() ?? "");
  }

  useEffect(() => {
    api<Options>("GET", "/api/studio", undefined, { "X-Admin-Key": adminKey }).then(
      (o) => {
        setOptions(o);
        use(o.presets[0]);
      },
      (e: Error) => setError(e.message),
    );
  }, [adminKey]);

  useEffect(() => {
    if (made) result.current?.scrollIntoView({ block: "start" });
  }, [made]);

  if (!options || !form) return error ? <Notice tone="stop">{error}</Notice> : null;
  const set = (change: Partial<Audience>) => setForm({ ...form, ...change });

  async function make(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const max_price = price.trim() ? Number(price) : null;
      const body = { ...form, avoid: words(avoid), max_price };
      setMade(await api<Made>("POST", "/api/studio/editions", body, headers));
    } catch (err) {
      setMade(undefined);
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-8 py-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">California catalog</h1>
        <p className="mt-1 text-slate-600">
          Describe a group of people. Don't enter one person's health details.
        </p>
      </div>
      <form onSubmit={make} className={`${card} space-y-6 p-6`}>
        <fieldset>
          <legend className="text-sm font-medium">Start from</legend>
          <div className="mt-3 flex flex-wrap gap-3" role="radiogroup">
            {options.presets.map((p) => (
              <Choice key={p.name} selected={form.name === p.name} onClick={() => use(p)}>
                {p.name}
              </Choice>
            ))}
          </div>
        </fieldset>
        <Field label="Audience">
          <input
            className={input}
            required
            minLength={3}
            maxLength={60}
            value={form.name}
            onChange={(e) => set({ name: e.target.value })}
          />
        </Field>
        <fieldset>
          <legend className="text-sm font-medium">Topics, up to 5</legend>
          <div className="mt-3 flex flex-wrap gap-3">
            {Object.entries(options.needs).map(([key, label]) => (
              <Choice
                key={key}
                multiple
                selected={form.needs.includes(key)}
                onClick={() =>
                  set({
                    needs: form.needs.includes(key)
                      ? form.needs.filter((n) => n !== key)
                      : [...form.needs, key].slice(0, 5),
                  })
                }
              >
                {label}
              </Choice>
            ))}
          </div>
        </fieldset>
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Active ingredients to avoid" hint="Separate them with commas">
            <input className={input} value={avoid} onChange={(e) => setAvoid(e.target.value)} />
          </Field>
          <Field label="Highest price, in dollars" hint="Optional">
            <input
              className={input}
              inputMode="decimal"
              pattern="\d+(\.\d{1,2})?"
              value={price}
              onChange={(e) => setPrice(e.target.value)}
            />
          </Field>
        </div>
        <div className="flex flex-wrap gap-3">
          <Choice multiple selected={form.non_drowsy} onClick={() => set({ non_drowsy: !form.non_drowsy })}>
            Leave out sedating ingredients
          </Choice>
          <Choice multiple selected={form.pilots} onClick={() => set({ pilots: !form.pilots })}>
            Apply FAA flying rules
          </Choice>
        </div>
        {error && <Notice tone="stop">{error}</Notice>}
        <Button type="submit" disabled={busy || !form.needs.length}>
          Make the catalog
        </Button>
      </form>

      {made && (
        <section ref={result} className="scroll-mt-4 space-y-5" aria-label="Result">
          <div className="flex flex-wrap items-center gap-3">
            {made.critic.map((c, n) => (
              <Badge key={n} tone={c.status === "APPROVED" ? "go" : "warn"}>
                Critic, round {n + 1}: {c.status === "APPROVED" ? "passed" : "needs changes"}
              </Badge>
            ))}
          </div>
          {made.approved ? (
            <Release key={made.trace_id} id={made.trace_id} headers={headers} file="california-catalog.pdf" />
          ) : (
            <Notice tone="stop">
              This failed its final check, so it isn't shown. {made.critic.at(-1)?.revision_notes}
            </Notice>
          )}
          {made.empty_needs.length > 0 && (
            <Notice tone="info">Nothing suits this audience for: {made.empty_needs.join(", ")}.</Notice>
          )}
          {made.approved && (
            <iframe
              title="Catalog preview"
              // No scripts can run in the preview. Same origin only lets us read its height.
              sandbox="allow-same-origin"
              srcDoc={made.html}
              style={{ height }}
              onLoad={(e) =>
                setHeight(e.currentTarget.contentDocument?.documentElement.scrollHeight ?? 900)
              }
              className="w-full rounded-xl border border-slate-300 bg-white"
            />
          )}
          <details className={`${card} p-5 text-sm`}>
            <summary className="cursor-pointer font-medium">
              Items left out, with reasons ({made.left_out.length})
            </summary>
            <ul className="mt-3 divide-y divide-slate-200">
              {made.left_out.map((x) => (
                <li key={x.item_number} className="py-2">
                  <span className="font-medium">
                    {x.name}, item {x.item_number}.
                  </span>{" "}
                  {x.reasons.join(". ")}.
                </li>
              ))}
            </ul>
          </details>
        </section>
      )}

      <details className={`${card} p-5 text-sm`}>
        <summary className="cursor-pointer font-medium">California rules applied</summary>
        <p className="mt-3 text-slate-700">
          Checked on {options.checked_on}. A California lawyer must confirm these before real use.
        </p>
        <ul className="mt-2 divide-y divide-slate-200">
          {options.rules.map((r) => (
            <li key={r.id} className="space-y-1 py-3 leading-6">
              <p className="font-medium">{r.title}</p>
              <p>{r.control}</p>
              <p className="text-slate-600">
                {r.law}. Text read: {r.source_read}. {r.limit}
              </p>
            </li>
          ))}
        </ul>
      </details>
    </div>
  );
}

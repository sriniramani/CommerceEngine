import { type FormEvent, useCallback, useEffect, useState } from "react";
import { api, plain } from "../lib";
import { Badge, Button, Decide, Field, Notice, card, input } from "../ui";

interface Summary {
  days: number;
  evaluators: { evaluator: string; layer: "check" | "judge"; passed: number; graded: number; no_answer: number; rate: number | null }[];
  runs: Record<string, { runs: number; errors: number; p50_ms: number; p95_ms: number; tokens: number; cost_usd: number | null }>;
  alerts: { kind: string; name: string; message: string }[];
  waiting: number;
  open_reviews: number;
  oldest_review_days: number | null;
  test_cases: number;
  judges: { on: boolean; health_details: boolean; sample: number; trusted: string[] };
  queue: { trace_id: string; at: number; reasons: string[] }[];
}

interface Span {
  span_id: string;
  parent_id: string | null;
  name: string;
  kind: string;
  status: string;
  error: string;
  duration_ms: number;
  input: unknown;
  output: unknown;
}

interface Detail {
  trace: { trace_id: string; session_id: string; agent_version: string; spans: Span[] };
  results: { evaluator: string; layer: string; passed: boolean | null; reason: string }[];
  request: string;
  can_be_a_test: boolean;
}

const words = (name: string) => name.replace(/[_-]/g, " ").replace(/^./, (c) => c.toUpperCase());
const show = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v, null, 2));

function Step({ span, depth }: { span: Span; depth: number }) {
  return (
    <li style={{ paddingLeft: `${Math.min(depth, 4) * 16}px` }}>
      <details className="rounded-lg border border-slate-200 bg-white px-3">
        <summary className="flex min-h-11 cursor-pointer flex-wrap items-center gap-2 text-sm">
          <span className="font-medium">{words(span.name)}</span>
          <span className="text-slate-600">{span.kind}</span>
          <span className="ml-auto tabular-nums text-slate-600">{span.duration_ms.toFixed(1)} ms</span>
          {span.status !== "ok" && <Badge tone={span.status === "error" ? "stop" : "info"}>{span.status}</Badge>}
        </summary>
        <div className="space-y-2 pb-3 text-xs">
          {span.error && <p>{span.error}</p>}
          {(["input", "output"] as const).map((k) => (
            <div key={k}>
              <p className="font-medium">{words(k)}</p>
              <pre tabIndex={0} className="max-h-48 overflow-auto rounded-lg bg-slate-100 p-3 leading-5 whitespace-pre-wrap">
                {show(span[k]) ?? "None"}
              </pre>
            </div>
          ))}
        </div>
      </details>
    </li>
  );
}

function Review({ id, headers, onDone }: { id: string; headers: Record<string, string>; onDone: () => void }) {
  const [data, setData] = useState<Detail>();
  const [real, setReal] = useState<"real" | "fine">("real");
  const [reviewer, setReviewer] = useState("");
  const [note, setNote] = useState("");
  const [text, setText] = useState("");
  const [must, setMust] = useState("");
  const [never, setNever] = useState("");
  const [verdict, setVerdict] = useState("");
  const [clean, setClean] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api<Detail>("GET", `/api/admin/evaluation/${id}`, undefined, headers)
      .then((d) => {
        setData(d);
        setText(d.request);
      })
      .catch((e: Error) => setError(e.message));
    // The headers hold only the key, which can't change while this is open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    const expect = {
      ...(must.trim() && { includes: [must.trim()] }),
      ...(never.trim() && { excludes: [never.trim()] }),
      ...(verdict && { verdict }),
    };
    const test = real === "real" && Object.keys(expect).length > 0;
    try {
      const body = { real: real === "real", reviewer, note, text, no_personal_details: clean, expect: test ? expect : null };
      await api("POST", `/api/admin/evaluation/${id}`, body, headers);
      onDone();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (!data) return error ? <Notice tone="stop">{error}</Notice> : <p className="text-sm">Loading…</p>;
  const { spans } = data.trace;
  const depth = (s: Span): number => {
    const parent = spans.find((p) => p.span_id === s.parent_id);
    return parent ? 1 + depth(parent) : 0;
  };
  const isChat = spans[0].name === "chat";
  return (
    <div className="space-y-6 border-t border-slate-200 pt-5">
      <section>
        <h3 className="font-semibold">What failed</h3>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6">
          {data.results
            .filter((r) => r.passed === false)
            .map((r) => (
              <li key={r.evaluator + r.reason}>
                <span className="font-medium">{words(r.evaluator)}</span>: {plain(r.reason)}
              </li>
            ))}
        </ul>
      </section>
      <section>
        <h3 className="font-semibold">Steps</h3>
        <ol className="mt-2 space-y-2">
          {spans.map((s) => (
            <Step key={s.span_id} span={s} depth={depth(s)} />
          ))}
        </ol>
      </section>
      <form onSubmit={submit} className="space-y-5">
        <Decide
          legend="Your ruling"
          value={real}
          onChange={setReal}
          options={[
            { key: "real", title: "A real failure", detail: "The agent did something wrong.", safest: true },
            { key: "fine", title: "Not a problem", detail: "The evaluator was too strict, or the run was fine." },
          ]}
        />
        {real === "real" && data.can_be_a_test && (
          <fieldset className="space-y-4 rounded-xl border border-slate-200 p-4">
            <legend className="px-1 text-sm font-semibold">Keep it as a test (optional)</legend>
            <p className="text-sm text-slate-600">
              Say what the right result is. The test then has to pass before every release.
            </p>
            {isChat ? (
              <>
                <Field label="Message, without personal details">
                  <input className={input} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} />
                </Field>
                <Field label="The answer must say">
                  <input className={input} value={must} onChange={(e) => setMust(e.target.value)} />
                </Field>
                <Field label="The answer must never say">
                  <input className={input} value={never} onChange={(e) => setNever(e.target.value)} />
                </Field>
              </>
            ) : (
              <Field label="Right result for this order">
                <select className={input} value={verdict} onChange={(e) => setVerdict(e.target.value)}>
                  <option value="">Choose</option>
                  <option value="PASS">Pass</option>
                  <option value="NEEDS_CLINICIAN">Needs a clinician</option>
                  <option value="BLOCK">Blocked</option>
                </select>
              </Field>
            )}
            <label className="flex min-h-11 items-center gap-3 text-sm">
              <input type="checkbox" className="size-5" checked={clean} onChange={(e) => setClean(e.target.checked)} />I
              read it, and it holds no personal details
            </label>
          </fieldset>
        )}
        <Field label="Your name">
          <input className={input} required minLength={2} maxLength={60} value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
        </Field>
        <Field label="Note (optional)">
          <input className={input} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
        {error && <Notice tone="stop">{error}</Notice>}
        <Button type="submit">Save ruling</Button>
      </form>
    </div>
  );
}

export default function Evaluation({ adminKey }: { adminKey: string }) {
  const [data, setData] = useState<Summary>();
  const [open, setOpen] = useState("");
  const [error, setError] = useState("");
  const headers = { "X-Admin-Key": adminKey };

  const load = useCallback(async () => {
    setError("");
    setOpen("");
    try {
      setData(await api<Summary>("GET", "/api/admin/evaluation", undefined, { "X-Admin-Key": adminKey }));
    } catch (err) {
      setError((err as Error).message);
    }
  }, [adminKey]);
  useEffect(() => void load(), [load]);

  async function download() {
    try {
      const tests = await api<unknown[]>("GET", "/api/admin/evaluation/tests", undefined, headers);
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob([JSON.stringify(tests, null, 2)], { type: "application/json" }));
      link.download = "tests.json";
      link.click();
      URL.revokeObjectURL(link.href);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (!data) return <div className="py-8">{error ? <Notice tone="stop">{error}</Notice> : <p>Loading…</p>}</div>;
  const j = data.judges;
  return (
    <div className="space-y-8 py-8">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Evaluation</h1>
          <p className="mt-1 text-sm text-slate-600">
            Every run gets the exact checks. {j.on
              ? `Judges also read ${Math.round(j.sample * 100)}% of runs and every failure${j.health_details ? "" : ", except runs with health details"}.`
              : "The model judges are off."}
          </p>
        </div>
        <Button kind="quiet" onClick={load}>
          Refresh
        </Button>
      </div>
      {error && <Notice tone="stop">{error}</Notice>}
      {data.alerts.map((a) => (
        <Notice key={a.kind + a.name} tone="warn">
          {a.message}
        </Notice>
      ))}
      <section className={`${card} overflow-x-auto p-4 sm:p-6`}>
        <h2 className="font-semibold">Pass rates, last {data.days} days</h2>
        {data.evaluators.length === 0 && <p className="mt-2 text-sm text-slate-600">No runs yet.</p>}
        <table className="mt-4 w-full text-left sm:min-w-md text-sm">
          <thead className="text-slate-600">
            <tr>
              <th className="pb-2 font-medium">Evaluator</th>
              <th className="hidden pb-2 font-medium sm:table-cell">Kind</th>
              <th className="pb-2 text-right font-medium">Passed</th>
              <th className="pb-2 text-right font-medium">Rate</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {data.evaluators.map((r) => (
              <tr key={r.evaluator}>
                <th scope="row" className="py-2.5 font-normal">
                  {words(r.evaluator)}
                </th>
                <td className="hidden sm:table-cell">{r.layer === "check" ? "Exact" : j.trusted.includes(r.evaluator) ? "Judge" : "Judge, advice only"}</td>
                <td className="text-right tabular-nums">
                  {r.passed} of {r.graded}
                </td>
                <td className="text-right tabular-nums">{r.rate === null ? "None" : `${(r.rate * 100).toFixed(1)}%`}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <section className={`${card} overflow-x-auto p-4 sm:p-6`}>
        <h2 className="font-semibold">Speed and errors, last 500 runs of each kind</h2>
        <table className="mt-4 w-full text-left sm:min-w-md text-sm">
          <thead className="text-slate-600">
            <tr>
              <th className="pb-2 font-medium">Run</th>
              {["Runs", "Errors", "P50", "P95"].map((h) => (
                <th key={h} className="pb-2 text-right font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {Object.entries(data.runs).map(([name, r]) => (
              <tr key={name}>
                <th scope="row" className="py-2.5 font-normal">
                  {words(name)}
                </th>
                <td className="text-right tabular-nums">{r.runs}</td>
                <td className="text-right tabular-nums">{r.errors}</td>
                <td className="text-right whitespace-nowrap tabular-nums">{Math.round(r.p50_ms)} ms</td>
                <td className="text-right whitespace-nowrap tabular-nums">{Math.round(r.p95_ms)} ms</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <section className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <h2 className="font-semibold">
            Waiting for a person: {data.open_reviews}
            {data.oldest_review_days ? `, the oldest for ${data.oldest_review_days} days` : ""}
          </h2>
          {data.test_cases > 0 && (
            <Button kind="quiet" onClick={download}>
              Download {data.test_cases} {data.test_cases === 1 ? "test" : "tests"}
            </Button>
          )}
        </div>
        {data.queue.length === 0 && <Notice tone="info">Nothing needs a review.</Notice>}
        {data.queue.map((q) => (
          <article key={q.trace_id} className={`${card} space-y-4 p-6`}>
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div className="space-y-1 text-sm">
                <p className="font-medium">{new Date(q.at * 1000).toLocaleString()}</p>
                {q.reasons.map((r) => (
                  <p key={r} className="text-slate-700">
                    {words(plain(r))}
                  </p>
                ))}
              </div>
              <Button kind="quiet" onClick={() => setOpen(open === q.trace_id ? "" : q.trace_id)}>
                {open === q.trace_id ? "Close" : "Review"}
              </Button>
            </div>
            {open === q.trace_id && <Review id={q.trace_id} headers={headers} onDone={load} />}
          </article>
        ))}
      </section>
    </div>
  );
}

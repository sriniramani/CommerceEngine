import { type FormEvent, useState } from "react";
import { type Critic, type Verdict, api, skillName } from "../lib";
import { Badge, Button, Field, Notice, card, input } from "../ui";
import { VERDICTS } from "./Review";
import Approvals from "./Approvals";
import Channels from "./Channels";
import Evaluation from "./Evaluation";
import Studio from "./Studio";

interface Dashboard {
  sessions_scored: number;
  sessions_started: number;
  grounding: number | null;
  tone_estimate: number | null;
  csat_estimate: number | null;
  member_rating: number | null;
  ratings: number;
  safety_pass: number | null;
  faa_pass: number | null;
  plan_pass: number | null;
  resolved: number | null;
  skill_verdicts: { skill: string; verdict: Verdict; count: number }[];
  recent: {
    session_id: string;
    rating: number | null;
    comment: string;
    created_at: string;
    critic: Critic[];
    metrics: { grounding_adherence_score: number; improvement_recommendations: string[] };
  }[];
  audit: { intact: boolean; events: number };
}

export default function Admin() {
  const [key, setKey] = useState("");
  const [data, setData] = useState<Dashboard>();
  const [error, setError] = useState("");
  const [tab, setTab] = useState<"quality" | "evaluation" | "studio" | "channels" | "approvals">("quality");

  async function load(e?: FormEvent) {
    e?.preventDefault();
    setError("");
    try {
      setData(await api<Dashboard>("GET", "/api/admin/dashboard", undefined, { "X-Admin-Key": key }));
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (!data)
    return (
      <form onSubmit={load} className="mx-auto max-w-md space-y-5 py-16">
        <h1 className="text-2xl font-semibold tracking-tight">Staff sign-in</h1>
        <Field label="Admin key">
          <input
            className={input}
            type="password"
            autoComplete="off"
            value={key}
            onChange={(e) => setKey(e.target.value)}
          />
        </Field>
        {error && <Notice tone="stop">{error}</Notice>}
        <Button type="submit" disabled={!key}>
          Open
        </Button>
      </form>
    );

  const tabs = (
    <div role="tablist" aria-label="Staff tools" className="flex flex-wrap gap-2 pt-6">
      {(["quality", "evaluation", "studio", "channels", "approvals"] as const).map((name) => (
        <button
          key={name}
          type="button"
          role="tab"
          aria-selected={tab === name}
          onClick={() => setTab(name)}
          className={`min-h-11 rounded-xl px-4 text-sm font-semibold ${
            tab === name ? "bg-slate-800 text-white" : "text-slate-700 hover:bg-slate-200"
          }`}
        >
          {{ quality: "Quality", evaluation: "Evaluation", studio: "Creative studio", channels: "Sales channels", approvals: "Approvals" }[name]}
        </button>
      ))}
    </div>
  );
  if (tab === "studio")
    return (
      <>
        {tabs}
        <Studio adminKey={key} />
      </>
    );

  if (tab === "evaluation")
    return (
      <>
        {tabs}
        <Evaluation adminKey={key} />
      </>
    );

  if (tab === "channels")
    return (
      <>
        {tabs}
        <Channels adminKey={key} />
      </>
    );

  if (tab === "approvals")
    return (
      <>
        {tabs}
        <Approvals />
      </>
    );

  const show = (value: number | null, unit: string) => (value === null ? "None yet" : `${value}${unit}`);
  const stats: [string, string][] = [
    ["Grounding", show(data.grounding, "/10")],
    ["Safety checks passed", show(data.safety_pass, "%")],
    ["Flying rules shown", show(data.faa_pass, "%")],
    ["Plan rules shown", show(data.plan_pass, "%")],
    ["Finished in one visit", show(data.resolved, "%")],
    [`Member rating (${data.ratings})`, show(data.member_rating, "/5")],
    ["Tone, estimate", show(data.tone_estimate, "/10")],
    ["Satisfaction, estimate", show(data.csat_estimate, "/5")],
  ];
  const skills = [...new Set(data.skill_verdicts.map((s) => s.skill))].sort();

  return (
    <div className="space-y-8 pb-8">
      {tabs}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Quality dashboard</h1>
          <p className="mt-1 text-sm text-slate-600">
            {data.sessions_scored} of {data.sessions_started} sessions scored
          </p>
        </div>
        <div className="flex items-center gap-3">
          <Badge tone={data.audit.intact ? "go" : "stop"}>
            {data.audit.intact ? `Audit log verified, ${data.audit.events} entries` : "Audit log altered"}
          </Badge>
          <Button kind="quiet" onClick={() => load()}>
            Refresh
          </Button>
        </div>
      </div>
      <dl className={`${card} grid grid-cols-2 gap-px overflow-hidden bg-slate-200 lg:grid-cols-4`}>
        {stats.map(([label, value]) => (
          <div key={label} className="bg-white p-5">
            <dt className="text-sm text-slate-600">{label}</dt>
            <dd className="mt-1 text-2xl font-semibold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      <section className={`${card} overflow-x-auto p-6`}>
        <h2 className="font-semibold">Results of each check</h2>
        <table className="mt-4 w-full min-w-xl text-left text-sm">
          <thead className="text-slate-600">
            <tr>
              <th className="pb-2 font-medium">Check</th>
              {(["PASS", "ADVICE", "NEEDS_CLINICIAN", "BLOCK", "ERROR"] as Verdict[]).map((v) => (
                <th key={v} className="pb-2 text-right font-medium">
                  {VERDICTS[v][1]}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {skills.map((name) => (
              <tr key={name}>
                <th scope="row" className="py-2.5 font-normal">
                  {skillName(name)}
                </th>
                {(["PASS", "ADVICE", "NEEDS_CLINICIAN", "BLOCK", "ERROR"] as Verdict[]).map((v) => (
                  <td key={v} className="text-right tabular-nums">
                    {data.skill_verdicts.find((s) => s.skill === name && s.verdict === v)?.count ?? 0}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </section>
      <section className={`${card} p-6`}>
        <h2 className="font-semibold">Recent sessions</h2>
        <ul className="mt-2 divide-y divide-slate-200">
          {data.recent.map((r) => (
            <li key={r.session_id} className="flex flex-wrap items-start justify-between gap-4 py-4 text-sm">
              <div className="space-y-1">
                <p className="font-medium">{r.session_id}</p>
                <p className="text-slate-600">
                  {r.rating ? `Rated ${r.rating} of 5` : "Not rated"}
                  {r.comment && `: “${r.comment}”`}
                </p>
                {r.metrics.improvement_recommendations.map((tip) => (
                  <p key={tip} className="text-slate-700">
                    {tip}
                  </p>
                ))}
              </div>
              <div className="flex flex-wrap gap-2">
                {r.critic.map((c, n) => (
                  <Badge key={n} tone={c.status === "APPROVED" ? "go" : "warn"}>
                    Card round {n + 1}: {c.status === "APPROVED" ? "approved" : "revise"}
                  </Badge>
                ))}
              </div>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

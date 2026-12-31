"use client";
import { useEffect, useState, type ReactNode } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Editor } from "@/components/editor";
import { Badge, Button, Page, Problem, Section, Table, Waiting, field } from "@/components/ui";
import { CHANNELS, call, label, safe, useApi, type Asset, type Json, type Judgement } from "@/lib/api";
import { diff } from "@/lib/diff";

const PASS = 8;
const SENDS = ["openai_ads", "meta_ads", "google_ads"];

function Changes({ before, after }: { before: string; after: string }) {
  const look = { same: "text-soft", gone: "text-bad line-through", new: "text-good" };
  const sign = { same: " ", gone: "−", new: "+" };
  return (
    <div className="max-h-96 overflow-y-auto rounded-lg border border-line bg-card p-3 text-sm" tabIndex={0} role="region" aria-label="Changes">
      {diff(before, after).map((p, i) => (
        <p key={i} className={`grid grid-cols-[1.25rem_1fr] ${look[p.kind]}`}><span aria-label={p.kind === "same" ? undefined : p.kind === "new" ? "added" : "removed"}>{sign[p.kind]}</span><span className="[overflow-wrap:anywhere]">{p.text}</span></p>
      ))}
    </div>
  );
}

function Verdict({ j, missing, advice }: { j: Judgement; missing: string[]; advice: string[] }) {
  return (
    <div className="space-y-3 text-sm">
      <p><span className="text-3xl font-semibold tabular-nums">{j.overall}</span> <span className="text-soft">of 10. {PASS} is needed to pass.</span></p>
      <dl className="grid grid-cols-[1fr_auto] gap-y-1 tabular-nums">
        <dt>Search and AI impact</dt><dd>{j.impact}</dd><dt>Persuasion</dt><dd>{j.conversion}</dd><dt>Fits the channel</dt><dd>{j.authenticity}</dd>
      </dl>
      {j.flags.length > 0 ? (
        <div>
          <p className="font-medium text-bad">Possible rule breaks</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">{j.flags.map((f) => <li key={f}>{f}{j.rule_flags.includes(f) && <span className="text-soft"> Must be fixed.</span>}</li>)}</ul>
        </div>
      ) : <p>No possible rule breaks.</p>}
      {missing.length > 0 && <div><p className="font-medium text-warn">Missing from our data</p><ul className="mt-1 list-disc pl-5">{missing.map((m) => <li key={m}>{m}</li>)}</ul></div>}
      {advice.length > 0 && <div><p className="font-medium">Good to know</p><ul className="mt-1 list-disc space-y-1 pl-5">{advice.map((m) => <li key={m}>{m}</li>)}</ul></div>}
      <details><summary className="text-accent">What the judge wrote</summary><p className="mt-2">{j.critique}</p><p className="mt-1 text-soft">Judge: {j.model}</p></details>
    </div>
  );
}

export function Draft({ id, programs, onClose, onChange, next }: {
  id: number; programs: Record<string, string>; onClose: () => void; onChange: () => void; next: (() => void) | null;
}) {
  const { data: a, error, load } = useApi<Asset>(`assets/${id}`);
  const [edited, setEdited] = useState<{ [k: string]: Json } | null>(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState("");
  const [said, setSaid] = useState("");
  useEffect(() => { setEdited(null); setText(""); setProblem(""); setSaid(""); window.scrollTo(0, 0); }, [id]);
  const dirty = !!a && !!edited && JSON.stringify(edited) !== JSON.stringify(a.draft);
  useEffect(() => {
    if (!dirty) return;
    const stop = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", stop);
    return () => window.removeEventListener("beforeunload", stop);
  }, [dirty]);

  if (!a) return <Page title="Draft"><Waiting error={error} what="the draft" /></Page>;
  const j = a.judgements[0];
  const doubt = j.overall < PASS || j.flags.some((f) => !j.rule_flags.includes(f));
  const blocked = j.rule_flags.length > 0 && !dirty;
  const leave = (go: () => void) => { if (!dirty || window.confirm("Leave without saving your edit?")) go(); };
  const act = async (what: string, body: unknown, done: (r: never) => string) => {
    setBusy(what); setProblem(""); setSaid("");
    try {
      const r = await call(`assets/${id}/${what}`, body);
      setSaid(done(r as never)); setEdited(null); setText("");
      await load(); onChange();
    } catch (e) { setProblem((e as Error).message); await load(); }
    setBusy("");
  };
  const open = a.status === "pending_hitl";
  const strategy = a.strategy;
  const outside = (url: string): ReactNode => <a className="text-accent underline [overflow-wrap:anywhere]" href={safe(url)} target="_blank" rel="noreferrer noopener">{url}</a>;

  return (
    <Page title={a.title} note={`${a.product}, ${a.program === "aeo" ? CHANNELS[a.channel] ?? label(a.channel) : programs[a.program] ?? a.program}`}>
      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => leave(onClose)}>Back to the list</Button>
        {next && <Button onClick={() => leave(next)}>Next draft</Button>}
        <Badge status={a.status} />
        {a.rewrites > 0 && <span className="text-sm text-soft">Rewritten {a.rewrites === 1 ? "once" : `${a.rewrites} times`}</span>}
      </div>
      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div className="min-w-0 space-y-8">
          {edited ? (
            <div className="space-y-4 rounded-lg border border-line bg-card p-4">
              <p className="text-sm text-soft">The disclosure, FDA statement, warnings, links and sources are added again when you approve.</p>
              <Editor name="" value={edited} onChange={(v) => setEdited(v as { [k: string]: Json })} />
              <Button onClick={() => { if (!dirty || window.confirm("Discard your edit?")) setEdited(null); }}>Discard my edit</Button>
            </div>
          ) : (
            <div className="space-y-3">
              <article className="rounded-lg border border-line bg-card p-5"><div className="prose-draft"><Markdown remarkPlugins={[remarkGfm]}>{a.markdown}</Markdown></div></article>
              {open && <Button onClick={() => setEdited(structuredClone(a.draft))}>Edit this draft</Button>}
            </div>
          )}
          {a.before && <Section title="Compared with today"><Changes before={Object.values(a.before).join("\n")} after={[a.draft.title, a.draft.description].map(String).join("\n")} /></Section>}
          {a.judgements.length > 1 && (
            <Section title="Compared with the first draft"><Changes before={a.judgements[a.judgements.length - 1].text} after={j.text} /></Section>
          )}
          {strategy && (
            <Section title="Plan">
              <dl className="space-y-3 text-sm">
                <div><dt className="text-soft">Goal{a.budget ? " and total budget" : ""}</dt><dd>{label(strategy.goal)}{a.budget ? `, $${a.budget.toLocaleString("en-US")}` : ""}</dd></div>
                <div><dt className="text-soft">What sets us apart</dt><dd>{strategy.key_differentiator}</dd></div>
                <div><dt className="text-soft">Audience</dt><dd>{strategy.target_audience_or_hints.join("; ")}</dd></div>
                <div><dt className="text-soft">Budget split</dt><dd>{strategy.budget_allocation.map((b) => `${b.name} ${b.percent}%`).join(", ")}</dd></div>
                <div><dt className="text-soft">Expected results (rough estimates)</dt><dd>{strategy.expected_kpis.join(" ")}</dd></div>
              </dl>
            </Section>
          )}
          {a.snapshot && (
            <Section title="What competitors show" note={a.snapshot.note}>
              <Table label="Competitors" head={["Brand or site", "Title", "Price"]}>
                {a.snapshot.items.map((c, i) => <tr key={i}><td><a className="text-accent underline" href={safe(String(c.url))} target="_blank" rel="noreferrer noopener">{String(c.name)}</a></td><td>{String(c.title)}</td><td>{String(c.price || "Not shown")}</td></tr>)}
              </Table>
            </Section>
          )}
          {(a.images.length > 0 || a.videos.length > 0) && (
            <details className="text-sm"><summary className="text-accent">Pictures and videos other brands use</summary>
              <p className="mt-2">For ideas only. They belong to those brands and are never exported.</p>
              <ul className="mt-2 space-y-1">{[...a.videos, ...a.images].map((u) => <li key={u}>{outside(u)}</li>)}</ul></details>
          )}
          <details className="text-sm"><summary className="text-accent">Exactly what will be sent</summary>
            <pre className="mt-2 max-h-96 overflow-auto rounded-lg border border-line bg-card p-3 text-xs">{JSON.stringify(a.schema ? { payload: a.payload, schema: a.schema } : a.payload, null, 2)}</pre></details>
        </div>
        <aside className="space-y-6 lg:sticky lg:top-4 lg:self-start">
          <Verdict j={j} missing={a.missing} advice={a.advice} />
          <div className="space-y-3 border-t border-line pt-5" aria-live="polite">
            {problem && <Problem>{problem}</Problem>}
            {said && <p className="text-sm font-medium text-good">{said}</p>}
            {(open || a.status === "rejected") && (
              <>
                <label className="block text-sm"><span className="mb-1 block">{open ? "Your note" : "What should change"}</span>
                  <textarea className={field} rows={3} maxLength={1000} value={text} onChange={(e) => setText(e.target.value)} />
                  <span className="mt-1 block text-soft">{open ? `Needed to reject${doubt ? ", and to approve because the judge did not pass this draft" : ""}. It also guides a new draft.` : "It guides the new draft."}</span></label>
                {open && <Button main className="w-full" disabled={!!busy || blocked} onClick={() => act("approve", { draft: dirty ? edited : null, reason: text }, () => "Approved.")}>{busy === "approve" ? "Approving…" : dirty ? "Approve my edit" : "Approve"}</Button>}
                {blocked && <p className="text-sm">Edit the flagged words or ask for a new draft before you approve.</p>}
                <div className="flex gap-3">
                  <Button className="flex-1" disabled={!!busy || dirty} onClick={() => act("regenerate", { text }, () => "The new draft is ready.")}>{busy === "regenerate" ? "Writing…" : "New draft"}</Button>
                  {open && <Button className="flex-1" disabled={!!busy || dirty} onClick={() => act("reject", { text }, () => "Rejected.")}>Reject</Button>}
                </div>
              </>
            )}
            {(a.status === "approved" || a.status === "published") && a.program === "feeds" && (
              <Button main className="w-full" disabled={!!busy} onClick={() => act("export", {}, () => "The product is in the feeds.")}>{a.status === "approved" ? "Publish to the feeds" : "Write the feeds again"}</Button>
            )}
            {(a.status === "approved" || a.status === "published") && a.program !== "feeds" && (
              <Button main className="w-full" disabled={!!busy} onClick={() => act("export", {}, () => "The files are ready.")}>Export files</Button>
            )}
            {a.status === "approved" && a.program !== "feeds" && (
              <>
                {(SENDS.includes(a.program) || ["pdp", "blog"].includes(a.channel)) && (
                  <Button className="w-full" disabled={!!busy || a.simulated} onClick={() => act("push", {}, () => "Sent.")}>
                    {busy === "push" ? "Sending…" : SENDS.includes(a.program) ? "Send as a paused campaign" : "Send to the website"}
                  </Button>
                )}
                {a.simulated && <p className="text-sm text-soft">This is a simulated product, so it can be exported but not sent.</p>}
                <label className="block text-sm"><span className="mb-1 block">Address, if you posted it yourself</span>
                  <input className={field} type="url" placeholder="https://" value={text} onChange={(e) => setText(e.target.value)} /></label>
                <Button className="w-full" disabled={!!busy} onClick={() => act("posted", { text }, () => "Marked as posted.")}>Mark as posted</Button>
              </>
            )}
            {a.status === "check_platform" && (
              <>
                <p className="text-sm">Sending stopped half way. Look at the ad platform and remove anything half made.</p>
                <Button className="w-full" disabled={!!busy} onClick={() => act("checked", {}, () => "You can send it again.")}>I have checked the platform</Button>
              </>
            )}
            {a.targets.some((t) => t.folder) && <p className="text-sm [overflow-wrap:anywhere]"><span className="text-soft">Files: </span>{a.targets.find((t) => t.folder)?.folder}</p>}
          </div>
        </aside>
      </div>
    </Page>
  );
}

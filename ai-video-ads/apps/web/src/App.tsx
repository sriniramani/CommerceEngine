import { useCallback, useEffect, useState, type ReactNode } from "react";
import type { Overview } from "../../orchestrator-api/src/platform.ts";
import { TIMES } from "../../script-engine/src/times.ts";

declare global { interface Window { __DATA__?: Overview } }
const SAVED = window.__DATA__;
const SKU = SAVED?.product.sku ?? new URLSearchParams(location.search).get("sku") ?? "SUP-0064";
const PLATFORM = { meta: "Meta (phone)", ctv_roku: "Roku", ctv_firetv: "Fire TV", ctv_samsung: "Samsung TV" };
const ACTION: Record<string, string> = { PAUSE: "Stop", SCALE_UP: "Raise budget", HOLD: "Keep", SKIPPED_LOW_SPEND: "Wait" };
const SCENE = ["Hook", "Why buy", "Benefits", "The win"];
const usd = (cents: number) => (cents / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });

function readKey(): string {
  const key = new URLSearchParams(location.hash.slice(1)).get("key");
  if (key) { sessionStorage.setItem("key", key); history.replaceState(null, "", location.pathname + location.search); }
  return sessionStorage.getItem("key") ?? "";
}

async function call<T>(key: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(path, { method: body ? "POST" : "GET", headers: { authorization: `Bearer ${key}`, ...(body ? { "content-type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  const got = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(got.error ?? `The server answered ${r.status}`);
  return got as T;
}

export function App() {
  const [key, setKey] = useState(readKey);
  const [d, setD] = useState<Overview | null>(SAVED ?? null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [reviewer, setReviewer] = useState("");

  const load = useCallback(async () => {
    if (SAVED || !key) return;
    try { setD(await call<Overview>(key, `/v1/skus/${encodeURIComponent(SKU)}`)); setError(""); } catch (e) { setError((e as Error).message); }
  }, [key]);
  useEffect(() => { void load(); }, [load]);

  const act = async (label: string, work: () => Promise<unknown>) => {
    setBusy(label); setError("");
    try { await work(); await load(); } catch (e) { setError((e as Error).message); } finally { setBusy(""); }
  };
  const post = (path: string, body: unknown) => call<any>(key, path, body);

  if (!d) return <main className="gate"><h1>Video ads</h1>{error && <p role="alert" className="error">{error}</p>}
    <form onSubmit={(e) => { e.preventDefault(); const k = String(new FormData(e.currentTarget).get("key")); sessionStorage.setItem("key", k); setKey(k); }}>
      <label>Operator key<input name="key" type="password" autoComplete="off" required /></label><button>Open</button></form></main>;

  const { product: p } = d;
  const latest = (r: string) => d.creatives.find((c) => c.ratio === r);
  const tv = latest("16:9"), phone = latest("9:16");
  const board = (tv ?? phone)?.board;
  const videos = [tv, phone].filter((c) => c !== undefined);
  const drafts = d.campaigns.filter((c) => c.status === "draft");
  const rival = d.competitors[0];
  const canLaunch = videos.length === 2 && videos.every((c) => c.status === "approved");

  return (
    <main>
      <header>
        <div>
          <p className="sku">{p.sku} · {p.brand}</p>
          <h1>{p.name}</h1>
          <p className="lead">{p.size}, {usd(p.priceCents)}. One script, two videos: 30 seconds for a TV and 30 seconds for a phone.</p>
        </div>
        {SAVED ? <p className="note">Saved copy. Campaigns, results and competitors here are simulated.</p> : (
          <div className="actions">
            <button disabled={!!busy} onClick={() => act("Making the videos. This takes about two minutes.", async () => { await post("/v1/intel/scan", { sku: SKU }); const r = await post("/v1/creatives/generate-batch", { skus: [SKU] }); if (r.results[0].error) throw new Error(r.results[0].error); })}>{videos.length ? "Check for changes" : "Make the videos"}</button>
          </div>)}
      </header>
      {busy && <p role="status" className="status">{busy}</p>}
      {error && <p role="alert" className="error">{error}</p>}

      {videos.length > 0 && <section aria-label="Videos">
        <div className="players">{videos.map((c) => (
          <figure key={c.id} className={c.ratio === "9:16" ? "tall" : "wide"}>
            <video controls playsInline preload="metadata" poster={c.poster} src={c.video} aria-label={`${c.ratio === "9:16" ? "Phone" : "TV"} ad for ${p.name}`} />
            <figcaption><b>{c.ratio === "9:16" ? "Phone, 1080 × 1920" : "TV, 1920 × 1080"}</b><Badge kind={c.status}>{c.status === "pending" ? "Waiting for review" : `${c.status === "approved" ? "Approved" : "Rejected"} by ${c.reviewedBy}`}</Badge></figcaption>
          </figure>))}
        </div>
        {!SAVED && videos.some((c) => c.status === "pending") && <form className="review" onSubmit={(e) => e.preventDefault()}>
          <label>Your name<input value={reviewer} onChange={(e) => setReviewer(e.target.value)} /></label>
          {[true, false].map((approve) => <button key={String(approve)} className={approve ? "" : "quiet"} disabled={!!busy || reviewer.trim().length < 2}
            onClick={() => act("Saving", async () => { for (const c of videos.filter((v) => v.status === "pending")) await post(`/v1/creatives/${c.id}/review`, { approve, reviewer }); })}>{approve ? "Approve both" : "Reject both"}</button>)}
        </form>}
      </section>}

      {board && <section>
        <h2>The script, and what backs it</h2>
        <div className="scroll"><table>
          <thead><tr><th>Scene</th><th>Spoken</th><th>On screen</th><th>Proof</th></tr></thead>
          <tbody>{board.scenes.map((s, i) => {
            const e = p.evidence.find((x) => x.id === s.evidenceId);
            return <tr key={i}><th scope="row">{SCENE[i]}<small>{TIMES[i]![0]}–{TIMES[i]![1]} s</small></th>
              <td>{s.voiceover}{i === 3 && <small>Phone: “{board.phoneCallToAction.split(". ").at(-1)}”</small>}</td>
              <td>{s.headline}{s.subheadline && <small>{s.subheadline}</small>}</td>
              <td>{e ? <><a href={e.url} target="_blank" rel="noreferrer">{e.label}</a><small>“{e.quote}”</small></> : <span className="dim">No claim to prove</span>}</td></tr>;
          })}</tbody>
        </table></div>
      </section>}

      <div className="pair">
        <section>
          <h2>Claims check</h2>
          {videos[0] ? <Checks problems={videos[0].problems} writer={videos[0].writtenBy} /> : <p className="dim">Runs when a script is written.</p>}
          <p>{p.coaUrl ? <a href={p.coaUrl}>Lab report</a> : "No lab report is on file for this product, so the ad doesn’t claim one."}</p>
          {p.labelMark && <p>The label photo shows an {p.labelMark} mark. We haven’t looked it up with the certifier.</p>}
        </section>
        <section>
          <h2>The gap we answer {rival?.simulated && <Badge kind="sim">Simulated</Badge>}</h2>
          {rival ? <><p><b>{rival.competitor_name}</b>, {Number(rival.duration_seconds) || "?"} seconds</p>{rival.transcript && <blockquote>{rival.transcript}</blockquote>}
            <ul>{rival.identified_gaps.map((g: string) => <li key={g}>{g}</li>)}</ul></> : <p className="dim">No competitor ads read yet.</p>}
        </section>
      </div>

      <section>
        <h2>Campaigns {d.campaigns.some((c) => c.simulated) && <Badge kind="sim">Simulated</Badge>}</h2>
        {!SAVED && <div className="actions">
          {!d.campaigns.length && <button disabled={!!busy || !canLaunch} onClick={() => act("Making drafts", () => post("/v1/campaigns/launch", { sku: SKU, platforms: Object.keys(PLATFORM), dailyBudgetCents: 20_000 }))}>Make 4 draft campaigns at $200 a day</button>}
          {drafts.length > 0 && <button disabled={!!busy} onClick={() => act("Starting", async () => { for (const c of drafts) await post(`/v1/campaigns/${c.id}/start`, {}); })}>Start {drafts.length} campaigns</button>}
          {d.campaigns.some((c) => c.status === "active") && <>
            <button className="quiet" disabled={!!busy} onClick={() => act("Adding a made-up day", () => post("/v1/campaigns/simulate-day", { sku: SKU }))}>Simulate a day</button>
            <button disabled={!!busy} onClick={() => act("Running the budget rules", () => post("/v1/campaigns/optimize", {}))}>Run the budget rules</button></>}
        </div>}
        {d.campaigns.length ? <div className="scroll"><table className="nums">
          <thead><tr><th>Where</th><th>Status</th><th>Watched to the end</th><th>Spent</th><th>Sales</th><th>Sales per $1</th><th>Decision</th><th>Daily budget</th></tr></thead>
          <tbody>{d.campaigns.map((c) => <tr key={c.id}>
            <th scope="row">{PLATFORM[c.platform]}</th><td><Badge kind={c.status}>{{ draft: "Draft", active: "Running", paused: "Stopped", completed: "Done" }[c.status]}</Badge></td>
            <td>{c.impressions ? `${Math.round((c.completions / c.impressions) * 100)}% of ${c.impressions.toLocaleString("en-US")}` : "–"}</td>
            <td>{c.spendCents ? usd(c.spendCents) : "–"}</td><td>{c.spendCents ? usd(c.revenueCents) : "–"}</td><td><b>{c.spendCents ? `$${c.roas.toFixed(2)}` : "–"}</b></td>
            <td className="why">{c.decision ? <><b>{ACTION[c.decision.action]}</b><small>{c.decision.reason}</small></> : "–"}</td><td>{usd(c.budgetCents)}</td></tr>)}</tbody>
        </table></div> : <p className="dim">{canLaunch ? "None yet." : "Both videos need approval first."}</p>}
        <p className="dim">The rules: judge from $50 spent, stop under $1.20, raise 25% from $3.00, at most once a day and up to $5,000.</p>
      </section>

      {d.vast && <section>
        <h2>What a TV ad server gets</h2>
        <details><summary>VAST 4.2 tag</summary><pre tabIndex={0}>{d.vast}</pre></details>
        <details><summary>OpenRTB 2.6 deal</summary><pre tabIndex={0}>{JSON.stringify(d.campaigns.find((c) => c.deal && c.status === "active")?.deal, null, 2)}</pre></details>
      </section>}
    </main>
  );
}

function Checks({ problems, writer }: { problems: string[]; writer: string }) {
  if (problems.length) return <ul className="error">{problems.map((x) => <li key={x}>{x}</li>)}</ul>;
  return <><p>Script by: {writer}. Passed all of these:</p><ul className="ok">
    <li>No treatment words and no disease names</li><li>Every number is in the product record</li><li>Every benefit is word for word from its source</li><li>The words fit the time of each scene</li></ul></>;
}

const Badge = ({ kind, children }: { kind: string; children: ReactNode }) => <span className={`badge ${kind}`}>{children}</span>;

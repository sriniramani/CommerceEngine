import { useEffect, useState } from "react";
import { type TraceEvent, type Verdict, api, plain, skillName } from "../lib";
import { Badge, Notice, Panel } from "../ui";
import { VERDICTS } from "./Review";

interface TraceData {
  events: TraceEvent[];
  audit: { intact: boolean; events: number };
  sent_to_agents: Record<string, unknown>;
}

const EVENTS: Record<string, string> = {
  consent_given: "You agreed to the privacy notice",
  intake_updated: "Answers saved",
  products_suggested: "Products suggested",
  cart_changed: "Cart changed",
  checks_completed: "All checks finished",
  approval_requested: "Approval requested",
  approval_decided: "Clinician decision",
  payment_token_issued: "Payment token created",
  order_completed: "Order completed",
  card_reviewed: "Critic reviewed the care card",
  card_image_stored: "Care card image stored",
  chat_reply: "Chat reply",
  session_scored: "Session scored",
};

function Event({ e }: { e: TraceEvent }) {
  const skill = e.actor.startsWith("skill:");
  const known = VERDICTS[e.verdict as Verdict];
  const lines = [...(e.detail.findings ?? []), ...(e.detail.advice ?? [])] as string[];
  return (
    <li className="py-3">
      <details>
        <summary className="flex cursor-pointer items-start justify-between gap-3 text-sm">
          <span>
            <span className="font-medium">
              {skill ? skillName(e.actor.slice(6)) : (EVENTS[e.event] ?? e.event)}
            </span>
            <span className="block text-slate-600">
              #{e.seq}, {new Date(e.at).toLocaleTimeString()}
              {skill && `, ${e.detail.duration_ms} ms`}
            </span>
          </span>
          {known ? <Badge tone={known[0]}>{known[1]}</Badge> : e.verdict && <Badge tone="info">{e.verdict}</Badge>}
        </summary>
        <div className="mt-3 space-y-2 text-sm leading-6 text-slate-700">
          {lines.map((l) => (
            <p key={l}>{plain(l)}</p>
          ))}
          {skill && (
            <p className="text-slate-600">
              Read only: {e.detail.inputs_used.join(", ")}. Source: {e.detail.sources}. Skill{" "}
              version {e.detail.version}, fingerprint {e.detail.skill_sha256.slice(0, 12)}.
            </p>
          )}
          {!skill && (
            <pre tabIndex={0} className="overflow-auto rounded-lg bg-slate-100 p-3 text-xs leading-5">
              {JSON.stringify(e.detail, null, 2)}
            </pre>
          )}
        </div>
      </details>
    </li>
  );
}

export default function Trace({ onClose }: { onClose: () => void }) {
  const [data, setData] = useState<TraceData>();
  const [error, setError] = useState("");
  useEffect(() => {
    api<TraceData>("GET", "/api/session/trace").then(setData, (e: Error) => setError(e.message));
  }, []);
  return (
    <Panel side title="How decisions were made" onClose={onClose}>
      {error && <Notice tone="stop">{error}</Notice>}
      {data && (
        <>
          <Notice tone={data.audit.intact ? "go" : "stop"}>
            {data.audit.intact
              ? `Log verified: all ${data.audit.events} linked entries on this system are unchanged.`
              : "The log has been altered."}
          </Notice>
          <details className="rounded-xl border border-slate-200 p-4 text-sm">
            <summary className="cursor-pointer font-medium">What the checks know about you</summary>
            <pre tabIndex={0} className="mt-3 overflow-auto rounded-lg bg-slate-100 p-3 text-xs leading-5">
              {JSON.stringify(data.sent_to_agents, null, 2)}
            </pre>
          </details>
          <ul className="divide-y divide-slate-200">
            {[...data.events].reverse().map((e) => (
              <Event key={e.seq} e={e} />
            ))}
          </ul>
        </>
      )}
    </Panel>
  );
}

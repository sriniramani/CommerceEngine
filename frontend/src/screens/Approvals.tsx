import { type FormEvent, useState } from "react";
import { type Approval, api, plain } from "../lib";
import { Button, Decide, Field, Notice, card, input } from "../ui";

type Role = "MD" | "AME";
const ROLES: Record<Role, string> = { MD: "Doctor (MD)", AME: "Aviation medical examiner (AME)" };

function Request({
  item,
  role,
  reviewer,
  headers,
  onDone,
}: {
  item: Approval;
  role: Role;
  reviewer: string;
  headers: Record<string, string>;
  onDone: () => void;
}) {
  const [ruling, setRuling] = useState<"decline" | "approve">("decline");
  const [note, setNote] = useState("");
  const [error, setError] = useState("");

  async function submit(e: FormEvent) {
    e.preventDefault();
    setError("");
    try {
      const body = { role, approve: ruling === "approve", reviewer, note };
      await api("POST", `/api/review/${item.id}`, body, headers);
      onDone();
    } catch (err) {
      setError((err as Error).message);
    }
  }

  return (
    <form onSubmit={submit} className={`${card} space-y-5 p-6`}>
      <div>
        <h2 className="font-semibold">{ROLES[role]}</h2>
        <p className="text-sm text-slate-600">
          Request {item.id}, {new Date(item.created_at).toLocaleString()}
        </p>
      </div>
      <ul className="list-disc space-y-1 pl-5 text-sm leading-6">
        {item.reasons[role].map((r) => (
          <li key={r}>{plain(r)}</li>
        ))}
      </ul>
      <details className="text-sm">
        <summary className="cursor-pointer font-medium">Full packet (FHIR, no name)</summary>
        <pre tabIndex={0} className="mt-3 max-h-64 overflow-auto rounded-lg bg-slate-100 p-3 text-xs leading-5">
          {JSON.stringify(item.bundle, null, 2)}
        </pre>
      </details>
      <Decide
        legend="Your decision"
        value={ruling}
        onChange={setRuling}
        options={[
          { key: "decline", title: "Decline", detail: "The member goes back to the safer options.", safest: true },
          { key: "approve", title: "Approve this exact order", detail: "Any change to it cancels the approval." },
        ]}
      />
      <Field label="Note to the member (optional)">
        <input className={input} maxLength={200} value={note} onChange={(e) => setNote(e.target.value)} />
      </Field>
      {error && <Notice tone="stop">{error}</Notice>}
      <Button type="submit">Save decision</Button>
    </form>
  );
}

/** Where a real clinician works. It needs its own key, separate from the admin key. */
export default function Approvals() {
  const [key, setKey] = useState("");
  const [reviewer, setReviewer] = useState("");
  const [queue, setQueue] = useState<Approval[]>();
  const [error, setError] = useState("");
  const headers = { "X-Reviewer-Key": key };

  async function load(e?: FormEvent) {
    e?.preventDefault();
    setError("");
    try {
      setQueue(await api<Approval[]>("GET", "/api/review", undefined, headers));
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (!queue)
    return (
      <form onSubmit={load} className="max-w-md space-y-5 py-8">
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Clinician approvals</h1>
        <Field label="Your name">
          <input className={input} required minLength={2} maxLength={60} value={reviewer} onChange={(e) => setReviewer(e.target.value)} />
        </Field>
        <Field label="Reviewer key">
          <input className={input} type="password" autoComplete="off" required value={key} onChange={(e) => setKey(e.target.value)} />
        </Field>
        {error && <Notice tone="stop">{error}</Notice>}
        <Button type="submit">Open</Button>
      </form>
    );
  const open = queue.flatMap((item) =>
    (Object.keys(item.reasons) as Role[]).filter((r) => !item.decisions[r]).map((role) => ({ item, role })),
  );
  return (
    <div className="space-y-6 py-8">
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Clinician approvals</h1>
        <Button kind="quiet" onClick={() => load()}>
          Refresh
        </Button>
      </div>
      {error && <Notice tone="stop">{error}</Notice>}
      {open.length === 0 && <Notice tone="info">No one is waiting for a decision.</Notice>}
      {open.map(({ item, role }) => (
        <Request key={item.id + role} item={item} role={role} reviewer={reviewer} headers={headers} onDone={load} />
      ))}
    </div>
  );
}

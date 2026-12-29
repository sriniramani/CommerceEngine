import { useEffect, useState } from "react";
import { type Approval, type Session, api } from "../lib";
import { Badge, Button, Notice, Panel } from "../ui";

const ROLES = { MD: "Doctor (MD)", AME: "Aviation medical examiner (AME)" };

export default function ApprovalDialog({
  session,
  onClose,
}: {
  session: Session;
  onClose: () => void;
}) {
  const [approval, setApproval] = useState<Approval>();
  const [error, setError] = useState("");

  useEffect(() => {
    api<Approval>("POST", "/api/session/approval").then(setApproval, (e: Error) =>
      setError(e.message),
    );
  }, []);

  const pending = approval?.status === "PENDING";
  useEffect(() => {
    if (!pending) return;
    const timer = setInterval(() => {
      api<Approval>("GET", "/api/session/approval").then(setApproval, () => {});
    }, 3000);
    return () => clearInterval(timer);
  }, [pending]);

  async function simulate(role: string, approve: boolean) {
    setError("");
    try {
      setApproval(
        await api<Approval>("POST", "/api/simulate/clinician", {
          role,
          approve,
          reviewer: "Simulated clinician",
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <Panel title="Clinician approval" onClose={onClose}>
      {error && <Notice tone="stop">{error}</Notice>}
      {approval && (
        <>
          <div className="flex items-center justify-between" aria-live="polite">
            <span className="text-sm text-slate-600">Request {approval.id}</span>
            {approval.status === "PENDING" && <Badge tone="warn">Pending</Badge>}
            {approval.status === "APPROVED" && <Badge tone="go">Approved</Badge>}
            {approval.status === "REJECTED" && <Badge tone="stop">Not approved</Badge>}
          </div>
          {(Object.entries(approval.reasons) as ["MD" | "AME", string[]][]).map(([role, why]) => {
            const decision = approval.decisions[role];
            return (
              <section key={role} className="rounded-xl border border-slate-200 p-4">
                <div className="flex items-center justify-between gap-3">
                  <h3 className="font-semibold">{ROLES[role]}</h3>
                  {decision && (
                    <Badge tone={decision.approved ? "go" : "stop"}>
                      {decision.approved ? "Approved" : "Declined"}
                    </Badge>
                  )}
                </div>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-6 text-slate-700">
                  {why.map((reason) => (
                    <li key={reason}>{reason}</li>
                  ))}
                </ul>
                {decision?.note && <p className="mt-3 text-sm">Their note: {decision.note}</p>}
                {session.simulation && pending && !decision && (
                  <div className="mt-4 flex flex-wrap gap-3">
                    <Button onClick={() => simulate(role, true)}>Simulate approval</Button>
                    <Button kind="quiet" onClick={() => simulate(role, false)}>
                      Simulate decline
                    </Button>
                  </div>
                )}
              </section>
            );
          })}
          {approval.reasons.AME && (
            <Notice tone="warn">
              Approval covers buying these items. It doesn't clear you to fly. The waiting times
              still apply.
            </Notice>
          )}
          <details className="rounded-xl border border-slate-200 p-4 text-sm">
            <summary className="cursor-pointer font-medium">
              What the clinician receives (FHIR, no name or member ID)
            </summary>
            <p className="mt-3 break-all text-slate-600">
              {approval.signature.algorithm} signature: {approval.signature.value}
            </p>
            <pre
              tabIndex={0}
              className="mt-3 max-h-64 overflow-auto rounded-lg bg-slate-100 p-3 text-xs leading-5"
            >
              {JSON.stringify(approval.bundle, null, 2)}
            </pre>
          </details>
          <Button className="w-full" onClick={onClose} kind={pending ? "quiet" : "primary"}>
            {pending ? "Close and wait" : approval.status === "REJECTED" ? "See safer options" : "Back to review"}
          </Button>
        </>
      )}
    </Panel>
  );
}

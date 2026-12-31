import type { Scores } from "@/lib/api";

const PARTS = [["seo", "Search (SEO)", "35% of the total"], ["aeo", "Answer engines (AEO)", "35%"],
  ["geo", "AI citations (GEO)", "30%"], ["overall", "Overall", ""]] as const;
const HATCH = "repeating-linear-gradient(135deg, var(--ours) 0 3px, transparent 3px 7px)";

export function Bar({ value, kind, name }: { value: number; kind: "ours" | "leader" | "plan"; name: string }) {
  return (
    <div className="flex items-center gap-2" title={`${name}: ${value} of 100`}>
      <div className="h-3 flex-1 rounded-r bg-fill">
        <div
          className={`h-3 rounded-r ${kind === "plan" ? "border border-ours" : ""}`}
          style={{
            width: `${Math.max(value, 0.5)}%`,
            background: kind === "plan" ? HATCH : `var(--${kind})`,
          }}
        />
      </div>
      <span className="w-10 text-right text-sm tabular-nums">{value}</span>
    </div>
  );
}

export function Legend({ leader, ours = "Our page now", plan = true }: { leader: string; ours?: string; plan?: boolean }) {
  const item = "inline-flex items-center gap-2";
  return (
    <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
      <span className={item}><i className="size-3 rounded-sm bg-ours" /> {ours}</span>
      <span className={item}><i className="size-3 rounded-sm bg-leader" /> {leader}</span>
      {plan && <span className={item}><i className="size-3 rounded-sm border border-ours" style={{ background: HATCH }} /> Our new draft</span>}
    </div>
  );
}

/** Every bar carries its number, so the chart is also its own table. */
export function ScoreChart({ ours, theirs, projected, leader }: {
  ours: Scores; theirs: Scores | null; projected: Scores | null; leader: string;
}) {
  return (
    <div className="rounded-lg border border-line bg-card p-4">
      <Legend leader={leader} plan={!!projected} />
      <dl className="mt-4 grid gap-x-8 gap-y-5 md:grid-cols-2">
        {PARTS.map(([key, name, share]) => (
          <div key={key}>
            <dt className="mb-1.5 text-sm font-medium">{name} {share && <span className="font-normal text-soft">{share}</span>}</dt>
            <dd className="space-y-1">
              <Bar kind="ours" value={ours[key]} name="Our page now" />
              {theirs && <Bar kind="leader" value={theirs[key]} name={leader} />}
              {projected && <Bar kind="plan" value={projected[key]} name="Our new draft" />}
            </dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

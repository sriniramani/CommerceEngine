"use client";
import Link from "@/components/link";
import { Bar, Legend } from "@/components/scores";
import { Progress } from "@/components/progress";
import { Page, Section, Table, Waiting } from "@/components/ui";
import { useApi, type Overview } from "@/lib/api";

export default function Scorecards() {
  const { data, error } = useApi<Overview>("overview");
  if (!data) return <Page title="Scorecards"><Waiting error={error} what="the scorecards" /></Page>;
  const waiting = data.status.pending_hitl ?? 0;
  return (
    <Page title="Scorecards" note="The ten best sellers, scored from 0 to 100 against the page that leads each search.">
      {!data.log_intact && <p role="alert" className="font-medium text-bad">The log has been changed from outside. Check it before you approve anything.</p>}
      <p>
        {waiting ? <Link className="text-accent underline" href="/review/">{waiting} {waiting === 1 ? "draft needs" : "drafts need"} your review</Link> : "No drafts are waiting for review."}
      </p>
      {data.progress.length > 1 && (
        <Section title="Average score over time">
          <Progress points={data.progress} ours="Our pages" leader="Leading pages" />
        </Section>
      )}
      {data.products.length === 0 ? (
        <p>No product has been audited yet. <Link className="text-accent underline" href="/run/">Run the audit</Link>.</p>
      ) : (
        <div className="space-y-3">
          <Legend leader="Leading page" plan={data.products.some((p) => p.projected)} />
          <Table label="Scores of the best sellers" head={["Rank", "Product", "Sold in 90 days", "Leading brand", <span key="s" className="block min-w-64">Overall score</span>]}>
            {data.products.map((p) => (
              <tr key={p.sku}>
                <td className="tabular-nums">{p.rank}</td>
                <td><Link className="text-accent underline" href={`/product/?sku=${encodeURIComponent(p.sku)}`}>{p.name}</Link><br /><span className="text-soft">{p.sku}, ${p.price.toFixed(2)}</span>{!!p.change && <span className="block">{p.change > 0 ? "Up" : "Down"} {Math.abs(p.change)} points since the first audit</span>}</td>
                <td className="tabular-nums">{p.units.toLocaleString("en-US")}</td>
                <td>{p.leader ?? "None found"}</td>
                <td className="space-y-1">
                  {p.ours ? <Bar kind="ours" value={p.ours.overall} name="Our page now" /> : "Not audited yet"}
                  {p.theirs && <Bar kind="leader" value={p.theirs.overall} name={p.leader ?? "Leading page"} />}
                  {p.projected && <Bar kind="plan" value={p.projected.overall} name="Our new draft" />}
                </td>
              </tr>
            ))}
          </Table>
        </div>
      )}
    </Page>
  );
}

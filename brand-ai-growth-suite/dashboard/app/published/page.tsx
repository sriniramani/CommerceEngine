"use client";
import Link from "@/components/link";
import { Page, Section, Table, Waiting } from "@/components/ui";
import { useApi, type Row } from "@/lib/api";

const FILES = [["openai.jsonl", "OpenAI product feed"], ["openai.csv", "OpenAI product feed, as a table"],
  ["google.xml", "Google Merchant Center, also read by Gemini"], ["llms.txt", "Index for AI crawlers"]];

export default function Feeds() {
  const { data, error } = useApi<Row[]>("assets");
  if (!data) return <Page title="Feeds"><Waiting error={error} what="the feeds" /></Page>;
  const live = data.filter((r) => r.program === "feeds" && r.status === "published");
  return (
    <Page title="Feeds" note="Only drafts that a person approved and then published appear here. These addresses work without a sign-in, so engines can read them.">
      <Section title="Files">
        <ul className="space-y-2">
          {FILES.map(([file, what]) => <li key={file}><a className="text-accent underline" href={`/feeds/${file}`}>{file}</a> <span className="text-soft">{what}</span></li>)}
        </ul>
      </Section>
      <Section title="Published products">
        {live.length === 0 ? <p>Nothing is published yet. <Link className="text-accent underline" href="/review/?program=feeds">Review the feed drafts</Link>.</p> : (
          <Table label="Published products" head={["Product", "Text", "Judge score"]}>
            {live.map((r) => (
              <tr key={r.id}><td>{r.sku}</td><td><Link className="text-accent underline" href={`/review/?id=${r.id}`}>{r.title}</Link></td><td className="tabular-nums">{r.score}</td></tr>
            ))}
          </Table>
        )}
      </Section>
    </Page>
  );
}

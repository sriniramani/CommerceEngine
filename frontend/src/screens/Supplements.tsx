import { type FormEvent, useState } from "react";
import { type Session, api } from "../lib";
import { Badge, Button, Choice, Notice, Panel, card, input } from "../ui";
import Plan from "./Plan";

interface Node {
  id: string;
  kind: string;
  label: string;
  held: boolean;
}
interface Edge {
  start: string;
  end: string;
  says: string;
  source: string;
  warns: boolean;
}
interface Said {
  text: string;
  about: string;
  title: string;
  source: string;
  reviewed: string;
  url: string;
}
interface Answer {
  status: "answered" | "no_evidence" | "declined" | "refer" | "emergency" | "blocked" | "none";
  text: string;
  nodes: Node[];
  edges: Edge[];
  paths: string[];
  studies: {
    number: number;
    pmid: string;
    title: string;
    journal: string;
    year: number;
    kind: string;
    says: string;
    url: string;
  }[];
  held: { name: string; why: string; source: string; url: string; quote: string }[];
  offers: {
    sku: string;
    title: string;
    price: string;
    size: string;
    product_url: string;
    label_warning: string;
    california_warning: string;
    ask_first_if: string[];
  }[];
  steps: string[];
  official: Said[];
  further: Said[];
  notice: string;
  // Answers from the nutrition textbook have these too.
  quotes?: { number: number; text: string; page: number }[];
  amounts?: { who: string; amount: string; source: string; url: string }[];
  foods?: { food: string; serving: string; amount: string; nutrient: string; page: number }[];
  seen?: { name: string; url: string; price: string }[];
}

const MODES = { graph: "Supplements", nutrition: "Food and nutrients", plan: "A nutrition plan" };
type Mode = keyof typeof MODES;

const EXAMPLES = {
  graph: [
    "Something for joints",
    "Something for sleep that won't upset my stomach",
    "Is ashwagandha effective for stress?",
    "What supplements interact with blood thinners?",
  ],
  nutrition: [
    "What should vegans watch for?",
    "Which foods are high in iron?",
    "How much calcium does a woman of 60 need?",
    "Does vitamin C help iron absorption?",
  ],
};
const COLUMNS = [
  { title: "Your question, and what to watch", kinds: ["need", "topic", "group", "medicine", "point", "effect"] },
  { title: "Ingredients", kinds: ["ingredient"] },
  { title: "Studies, foods, pages and products", kinds: ["study", "helper", "food", "page", "product"] },
];
const FILL: Record<string, string> = {
  need: "#e6edfb",
  topic: "#e6edfb",
  medicine: "#fdeceb",
  effect: "#fdeceb",
  ingredient: "#e2f1ec",
  study: "#f3eefb",
  product: "#fdf3de",
  group: "#e6edfb",
  point: "#e6edfb",
  helper: "#e2f1ec",
  food: "#eef6dc",
  page: "#e8edf1",
};
const WIDE = 270;
const GAP = 120;
const HIGH = 46;
const STEP = 58;
const TOP = 40;
const MOST = 8;

function lines(label: string): string[] {
  const out = [""];
  for (const word of label.split(" ")) {
    const last = out[out.length - 1];
    if (`${last} ${word}`.trim().length > 34) out.push(word);
    else out[out.length - 1] = `${last} ${word}`.trim();
  }
  return out.length > 2 ? [out[0], `${out[1].slice(0, 32)}…`] : out;
}

/** The links the answer walked. Every line is also listed in words, so nothing needs the picture. */
function Graph({ nodes, edges }: { nodes: Node[]; edges: Edge[] }) {
  const late: Record<string, number> = { medicine: 1, point: 1, effect: 2, food: 1, page: 2, product: 3 };
  const place = new Map<string, [number, number]>();
  const columns = COLUMNS.map((c) => ({
    ...c,
    rows: nodes
      .filter((n) => c.kinds.includes(n.kind))
      .sort((a, b) => (late[a.kind] ?? 0) - (late[b.kind] ?? 0)),
  })).filter((c) => c.rows.length);
  columns.forEach((c, x) =>
    c.rows.slice(0, MOST).forEach((n, y) => place.set(n.id, [x * (WIDE + GAP), TOP + y * STEP])),
  );
  const rows = Math.max(...columns.map((c) => Math.min(c.rows.length, MOST + 0.5)));
  const width = columns.length * (WIDE + GAP) - GAP;
  return (
    <svg
      viewBox={`-2 0 ${width + 4} ${TOP + rows * STEP}`}
      role="img"
      aria-label="The links behind this answer"
      className="w-full"
    >
      {edges
        .filter((e) => `${e.start} ${e.end}`.includes("ingredient:"))
        .map((e, n) => {
          const [a, b] = [place.get(e.start), place.get(e.end)];
          if (!a || !b) return null;
          const [from, to] = a[0] < b[0] ? [a[0] + WIDE, b[0]] : [a[0], b[0] + WIDE];
          const [y1, y2, mid] = [a[1] + HIGH / 2, b[1] + HIGH / 2, (from + to) / 2];
          return (
            <path
              key={n}
              d={`M${from} ${y1} C${mid} ${y1},${mid} ${y2},${to} ${y2}`}
              fill="none"
              strokeWidth="1.8"
              stroke={e.warns ? "#b3261e" : "#94a3b8"}
              strokeDasharray={e.warns ? "5 3" : undefined}
            >
              <title>{`${e.says} (${e.source})`}</title>
            </path>
          );
        })}
      {columns.map((c, x) => (
        <g key={c.title}>
          <text x={x * (WIDE + GAP)} y="20" fontSize="14" fontWeight="600" fill="#475569">
            {c.title}
          </text>
          {c.rows.slice(0, MOST).map((n) => {
            const [left, top] = place.get(n.id)!;
            const text = lines(n.label);
            return (
              <g key={n.id}>
                <rect
                  x={left}
                  y={top}
                  width={WIDE}
                  height={HIGH}
                  rx="9"
                  fill={FILL[n.kind]}
                  stroke={n.held ? "#b3261e" : "#94a3b8"}
                  strokeWidth={n.held ? 2 : 1}
                  strokeDasharray={n.held ? "5 3" : undefined}
                />
                {text.map((t, i) => (
                  <text
                    key={i}
                    x={left + 12}
                    y={top + (text.length > 1 ? 19 : 28) + i * 16}
                    fontSize="14"
                    fill="#0f172a"
                  >
                    {t}
                  </text>
                ))}
              </g>
            );
          })}
          {c.rows.length > MOST && (
            <text x={x * (WIDE + GAP)} y={TOP + MOST * STEP + 14} fontSize="14" fill="#475569">
              and {c.rows.length - MOST} more, listed below
            </text>
          )}
        </g>
      ))}
    </svg>
  );
}

const TONE = { emergency: "stop", refer: "warn", declined: "warn", blocked: "warn" } as const;
const link = "font-medium text-emerald-800 underline underline-offset-4";

export default function Supplements({
  session,
  onClose,
}: {
  session: Session;
  onClose: () => void;
}) {
  const [mode, setMode] = useState<Mode>("graph");
  const [text, setText] = useState("");
  const [answer, setAnswer] = useState<Answer>();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const known = [...session.medications, ...session.allergies.map((a) => `${a} allergy`)];

  async function ask(question: string) {
    if (!question.trim() || busy) return;
    setText(question);
    setBusy(true);
    setError("");
    try {
      setAnswer(await api<Answer>("POST", `/api/supplements/${mode}`, { question }));
    } catch (e) {
      setError((e as Error).message);
      setAnswer(undefined);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel wide title="Supplements and nutrition" onClose={onClose}>
      <div role="radiogroup" aria-label="What to look up" className="flex flex-wrap gap-2">
        {Object.entries(MODES).map(([k, name]) => (
          <Choice
            key={k}
            selected={mode === k}
            onClick={() => {
              setMode(k as Mode);
              setAnswer(undefined);
              setError("");
            }}
          >
            {name}
          </Choice>
        ))}
      </div>
      {mode === "plan" && <Plan />}
      {mode !== "plan" && <form
        className="flex gap-3"
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          ask(text);
        }}
      >
        <input
          className={input}
          aria-label="Your question about supplements"
          placeholder="What do you need, or what do you want to know?"
          maxLength={500}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <Button type="submit" disabled={busy || !text.trim()}>
          {busy ? "Looking" : "Ask"}
        </Button>
      </form>}
      {mode !== "plan" && !answer && (
        <div className="flex flex-wrap gap-2">
          {EXAMPLES[mode].map((q) => (
            <Button key={q} kind="quiet" onClick={() => ask(q)}>
              {q}
            </Button>
          ))}
        </div>
      )}
      <p className="text-sm text-slate-600">
        {known.length
          ? `Checked against what you told us: ${known.join(", ")}.`
          : "You told us about no medicines or allergies. Add them to your answers for a safer check."}{" "}
        Supplements are not part of your benefit.
      </p>
      {mode !== "plan" && <div aria-live="polite" className="space-y-6">
        {error && <Notice tone="stop">{error}</Notice>}
        {answer && (
          <>
            <Notice tone={TONE[answer.status as keyof typeof TONE] ?? "info"}>
              {answer.text.split("\n").map((t, n) => (
                <p key={n} className={n ? "mt-2" : ""}>
                  {t}
                </p>
              ))}
            </Notice>
            {!!answer.amounts?.length && (
              <section>
                <h3 className="font-semibold">Daily amounts</h3>
                <ul className="mt-3 space-y-1 text-sm leading-6">
                  {answer.amounts.map((a) => (
                    <li key={`${a.who} ${a.amount}`}>
                      {a.who}: <strong>{a.amount}</strong>{" "}
                      <a className={link} href={a.url} target="_blank" rel="noopener">
                        {a.source}
                      </a>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {!!answer.quotes?.length && (
              <section>
                <h3 className="font-semibold">In the book's words</h3>
                <ol className="mt-3 space-y-2 text-sm leading-6">
                  {answer.quotes.map((q) => (
                    <li key={q.number}>
                      {q.number}. <q>{q.text}</q> Page {q.page}.
                    </li>
                  ))}
                </ol>
              </section>
            )}
            {answer.official.length > 0 && (
              <section>
                <h3 className="font-semibold">What official pages say</h3>
                <ul className="mt-3 space-y-2 text-sm leading-6">
                  {answer.official.map((s) => (
                    <li key={s.url + s.text}>
                      <q>{s.text}</q>{" "}
                      <a className={link} href={s.url} target="_blank" rel="noopener">
                        {s.source}: {s.title}
                      </a>
                      {s.reviewed && `, reviewed ${s.reviewed}`}
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {answer.further.length > 0 && (
              <section>
                <h3 className="font-semibold">Read more</h3>
                <ul className="mt-3 list-disc space-y-1 pl-5 text-sm leading-6">
                  {answer.further.map((s) => (
                    <li key={s.url}>
                      <a className={link} href={s.url} target="_blank" rel="noopener">
                        {s.title}
                      </a>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {!!answer.seen?.length && (
              <p className="text-sm leading-6">
                Seen for sale elsewhere:{" "}
                {answer.seen.map((s) => (
                  <a key={s.url} className={link} href={s.url} target="_blank" rel="noopener">
                    {s.name}
                  </a>
                ))}
              </p>
            )}
            {answer.edges.length > 0 && (
              <section>
                <h3 className="font-semibold">How we got there</h3>
                <div className={`${card} mt-3 overflow-x-auto p-4`}>
                  <div className="min-w-[640px]">
                    <Graph nodes={answer.nodes} edges={answer.edges} />
                  </div>
                </div>
                <details className="mt-3 text-sm leading-6">
                  <summary className="cursor-pointer font-medium text-slate-700">
                    These links in words
                  </summary>
                  <ul className="mt-2 list-disc space-y-1 pl-5">
                    {[...new Set(answer.paths)].map((p) => (
                      <li key={p}>{p}</li>
                    ))}
                  </ul>
                </details>
              </section>
            )}
            {answer.offers.length > 0 && (
              <section>
                <h3 className="font-semibold">Products that contain these ingredients</h3>
                <ul className="mt-3 grid gap-3 sm:grid-cols-2">
                  {answer.offers.map((o) => (
                    <li key={o.sku} className={`${card} p-4 text-sm leading-6`}>
                      <div>
                        <p className="font-medium">{o.title}</p>
                        <p className="text-slate-600">
                          {o.price}, {o.size}
                        </p>
                        {o.california_warning && (
                          <p className="text-rose-800">California: {o.california_warning}</p>
                        )}
                        <a className={link} href={o.product_url} target="_blank" rel="noopener">
                          Store page
                        </a>
                      </div>
                    </li>
                  ))}
                </ul>
              </section>
            )}
            {answer.held.length > 0 && (
              <section>
                <h3 className="font-semibold">Held back or listed</h3>
                <ul className="mt-3 space-y-2 text-sm leading-6">
                  {answer.held.slice(0, 12).map((h) => (
                    <li key={h.name}>
                      <Badge tone="warn">{h.name}</Badge> {h.why}{" "}
                      {h.quote && <q className="text-slate-700">{h.quote}</q>}{" "}
                      <a className={link} href={h.url} target="_blank" rel="noopener">
                        {h.source}
                      </a>
                    </li>
                  ))}
                  {answer.held.length > 12 && <li>And {answer.held.length - 12} more.</li>}
                </ul>
              </section>
            )}
            {answer.studies.length > 0 && (
              <section>
                <h3 className="font-semibold">Studies quoted</h3>
                <ol className="mt-3 space-y-2 text-sm leading-6">
                  {answer.studies.map((s) => (
                    <li key={s.pmid}>
                      {s.number}.{" "}
                      <a className={link} href={s.url} target="_blank" rel="noopener">
                        {s.title}
                      </a>{" "}
                      {s.kind[0].toUpperCase() + s.kind.slice(1)}, {s.journal}, {s.year}. {s.says}
                    </li>
                  ))}
                </ol>
              </section>
            )}
            <p className="text-sm text-slate-600">{answer.notice}</p>
          </>
        )}
      </div>}
    </Panel>
  );
}

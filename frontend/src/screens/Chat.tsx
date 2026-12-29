import { Send } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { type Session, api } from "../lib";
import { Button, Notice, Panel, input } from "../ui";

/** The agent's replies use bold, italics, quotes and lists only. Text is never used as HTML. */
function Text({ value }: { value: string }) {
  const inline = (line: string): ReactNode[] =>
    line
      .replace(/\\\*/g, "∗")
      .split(/(\*\*[^*]+\*\*|\*[^*]+\*)/)
      .map((part, n) =>
        part.startsWith("**") ? (
          <strong key={n}>{part.slice(2, -2)}</strong>
        ) : part.startsWith("*") && part.length > 2 ? (
          <em key={n}>{part.slice(1, -1)}</em>
        ) : (
          part
        ),
      );
  return (
    <>
      {value.split("\n").map((line, n) => {
        const clean = line.replace(/^>\s?/, "");
        return clean ? (
          <p key={n} className={/^(- |\d+\. )/.test(clean) ? "pl-3" : ""}>
            {inline(clean)}
          </p>
        ) : (
          <div key={n} className="h-2" />
        );
      })}
    </>
  );
}

export default function Chat({
  session,
  onChange,
  onClose,
}: {
  session: Session;
  onChange: (session: Session) => void;
  onClose: () => void;
}) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [session.messages.length]);

  async function send(e: FormEvent) {
    e.preventDefault();
    if (!text.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      onChange((await api<{ session: Session }>("POST", "/api/session/chat", { text })).session);
      setText("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel side title="Ask a question" onClose={onClose}>
      <div className="space-y-4 text-sm leading-6" aria-live="polite">
        <p className="text-slate-600">
          This is an automated assistant. Ask about items, prices, your benefit or mixing
          medicines. Please don't share your member ID or card number.
        </p>
        {session.messages.map((m, n) => (
          <div
            key={n}
            className={
              m.role === "member"
                ? "ml-12 rounded-2xl bg-emerald-700 px-4 py-3 text-white"
                : "mr-6 rounded-2xl bg-slate-100 px-4 py-3"
            }
          >
            <Text value={m.text} />
          </div>
        ))}
        {error && <Notice tone="stop">{error}</Notice>}
        <div ref={end} />
      </div>
      <form
        onSubmit={send}
        className="sticky bottom-0 -mx-6 -mb-6 flex gap-3 border-t border-slate-200 bg-white px-6 py-4"
      >
        <input
          className={input}
          aria-label="Your question"
          maxLength={1000}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <Button type="submit" disabled={busy || !text.trim()} aria-label="Send">
          <Send aria-hidden className="size-4" />
        </Button>
      </form>
    </Panel>
  );
}

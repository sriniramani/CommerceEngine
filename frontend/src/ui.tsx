import { AlertTriangle, CheckCircle2, Info, OctagonX, X } from "lucide-react";
import { type ButtonHTMLAttributes, type ReactNode, useEffect, useId, useRef } from "react";

export type Tone = "go" | "warn" | "stop" | "info";

const TONES: Record<Tone, string> = {
  go: "border-emerald-200 bg-emerald-50 text-emerald-900",
  warn: "border-amber-300 bg-amber-50 text-amber-900",
  stop: "border-rose-300 bg-rose-50 text-rose-900",
  info: "border-slate-200 bg-white text-slate-700",
};
const ICONS = { go: CheckCircle2, warn: AlertTriangle, stop: OctagonX, info: Info };
const ICON_TONES: Record<Tone, string> = {
  go: "text-emerald-600",
  warn: "text-amber-600",
  stop: "text-rose-600",
  info: "text-slate-500",
};

export function Notice({ tone, children }: { tone: Tone; children: ReactNode }) {
  const Icon = ICONS[tone];
  return (
    <div className={`flex gap-3 rounded-xl border px-4 py-3 text-sm leading-6 ${TONES[tone]}`}>
      <Icon aria-hidden className={`mt-0.5 size-5 shrink-0 ${ICON_TONES[tone]}`} />
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

/** Proposition 65 warning, laid out as 27 CCR 25603(a) describes. */
export function Prop65({ text }: { text: string }) {
  return (
    <p className="flex gap-2 rounded border-2 border-black bg-white p-2.5 text-xs leading-5 text-black">
      <svg viewBox="0 0 26 24" className="h-5 w-6 shrink-0" role="img" aria-label="Warning symbol">
        <path d="M13 2 24.5 22H1.5Z" fill="#FFD800" stroke="#000" strokeWidth="2.4" strokeLinejoin="round" />
        <path d="M13 9v6.2M13 17.4v2" stroke="#000" strokeWidth="2.4" />
      </svg>
      <span>
        <strong>WARNING:</strong> {text}
      </span>
    </p>
  );
}

export function Badge({ tone, children }: { tone: Tone; children: ReactNode }) {
  const Icon = ICONS[tone];
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium ${TONES[tone]}`}
    >
      <Icon aria-hidden className={`size-3.5 shrink-0 ${ICON_TONES[tone]}`} />
      {children}
    </span>
  );
}

export function Button({
  kind = "primary",
  className = "",
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: "primary" | "quiet" }) {
  const look =
    kind === "primary"
      ? "bg-emerald-700 text-white hover:bg-emerald-800 disabled:bg-slate-200 disabled:text-slate-500"
      : "border border-slate-300 bg-white text-slate-800 hover:bg-slate-100 disabled:text-slate-400";
  return (
    <button
      type="button"
      className={`inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-5 text-sm font-semibold transition-colors ${look} ${className}`}
      {...props}
    />
  );
}

export function Choice({
  selected,
  onClick,
  children,
  multiple = false,
}: {
  selected: boolean;
  onClick: () => void;
  children: ReactNode;
  multiple?: boolean;
}) {
  return (
    <button
      type="button"
      role={multiple ? "checkbox" : "radio"}
      aria-checked={selected}
      onClick={onClick}
      className={`min-h-11 rounded-full border px-5 text-sm font-medium transition-colors ${
        selected
          ? "border-emerald-700 bg-emerald-700 text-white"
          : "border-slate-300 bg-white text-slate-800 hover:border-slate-500"
      }`}
    >
      {children}
    </button>
  );
}

/** Options for a person to decide on. The safest is listed first and already selected. */
export function Decide<K extends string>({
  legend,
  options,
  value,
  onChange,
}: {
  legend: string;
  options: { key: K; title: string; detail: string; safest?: boolean }[];
  value: K;
  onChange: (key: K) => void;
}) {
  const name = useId();
  return (
    <fieldset>
      <legend className="font-semibold">{legend}</legend>
      <div className="mt-3 space-y-2">
        {options.map((o) => (
          <label
            key={o.key}
            className={`flex cursor-pointer gap-3 rounded-xl border p-3 text-sm leading-6 ${
              value === o.key ? "border-emerald-700 bg-emerald-50" : "border-slate-300 bg-white hover:border-slate-500"
            }`}
          >
            <input
              type="radio"
              name={name}
              checked={value === o.key}
              onChange={() => onChange(o.key)}
              className="mt-0.5 size-5 shrink-0 accent-emerald-700"
            />
            <span className="min-w-0">
              <span className="flex flex-wrap items-center gap-2 font-medium">
                {o.title}
                {o.safest && <Badge tone="go">Safest</Badge>}
              </span>
              <span className="block text-slate-700">{o.detail}</span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** Native dialog, so focus is trapped and Escape closes it. */
export function Panel({
  title,
  onClose,
  side = false,
  wide = false,
  children,
}: {
  title: string;
  onClose: () => void;
  side?: boolean;
  wide?: boolean;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    if (!dialog.open) dialog.showModal();
    return () => dialog.close();
  }, []);
  const place = side
    ? "ml-auto mr-0 my-0 h-dvh max-h-none w-full max-w-lg sm:rounded-l-2xl"
    : `m-auto max-h-[90dvh] w-[calc(100%-2rem)] ${wide ? "max-w-5xl" : "max-w-xl"} rounded-2xl`;
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => e.target === ref.current && onClose()}
      className={`bg-white p-0 text-slate-900 shadow-2xl ${place}`}
    >
      <div className="flex max-h-[inherit] min-h-full flex-col">
        <header className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-200 bg-white px-6 py-4">
          <h2 className="text-lg font-semibold">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="grid size-11 place-items-center rounded-full text-slate-600 hover:bg-slate-100"
          >
            <X aria-hidden className="size-5" />
          </button>
        </header>
        <div className="flex-1 space-y-6 px-6 py-6">{children}</div>
      </div>
    </dialog>
  );
}

export function Field({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <label className="block text-sm font-medium text-slate-800">
      {label}
      {hint && <span className="mt-0.5 block font-normal text-slate-600">{hint}</span>}
      <span className="mt-2 block">{children}</span>
    </label>
  );
}

export const input =
  "block min-h-11 w-full rounded-xl border border-slate-300 bg-white px-4 py-2 text-base font-normal text-slate-900 placeholder:text-slate-500";
export const card = "rounded-2xl border border-slate-200 bg-white";

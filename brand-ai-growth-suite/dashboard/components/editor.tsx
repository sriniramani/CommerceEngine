"use client";
import { field } from "@/components/ui";
import { label, type Json } from "@/lib/api";

/** Edits any draft. Text can change, the structure can't, so the service can always check it. */
export function Editor({ name, value, onChange }: { name: string; value: Json; onChange: (v: Json) => void }) {
  if (typeof value === "string") {
    const long = value.length > 90 || value.includes("\n") || name.endsWith("markdown");
    const id = `edit-${name}`;
    return (
      <div className="text-sm">
        <label htmlFor={id} className="mb-1 flex justify-between gap-3">
          <span className="text-soft">{label(name.split(".").pop() ?? name)}</span>
          <span className="tabular-nums text-soft">{value.length} characters</span>
        </label>
        {long
          ? <textarea id={id} className={field} rows={name.endsWith("markdown") ? 24 : 3} value={value} onChange={(e) => onChange(e.target.value)} />
          : <input id={id} className={field} value={value} onChange={(e) => onChange(e.target.value)} />}
      </div>
    );
  }
  if (Array.isArray(value))
    return (
      <fieldset className="space-y-3">
        <legend className="mb-2 text-sm font-medium">{label(name.split(".").pop() ?? name)}</legend>
        {value.map((v, i) => (
          <Editor key={i} name={`${name}.${i + 1}`} value={v} onChange={(next) => onChange(value.map((old, j) => (j === i ? next : old)))} />
        ))}
      </fieldset>
    );
  if (value && typeof value === "object")
    return (
      <div className="space-y-3">
        {Object.entries(value).map(([k, v]) => (
          <Editor key={k} name={name ? `${name}.${k}` : k} value={v} onChange={(next) => onChange({ ...value, [k]: next })} />
        ))}
      </div>
    );
  return null;
}

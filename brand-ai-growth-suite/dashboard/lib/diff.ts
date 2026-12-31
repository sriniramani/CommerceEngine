export type Part = { kind: "same" | "gone" | "new"; text: string };

/** Which lines were removed and added, by longest common subsequence. */
export function diff(before: string, after: string): Part[] {
  const a = before.split("\n").filter((l) => l.trim());
  const b = after.split("\n").filter((l) => l.trim());
  const t = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--)
    for (let j = b.length - 1; j >= 0; j--)
      t[i][j] = a[i] === b[j] ? t[i + 1][j + 1] + 1 : Math.max(t[i + 1][j], t[i][j + 1]);
  const out: Part[] = [];
  let i = 0, j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) { out.push({ kind: "same", text: a[i++] }); j++; }
    else if (i < a.length && (j === b.length || t[i + 1][j] >= t[i][j + 1])) out.push({ kind: "gone", text: a[i++] });
    else out.push({ kind: "new", text: b[j++] });
  }
  return out;
}

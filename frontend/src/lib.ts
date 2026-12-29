export type FaaStatus = "GO" | "NO_GO" | "CONDITIONAL_GROUND_TRIAL" | "N/A";
export type Verdict = "PASS" | "ADVICE" | "NEEDS_CLINICIAN" | "BLOCK" | "NOT_APPLICABLE" | "ERROR";
export type Plan = "HealthSpring_2026_Flex" | "Aetna_Better_Health_OTC";

export interface Faa {
  faa_status: FaaStatus;
  wait_time_hours: number;
  rationale: string;
  clearance_required: boolean;
}

export interface Product {
  item_number: string;
  name: string;
  strength: string;
  packaging: string;
  price: string;
  price_cents: number;
  page: number;
  part_b_d: boolean;
  dual_purpose: boolean;
  ingredients: string;
  ingredient_basis: string;
  blocked: string[];
  unverified: boolean;
  faa: Faa | null;
  covered: boolean;
  warning: string;
  notices: string[];
  safest?: boolean;
  for?: string;
  quantity?: number;
  swaps?: Product[];
}

export interface Intake {
  age_group: "under_18" | "18_to_64" | "65_plus" | null;
  pregnant: boolean;
  conditions: string[];
  allergies: string[] | null;
  problem: string;
  severity: "mild" | "moderate" | "severe";
  medications: string | null;
  is_pilot: boolean | null;
  self_check: boolean[];
  used_before: string[];
  plan: Plan;
  in_california: boolean;
  allowance: number | null;
}

export interface SkillResult {
  verdict: Verdict;
  findings: string[];
  advice: string[];
  items: string[];
  data: Record<string, any>;
}

export interface SkillRun {
  skill: string;
  version: string;
  sources: string;
  gate: string;
  inputs_used: string[];
  duration_ms: number;
  result: SkillResult;
}

export interface Approval {
  id: string;
  status: "PENDING" | "APPROVED" | "REJECTED";
  created_at: string;
  reasons: Record<"MD" | "AME", string[]>;
  decisions: Record<string, { approved: boolean; reviewer: string; at: string; note: string }>;
  bundle: Record<string, unknown>;
  signature: { algorithm: string; value: string };
}

export interface Quote {
  subtotal_cents: number;
  flex_cents: number;
  card_cents: number;
  tax_cents: number | null;
  part_b_d: string[];
}

export interface Option {
  kind: "swap" | "remove" | "clinician";
  title: string;
  detail: string;
  verdict: Verdict;
  default: boolean;
}

export interface Checked {
  reviewed: string;
  options: Option[];
  report: { trace_id: string; verdict: "PASS" | "NEEDS_CLINICIAN" | "BLOCK"; runs: SkillRun[] };
  quote: Quote;
  approval: Approval | null;
  cart: Product[];
}

export interface Order {
  order_id: string;
  type: "OTC_ORDER" | "PRESCRIPTION_LIST";
  member_id_masked: string;
  lines: { item_number: string; name: string; quantity: number; total: string }[];
  subtotal: string;
  payment: { flex_cents: number; card_cents: number; auth_codes: string[] };
  delivery: { earliest: string; latest: string; text: string } | null;
}

export interface Critic {
  status: string;
  grounding_ok: boolean;
  regulatory_disclaimers_present: boolean;
  brand_tone_score: number;
  revision_notes: string | null;
}

export interface Session {
  id: string;
  trace_id: string;
  intake: Intake;
  missing: string[];
  allergies: string[];
  medications: string[];
  unchecked: string[];
  cart: Record<string, number>;
  messages: { role: "member" | "agent"; text: string }[];
  order: Order | null;
  card: { image?: string; pdf?: string };
  critic: Critic[];
  simulation: boolean;
}

export interface TraceEvent {
  seq: number;
  at: string;
  actor: string;
  event: string;
  verdict: string;
  detail: Record<string, any>;
  hash: string;
}

let token = sessionStorage.getItem("safeotc") ?? "";

export function setToken(value: string) {
  token = value;
  if (value) sessionStorage.setItem("safeotc", value);
  else sessionStorage.removeItem("safeotc");
}

export const hasToken = () => token !== "";

export async function api<T>(
  method: "GET" | "POST" | "PUT",
  path: string,
  body?: unknown,
  headers: Record<string, string> = {},
): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: {
        ...(token && { Authorization: `Bearer ${token}` }),
        ...(body !== undefined && { "Content-Type": "application/json" }),
        ...headers,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("Can't reach the server. Check your connection and try again.");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    throw new Error(
      typeof detail === "string" ? detail : "Some details aren't valid. Check them and try again.",
    );
  }
  return data as T;
}

export const money = (cents: number) =>
  (cents / 100).toLocaleString("en-US", { style: "currency", currency: "USD" });

export const plain = (text: string) => text.replace(/\*\*/g, "");

/** "faa-fitness-to-fly" -> "FAA fitness to fly" */
export const skillName = (name: string) =>
  name
    .replace(/-/g, " ")
    .replace(/^./, (c) => c.toUpperCase())
    .replace(/^Faa/, "FAA")
    .replace(/^Nsaid/, "NSAID")
    .replace(/^Healthspring/, "HealthSpring");

export const day = (iso: string) =>
  new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", {
    weekday: "short",
    month: "short",
    day: "numeric",
  });

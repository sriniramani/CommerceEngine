import { Minus, Plus, Search } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { type Faa, type Product, type Session, api } from "../lib";
import { Badge, Button, Notice, Prop65, card, input } from "../ui";

export function FlyBadge({ faa }: { faa: Faa | null }) {
  if (!faa || faa.faa_status === "N/A") return null;
  if (faa.faa_status === "GO") return <Badge tone="go">GO</Badge>;
  if (faa.faa_status === "NO_GO")
    return (
      <Badge tone="stop">
        NO GO{faa.wait_time_hours ? `: wait ${faa.wait_time_hours} h` : ""}
        {faa.clearance_required ? ", ask your AME" : ""}
      </Badge>
    );
  return (
    <Badge tone="warn">
      {faa.clearance_required ? "Ask your AME first" : `Ground trial: ${faa.wait_time_hours} h`}
    </Badge>
  );
}

export function Quantity({
  name,
  value,
  onChange,
}: {
  name: string;
  value: number;
  onChange: (value: number) => void;
}) {
  const step =
    "grid size-11 place-items-center rounded-full border border-slate-300 hover:bg-slate-100 disabled:text-slate-400";
  return (
    <div className="flex items-center gap-2">
      <button
        type="button"
        className={step}
        aria-label={`Remove one ${name}`}
        onClick={() => onChange(value - 1)}
      >
        <Minus aria-hidden className="size-4" />
      </button>
      <span className="w-6 text-center text-sm font-semibold tabular-nums">{value}</span>
      <button
        type="button"
        className={step}
        aria-label={`Add one ${name}`}
        disabled={value >= 20}
        onClick={() => onChange(value + 1)}
      >
        <Plus aria-hidden className="size-4" />
      </button>
    </div>
  );
}

function Item({
  p,
  session,
  quantity,
  onQuantity,
}: {
  p: Product;
  session: Session;
  quantity: number;
  onQuantity: (value: number) => void;
}) {
  const blocked = p.blocked.length > 0;
  const flex = session.intake.plan === "HealthSpring_2026_Flex";
  return (
    <li className={`${card} flex flex-col p-5 ${blocked ? "bg-slate-50" : ""}`}>
      <div className="flex gap-4">
        <img
          src={`/product-images/${p.item_number}.jpg`}
          alt=""
          loading="lazy"
          className="size-20 shrink-0 object-contain"
        />
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold leading-6 text-balance">{p.name}</h3>
          <p className="mt-1 text-sm text-slate-600">
            {[p.strength, p.packaging].filter(Boolean).join(", ")}
          </p>
          <p className="text-sm text-slate-600">
            Item {p.item_number}, page {p.page}
          </p>
        </div>
      </div>
      <div className="mt-4 flex flex-wrap gap-2">
        {blocked && <Badge tone="stop">Allergy</Badge>}
        <FlyBadge faa={p.faa} />
        {p.unverified && <Badge tone="warn">Check label for allergens</Badge>}
        {!p.covered && <Badge tone="stop">Not on Aetna's list</Badge>}
        {flex && p.dual_purpose && <Badge tone="warn">Needs doctor</Badge>}
        {flex && p.part_b_d && <Badge tone="warn">Part B/D rule</Badge>}
        {flex && !p.dual_purpose && !p.part_b_d && !blocked && (
          <Badge tone="info">Flex eligible</Badge>
        )}
      </div>
      {p.ingredient_basis !== "none" && (
        <p className="mt-3 text-sm leading-6 text-slate-700">
          <span className="font-medium">Active: </span>
          {p.ingredients}
          {p.ingredient_basis === "inferred" && (
            <span className="text-slate-600"> (not printed in the booklet, check the label)</span>
          )}
        </p>
      )}
      {p.notices.map((n) => (
        <p key={n} className="mt-3 text-sm font-medium text-slate-800">
          {n}
        </p>
      ))}
      {p.warning && (
        <div className="mt-3">
          <Prop65 text={p.warning} />
        </div>
      )}
      {blocked && <p className="mt-3 text-sm text-rose-900 first-letter:uppercase">{p.blocked.join(" ")}</p>}
      <div className="mt-auto flex items-center justify-between pt-5">
        <span className="text-lg font-semibold tabular-nums">{p.price}</span>
        {quantity ? (
          <Quantity name={p.name} value={quantity} onChange={onQuantity} />
        ) : (
          <Button
            disabled={blocked || !p.covered}
            onClick={() => onQuantity(1)}
            aria-label={`${blocked || !p.covered ? "Not available:" : "Add"} ${p.name}`}
          >
            {blocked || !p.covered ? "Not available" : "Add"}
          </Button>
        )}
      </div>
    </li>
  );
}

/** The safest match for each problem, already ticked. The member decides what goes in the cart. */
function Starter({ profile, onAdd }: { profile: string; onAdd: (items: string[]) => void }) {
  const [picks, setPicks] = useState<Product[]>([]);
  const [on, setOn] = useState<string[]>([]);
  useEffect(() => {
    let stale = false;
    api<Product[]>("GET", "/api/session/starter").then(
      (rows) => {
        if (stale) return;
        setPicks(rows);
        setOn(rows.map((p) => p.item_number));
      },
      () => {}, // the full list below still works
    );
    return () => {
      stale = true;
    };
  }, [profile]);
  if (!picks.length) return null;
  return (
    <section className={`${card} mt-6 p-5`} aria-labelledby="starter">
      <h2 id="starter" className="font-semibold">
        Picked for you, safest first
      </h2>
      <p className="mt-1 text-sm text-slate-600">
        Chosen by fixed rules from your answers. You decide what to add.
      </p>
      <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {picks.map((p) => (
          <li key={p.item_number}>
            <label className="flex cursor-pointer gap-3 text-sm leading-6">
              <input
                type="checkbox"
                checked={on.includes(p.item_number)}
                onChange={() =>
                  setOn(on.includes(p.item_number) ? on.filter((n) => n !== p.item_number) : [...on, p.item_number])
                }
                className="mt-0.5 size-5 shrink-0 accent-emerald-700"
              />
              <span>
                <span className="block text-slate-600 first-letter:uppercase">{p.for}</span>
                <span className="font-medium">
                  {p.name}, {p.price}
                </span>
                <span className="block text-slate-700">{p.ingredients}</span>
              </span>
            </label>
          </li>
        ))}
      </ul>
      <Button className="mt-4" disabled={!on.length} onClick={() => onAdd(on)}>
        Add selected
      </Button>
    </section>
  );
}

export default function Products({
  session,
  onCart,
  onReview,
}: {
  session: Session;
  onCart: (cart: Record<string, number>) => void;
  onReview: () => void;
}) {
  const [text, setText] = useState(session.intake.problem);
  const [query, setQuery] = useState(session.intake.problem);
  const [found, setFound] = useState<Product[]>();
  const [error, setError] = useState("");
  const count = Object.values(session.cart).reduce((a, b) => a + b, 0);
  const profile = JSON.stringify([session.allergies, session.intake]);

  useEffect(() => {
    let stale = false;
    setError("");
    api<Product[]>("GET", `/api/recommendations?q=${encodeURIComponent(query)}`).then(
      (rows) => !stale && setFound(rows),
      (e: Error) => !stale && setError(e.message),
    );
    return () => {
      stale = true;
    };
  }, [query, profile]);

  function search(e: FormEvent) {
    e.preventDefault();
    setQuery(text.trim());
  }

  return (
    <div className="py-8">
      <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Products for you</h1>
      {count === 0 && (
        <Starter
          profile={profile}
          onAdd={(items) => onCart(Object.fromEntries(items.map((n) => [n, 1])))}
        />
      )}
      <form onSubmit={search} role="search" className="mt-5 flex max-w-xl gap-3">
        <input
          className={input}
          aria-label="Search products"
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <Button type="submit">
          <Search aria-hidden className="size-4" />
          Search
        </Button>
      </form>
      <div className="mt-6" aria-live="polite">
        {error && <Notice tone="stop">{error}</Notice>}
        {found?.length === 0 && (
          <Notice tone="info">No match for “{query}”. Try a simpler word, such as pain.</Notice>
        )}
      </div>
      {!!found?.length && (
        <p className="text-sm text-slate-600">Sorted safest first, using your answers.</p>
      )}
      <ul className="mt-3 grid gap-5 pb-28 sm:grid-cols-2 lg:grid-cols-3">
        {found?.map((p) => (
          <Item
            key={p.item_number}
            p={p}
            session={session}
            quantity={session.cart[p.item_number] ?? 0}
            onQuantity={(n) => onCart({ ...session.cart, [p.item_number]: n })}
          />
        ))}
      </ul>
      {count > 0 && (
        <div className="fixed inset-x-0 bottom-0 border-t border-slate-200 bg-white">
          <div className="mx-auto flex max-w-6xl items-center justify-between px-5 py-3">
            <p className="text-sm font-medium">
              {count} {count === 1 ? "item" : "items"} in your cart
            </p>
            <Button onClick={onReview}>Review safety and cost</Button>
          </div>
        </div>
      )}
    </div>
  );
}

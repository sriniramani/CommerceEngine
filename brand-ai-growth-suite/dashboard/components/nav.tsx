"use client";
import Link from "@/components/link";
import { usePathname } from "next/navigation";
import { useApi, type Overview } from "@/lib/api";

const PAGES = [["/", "Scorecards"], ["/actions/", "Action center"], ["/visibility/", "AI visibility"],
  ["/review/", "Review"], ["/published/", "Feeds"], ["/run/", "Run"], ["/log/", "Log"]];

export function Nav() {
  const here = usePathname();
  const { data } = useApi<Overview>("overview");
  return (
    <header className="border-b border-line bg-card">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-1 px-4 py-2 sm:px-6">
        <span className="font-semibold">{data?.brand ?? "Growth suite"}</span>
        <nav aria-label="Pages" className="flex flex-wrap gap-x-1">
          {PAGES.map(([path, name]) => {
            const on = here === path || (path === "/" && here.startsWith("/product"));
            return (
              <Link key={path} href={path} aria-current={on ? "page" : undefined}
                className={`rounded-md px-3 py-2 text-sm ${on ? "bg-fill font-medium" : "text-soft hover:text-ink"}`}>
                {name}
              </Link>
            );
          })}
        </nav>
        {data && <span className="ml-auto text-sm text-soft">{data.person}</span>}
      </div>
      {data?.mode === "demo" && (
        <p className="border-t border-line bg-fill px-4 py-1.5 text-center text-sm">
          Demo. Products, competitors, search results and AI answers are simulated. Nothing can be sent.
        </p>
      )}
    </header>
  );
}

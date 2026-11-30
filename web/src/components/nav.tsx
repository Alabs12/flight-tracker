"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { logout } from "@/lib/actions";
import { RefreshButton } from "./refresh-button";

export function Nav({ isOwner }: { isOwner: boolean }) {
  const path = usePathname();
  const is = (p: string) => path === p || path.startsWith(`${p}/`);
  const link = (href: string, label: string) => (
    <Link href={href} aria-current={is(href) ? "page" : undefined} className={`flex min-h-10 items-center rounded-lg px-2 text-sm ${is(href) ? "font-semibold text-ink" : "text-muted hover:text-ink"}`}>
      {label}
    </Link>
  );
  const mode = (href: string, label: string) => (
    <Link
      href={href}
      aria-current={is(href) ? "page" : undefined}
      className={`flex min-h-9 flex-1 items-center justify-center rounded-md px-4 text-sm font-medium sm:flex-none ${is(href) ? "bg-surface text-ink shadow-sm" : "text-muted hover:text-ink"}`}
    >
      {label}
    </Link>
  );
  return (
    <header className="sticky top-0 z-20 border-b border-line bg-page/95 pt-[env(safe-area-inset-top)] backdrop-blur">
      <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 sm:px-6">
        <nav aria-label="Mode" className="flex w-full rounded-lg bg-sunken p-0.5 sm:w-auto">
          {mode("/tunisia", "Tunisia")}
          {mode("/explore", "Explore")}
        </nav>
        <nav aria-label="Pages" className="-ml-2 flex items-center sm:ml-auto">
          {link("/watches", "Watches")}
          {isOwner && link("/settings", "Settings")}
          {link("/health", "Health")}
        </nav>
        <div className="ml-auto flex items-center gap-1 sm:ml-0">
          <RefreshButton className="btn !min-h-9 text-sm" />
          <form action={logout} className="hidden sm:block">
            <button className="min-h-10 rounded-lg px-2 text-sm text-muted hover:text-ink">Log out</button>
          </form>
        </div>
      </div>
    </header>
  );
}

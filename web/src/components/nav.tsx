"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { logout } from "@/lib/actions";
import { Gear, Leave } from "./icons";
import { ThemeToggle } from "./theme-toggle";

const TABS = [["/tunisia", "Tunisia"], ["/explore", "Explore"], ["/watches", "Watches"], ["/health", "Health"]] as const;

/** One pill track. At the top on wide screens, under the thumb on the phone. */
export function Nav({ isOwner, theme }: { isOwner: boolean; theme: "dark" | "light" }) {
  const path = usePathname();
  const is = (p: string) => path === p || path.startsWith(`${p}/`) || (p === "/watches" && path === "/trip");
  return (
    <header className="pt-[env(safe-area-inset-top)]">
      <div className="absolute right-[max(0.5rem,env(safe-area-inset-right))] top-[calc(0.5rem+env(safe-area-inset-top))] z-10 flex min-[860px]:right-4 min-[860px]:top-4">
        <ThemeToggle initial={theme} />
        {isOwner && <Link className={`icon-btn ${is("/settings") ? "!text-ink" : ""}`} href="/settings" aria-label="Settings" aria-current={is("/settings") ? "page" : undefined}><Gear /></Link>}
        <form action={logout}><button className="icon-btn" aria-label="Log out"><Leave /></button></form>
      </div>
      <nav
        aria-label="Pages"
        className="fixed inset-x-0 bottom-0 z-20 border-t border-line bg-page px-4 pb-[calc(0.5rem+env(safe-area-inset-bottom))] pt-2 min-[860px]:static min-[860px]:border-0 min-[860px]:px-0 min-[860px]:pb-0 min-[860px]:pt-4"
      >
        <div className="mx-auto flex max-w-[33rem] rounded-full bg-surface p-1">
          {TABS.map(([href, label]) => (
            <Link
              key={href}
              href={href}
              aria-current={is(href) ? "page" : undefined}
              className={`flex min-h-11 flex-1 items-center justify-center rounded-full text-[0.8125rem] font-medium ${is(href) ? "bg-raised text-ink" : "text-muted hover:text-ink"}`}
            >
              {label}
            </Link>
          ))}
        </div>
      </nav>
      <div className="h-11 min-[860px]:hidden" />
    </header>
  );
}

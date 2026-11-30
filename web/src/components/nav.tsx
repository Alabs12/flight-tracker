"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Bell, Gear, Plane, Pulse } from "./icons";

const TABS = [["/tunisia", "Tunisia"], ["/explore", "Explore"]] as const;

/** Name, the two searches, and icons for the rest. The searches get a line of their own on the phone. */
export function Nav({ isOwner }: { isOwner: boolean }) {
  const path = usePathname();
  const is = (p: string) => path === p || path.startsWith(`${p}/`);
  const icons = [["/watches", "Watches", Bell], ["/health", "Health", Pulse], ...(isOwner ? [["/settings", "Settings", Gear] as const] : [])] as const;
  return (
    <header className="border-b border-line bg-page pt-[env(safe-area-inset-top)]">
      <div className="page flex flex-wrap items-center gap-x-6 min-[720px]:h-16 min-[720px]:flex-nowrap">
        <Link href="/" className="flex h-14 items-center gap-2.5 font-semibold tracking-tight">
          <span className="flex size-8 items-center justify-center rounded-[0.625rem] bg-accent text-accent-ink"><Plane size={18} /></span>
          Flight tracker
        </Link>
        <nav aria-label="Search" className="order-last flex w-full gap-2 pb-3 min-[720px]:order-none min-[720px]:w-auto min-[720px]:pb-0">
          {TABS.map(([href, label]) => (
            <Link
              key={href}
              href={href}
              aria-current={is(href) ? "page" : undefined}
              className={`flex min-h-11 flex-1 items-center justify-center rounded-xl px-5 text-[0.9375rem] font-medium transition-colors min-[720px]:flex-none ${is(href) ? "bg-accent text-accent-ink" : "bg-surface text-ink hover:bg-raised min-[720px]:bg-transparent"}`}
            >
              {label}
            </Link>
          ))}
        </nav>
        <nav aria-label="More" className="-mr-2 ml-auto flex">
          {icons.map(([href, label, Icon]) => (
            <Link key={href} href={href} className="icon-btn" aria-label={label} title={label} aria-current={is(href) ? "page" : undefined}><Icon /></Link>
          ))}
        </nav>
      </div>
    </header>
  );
}

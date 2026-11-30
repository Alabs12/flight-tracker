import type { Metadata, Viewport } from "next";
import { GeistSans } from "geist/font/sans";
import { cookies } from "next/headers";
import "./globals.css";
import { Nav } from "@/components/nav";
import { ServiceWorker } from "@/components/service-worker";
import { currentUser } from "@/lib/auth";

export const metadata: Metadata = {
  title: { default: "Flight tracker", template: "%s · Flight tracker" },
  robots: { index: false, follow: false },
  appleWebApp: { capable: true, title: "Flights", statusBarStyle: "black" },
  icons: { icon: "/icons/icon.svg", apple: "/icons/icon-180.png" },
};

/** Dark unless the toggle said otherwise. */
const themeCookie = async () => ((await cookies()).get("theme")?.value === "light" ? "light" : "dark");

export async function generateViewport(): Promise<Viewport> {
  return { width: "device-width", initialScale: 1, viewportFit: "cover", themeColor: (await themeCookie()) === "light" ? "#ffffff" : "#000000" };
}

export const dynamic = "force-dynamic";

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const [user, theme] = await Promise.all([currentUser(), themeCookie()]);
  return (
    <html lang="en" data-theme={theme} className={GeistSans.variable}>
      <body className="min-h-dvh font-sans antialiased">
        {user && <Nav isOwner={user.isOwner} theme={theme} />}
        <main className="page pb-[calc(6.5rem+env(safe-area-inset-bottom))] min-[860px]:pb-20">{children}</main>
        <ServiceWorker />
      </body>
    </html>
  );
}

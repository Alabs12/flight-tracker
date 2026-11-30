import type { Metadata, Viewport } from "next";
import { GeistSans } from "geist/font/sans";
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

export const viewport: Viewport = { width: "device-width", initialScale: 1, viewportFit: "cover", themeColor: "#0b0f17" };

export const dynamic = "force-dynamic";

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const user = await currentUser();
  return (
    <html lang="en" className={GeistSans.variable}>
      <body className="min-h-dvh font-sans antialiased">
        {user && <Nav isOwner={user.isOwner} />}
        <main className="page pb-[calc(3rem+env(safe-area-inset-bottom))]">{children}</main>
        <ServiceWorker />
      </body>
    </html>
  );
}

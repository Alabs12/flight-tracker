import type { Metadata, Viewport } from "next";
import "./globals.css";
import { Nav } from "@/components/nav";
import { ServiceWorker } from "@/components/service-worker";
import { currentUser } from "@/lib/auth";

export const metadata: Metadata = {
  title: { default: "Flight tracker", template: "%s · Flight tracker" },
  robots: { index: false, follow: false },
  appleWebApp: { capable: true, title: "Flights", statusBarStyle: "default" },
  icons: { icon: "/icons/icon.svg", apple: "/icons/icon-180.png" },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#f7f8fa" },
    { media: "(prefers-color-scheme: dark)", color: "#0e1013" },
  ],
};

export const dynamic = "force-dynamic";

export default async function RootLayout({ children }: { children: React.ReactNode }) {
  const user = await currentUser();
  return (
    <html lang="en">
      <body className="min-h-dvh font-sans antialiased">
        {user && <Nav isOwner={user.isOwner} />}
        <main className="mx-auto w-full max-w-6xl px-4 pb-24 pt-4 sm:px-6">{children}</main>
        <ServiceWorker />
      </body>
    </html>
  );
}

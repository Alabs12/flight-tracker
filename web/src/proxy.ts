import { NextResponse, type NextRequest } from "next/server";
import { COOKIE, readToken } from "@/lib/session";

/** First gate. Every page and server action checks the user again (src/lib/auth.ts). */
export function proxy(request: NextRequest) {
  if (readToken(request.cookies.get(COOKIE)?.value)) return NextResponse.next();
  const login = new URL("/login", request.url);
  return NextResponse.redirect(login);
}

export const config = {
  matcher: ["/((?!login|_next/static|_next/image|icons/|favicon.ico|manifest.webmanifest|sw.js|offline.html).*)"],
};

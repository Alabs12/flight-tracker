"use client";

import { useState } from "react";
import { Moon, Sun } from "./icons";

/** Kept in a cookie, so the server already renders the right theme. */
export function ThemeToggle({ initial }: { initial: "dark" | "light" }) {
  const [theme, setTheme] = useState(initial);
  const next = theme === "dark" ? "light" : "dark";
  return (
    <button
      type="button"
      className="icon-btn"
      aria-label={`Switch to ${next} mode`}
      onClick={() => {
        document.cookie = `theme=${next}; path=/; max-age=31536000; samesite=lax`;
        document.documentElement.dataset.theme = next;
        document.querySelector('meta[name="theme-color"]')?.setAttribute("content", next === "dark" ? "#000000" : "#ffffff");
        setTheme(next);
      }}
    >
      {theme === "dark" ? <Sun /> : <Moon />}
    </button>
  );
}

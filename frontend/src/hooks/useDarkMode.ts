import { useCallback, useEffect, useRef, useState } from "react";
import { safeGet, safeSet } from "@/lib/storage";
import { publishThemeChange } from "@/lib/theme-store";

const STORAGE_KEY = "qa-theme";

/**
 * Light is the product default. The OS `prefers-color-scheme` is deliberately
 * NOT consulted — dark ships only when the user picks it in-app.
 *
 * This must stay in lockstep with `public/theme-boot.js`, which applies the
 * same rule before React mounts. When the two disagree the page boots in one
 * theme and flips to the other on hydration, which is both a visible flash and
 * the wrong default.
 */
function getPreferredTheme(): boolean {
  return safeGet(STORAGE_KEY) === "dark";
}

export function useDarkMode() {
  const [dark, setDark] = useState(getPreferredTheme);
  const darkRef = useRef(dark);

  useEffect(() => {
    darkRef.current = dark;
    document.documentElement.classList.toggle("dark", dark);
    document.documentElement.style.colorScheme = dark ? "dark" : "light";
    publishThemeChange();
  }, [dark]);

  useEffect(() => {
    const syncTheme = (nextDark: boolean) => {
      const changed = darkRef.current !== nextDark;
      darkRef.current = nextDark;
      setDark(nextDark);
      if (!changed) publishThemeChange();
    };

    // Cross-tab sync only. The OS preference is not watched: light is the
    // product default, so a system theme change must not move the app off it.
    const onStorage = (event: StorageEvent) => {
      if (event.key !== STORAGE_KEY && event.key !== null) return;
      syncTheme(getPreferredTheme());
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  const toggle = useCallback(() => {
    const nextDark = !darkRef.current;
    darkRef.current = nextDark;
    safeSet(STORAGE_KEY, nextDark ? "dark" : "light");
    setDark(nextDark);
  }, []);

  return { dark, toggle };
}

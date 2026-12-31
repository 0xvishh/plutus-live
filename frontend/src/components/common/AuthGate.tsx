import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { getApiAuthKey, setApiAuthKey } from "@/lib/apiAuth";

// Same base the rest of the API uses. On Vercel a bare `/sessions` 307s to the
// API host, and browsers strip Authorization across a cross-origin redirect —
// so probing the relative path rejected every key.
const API_BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ?? "";
import { BrandMark } from "@/components/common/BrandMark";
import { Loader2 } from "@/lib/icons";

/**
 * The deployment's front door.
 *
 * The API key used to be entered on the Settings page. That page was removed
 * from the navigation (the deployment is configured on the VPS, so an in-app
 * settings screen was a weaker second source of truth) — which left a fresh
 * browser with no way to authenticate at all: every request 401s and nothing
 * on screen explains why.
 *
 * This is the replacement, and it is a better fit anyway. A private
 * single-operator deployment wants one unlock screen, not a settings field
 * buried behind navigation.
 *
 * Behaviour:
 *   - No key stored -> show the unlock screen, render nothing else.
 *   - Key stored    -> verify it against the backend before letting the app
 *                      mount, so a stale or rotated key surfaces here rather
 *                      than as a wall of failed panels on every page.
 *   - Backend unreachable -> let the app through. A dev machine with no
 *                      backend running, and a loopback deployment with auth
 *                      disabled, must both stay usable; this gate exists to
 *                      collect a credential, not to be an availability check.
 */
type State = "checking" | "locked" | "unlocked";

async function keyWorks(key: string): Promise<boolean | "unreachable"> {
  try {
    const res = await fetch(`${API_BASE}/sessions`, {
      headers: key ? { Authorization: `Bearer ${key}` } : {},
    });
    if (res.status === 401 || res.status === 403) return false;
    return true;
  } catch {
    // Network-level failure: no backend on this origin at all.
    return "unreachable";
  }
}

export function AuthGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<State>("checking");
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const verify = useCallback(async () => {
    const stored = getApiAuthKey();
    const result = await keyWorks(stored);
    // "unreachable" deliberately unlocks: see the note above.
    setState(result === false ? "locked" : "unlocked");
  }, []);

  useEffect(() => { void verify(); }, [verify]);

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    const trimmed = value.trim();
    if (!trimmed || submitting) return;
    setSubmitting(true);
    setError(null);

    const result = await keyWorks(trimmed);
    if (result === false) {
      setError("That key was rejected. Check it and try again.");
      setSubmitting(false);
      return;
    }
    setApiAuthKey(trimmed);
    setState("unlocked");
    setSubmitting(false);
  };

  if (state === "checking") {
    return (
      <div className="flex h-[100dvh] items-center justify-center bg-background">
        <Loader2 className="h-4 w-4 animate-spin text-muted-foreground" />
      </div>
    );
  }

  if (state === "unlocked") return <>{children}</>;

  return (
    <div className="flex h-[100dvh] items-center justify-center bg-background px-6 pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)]">
      <form onSubmit={onSubmit} className="w-full max-w-[320px]">
        <div className="mb-7 flex flex-col items-center gap-3">
          <BrandMark className="h-8 w-8 text-foreground" />
          <p className="text-[15px] text-body">Enter your access key</p>
        </div>

        {/*
          The mask glyphs are drawn at the field's own font-size, and touch
          browsers pin that to 16px (see index.css) or they zoom the page on
          focus. 16px bullets set solid read as a row of fat blobs, so the
          field carries its own tracking: the dots get the spacing of a
          passcode field instead of the spacing of a word.
        */}
        <input
          autoFocus
          type="password"
          inputMode="text"
          autoCapitalize="off"
          autoCorrect="off"
          spellCheck={false}
          autoComplete="current-password"
          value={value}
          onChange={(e) => setValue(e.target.value)}
          aria-label="Access key"
          aria-invalid={error !== null}
          placeholder="••••••••••••"
          className="h-12 w-full rounded-full bg-background px-4 text-center text-[14px] tracking-[0.18em] text-foreground shadow-[0_0_0_1px_rgba(0,0,0,0.06)] outline-none transition-shadow placeholder:tracking-[0.18em] placeholder:text-muted-foreground/40 focus:shadow-[0_0_0_1px_rgba(0,0,0,0.16)]"
        />

        {error && (
          <p role="alert" className="mt-2.5 text-center text-[13px] text-danger">
            {error}
          </p>
        )}

        <button
          type="submit"
          disabled={!value.trim() || submitting}
          className="mt-3 flex h-12 w-full items-center justify-center gap-2 rounded-full bg-primary text-[15px] font-medium text-primary-foreground transition-colors hover:bg-primary-active active:scale-[0.98] disabled:opacity-25 lg:h-10 lg:text-[14px]"
        >
          {submitting && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
          Unlock
        </button>
      </form>
    </div>
  );
}

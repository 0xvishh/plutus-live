import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AuthGate } from "../AuthGate";
import { getApiAuthKey } from "@/lib/apiAuth";

const CHILD = "app-content";

function mockFetch(impl: (key: string | null) => Response | Promise<Response>) {
  return vi.fn(async (_url: string, init?: RequestInit) => {
    const auth = new Headers(init?.headers).get("Authorization");
    const key = auth?.replace(/^Bearer /, "") ?? null;
    return impl(key);
  });
}

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("AuthGate", () => {
  it("locks the app when no key is stored and the backend rejects", async () => {
    vi.stubGlobal("fetch", mockFetch(() => new Response(null, { status: 401 })));

    render(<AuthGate><div>{CHILD}</div></AuthGate>);

    expect(await screen.findByLabelText("Access key")).toBeInTheDocument();
    expect(screen.queryByText(CHILD)).toBeNull();
  });

  it("stores a working key and reveals the app", async () => {
    vi.stubGlobal(
      "fetch",
      mockFetch((key) => new Response(null, { status: key === "good-key" ? 200 : 401 })),
    );

    render(<AuthGate><div>{CHILD}</div></AuthGate>);
    await userEvent.type(await screen.findByLabelText("Access key"), "good-key");
    await userEvent.click(screen.getByRole("button", { name: /unlock/i }));

    expect(await screen.findByText(CHILD)).toBeInTheDocument();
    expect(getApiAuthKey()).toBe("good-key");
  });

  it("rejects a bad key without storing it", async () => {
    vi.stubGlobal("fetch", mockFetch(() => new Response(null, { status: 401 })));

    render(<AuthGate><div>{CHILD}</div></AuthGate>);
    await userEvent.type(await screen.findByLabelText("Access key"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: /unlock/i }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
    expect(getApiAuthKey()).toBe("");
    expect(screen.queryByText(CHILD)).toBeNull();
  });

  // A stale key must surface here, not as a wall of failed panels on every
  // page — that was the failure mode this gate exists to prevent.
  it("re-locks when a previously stored key has stopped working", async () => {
    window.localStorage.setItem("vibe_trading_api_auth_key", "rotated-away");
    vi.stubGlobal("fetch", mockFetch(() => new Response(null, { status: 403 })));

    render(<AuthGate><div>{CHILD}</div></AuthGate>);

    expect(await screen.findByLabelText("Access key")).toBeInTheDocument();
  });

  // Two legitimate no-backend cases share this path: a dev machine with the
  // API server not running, and a loopback deployment with auth disabled.
  // Blocking either behind an unlock screen would make the app unusable.
  it("lets the app through when the backend is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Failed to fetch"); }));

    render(<AuthGate><div>{CHILD}</div></AuthGate>);

    await waitFor(() => expect(screen.getByText(CHILD)).toBeInTheDocument());
  });

  it("lets the app through when the backend does not require auth", async () => {
    vi.stubGlobal("fetch", mockFetch(() => new Response("[]", { status: 200 })));

    render(<AuthGate><div>{CHILD}</div></AuthGate>);

    await waitFor(() => expect(screen.getByText(CHILD)).toBeInTheDocument());
  });
});

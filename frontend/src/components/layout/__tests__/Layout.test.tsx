import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import { Layout } from "../Layout";

const sessions = [
  {
    session_id: "session-1",
    title: "A very long session title that must truncate",
  },
];

vi.mock("react-i18next", () => ({
  useTranslation: () => ({
    t: (key: string) => ({
      "app.version": "v0.1.13",
      "layout.agent": "Agent",
      "layout.alphaZoo": "Alpha Zoo",
      "layout.cancel": "Cancel",
      "layout.closeMenu": "Close menu",
      "layout.collapse": "Collapse",
      "layout.confirm": "Confirm",
      "layout.correlation": "Correlation Matrix",
      "layout.dark": "Dark",
      "layout.delete": "Delete",
      "layout.expand": "Expand",
      "layout.home": "Home",
      "layout.idle": "Idle",
      "layout.language": "Language",
      "layout.light": "Light",
      "layout.mainNavigation": "Main navigation",
      "layout.more": "More",
      "layout.newChat": "New chat",
      "layout.noSessions": "No sessions yet",
      "layout.offline": "Offline",
      "layout.openMenu": "Open menu",
      "layout.rename": "Rename",
      "layout.reports": "Reports",
      "layout.runtime": "Runtime",
      "layout.search": "Search chats",
      "layout.sessionOptions": "Session options",
      "layout.sessions": "Recents",
      "layout.settings": "Settings",
      "layout.sidebar": "Vish sidebar",
      "layout.skipToMain": "Skip to main content",
      "layout.thinking": "Thinking",
    })[key] ?? key,
    i18n: {
      language: "en",
      languages: ["en"],
      changeLanguage: vi.fn().mockResolvedValue(undefined),
    },
  }),
}));

vi.mock("@/hooks/useDarkMode", () => ({
  useDarkMode: () => ({ dark: false, toggle: vi.fn() }),
}));

import { api } from "@/lib/api";

vi.mock("@/lib/api", () => ({
  api: {
    listSessions: vi.fn().mockResolvedValue([
      {
        session_id: "session-1",
        title: "A very long session title that must truncate",
      },
    ]),
    deleteSession: vi.fn().mockResolvedValue(undefined),
    renameSession: vi.fn().mockResolvedValue(undefined),
  },
}));

vi.mock("@/stores/agent", () => ({
  useAgentStore: (selector: (state: {
    sseStatus: string;
    sseRetryAttempt: number;
    streamingSessionId: null;
  }) => unknown) => selector({
    sseStatus: "connected",
    sseRetryAttempt: 0,
    streamingSessionId: null,
  }),
}));

function renderLayout() {
  return render(
    <MemoryRouter initialEntries={["/agent"]}>
      <Routes>
        <Route element={<Layout />}>
          <Route path="/agent" element={<div>Agent content</div>} />
        </Route>
      </Routes>
    </MemoryRouter>,
  );
}

describe("Layout accessibility", () => {
  // The collapse control persists to localStorage; without this a test that
  // collapses the rail leaks that state into every test after it.
  beforeEach(() => window.localStorage.removeItem("qa-sidebar"));

  it("labels landmarks, brand, main content, and the new-chat affordance", () => {
    renderLayout();

    // Off canvas by default (below `lg`) — the drawer only slides on screen
    // once opened via the hamburger. See the "Layout mobile drawer" suite
    // below for the open/close behavior itself.
    expect(screen.getByRole("complementary", { name: "Vish sidebar" })).toHaveClass("-translate-x-full");
    expect(screen.getByRole("button", { name: "Open menu" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main navigation" })).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: "Vish" }).length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: "New chat" })).toHaveAttribute("title", "New chat");
    expect(screen.getByText("Skip to main content")).toHaveAttribute("href", "#main");
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
    expect(screen.getByRole("main").parentElement).toHaveClass("relative");
  });

  // Rename/Delete moved behind one overflow menu. Previously they rendered as
  // absolutely-positioned buttons on top of the row, so a long session title
  // collided with the word "Cancel" and both became unreadable. A menu owns
  // its own space and cannot overlap the title it acts on.
  it("puts session actions behind one overflow menu and labels the rename input", async () => {
    const user = userEvent.setup();
    renderLayout();

    const title = await screen.findByText(sessions[0].title);
    expect(title).toHaveClass("min-w-0", "truncate");

    // No bare Rename/Delete buttons sitting over the row any more.
    expect(screen.queryByRole("button", { name: "Rename" })).toBeNull();

    const trigger = screen.getAllByRole("button", { name: "Session options" })[0];
    // Reachable on touch; hover-revealed only where a mouse exists.
    expect(trigger).toHaveClass("max-lg:opacity-100");
    expect(trigger).toHaveClass("lg:group-focus-within:opacity-100");

    await user.click(trigger);
    await user.click(await screen.findByRole("menuitem", { name: /rename/i }));

    expect(
      screen.getByRole("textbox", { name: `Rename: ${sessions[0].title}` }),
    ).toBeInTheDocument();
  });

  it("requires a second confirm inside the menu before deleting a session", async () => {
    const user = userEvent.setup();
    renderLayout();
    await screen.findByText(sessions[0].title);

    await user.click(screen.getAllByRole("button", { name: "Session options" })[0]);
    await user.click(await screen.findByRole("menuitem", { name: /delete/i }));

    // First click arms it; the destructive call must not have fired yet.
    expect(api.deleteSession).not.toHaveBeenCalled();
    expect(await screen.findByRole("menuitem", { name: /confirm/i })).toBeInTheDocument();
  });

  it("does not crash when localStorage access is blocked", () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("Blocked", "SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("Blocked", "SecurityError");
    });

    expect(() => renderLayout()).not.toThrow();
  });

  // The language switcher, theme toggle, version stamp, and About link were
  // deliberately removed from the shell: none is something the operator uses
  // while working, and each paid permanent rent on the most-viewed surface.
  // Light is now the only theme. The Online/Idle/Offline live-state row went
  // the same way — a status light nobody can act on is decoration. The
  // reconnect banner followed it: the stream retries forever, so any notice
  // could only report a condition already being fixed. This asserts they stay
  // gone, so a future change has to be a decision, not a regression.
  it("keeps the shell free of chrome the operator never uses mid-task", () => {
    renderLayout();

    expect(screen.queryByRole("button", { name: "Language" })).toBeNull();
    expect(screen.queryByRole("button", { name: /dark|light/i })).toBeNull();
    expect(screen.queryByRole("link", { name: /about/i })).toBeNull();
    expect(screen.queryByText("Idle")).toBeNull();
    expect(screen.queryByText("Offline")).toBeNull();
    expect(screen.queryByText("Thinking")).toBeNull();
  });

  it("puts the collapse control and search in the sidebar's top row", () => {
    renderLayout();

    const sidebar = screen.getByRole("complementary", { name: "Vish sidebar" });
    const topRow = sidebar.firstElementChild!;
    const collapse = screen.getByRole("button", { name: "Collapse" });
    const search = screen.getByRole("button", { name: "Search chats" });

    // Both live on the brand's row, not in a footer.
    expect(topRow).toContainElement(collapse);
    expect(topRow).toContainElement(search);
    expect(topRow).toContainElement(screen.getByRole("button", { name: "Close menu" }));

    fireEvent.click(collapse);
    expect(sidebar).toHaveClass("lg:w-14");
    expect(screen.getByRole("button", { name: "Expand" })).toBeInTheDocument();
  });

  it("filters Recents from the top-row search", async () => {
    const user = userEvent.setup();
    renderLayout();
    await screen.findByText(sessions[0].title);

    await user.click(screen.getByRole("button", { name: "Search chats" }));
    const field = screen.getByRole("textbox", { name: "Search chats" });

    await user.type(field, "very long");
    expect(screen.getByText(sessions[0].title)).toBeInTheDocument();

    await user.clear(field);
    await user.type(field, "no such chat");
    expect(screen.queryByText(sessions[0].title)).toBeNull();
    expect(screen.getByText("No sessions yet")).toBeInTheDocument();
  });

  it("leads the nav with New chat and hides the rest behind More", async () => {
    const user = userEvent.setup();
    renderLayout();

    const nav = screen.getByRole("navigation", { name: "Main navigation" });
    const items = within(nav).getAllByRole("link");
    expect(items[0]).toHaveAccessibleName("New chat");
    // No "Agent" row: it opened the same chat surface "New chat" does.
    expect(items.map((el) => el.textContent)).toEqual([
      "New chat",
      "layout.signalScan",
      "layout.portfolio",
      "layout.journal",
    ]);

    // Collapsed by default — the four exploration surfaces are not daily.
    expect(within(nav).queryByRole("link", { name: "Alpha Zoo" })).toBeNull();

    const more = within(nav).getByRole("button", { name: "More" });
    expect(more).toHaveAttribute("aria-expanded", "false");
    await user.click(more);

    expect(more).toHaveAttribute("aria-expanded", "true");
    for (const label of ["Alpha Zoo", "layout.optionsLab", "layout.scheduled", "Reports"]) {
      expect(within(nav).getByRole("link", { name: label })).toBeInTheDocument();
    }
  });

  it("names the session group Recents", async () => {
    renderLayout();
    expect(await screen.findByText("Recents")).toBeInTheDocument();
    expect(screen.queryByText("Sessions")).toBeNull();
  });

  it("synchronizes the sidebar preference from another tab", () => {
    window.localStorage.setItem("qa-sidebar", "expanded");
    renderLayout();
    const sidebar = screen.getByRole("complementary", { name: "Vish sidebar" });
    expect(sidebar).toHaveClass("lg:w-64");

    window.localStorage.setItem("qa-sidebar", "collapsed");
    fireEvent(window, new StorageEvent("storage", { key: "qa-sidebar" }));

    expect(sidebar).toHaveClass("lg:w-14");
  });
});

describe("Layout mobile drawer", () => {
  it("opens via the hamburger and closes via the close button", async () => {
    const user = userEvent.setup();
    renderLayout();
    const sidebar = screen.getByRole("complementary", { name: "Vish sidebar" });
    expect(sidebar).toHaveClass("-translate-x-full");

    await user.click(screen.getByRole("button", { name: "Open menu" }));
    expect(sidebar).toHaveClass("translate-x-0");

    await user.click(screen.getByRole("button", { name: "Close menu" }));
    expect(sidebar).toHaveClass("-translate-x-full");
  });

  it("closes when Escape is pressed", async () => {
    const user = userEvent.setup();
    renderLayout();
    const sidebar = screen.getByRole("complementary", { name: "Vish sidebar" });

    await user.click(screen.getByRole("button", { name: "Open menu" }));
    expect(sidebar).toHaveClass("translate-x-0");

    await user.keyboard("{Escape}");
    expect(sidebar).toHaveClass("-translate-x-full");
  });

  it("closes when the scrim is tapped", async () => {
    const user = userEvent.setup();
    const { container } = renderLayout();
    const sidebar = screen.getByRole("complementary", { name: "Vish sidebar" });

    await user.click(screen.getByRole("button", { name: "Open menu" }));
    expect(sidebar).toHaveClass("translate-x-0");

    const scrim = container.querySelector('[aria-hidden="true"].fixed.inset-0');
    expect(scrim).not.toBeNull();
    await user.click(scrim as Element);
    expect(sidebar).toHaveClass("-translate-x-full");
  });

  it("closes when a session in the drawer is followed (navigate)", async () => {
    const user = userEvent.setup();
    renderLayout();
    const sidebar = screen.getByRole("complementary", { name: "Vish sidebar" });

    await user.click(screen.getByRole("button", { name: "Open menu" }));
    expect(sidebar).toHaveClass("translate-x-0");

    const sessionLink = await screen.findByRole("link", { name: new RegExp(sessions[0].title) });
    await user.click(sessionLink);
    expect(sidebar).toHaveClass("-translate-x-full");
  });

  it("traps focus inside the drawer while open", async () => {
    const user = userEvent.setup();
    renderLayout();
    const sidebar = screen.getByRole("complementary", { name: "Vish sidebar" });

    await user.click(screen.getByRole("button", { name: "Open menu" }));
    // Focus moves into the drawer on open (first focusable element).
    expect(sidebar.contains(document.activeElement)).toBe(true);

    // Shift+Tab from the first focusable element wraps to the last one
    // instead of escaping the drawer.
    await user.tab({ shift: true });
    expect(sidebar.contains(document.activeElement)).toBe(true);
  });
});

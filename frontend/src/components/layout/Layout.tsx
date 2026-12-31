import { useTranslation } from "react-i18next";
import { useEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation, useSearchParams } from "react-router";
import { AppleStocks, CalendarClock, CandlestickChart, FileText, Horse, Loader2, Menu, MoreHorizontal, NotebookPen, PanelLeft, Pencil, PiggyBank, Search, SquarePen, Trash2, X } from "@/lib/icons";
import { cn } from "@/lib/utils";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { api, type SessionItem } from "@/lib/api";
import { safeGet, safeSet } from "@/lib/storage";
import { useAgentStore } from "@/stores/agent";
import { BrandMark } from "@/components/common/BrandMark";
import { usePullToRefresh } from "@/hooks/usePullToRefresh";

// APP_VERSION is sourced from i18n locale files (app.version key) to keep a
// single source of truth across the footer and every localised README.

export function Layout() {
  const { t } = useTranslation();

  // The nav is Plutus's actual job, not the upstream framework's feature list.
  //
  // Removed deliberately:
  //   /runtime  — "Live / Paper Runtime Status" is about order-execution
  //               runners. This product never executes a trade, so the page
  //               advertises a capability that does not and will not exist.
  //   /settings — the deployment is configured on the VPS (env + systemd),
  //               so an in-app settings page is a second, weaker source of
  //               truth for values the operator already sets over SSH.
  //   /correlation — still routed and reachable by URL, just not daily enough
  //               to earn permanent space in the chrome.
  //
  // The daily loop is top-level; everything opened less than daily lives
  // behind the "More" disclosure below it (ChatGPT's own shape). Grouping by
  // frequency-of-use beats grouping by feature category.
  // No "Agent" entry: it pointed at the same chat surface "New chat" opens,
  // so the nav listed one destination twice. Both / and /agent still route.
  const NAV_PRIMARY = [
    { to: "/signal-scan", icon: AppleStocks, label: t('layout.signalScan', { defaultValue: 'Signal Scan' }) },
    { to: "/portfolio", icon: PiggyBank, label: t('layout.portfolio', { defaultValue: 'Portfolio' }) },
    { to: "/journal", icon: NotebookPen, label: t('layout.journal', { defaultValue: 'Journal' }) },
  ];
  const NAV_EXPLORE = [
    { to: "/alpha-zoo", icon: Horse, label: t('layout.alphaZoo') },
    { to: "/options", icon: CandlestickChart, label: t('layout.optionsLab') },
    { to: "/scheduled", icon: CalendarClock, label: t('layout.scheduled') },
    { to: "/reports", icon: FileText, label: t('layout.reports') },
  ];
  const { pathname } = useLocation();
  const [searchParams] = useSearchParams();
  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [sessionsLoading, setSessionsLoading] = useState(true);
  const streamingSessionId = useAgentStore(s => s.streamingSessionId);
  const [collapsed, setCollapsed] = useState(() => safeGet("qa-sidebar") === "collapsed");
  // Off-canvas drawer state (below `lg`). At `lg` and up the sidebar is
  // always in-flow (see the `lg:` overrides on the <aside> below), so this
  // flag is only ever flipped true by the mobile hamburger button.
  const [drawerOpen, setDrawerOpen] = useState(false);
  // "More" is collapsed by default — the four items behind it are not daily.
  const [moreOpen, setMoreOpen] = useState(false);
  // The search icon in the top row is honest: it filters Recents in place
  // rather than opening a modal nothing behind it could serve.
  const [searchOpen, setSearchOpen] = useState(false);
  const [query, setQuery] = useState("");
  const asideRef = useRef<HTMLElement>(null);
  const mainRef = useRef<HTMLElement>(null);
  const { pull, refreshing } = usePullToRefresh(mainRef, () => window.location.reload());

  const activeSessionId = searchParams.get("session");

  useEffect(() => {
    safeSet("qa-sidebar", collapsed ? "collapsed" : "expanded");
  }, [collapsed]);

  useEffect(() => {
    const syncSidebarPreference = (event: StorageEvent) => {
      if (event.key !== null && event.key !== "qa-sidebar") return;
      setCollapsed(safeGet("qa-sidebar") === "collapsed");
    };
    window.addEventListener("storage", syncSidebarPreference);
    return () => window.removeEventListener("storage", syncSidebarPreference);
  }, []);

  // Escape closes the drawer; Tab is trapped inside it while open (same
  // hand-rolled pattern as ConfirmDialog's focus trap — no dependency
  // pulled in for a single off-canvas panel).
  useEffect(() => {
    if (!drawerOpen) return;
    const previouslyFocused = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    asideRef.current?.querySelector<HTMLElement>('a[href], button:not([disabled])')?.focus();

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        setDrawerOpen(false);
        return;
      }
      if (e.key !== "Tab") return;
      const aside = asideRef.current;
      if (!aside) return;
      const focusable = Array.from(aside.querySelectorAll<HTMLElement>(
        'a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex="-1"])',
      ));
      if (focusable.length === 0) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      const active = document.activeElement;
      if (e.shiftKey && (active === first || !aside.contains(active))) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && (active === last || !aside.contains(active))) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = "";
      if (previouslyFocused?.isConnected) previouslyFocused.focus();
    };
  }, [drawerOpen]);

  const loadSessions = () => {
    api.listSessions()
      .then((list) => setSessions(Array.isArray(list) ? list : []))
      .catch(() => {})
      .finally(() => setSessionsLoading(false));
  };

  // Load sessions on mount. Also refresh when navigating TO /agent or when
  // the active session changes (covers new session creation from Agent).
  const isAgentPage = pathname.startsWith("/agent");
  useEffect(() => { loadSessions(); }, [isAgentPage, activeSessionId]);

  // Re-list after out-of-band title changes (e.g. LLM auto-titling on the
  // first completed exchange).
  useEffect(() => {
    const refresh = () => loadSessions();
    window.addEventListener("vibe:sessions-refresh", refresh);
    return () => window.removeEventListener("vibe:sessions-refresh", refresh);
  }, []);

  const [deleteTarget, setDeleteTarget] = useState<string | null>(null);
  const [menuTarget, setMenuTarget] = useState<string | null>(null);
  const [renameTarget, setRenameTarget] = useState<string | null>(null);
  const [renameValue, setRenameValue] = useState("");

  const deleteSession = async (sid: string) => {
    try {
      await api.deleteSession(sid);
      setSessions((prev) => prev.filter((s) => s.session_id !== sid));
    } catch { /* ignore */ }
    setDeleteTarget(null);
  };

  const renameSession = async (sid: string) => {
    if (!renameValue.trim()) { setRenameTarget(null); return; }
    try {
      await api.renameSession(sid, renameValue.trim());
      setSessions((prev) => prev.map((s) => s.session_id === sid ? { ...s, title: renameValue.trim() } : s));
    } catch { /* ignore */ }
    setRenameTarget(null);
  };

  // Nothing renders connection state any more. `useSSE` retries forever with
  // a 250ms first attempt backing off to 30s, so a dropped stream always
  // recovers on its own — a banner could only report a condition the app was
  // already fixing, and every ambient notice about it was interruption
  // without a decision attached. A genuine outage surfaces where it actually
  // blocks the user: the send that fails, with its own error.
  const visibleSessions = query.trim()
    ? sessions.filter((s) => (s.title || s.session_id).toLowerCase().includes(query.trim().toLowerCase()))
    : sessions;

  return (
    // dvh, not vh: on iOS `100vh` is the tallest the viewport ever gets, so the
    // composer sits under the URL bar until you scroll. dvh tracks the real one.
    <div className="flex h-[100dvh] overflow-hidden bg-background rtl:flex-row-reverse">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:fixed focus:start-4 focus:top-4 focus:z-[70] focus:rounded-md focus:border focus:border-border focus:bg-background focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-foreground focus:outline-none focus:ring-2 focus:ring-primary/40"
      >
        {t('layout.skipToMain', { defaultValue: 'Skip to main content' })}
      </a>

      {/* Scrim — mobile drawer only. Tapping it closes the drawer. */}
      {drawerOpen && (
        <div
          className="fixed inset-0 z-40 bg-foreground/40 lg:hidden"
          onClick={() => setDrawerOpen(false)}
          aria-hidden="true"
        />
      )}

      {/* Sidebar. Below `lg` this is a fixed off-canvas drawer (translated
          off/on screen by `drawerOpen`); at `lg` and up it's the persistent,
          collapsible panel. A single click-delegation handler closes the
          drawer whenever any link inside is followed — covers every nav
          item, the session list, "New Chat", and "About" without wiring an
          onClick onto each one individually. */}
      <aside
        id="app-sidebar"
        ref={asideRef}
        aria-label={t('layout.sidebar', { defaultValue: 'Vish sidebar' })}
        onClick={(e) => {
          if ((e.target as HTMLElement).closest("a")) setDrawerOpen(false);
        }}
        className={cn(
          "fixed inset-y-0 start-0 z-50 flex w-72 max-w-[85vw] flex-col overflow-visible border-e border-border/70 bg-sidebar transition-transform duration-200 ease-out",
          // Drawer spans the full screen height, island included, so it pads
          // itself top and bottom. At lg it is in-flow and the insets are 0.
          "pt-[env(safe-area-inset-top)] pb-[env(safe-area-inset-bottom)]",
          "lg:static lg:z-auto lg:max-w-none lg:translate-x-0 lg:pt-0 lg:pb-0",
          collapsed ? "lg:w-14" : "lg:w-64",
          drawerOpen ? "translate-x-0" : "-translate-x-full rtl:translate-x-full",
        )}
      >
        {/* Top row: brand on the leading edge, then search and the panel
            toggle at the trailing end — the same shape the mobile drawer
            uses, where the toggle is replaced by a close X. No border
            beneath it; the sidebar's own tint separates it from the canvas. */}
        <div className={cn("flex items-center gap-1 p-3 pb-2", collapsed && "lg:flex-col lg:gap-1 lg:p-2")}>
          <Link
            to="/"
            aria-label="Vish"
            className={cn("flex flex-1 items-center gap-2 rounded-lg px-1 py-1", collapsed && "lg:flex-none lg:gap-0 lg:px-0")}
          >
            <BrandMark className="h-[22px] w-[22px] shrink-0 text-foreground" />
            <span className={cn("text-[15px] font-medium tracking-[-0.01em] text-foreground", collapsed && "lg:hidden")}>Vish</span>
          </Link>
          <button
            type="button"
            onClick={() => { setSearchOpen((v) => !v); if (searchOpen) setQuery(""); }}
            aria-expanded={searchOpen}
            aria-label={t('layout.search', { defaultValue: 'Search chats' })}
            title={t('layout.search', { defaultValue: 'Search chats' })}
            className={cn(
              "flex h-10 w-10 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-black/[0.05] hover:text-foreground lg:h-8 lg:w-8",
              collapsed && "lg:hidden",
            )}
          >
            <Search className="h-[18px] w-[18px]" />
          </button>
          <button
            type="button"
            onClick={() => setCollapsed((v) => !v)}
            aria-label={collapsed ? t('layout.expand') : t('layout.collapse')}
            title={collapsed ? t('layout.expand') : t('layout.collapse')}
            className="hidden h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-black/[0.05] hover:text-foreground lg:inline-flex"
          >
            <PanelLeft className="h-[18px] w-[18px]" />
          </button>
          <button
            type="button"
            onClick={() => setDrawerOpen(false)}
            aria-label={t('layout.closeMenu', { defaultValue: 'Close menu' })}
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-black/[0.05] hover:text-foreground lg:hidden"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        {/* Nav. Selection is a neutral grey wash, never a tint — nothing in
            the chrome should compete with the content for attention.
            "New chat" leads, then the daily loop, then a "More" disclosure
            holding the four surfaces that are not opened every day. */}
        <nav
          aria-label={t('layout.mainNavigation', { defaultValue: 'Main navigation' })}
          className={cn("px-2", collapsed && "lg:px-1.5")}
        >
          <div className="space-y-px">
            {/* Never renders active: it is an action (start a chat), not a
                destination, even though it navigates to /agent. */}
            <Link
              to="/agent"
              aria-label={t('layout.newChat')}
              title={t('layout.newChat')}
              className={cn(
                "flex items-center gap-2.5 rounded-lg px-2.5 text-[14px] text-body transition-colors duration-100 hover:bg-black/[0.04] hover:text-foreground max-lg:min-h-11 lg:py-[7px]",
                collapsed && "lg:justify-center lg:gap-0 lg:px-2",
              )}
            >
              <SquarePen className="h-[18px] w-[18px] shrink-0" aria-hidden="true" />
              <span className={cn(collapsed && "lg:hidden")}>{t('layout.newChat')}</span>
            </Link>
            {NAV_PRIMARY.map(({ to, icon: Icon, label }) => {
              const active = pathname.startsWith(to);
              return (
                <Link
                  key={to}
                  to={to}
                  aria-label={label}
                  className={cn(
                    "flex items-center gap-2.5 rounded-lg px-2.5 text-[14px] transition-colors duration-100 max-lg:min-h-11 lg:py-[7px]",
                    collapsed && "lg:justify-center lg:gap-0 lg:px-2",
                    active
                      ? "bg-black/[0.06] font-medium text-foreground"
                      : "text-body hover:bg-black/[0.04] hover:text-foreground"
                  )}
                  title={collapsed ? label : undefined}
                >
                  <Icon className="h-[18px] w-[18px] shrink-0" aria-hidden="true" />
                  <span className={cn(collapsed && "lg:hidden")}>{label}</span>
                </Link>
              );
            })}

            <button
              type="button"
              onClick={() => setMoreOpen((v) => !v)}
              aria-expanded={moreOpen}
              aria-controls="nav-more"
              title={t('layout.more', { defaultValue: 'More' })}
              className={cn(
                "flex w-full items-center gap-2.5 rounded-lg px-2.5 text-[14px] text-body transition-colors duration-100 hover:bg-black/[0.04] hover:text-foreground max-lg:min-h-11 lg:py-[7px]",
                collapsed && "lg:justify-center lg:gap-0 lg:px-2",
              )}
            >
              <MoreHorizontal className="h-[18px] w-[18px] shrink-0" />
              <span className={cn(collapsed && "lg:hidden")}>{t('layout.more', { defaultValue: 'More' })}</span>
            </button>

            {moreOpen && (
              <div id="nav-more" className="space-y-px">
                {NAV_EXPLORE.map(({ to, icon: Icon, label }) => {
                  const active = pathname.startsWith(to);
                  return (
                    <Link
                      key={to}
                      to={to}
                      aria-label={label}
                      className={cn(
                        "flex items-center gap-2.5 rounded-lg px-2.5 text-[14px] transition-colors duration-100 max-lg:min-h-11 lg:py-[7px]",
                        collapsed ? "lg:justify-center lg:gap-0 lg:px-2" : "ps-8",
                        active
                          ? "bg-black/[0.06] font-medium text-foreground"
                          : "text-body hover:bg-black/[0.04] hover:text-foreground"
                      )}
                      title={collapsed ? label : undefined}
                    >
                      <Icon className="h-[18px] w-[18px] shrink-0" aria-hidden="true" />
                      <span className={cn(collapsed && "lg:hidden")}>{label}</span>
                    </Link>
                  );
                })}
              </div>
            )}
          </div>
        </nav>

        {/* Sessions. Always rendered (the mobile drawer always shows the
            full list — the icon-only rail is a desktop-only affordance),
            hidden via CSS only when collapsed at `lg`+. */}
        <div className={cn("mt-5 flex flex-1 flex-col overflow-auto pb-2", collapsed && "lg:hidden")}>
          {searchOpen && (
            <div className="px-2 pb-2">
              <input
                autoFocus
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Escape") { setSearchOpen(false); setQuery(""); } }}
                placeholder={t('layout.search', { defaultValue: 'Search chats' })}
                aria-label={t('layout.search', { defaultValue: 'Search chats' })}
                className="w-full rounded-lg bg-black/[0.04] px-3 py-2 text-[14px] outline-none transition-colors placeholder:text-muted-foreground focus:bg-black/[0.07] focus:ring-1 focus:ring-inset focus:ring-black/[0.12] max-lg:min-h-11"
              />
            </div>
          )}
          <div className="px-4 pb-1">
            <span className="text-[12px] font-medium text-muted-foreground">
              {t('layout.sessions')}
            </span>
          </div>

          <div className="flex-1 space-y-0.5 overflow-auto px-2 pb-2">
            {sessionsLoading ? (
              <div className="space-y-1.5 px-2 py-1">
                {[1, 2, 3].map((i) => (
                  <div key={i} className="h-7 rounded-md bg-muted/50 animate-pulse" />
                ))}
              </div>
            ) : visibleSessions.length === 0 ? (
              <p className="px-3 py-2 text-caption text-muted-foreground/60">{t('layout.noSessions')}</p>
            ) : null}
            {visibleSessions.map((s) => {
              const isActive = s.session_id === activeSessionId;
              const isDeleting = deleteTarget === s.session_id;
              const isRenaming = renameTarget === s.session_id;
              return (
                <div key={s.session_id} className="group relative flex items-center">
                  {isRenaming ? (
                    <input
                      autoFocus
                      value={renameValue}
                      onChange={(e) => setRenameValue(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter") renameSession(s.session_id); if (e.key === "Escape") setRenameTarget(null); }}
                      onBlur={() => renameSession(s.session_id)}
                      aria-label={`${t('layout.rename')}: ${s.title || s.session_id}`}
                      className="min-w-0 flex-1 rounded-md border border-primary bg-background py-1.5 ps-3 pe-2 text-caption outline-none focus:ring-2 focus:ring-primary/40 max-lg:py-3"
                    />
                  ) : (
                    <Link
                      to={`/agent?session=${s.session_id}`}
                      className={cn(
                        // pe reserves room for the rename/delete pair, which is
                        // two 44px targets on touch and two 24px ones on desktop.
                        "block flex-1 min-w-0 truncate rounded-lg py-[7px] ps-2.5 pe-14 text-[14px] transition-colors max-lg:py-3 max-lg:pe-24",
                        isActive
                          ? "bg-black/[0.06] font-medium text-foreground"
                          : "text-body hover:bg-black/[0.04] hover:text-foreground"
                      )}
                      title={s.title || s.session_id}
                    >
                      <span className="flex min-w-0 items-center gap-1.5">
                        {streamingSessionId === s.session_id ? (
                          <Loader2 className="h-3 w-3 shrink-0 animate-spin text-primary" />
                        ) : (
                          // Transparent placeholder keeps titles aligned with
                          // spinner rows without a meaningless gray dot.
                          <span className={cn(
                            "h-1.5 w-1.5 rounded-full shrink-0",
                            isActive ? "bg-info" : "bg-transparent"
                          )} />
                        )}
                        <span className="min-w-0 truncate">{s.title || s.session_id.slice(0, 16)}</span>
                      </span>
                    </Link>
                  )}
                  {/* One overflow trigger, not a row of inline buttons.
                      Confirm/Cancel used to render absolutely on top of the
                      title, so a long name collided with the words "Cancel"
                      and both became unreadable. A menu owns its own space
                      and destructive confirmation happens inside it. */}
                  {!isRenaming && (
                    <DropdownMenu
                      open={menuTarget === s.session_id}
                      onOpenChange={(open) => {
                        setMenuTarget(open ? s.session_id : null);
                        if (!open) setDeleteTarget(null);
                      }}
                    >
                      <DropdownMenuTrigger asChild>
                        <button
                          onClick={(e) => { e.preventDefault(); e.stopPropagation(); }}
                          aria-label={t('layout.sessionOptions', { defaultValue: 'Session options' })}
                          className={cn(
                            "absolute end-1 flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground transition-all hover:bg-black/[0.06] hover:text-foreground max-lg:h-9 max-lg:w-9",
                            // Always reachable on touch; hover-revealed on desktop
                            // but pinned open while its own menu is showing.
                            "max-lg:opacity-100",
                            menuTarget === s.session_id
                              ? "lg:opacity-100"
                              : "lg:opacity-0 lg:group-hover:opacity-100 lg:group-focus-within:opacity-100",
                          )}
                        >
                          <MoreHorizontal className="h-4 w-4" />
                        </button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="end" side="bottom" sideOffset={4} className="w-44">
                        <DropdownMenuItem
                          onSelect={(e) => {
                            e.preventDefault();
                            setMenuTarget(null);
                            setRenameTarget(s.session_id);
                            setRenameValue(s.title || "");
                          }}
                        >
                          <Pencil className="h-4 w-4" />
                          {t('layout.rename')}
                        </DropdownMenuItem>
                        <DropdownMenuSeparator />
                        {isDeleting ? (
                          <DropdownMenuItem
                            className="text-danger focus:bg-danger/10 focus:text-danger"
                            onSelect={(e) => { e.preventDefault(); deleteSession(s.session_id); setMenuTarget(null); }}
                          >
                            <Trash2 className="h-4 w-4" />
                            {t('layout.confirm')}
                          </DropdownMenuItem>
                        ) : (
                          <DropdownMenuItem
                            className="text-danger focus:bg-danger/10 focus:text-danger"
                            onSelect={(e) => { e.preventDefault(); setDeleteTarget(s.session_id); }}
                          >
                            <Trash2 className="h-4 w-4" />
                            {t('layout.delete')}
                          </DropdownMenuItem>
                        )}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* No footer. The theme toggle, language switcher, version stamp and
            About link were removed earlier; the Online/Idle/Offline row went
            with this pass — a status light the operator cannot act on is
            decoration. The collapse control now lives in the top row. */}
      </aside>

      {/* Right column: mobile top bar + main. The aside is `fixed` (out of
          flow) below `lg`, so this column naturally takes the full row. */}
      <div className="relative flex flex-1 flex-col overflow-hidden">
        {/* Mobile top bar — carries the hamburger + brand once the sidebar
            becomes an off-canvas drawer and no longer sits in the flow.
            The status-bar inset is padding, not margin, so the bar's own
            background fills the strip behind the Dynamic Island instead of
            leaving a bare band above it. */}
        <header className="sticky top-0 z-30 flex h-14 shrink-0 items-center gap-2 bg-background px-3 pt-[env(safe-area-inset-top)] [height:calc(3.5rem+env(safe-area-inset-top))] lg:hidden">
          <button
            type="button"
            onClick={() => setDrawerOpen(true)}
            aria-label={t('layout.openMenu', { defaultValue: 'Open menu' })}
            aria-expanded={drawerOpen}
            aria-controls="app-sidebar"
            className="flex h-11 w-11 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-colors hover:bg-muted/60 hover:text-foreground"
          >
            <Menu className="h-5 w-5" aria-hidden="true" />
          </button>
          <Link to="/" aria-label="Vish" className="flex items-center gap-2">
            <BrandMark className="h-5 w-5 text-foreground" />
            <span className="text-title-sm tracking-[-0.02em] text-foreground">Vish</span>
          </Link>
          {/* Portal target. Page-level actions (chat export) belong in this bar
              on mobile, not floating over the transcript — see Agent.tsx. */}
          <div id="mobile-header-actions" className="ms-auto flex items-center gap-1" />
        </header>

        <main id="main" ref={mainRef} className="flex-1 overflow-auto">
          {/* Installed, there is no browser chrome and so no other way to
              re-fetch. A full reload is what the gesture means here. */}
          <div
            aria-hidden={pull === 0}
            className="pointer-events-none sticky top-0 z-20 flex h-0 items-start justify-center overflow-visible"
          >
            <div
              className={cn(
                "flex h-8 w-8 items-center justify-center rounded-full border border-border bg-card shadow-sm",
                pull === 0 && "opacity-0",
              )}
              style={{
                transform: `translateY(${Math.max(pull - 32, 0)}px)`,
                opacity: pull === 0 ? 0 : Math.min(pull / 72, 1),
                // No easing mid-drag: the indicator has to track the finger.
                transition: pull === 0 ? "opacity 150ms ease-out" : "none",
              }}
            >
              <span
                className="flex"
                style={refreshing ? undefined : { transform: `rotate(${pull * 3}deg)` }}
              >
                <Loader2
                  className={cn("h-4 w-4 text-muted-foreground", refreshing && "animate-spin")}
                  aria-hidden="true"
                />
              </span>
            </div>
          </div>
          <Outlet />
        </main>
      </div>
    </div>
  );
}

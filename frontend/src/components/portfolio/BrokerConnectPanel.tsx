import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { api, ApiError, type IbkrCportalStatus } from "@/lib/api";
import { StatePanel } from "@/components/common/StatePanel";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Check, CheckCircle2, CircleX, Copy, Loader2 } from "@/lib/icons";

/**
 * The setup surface shown when no broker is reachable.
 *
 * This used to be a connection form -- four TWS socket presets, a host/port
 * scan, an `ib_async` install hint. None of that is the live path any more.
 * The deployment is an IBKR **Client Portal Gateway** on its own host, an SSH
 * tunnel into it, the `ibkr-live-cportal-readonly` profile, and a keepalive
 * that tickles the session every two minutes. All of it is built and verified.
 *
 * So the panel's job changed from *configure a connection* to *log in*. There
 * is nothing left to set; IBKR simply expires the session every night and only
 * a human at IBKR's own login page can restore it. The instructions here are
 * the same ones in the IBKR login doc -- keep the two in step.
 *
 * No credential field, ever: a username or password box on this page would be
 * a phishing surface for the one thing the design guarantees never touches us.
 * And no execution affordance, ever: the product has no order path at all.
 */

/** Retyped every morning, so it gets a copy button rather than good luck. */
const SSH_COMMAND = "ssh -N -L 5000:127.0.0.1:5000 -i ~/.ssh/nay_ibkr_tunnel ubuntu@68.233.118.44";
const GATEWAY_URL = "https://localhost:5000";

const DEFAULT_TWS = { host: "127.0.0.1", port: "7496", clientId: "77" };

function messageOf(err: unknown): string {
  return err instanceof ApiError ? err.message : err instanceof Error ? err.message : String(err);
}

export function BrokerConnectPanel({ error }: { error?: string | null }) {
  const { t } = useTranslation();
  const alive = useRef(true);

  const [status, setStatus] = useState<IbkrCportalStatus | null>(null);
  const [checking, setChecking] = useState(true);
  const [checkError, setCheckError] = useState<string | null>(null);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  async function refresh() {
    setChecking(true);
    setCheckError(null);
    try {
      const res = await api.getIbkrCportalStatus();
      if (alive.current) setStatus(res);
    } catch (err) {
      // Losing the status call must not take the instructions down with it --
      // the login is exactly as doable without a working diagnostic.
      if (alive.current) {
        setStatus(null);
        setCheckError(messageOf(err));
      }
    } finally {
      if (alive.current) setChecking(false);
    }
  }

  useEffect(() => {
    void refresh();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const authenticated = status?.authenticated === true;

  return (
    <section className="space-y-8" aria-labelledby="ibkr-connect-heading">
      <StatePanel
        title={
          authenticated
            ? t("portfolio.connect.readyTitle", { defaultValue: "Broker session is live" })
            : t("portfolio.connect.title", { defaultValue: "One step left: sign in to IBKR" })
        }
        body={
          <>
            {authenticated
              ? t("portfolio.connect.readyLede", {
                  defaultValue:
                    "Vish is reading your Interactive Brokers account. Positions land here as soon as the next read completes.",
                })
              : t("portfolio.connect.lede", {
                  defaultValue:
                    "The connection to Interactive Brokers is already built — the gateway, the tunnel and the read-only connector are all in place. IBKR expires live sessions every night, so the one thing left is signing in through their own login page.",
                })}
            {error ? <span className="mt-2 block text-[13px] opacity-80">{error}</span> : null}
          </>
        }
      />

      <div className="space-y-6">
        <h2 id="ibkr-connect-heading" className="text-[18px] font-semibold text-foreground">
          {t("portfolio.connect.heading", { defaultValue: "Sign in to Interactive Brokers" })}
        </h2>

        {/* Status. What blocks progress, and nothing else -- the old six-row
            port scan was noise the operator had to read past every time. */}
        <div data-testid="ibkr-status" className="rounded-2xl bg-black/[0.02] p-5">
          {checking && !status ? (
            <p className="flex items-center gap-2 text-[13px] text-muted-foreground">
              <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
              {t("portfolio.connect.checking", { defaultValue: "Checking the gateway…" })}
            </p>
          ) : status ? (
            <ul className="space-y-2">
              {authenticated ? (
                <StatusLine
                  ok
                  text={t("portfolio.connect.signedIn", {
                    defaultValue: "Signed in — the gateway is reachable and the session is live.",
                  })}
                />
              ) : (
                <>
                  <StatusLine
                    ok={status.reachable}
                    text={
                      status.reachable
                        ? t("portfolio.connect.gatewayUp", {
                            defaultValue: "Gateway reachable",
                          })
                        : t("portfolio.connect.gatewayDown", {
                            defaultValue: "Gateway not reachable — is the tunnel open?",
                          })
                    }
                  />
                  <StatusLine
                    ok={false}
                    text={t("portfolio.connect.sessionOut", {
                      defaultValue: "Session not signed in — do the steps below",
                    })}
                  />
                </>
              )}
            </ul>
          ) : (
            <p className="text-[13px] leading-[1.6] text-muted-foreground">
              {checkError ??
                t("portfolio.connect.noStatus", { defaultValue: "Gateway status unavailable." })}
            </p>
          )}
        </div>

        {/* The login itself. Hidden once there is nothing to do. */}
        {authenticated ? null : (
          <ol data-testid="ibkr-login-steps" className="space-y-5">
            <Step
              n={1}
              text={t("portfolio.connect.step1", {
                defaultValue:
                  "Open the tunnel. In Terminal, run this and leave the window open — no output and no prompt returning is correct.",
              })}
            >
              <CommandBlock command={SSH_COMMAND} />
            </Step>
            <Step
              n={2}
              text={t("portfolio.connect.step2", { defaultValue: "Go to this address in your browser." })}
            >
              <a
                href={GATEWAY_URL}
                target="_blank"
                rel="noreferrer"
                className="inline-block break-all font-mono text-[13px] text-foreground underline underline-offset-4"
              >
                {GATEWAY_URL}
              </a>
            </Step>
            <Step
              n={3}
              text={t("portfolio.connect.step3", {
                defaultValue:
                  'A certificate warning is expected — "Your connection is not private". Click Advanced → Proceed to localhost. In Brave or Chrome, if no Proceed link appears, click once on the warning page and type thisisunsafe — nothing shows as you type, and the page loads.',
              })}
            />
            <Step
              n={4}
              text={t("portfolio.connect.step4", {
                defaultValue:
                  "IBKR's own login page appears. Sign in there, then approve the push notification in the IB Key app on your phone. Your credentials go straight to IBKR and never pass through Vish.",
              })}
            />
            <Step
              n={5}
              text={t("portfolio.connect.step5", {
                defaultValue:
                  "Once it says you are authenticated, close the tab and leave the Terminal window open. Vish reads your positions from here on.",
              })}
            >
              <Button
                variant="outline"
                onClick={() => void refresh()}
                disabled={checking}
                className="min-h-11 sm:min-h-9"
              >
                {checking ? <Loader2 className="animate-spin" aria-hidden="true" /> : null}
                {t("portfolio.connect.recheck", { defaultValue: "Check again" })}
              </Button>
            </Step>
          </ol>
        )}

        {/* The safety story. Read-Only API is the highest-value line here: it
            is the one guarantee enforced by the broker rather than by us. */}
        <div className="space-y-3 rounded-2xl bg-black/[0.02] p-5">
          <p className="text-[14px] leading-[1.6] text-foreground">
            {t("portfolio.connect.noOrders", {
              defaultValue:
                "Vish never places an order. There is no execution path in this product — it reads positions, market value and how they change, and that is all it can do.",
            })}
          </p>
          <p className="text-[14px] leading-[1.6] text-muted-foreground">
            {t("portfolio.connect.readOnlyApi", {
              defaultValue:
                "For a second guarantee that does not depend on trusting that: in IB Gateway under Global Configuration → API → Settings, tick Read-Only API. Then the broker itself refuses any order, whatever is asked of it.",
            })}
          </p>
        </div>

        {/* TWS is still a selectable connector profile (ibkr-paper-local,
            ibkr-live-local-readonly), so the form that configures it stays --
            closed, and out of the way of the path anyone actually uses. */}
        <details data-testid="ibkr-advanced-tws" className="rounded-2xl bg-black/[0.02] px-5 py-4">
          <summary className="cursor-pointer list-none text-[13px] text-muted-foreground marker:content-none hover:text-foreground">
            {t("portfolio.connect.advanced", {
              defaultValue: "Advanced: connect a local TWS instead",
            })}
          </summary>
          <TwsForm />
        </details>
      </div>
    </section>
  );
}

/** The pre-gateway transport, kept for the two `*-local` profiles. */
function TwsForm() {
  const { t } = useTranslation();
  const [host, setHost] = useState(DEFAULT_TWS.host);
  const [port, setPort] = useState(DEFAULT_TWS.port);
  const [clientId, setClientId] = useState(DEFAULT_TWS.clientId);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  async function save() {
    setSaving(true);
    setSaved(false);
    setSaveError(null);
    try {
      await api.saveIbkrLocalConfig({ host: host.trim(), port: Number(port), client_id: Number(clientId) });
      setSaved(true);
    } catch (err) {
      setSaveError(messageOf(err));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mt-4 space-y-4">
      <p className="text-[13px] leading-[1.6] text-muted-foreground">
        {t("portfolio.connect.twsNote", {
          defaultValue:
            "For a TWS or IB Gateway socket you run yourself. Vish runs on a server, so 127.0.0.1 here means that server, not your own machine.",
        })}
      </p>
      <div className="grid gap-4 sm:grid-cols-[2fr_1fr_1fr]">
        <Field id="ibkr-host" label={t("portfolio.connect.host", { defaultValue: "Host" })}>
          <Input
            id="ibkr-host"
            value={host}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => setHost(event.target.value)}
          />
        </Field>
        <Field id="ibkr-port" label={t("portfolio.connect.port", { defaultValue: "Port" })}>
          <Input
            id="ibkr-port"
            inputMode="numeric"
            value={port}
            className="tabular-nums"
            onChange={(event) => setPort(event.target.value)}
          />
        </Field>
        <Field id="ibkr-client-id" label={t("portfolio.connect.clientId", { defaultValue: "Client ID" })}>
          <Input
            id="ibkr-client-id"
            inputMode="numeric"
            value={clientId}
            className="tabular-nums"
            onChange={(event) => setClientId(event.target.value)}
          />
        </Field>
      </div>
      {saveError ? (
        <p role="alert" className="text-[13px] leading-[1.6] text-danger">
          {saveError}
        </p>
      ) : null}
      <div className="flex items-center gap-3">
        <Button variant="outline" onClick={() => void save()} disabled={saving} className="min-h-11 sm:min-h-9">
          {saving ? <Loader2 className="animate-spin" aria-hidden="true" /> : null}
          {t("portfolio.connect.saveTws", { defaultValue: "Save TWS address" })}
        </Button>
        {saved ? (
          <span className="text-[13px] text-muted-foreground">
            {t("portfolio.connect.savedTws", { defaultValue: "Saved." })}
          </span>
        ) : null}
      </div>
    </div>
  );
}

function StatusLine({ ok, text }: { ok: boolean; text: string }) {
  return (
    <li className="flex items-start gap-2 text-[13px] leading-[1.6]">
      {ok ? (
        <CheckCircle2 className="mt-[3px] h-3.5 w-3.5 shrink-0 text-success" aria-hidden="true" />
      ) : (
        <CircleX className="mt-[3px] h-3.5 w-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
      )}
      <span className={ok ? "text-foreground" : "text-muted-foreground"}>{text}</span>
    </li>
  );
}

function Step({ n, text, children }: { n: number; text: string; children?: React.ReactNode }) {
  return (
    <li className="flex gap-3">
      <span className="mt-[1px] flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-black/[0.06] text-[11px] font-medium tabular-nums text-muted-foreground">
        {n}
      </span>
      <div className="min-w-0 flex-1 space-y-3">
        <p className="text-[14px] leading-[1.6] text-body">{text}</p>
        {children}
      </div>
    </li>
  );
}

/** A one-line shell command that must survive a 390px viewport: it scrolls
 * inside its own box rather than widening the page. */
function CommandBlock({ command }: { command: string }) {
  const { t } = useTranslation();
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // A clipboard the browser refuses is not an error worth a red box --
      // the command is right there to select by hand.
    }
  }

  return (
    <div className="flex items-start gap-2 rounded-xl bg-black/[0.04] p-3">
      <code className="min-w-0 flex-1 overflow-x-auto whitespace-pre py-1 font-mono text-[12px] leading-[1.6] text-foreground">
        {command}
      </code>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => void copy()}
        aria-label={t("portfolio.connect.copy", { defaultValue: "Copy command" })}
        className="h-8 w-8 shrink-0"
      >
        {copied ? (
          <Check className="h-3.5 w-3.5 text-success" aria-hidden="true" />
        ) : (
          <Copy className="h-3.5 w-3.5" aria-hidden="true" />
        )}
      </Button>
    </div>
  );
}

function Field({ id, label, children }: { id: string; label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={id} className="block text-[13px] text-muted-foreground">
        {label}
      </label>
      {children}
    </div>
  );
}

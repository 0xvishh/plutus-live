import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { BrokerConnectPanel } from "../BrokerConnectPanel";
import type { IbkrCportalStatus } from "@/lib/api";

const apiMock = vi.hoisted(() => ({
  getIbkrCportalStatus: vi.fn(),
  saveIbkrLocalConfig: vi.fn(),
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return { ...actual, api: apiMock };
});

/** The state the deployment is actually in today: everything wired, nobody
 * logged in yet. */
function pending(over: Partial<IbkrCportalStatus> = {}): IbkrCportalStatus {
  return {
    reachable: true,
    authenticated: false,
    message:
      "IBKR Client Portal Gateway session is not authenticated. Live sessions expire daily; the fix is a re-login.",
    ...over,
  };
}

describe("BrokerConnectPanel", () => {
  beforeEach(() => {
    apiMock.getIbkrCportalStatus.mockReset();
    apiMock.saveIbkrLocalConfig.mockReset();
    apiMock.getIbkrCportalStatus.mockResolvedValue(pending());
  });

  // -------------------------------------------------------------------
  // The panel's job: log in. Not configure.
  // -------------------------------------------------------------------

  it("says the setup is done and signing in is the one step left", async () => {
    render(<BrokerConnectPanel />);

    expect(await screen.findByText(/one step left: sign in to IBKR/i)).toBeInTheDocument();
    expect(screen.getByText(/already built/i)).toBeInTheDocument();
    const steps = await screen.findByTestId("ibkr-login-steps");
    expect(steps).toHaveTextContent(/https:\/\/localhost:5000/);
  });

  it("shows the login steps while the session is not authenticated", async () => {
    render(<BrokerConnectPanel />);

    const steps = await screen.findByTestId("ibkr-login-steps");
    expect(steps).toHaveTextContent(
      "ssh -N -L 5000:127.0.0.1:5000 -i ~/.ssh/nay_ibkr_tunnel ubuntu@68.233.118.44",
    );
    expect(steps).toHaveTextContent(/certificate warning/i);
    expect(steps).toHaveTextContent(/thisisunsafe/);
    expect(steps).toHaveTextContent(/2FA|IB Key|phone/i);
  });

  it("says credentials go to IBKR and never through this app", async () => {
    render(<BrokerConnectPanel />);

    const steps = await screen.findByTestId("ibkr-login-steps");
    expect(steps).toHaveTextContent(/never pass through|never through|straight to IBKR/i);
  });

  it("copies the ssh command, since it is retyped daily", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
    render(<BrokerConnectPanel />);

    await userEvent.click(await screen.findByRole("button", { name: /copy/i }));

    expect(writeText).toHaveBeenCalledWith(
      "ssh -N -L 5000:127.0.0.1:5000 -i ~/.ssh/nay_ibkr_tunnel ubuntu@68.233.118.44",
    );
  });

  // -------------------------------------------------------------------
  // Status: at most three lines, one when it is fine.
  // -------------------------------------------------------------------

  it("collapses to a single confirmation line once authenticated", async () => {
    apiMock.getIbkrCportalStatus.mockResolvedValue({
      reachable: true,
      authenticated: true,
      message: null,
    });

    render(<BrokerConnectPanel />);

    const status = await screen.findByTestId("ibkr-status");
    await waitFor(() => expect(within(status).getAllByRole("listitem")).toHaveLength(1));
    expect(status).toHaveTextContent(/signed in/i);
    // Nothing left to instruct: the steps are gone.
    expect(screen.queryByTestId("ibkr-login-steps")).not.toBeInTheDocument();
  });

  it("names the two things that can block progress, and nothing else", async () => {
    render(<BrokerConnectPanel />);

    const status = await screen.findByTestId("ibkr-status");
    await waitFor(() => expect(within(status).getAllByRole("listitem")).toHaveLength(2));
    expect(status).toHaveTextContent(/gateway/i);
    expect(status).toHaveTextContent(/session/i);
  });

  it("renders no port list -- that belonged to the TWS socket", async () => {
    render(<BrokerConnectPanel />);
    await screen.findByTestId("ibkr-status");

    for (const port of ["7496", "7497", "4001", "4002"]) {
      expect(screen.queryByText(new RegExp(`\\b${port}\\b`))).not.toBeInTheDocument();
    }
    expect(screen.queryByText(/ib_async/)).not.toBeInTheDocument();
    expect(screen.queryByText(/pip install/)).not.toBeInTheDocument();
  });

  it("still renders the login steps when the status call fails", async () => {
    apiMock.getIbkrCportalStatus.mockRejectedValue(new Error("network down"));

    render(<BrokerConnectPanel />);

    expect(await screen.findByTestId("ibkr-login-steps")).toBeInTheDocument();
    expect(screen.getByTestId("ibkr-status")).toHaveTextContent(/network down/);
  });

  // -------------------------------------------------------------------
  // The safety story, unchanged.
  // -------------------------------------------------------------------

  it("keeps the never-places-an-order statement and the Read-Only API advice", async () => {
    render(<BrokerConnectPanel />);

    await screen.findByText(/never places an order/i);
    expect(screen.getByText(/Read-Only API/)).toBeInTheDocument();
    expect(screen.getByText(/Global Configuration/)).toBeInTheDocument();
  });

  it("offers no credential field and no execution affordance", async () => {
    const { container } = render(<BrokerConnectPanel />);
    await screen.findByTestId("ibkr-status");

    expect(container.querySelector("input[type='password']")).toBeNull();
    for (const label of [/password/i, /username/i, /2fa code/i, /api key/i, /secret/i]) {
      expect(screen.queryByLabelText(label)).not.toBeInTheDocument();
    }
    for (const name of [/buy/i, /sell/i, /place order/i, /^trade$/i]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
  });

  // -------------------------------------------------------------------
  // TWS: still a selectable profile in the backend, so still reachable --
  // but closed, and out of the way.
  // -------------------------------------------------------------------

  it("keeps the local TWS form behind a disclosure that starts closed", async () => {
    render(<BrokerConnectPanel />);

    const advanced = await screen.findByTestId("ibkr-advanced-tws");
    expect(advanced).not.toHaveAttribute("open");
    expect(screen.queryByLabelText(/Host/i)).not.toBeVisible();

    await userEvent.click(within(advanced).getByText(/local TWS/i));

    expect(await screen.findByLabelText(/Host/i)).toBeVisible();
    expect(screen.getByLabelText(/Port/i)).toBeVisible();
  });

  it("saves the TWS socket address and nothing resembling a credential", async () => {
    apiMock.saveIbkrLocalConfig.mockResolvedValue({ saved: true });
    render(<BrokerConnectPanel />);

    const advanced = await screen.findByTestId("ibkr-advanced-tws");
    await userEvent.click(within(advanced).getByText(/local TWS/i));

    const port = await screen.findByLabelText(/Port/i);
    await userEvent.clear(port);
    await userEvent.type(port, "4001");
    await userEvent.click(screen.getByRole("button", { name: /save/i }));

    await waitFor(() => expect(apiMock.saveIbkrLocalConfig).toHaveBeenCalled());
    const sent = apiMock.saveIbkrLocalConfig.mock.calls[0][0];
    expect(sent.port).toBe(4001);
    expect(Object.keys(sent).sort()).toEqual(["client_id", "host", "port"]);
  });

  it("surfaces a rejected TWS save instead of pretending it worked", async () => {
    const { ApiError } = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
    apiMock.saveIbkrLocalConfig.mockRejectedValue(new ApiError("port must be between 1 and 65535", 422));
    render(<BrokerConnectPanel />);

    const advanced = await screen.findByTestId("ibkr-advanced-tws");
    await userEvent.click(within(advanced).getByText(/local TWS/i));
    await userEvent.click(await screen.findByRole("button", { name: /save/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent(/port must be between 1 and 65535/);
  });
});

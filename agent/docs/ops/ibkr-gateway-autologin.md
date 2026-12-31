# IBKR Client Portal Gateway: auto-login with IBC

## Why

IBKR expires the CP Gateway's brokerage session daily — this is enforced on
IBKR's server side, not by our tunnel or code (see the `_RELOGIN_HINT` in
`src/trading/connectors/ibkr/cportal.py`). There is no way to make a session
survive forever. With 2FA on (IBKR Mobile push), the floor we can get to is
**one approval tap a day**, at a predictable time, with everything else
automated.

This uses [IBC (IBController)](https://github.com/IbcAlpha/IBC) to drive the
Gateway's login UI automatically, and a daily systemd timer to trigger the
re-login before market open — so the only thing left to do is glance at
the phone and tap Approve.

Do this on the **gateway host** (the one already running `ibkr-cpgw.service`),
not the agent box.

## 1. Install IBC

```bash
cd /opt
sudo curl -L -o ibc.zip \
  https://github.com/IbcAlpha/IBC/releases/latest/download/IBCLinux-3.20.0.zip
sudo unzip ibc.zip -d ibc && sudo chmod +x /opt/ibc/*.sh /opt/ibc/scripts/*.sh
```

(Check the releases page for the current version — pin whatever's latest at
setup time.)

## 2. Store credentials outside the repo

Never put IBKR credentials in this codebase or in IBC's `config.ini` in
plaintext-committed form. Put them in a root-only file on the gateway host:

```bash
sudo install -m 600 -o root -g root /dev/null /etc/ibkr/credentials.env
sudo tee /etc/ibkr/credentials.env >/dev/null <<'EOF'
IBC_USER=her_ibkr_username
IBC_PASSWORD=her_ibkr_password
EOF
```

## 3. Configure IBC

Edit `/opt/ibc/config.ini` (key settings only — leave the rest at IBC's
defaults):

```ini
IbLoginId=${IBC_USER}
IbPassword=${IBC_PASSWORD}
TradingMode=live

# Loopback-only reach already enforced by the host firewall (per
# cportal.py's docstring) — safe to auto-accept the incoming API connection.
AcceptIncomingConnectionAction=accept

# Push-notification 2FA: give a real window to see the phone and tap
# Approve. IBC polls and proceeds automatically once that happens.
SecondFactorAuthenticationTimeout=180

# If a stale session from a previous run is still marked active, take over
# rather than failing the login.
ExistingSessionDetectedAction=primary
```

`gatewaystart.sh` sources environment variables, so `${IBC_USER}` /
`${IBC_PASSWORD}` resolve from `/etc/ibkr/credentials.env` if that file is
loaded via the systemd unit's `EnvironmentFile=` (step 4) — this keeps
secrets out of `config.ini` itself.

## 4. Point the existing systemd service at IBC

Update `ibkr-cpgw.service` (the unit already referenced in this repo's error
messages) to launch through IBC instead of the raw Gateway jar:

```ini
[Service]
EnvironmentFile=/etc/ibkr/credentials.env
ExecStart=/opt/ibc/gatewaystart.sh -inline
Restart=on-failure
RestartSec=30
```

## 5. Schedule the daily re-login

A timer that restarts the service once, shortly before market open, so the
2FA prompt fires at a time you can expect and plan around:

```ini
# /etc/systemd/system/ibkr-cpgw-relogin.timer
[Unit]
Description=Daily IBKR Gateway re-login

[Timer]
OnCalendar=*-*-* 08:30:00 America/New_York
Persistent=true

[Install]
WantedBy=timers.target
```

```ini
# /etc/systemd/system/ibkr-cpgw-relogin.service
[Unit]
Description=Restart IBKR Gateway for daily re-auth

[Service]
Type=oneshot
ExecStart=/bin/systemctl restart ibkr-cpgw.service
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now ibkr-cpgw-relogin.timer
```

## 6. Verify

```bash
sudo journalctl -u ibkr-cpgw -f
```

Restart once by hand (`sudo systemctl restart ibkr-cpgw`) and confirm IBC logs
show it waiting for, then receiving, the 2FA approval — no other prompts.
Then from the agent box, confirm the tunnel and session:

```python
from src.trading.connectors.ibkr.cportal import check_cportal_status
check_cportal_status()  # expect {"authenticated": True, ...}
```

## What's left manual

You still have to tap Approve on IBKR Mobile once a day, at (or shortly after)
08:30 America/New_York. That's IBKR's 2FA design, not something to automate
away. If you are away from your phone at that time, the login stalls until you
tap — no retry storms, IBC just waits out `SecondFactorAuthenticationTimeout`
and fails cleanly if nobody responds, which surfaces as the same
`_RELOGIN_HINT` error this codebase already handles.

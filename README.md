# FlashForge Monitor

[![CI](https://github.com/KennethDale/flashforge-monitor/actions/workflows/ci.yml/badge.svg)](https://github.com/KennethDale/flashforge-monitor/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

A small self-hosted web app for watching and controlling a **FlashForge Adventurer 5M** from your phone
or any browser, from anywhere. Install it to your home screen and it behaves like an app.

<p align="center">
  <img src="docs/screenshot-mobile.png" alt="Phone view: progress ring, controls, temperatures, camera, history" width="300">
  &nbsp;
  <img src="docs/screenshot-desktop.png" alt="Desktop view" width="420">
</p>
<p align="center"><sub>Screenshots use the built-in simulated printer (<code>--demo</code>).</sub></p>

## Features

- **Live status**: progress, time left and finish time, layer, nozzle and bed temperatures, with a 30 minute chart.
- **Camera**: the printer's MJPEG stream, shared between viewers so the printer only serves one connection.
- **Control**: pause, resume, cancel (with a confirm step) and the chamber light.
- **Push notifications** when a print finishes, is cancelled, fails or pauses (Web Push; works with the installed app).
- **History** of prints, kept in SQLite.
- **Login** with any OpenID Connect provider (built with [Pocket ID](https://pocket-id.org) in mind), restricted to a group.
- **One container**, no build step for the front end, no cloud account for the printer.

It talks to the printer over your LAN. The protocol notes are based on
[UshMask/flashforge-device-tab](https://github.com/UshMask/flashforge-device-tab) and are in
[docs/protocol.md](docs/protocol.md).

## Try it in one minute (no printer needed)

```sh
pip install .
flashforge-monitor --demo        # http://localhost:8000, simulated printer, no login
```

## Setting up

You need:

1. The printer's **IP address** (give it a DHCP reservation so it stays put).
2. The printer's **CheckCode**, from its network settings screen. Without it the app is a read-only monitor
   with basic readings. With it you also get file name, layers, time left, light and pause/resume/cancel.
3. The printer must be switched to **LAN mode** (Settings → Network on the printer).
4. A host that can reach the printer, and a way to serve the app over **HTTPS** (a reverse proxy or a
   Cloudflare Tunnel). HTTPS is required for installing the app and for push notifications.

### Docker (recommended)

```sh
mkdir flashforge-monitor && cd flashforge-monitor
curl -O https://raw.githubusercontent.com/KennethDale/flashforge-monitor/main/docker-compose.example.yml
curl -o .env https://raw.githubusercontent.com/KennethDale/flashforge-monitor/main/.env.example
chmod 600 .env && $EDITOR .env
docker compose -f docker-compose.example.yml up -d
```

The app listens on port 8000 inside the container. The example binds it to `127.0.0.1` only; put your
reverse proxy or tunnel in front of it. The container needs a network route to the printer.

### From source

```sh
python -m venv .venv && . .venv/bin/activate
pip install .
set -a; . ./.env; set +a
flashforge-monitor --port 8000
```

## Login

Set `FFM_AUTH=oidc` (the default) and register an OIDC client with your provider:

| Setting | Value |
|---|---|
| Redirect URI | `<FFM_PUBLIC_URL>/auth/callback` |
| Type | Confidential client with PKCE (S256) |
| Scopes | `openid profile email groups` |
| Groups | The provider must send a `groups` claim in userinfo |

Put the client id and secret in `FFM_OIDC_CLIENT_ID` / `FFM_OIDC_CLIENT_SECRET`, and name the group that may
use the printer in `FFM_OIDC_GROUP`. The app **refuses to start** without a group unless `FFM_READ_ONLY=true`,
so a misconfiguration cannot hand printer controls to every user of your provider. Sessions last 7 days, so a
removed user loses access within a week. `FFM_AUTH=none` turns login off; use it only on a trusted network.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `FFM_PRINTER_HOST` | required | Printer IP address |
| `FFM_PRINTER_NAME` | `Adventurer 5M` | Name shown in the app |
| `FFM_PRINTER_CHECK_CODE` | empty | Enables controls and detailed status |
| `FFM_PRINTER_SERIAL` | read from printer | Serial number, if you want to pin it |
| `FFM_PUBLIC_URL` | required for OIDC | The `https://` address people use |
| `FFM_AUTH` | `oidc` | `oidc` or `none` |
| `FFM_OIDC_ISSUER`, `FFM_OIDC_CLIENT_ID`, `FFM_OIDC_CLIENT_SECRET` | | Your provider |
| `FFM_OIDC_GROUP` | | Group allowed in |
| `FFM_READ_ONLY` | `false` | Turn controls off |
| `FFM_DATA_DIR` | `/data` | History, push keys, session secret (keep it on a volume) |
| `FFM_POLL_ACTIVE` / `FFM_POLL_IDLE` | `2` / `5` | Seconds between polls |
| `FFM_VAPID_SUBJECT` | `mailto:admin@example.com` | Contact address sent with push messages |
| `FFM_TCP_PORT`, `FFM_API_PORT`, `FFM_CAMERA_PORT` | `8899`, `8898`, `8080` | Only if you changed them |

## Security notes

- Anyone who can sign in can **stop your print**. Keep the group small.
- Don't expose port 8000 directly to the internet; use HTTPS in front. See [SECURITY.md](SECURITY.md).
- The printer's own protocols have no encryption and the CheckCode is sent in clear on your LAN. Keep the printer
  off untrusted networks. This app is the only thing that should be talking to it.
- The CheckCode lives in `.env`, never in the data folder or the image.

## OrcaSlicer Device tab

[`plugins/orca`](plugins/orca/README.md) is an OrcaSlicer 2.5+ plugin. It fills OrcaSlicer's **Device** tab, which is otherwise
blank for FlashForge printers, with the same status, camera and controls. It talks to the printer directly and finds it
on the network by itself, so no server is needed:

```sh
python plugins/orca/build.py --install   # then restart OrcaSlicer and enable the plugin under File → Plugins
```

![The Device tab in OrcaSlicer](docs/orca-device-tab.png)

The printer preset also needs one line, `"print_host_webui": "http://127.0.0.1:18898/"`. See the
[plugin README](plugins/orca/README.md) for that and for the setup steps.

## Development

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e '.[dev]'
ruff check . && ruff format --check . && pyright && pytest
flashforge-monitor --demo
```

The test suite runs against a simulated printer ([`simulator.py`](src/flashforge_monitor/simulator.py)) that
speaks the same TCP, HTTP and camera protocols. See [CONTRIBUTING.md](CONTRIBUTING.md).

Only the Adventurer 5M has been tried against real hardware. Other FlashForge models (5M Pro, AD5X) use similar
protocols and may work; reports are welcome.

## Licence

[MIT](LICENSE). Not affiliated with or endorsed by FlashForge.

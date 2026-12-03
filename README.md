# XGIMI PJLink for Home Assistant

The beta firmware for XGIMI projectors added PJLink (network control on TCP 4352). Home Assistant's built-in **PJLink** integration connects to it, but **no entities show up**. Some replies from the projector break the PJLink specification, and the library behind the core integration crashes on them.

This repository works around that in two ways:

| | What it is | Use it if |
|---|---|---|
| **Integration** (`custom_components/xgimi_pjlink`) | A Home Assistant integration with its own tolerant PJLink client. Nothing else to run. | You use Home Assistant: OS, Container/Docker, Core, any install type. |
| **Proxy** (`proxy/`, Docker image) | A small server that sits between any PJLink client and the projector and rewrites the replies into valid PJLink. | You want the core PJLink integration, or another PJLink client (Crestron, Control4, scripts…). |

> Not affiliated with XGIMI. "XGIMI" is used only to say which projectors this is for.

## What works

Tested on a **Titan Noir Max, firmware v1.3.38 (beta)**, PJLink enabled, no password.

| Function | Status |
|---|---|
| Power state (on/off) | ✅ verified |
| Stays reachable in standby | ✅ verified (answered status polls for more than 24 h while off) |
| Power off | ✅ verified |
| Power on from standby (`POWR 1`) | ⚠️ not verified yet |
| Current input | ✅ reads `HDMI 1` while on |
| Input switching (HDMI 1–3) | ⚠️ not verified yet |
| Mute (AVMT) | ⚠️ reading works; setting not verified |
| Name / manufacturer / info | ✅ while on; most queries answer ERR3 in standby, which is allowed by the spec |

If you test one of the ⚠️ items, please open an issue with your model and firmware.

## Option 1: integration (recommended)

### Install from the Marketplace (Home Assistant 2026.11 and later)

1. **Settings → Marketplace**, open the ⋮ menu, then **Custom repositories**.
2. Add `https://github.com/inno3759/xgimi-pjlink`, category **Integration**.
3. Download **XGIMI PJLink** and restart Home Assistant.

On older versions, use HACS the same way, or copy `custom_components/xgimi_pjlink` into `<config>/custom_components/` and restart.

### Set up

1. On the projector, turn on PJLink: **Settings → beta features**.
2. Give the projector a fixed IP in your router.
3. In Home Assistant, go to **Settings → Devices & services → Add integration → XGIMI PJLink**, then enter the projector's IP. The port is 4352.

That's all. You get a `media_player` with on/off, source and mute.

**Options** (optional): polling interval while on (default 10 s) and while off (default 30 s). While the projector is off, only the power state is checked. A longer off interval means fewer queries, but if you turn the projector on with the remote, Home Assistant takes longer to notice.

## Option 2: proxy (Docker)

```bash
mkdir xgimi-pjlink-proxy && cd xgimi-pjlink-proxy
curl -O https://raw.githubusercontent.com/inno3759/xgimi-pjlink/main/proxy/docker-compose.yml
curl -o .env https://raw.githubusercontent.com/inno3759/xgimi-pjlink/main/proxy/.env.example
# edit .env: PJ_HOST=<projector IP>
docker compose up -d
```

Then add the core **PJLink** integration in Home Assistant with host = the Docker host's IP and port 4352. This works with Docker Desktop on macOS and Windows, because it uses a port mapping, not host networking. If Home Assistant runs in Docker on the same machine, use the host's LAN IP or `host.docker.internal`.

`.env` has three settings:

| Variable | Default | Meaning |
|---|---|---|
| `PJ_HOST` | required | Projector IP |
| `PJ_PORT` | `4352` | PJLink port |
| `PJ_OFF_CACHE` | `30` | While the projector is off, reuse the "off" reading for this many seconds instead of asking the projector on every poll. `0` asks every time. Commands always go through. |

The proxy logs every exchange. Replies it makes up instead of passing through are marked `SYNTH`.

## What the firmware gets wrong

The specs are the JBMIA PJLink Specifications, v1.04 (Class 1) and v2.10 (Class 2).

| # | Behaviour | Spec | Effect |
|---|---|---|---|
| 1 | Error replies cut the command to 3 letters: `%1INS=ERR1` instead of `%1INST=ERR1` | §2.2 | pypjlink2 raises `AssertionError`, so the core integration creates no entities |
| 2 | Closes the TCP connection after every reply | §5.3 | Clients that send several commands per connection hang or fail |
| 3 | `%1INPT ?` → ERR1, while `%2INPT ?` works | §4.4 | The current input can't be read with a Class 1 query |
| 4 | `INST ?` and `INF2 ?` are not implemented | §4.9, §4.12 | The input list and model are missing |
| 5 | `AVMT ?` returns `10`/`20` | §4.6 | Those are not valid Class 1 values |
| 6 | Some `%2` queries are answered with a `%1` header | §2.2 | Strict clients reject the reply |
| 7 | Lower-case commands are rejected | §2.1 | — |
| 8 | `LAMP` has a trailing space; `NAME` contains a non-breaking space | — | Parsing problems |

These were reported to XGIMI through the beta feedback form. When a firmware update fixes them, the core integration should work on its own.

## Development

```bash
pip install pypjlink2 ruff
ruff check .
python -m unittest discover -s tests -v
```

`tests/fake_projector.py` emulates the firmware quirks, so you can test without a projector.

## License

MIT

# XGIMI PJLink for Home Assistant

The beta firmware for XGIMI projectors added PJLink (network control on TCP 4352). Home Assistant's built-in **PJLink** integration connects to it, but **no entities show up**. Some replies from the projector break the PJLink specification, and the library behind the core integration crashes on them.

This repository works around that in two ways:

| | What it is | Use it if |
|---|---|---|
| **Integration** (`custom_components/xgimi_pjlink`) | A Home Assistant integration with its own tolerant PJLink client. Nothing else to run. | You use Home Assistant: OS, Container/Docker, Core, any install type. |
| **Proxy** (`proxy/`, Docker image) | A small server that sits between any PJLink client and the projector and rewrites the replies into valid PJLink. | You want the core PJLink integration, or another PJLink client (Crestron, Control4, scripts…). |

> Not affiliated with XGIMI. "XGIMI" is used only to say which projectors this is for.

## What works

Tested on a **Titan Noir Max, firmware v1.3.38 (beta)** on 2026-12-03, PJLink enabled, no password. Every ✅, ⚠️ and ❌ below was checked on the projector. **Firmware v1.3.44** (2026-12-13): every PJLink reply is the same as on v1.3.38, and the integration works unchanged (power, input, volume and picture mute re-checked).

| Function | Status |
|---|---|
| Power state (on/off) | ✅ |
| Power off | ✅ reads "off" about 5.5 s after the command |
| Power on from standby | ✅ reads "on" about 8 s after the command |
| Reachable in standby | ✅ answered status polls for more than 24 h while off. In standby only the power state is answered; everything else returns ERR3. |
| Input switching (HDMI 1–3) | ✅ works, but only with the Class 2 form of the command (`%2INPT`) |
| Current input | ⚠️ the projector reports the first HDMI input that has a signal, not the selected one: it kept reporting HDMI1 while it was on HDMI2 with nothing connected there |
| Input names | ✅ `HDMI1`, `HDMI2`, `HDMI3` |
| Picture mute (blank the image) | ✅ |
| Audio mute | ❌ not in the firmware; every audio-mute command is rejected |
| Volume up / down | ✅ one step per command. The level can't be read. |
| Input resolution | ✅ for example `3840x2160` |
| Name, manufacturer, model, serial number, firmware version, MAC address | ✅ while on |
| Freeze | ❌ not in the firmware |
| Light-source hours | ❌ the projector always reports 0 |
| Error status | ❌ not usable: it reports a temperature warning all the time |
| Push updates | ❌ the projector sends no status notifications, so the integration polls |
| Network discovery (UDP search) | ✅ the projector answers a search from its own subnet. The integration uses it to fill in the IP. |

If your model or firmware behaves differently, please open an issue.

## Option 1: integration (recommended)

### Install from the Marketplace (Home Assistant 2026.11 and later)

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=inno3759&repository=xgimi-pjlink&category=integration)

The button opens this repository in your Home Assistant's Marketplace; install **XGIMI PJLink** and restart. Or by hand:

1. **Settings → Marketplace**, open the ⋮ menu, then **Custom repositories**.
2. Under **Add from a GitHub link**, paste `https://github.com/inno3759/xgimi-pjlink` and pick the type **Integration**. Home Assistant asks you to connect GitHub the first time.
3. Install **XGIMI PJLink** and restart Home Assistant.

On older versions, use HACS the same way ([open in HACS](https://my.home-assistant.io/redirect/hacs_repository/?owner=inno3759&repository=xgimi-pjlink&category=integration)), or copy `custom_components/xgimi_pjlink` into `<config>/custom_components/` and restart.

### Set up

1. On the projector, turn on PJLink: **Settings → beta features**.
2. Give the projector a fixed IP in your router.
3. In Home Assistant, go to **Settings → Devices & services → Add integration → XGIMI PJLink** (or use the button below), then enter the projector's IP. The port is 4352. If Home Assistant finds the projector on your network, the IP is already filled in.

   [![Open your Home Assistant instance and start setting up XGIMI PJLink.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=xgimi_pjlink)

That's all. You get one device with:

- a **media player**: on/off, source selection (HDMI 1–3, with the names the projector reports) and volume up/down;
- a **Picture mute** switch, which blanks the image without muting the sound;
- an **Input resolution** diagnostic sensor;
- device information: model, serial number and firmware version.

If the projector's IP changes, use **Reconfigure** on the integration entry; the new address is filled in when the projector is found. A diagnostics file can be downloaded from the device page. The interface is available in English and Brazilian Portuguese.

**Options** (optional): polling interval while on (default 10 s) and while off (default 30 s). While the projector is off, only the power state is checked. A longer off interval means fewer queries, but if you turn the projector on with the remote, Home Assistant takes longer to notice.

**Source shown in Home Assistant.** The projector does not report the selected input; it reports the first HDMI input that has a signal. So the integration shows the source you last selected through Home Assistant, until the projector is turned off. Before you select anything it shows what the projector reports, which is right when only one input has a source. If you switch inputs with the remote, the source shown can be wrong.

**Finding the projector.** The search only works when Home Assistant is on the same subnet as the projector, has UDP port 4352 free, and is not behind Docker's bridge network (Home Assistant OS and host networking are fine). The projector sends its answer to port 4352, not back to the port the search came from. When the search finds nothing, type the IP.

**Don't point TCP port monitors at port 4352.** The projector serves one PJLink client at a time, and a connection that sends nothing blocks PJLink for everyone else.

### Changes since 0.1.0

- **Mute was removed from the media player.** The projector has no audio mute, so the button never worked. Use the **Picture mute** switch to blank the image, or volume down for the sound.
- **Source names changed** from `HDMI 1` to the names the projector reports, for example `HDMI1`. This is a breaking change: update automations and scripts that select a source by name.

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

The specs are the JBMIA PJLink Specifications, v1.04 (Class 1) and v2.10 (Class 2). Section numbers are from v2.10.

| # | Behaviour | Spec | Effect |
|---|---|---|---|
| 1 | Error replies cut the command to 3 letters: `%1INS=ERR1` instead of `%1INST=ERR1` | §2.2 | pypjlink2 raises `AssertionError`, so the core integration creates no entities |
| 2 | Closes the TCP connection after every reply | §5.3 | Clients that send several commands per connection hang or fail |
| 3 | `%1INPT ?` → ERR1, while `%2INPT ?` works | §4.4 | The current input can't be read with a Class 1 query |
| 4 | `INST ?` and `INF2 ?` are not implemented | §4.9, §4.12 | The input list and model are missing |
| 5 | `AVMT ?` returns `10` when nothing is muted | §4.6 | Not a valid answer; it should be `30` |
| 6 | Some `%2` queries are answered with a `%1` header, and Class 2 queries sent with `%1` come back with `%2` | §2.2 | Strict clients reject the reply |
| 7 | Lower-case commands are rejected | §2.1 | — |
| 8 | `LAMP` has a trailing space; `NAME` contains a non-breaking space | §4.8 | Parsing problems |
| 9 | `AVMT` accepts only `11`/`10` (picture). `21`/`20` and `31`/`30` answer ERR1 | §4.5 | Mute in standard clients fails; there is no audio mute |
| 10 | `%1INPT <n>` answers ERR1; only `%2INPT <n>` switches | §4.3 | Class 1 clients can't switch inputs |
| 11 | `%2INPT ?` answers the first HDMI input that has a signal, not the selected one: it kept answering `31` while the projector was on HDMI2 (no source there) | §4.4 | The source shown can be wrong |
| 12 | `SVER ?` has a line feed inside the value | §4.16 | Clients that split on line ends cut the version |
| 13 | `IRES ?` uses an upper-case `X` (`3840X2160`), and answers ERR1 instead of `-` with no signal | §4.18 | Strict parsers reject it |
| 14 | `INNM ?` answers ERR1, not ERR2, for an input that doesn't exist; `INNM ?34` answers `HDMI4` on a projector with three HDMI inputs | §4.17 | A phantom input can show up |
| 15 | `RLMP ?` and `RFIL ?` answer ERR1 instead of an empty value | §4.21, §4.22 | — |
| 16 | `AVMT ?` reads `11` by itself for a few seconds, for example after power-on or an input switch | §4.6 | The picture-mute state flickers |
| 17 | `ERST ?` always reports a temperature warning (`001000`); `LAMP ?` always reports 0 hours | §4.7, §4.8 | Not usable as sensors |
| 18 | An undocumented `LKUP` query over TCP answers `%2ERST=<MAC>` | §3.3.2 | Wrong command in the reply; not part of the TCP protocol |
| 19 | The UDP search port answers any datagram, not only `%2SRCH`, and at once instead of after a random delay of up to 10 s | §3.2 | Harmless for one projector |

Items 1–8 were reported to XGIMI through the beta feedback form. When a firmware update fixes them, the core integration should work on its own.

## Development

```bash
pip install pypjlink2 ruff
ruff check .
python -m unittest discover -s tests -v      # PJLink client and proxy

pip install pytest-homeassistant-custom-component
pytest                                       # the integration inside Home Assistant
```

`tests/fake_projector.py` emulates the firmware, quirks included, so you can test without a projector.

## License

MIT

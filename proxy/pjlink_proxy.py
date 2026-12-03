#!/usr/bin/env python3
"""
PJLink class-1 translation proxy for XGIMI projectors with the beta PJLink firmware
(tested on a Titan Noir Max, firmware v1.3.38).

Presents a spec-compliant PJLink class 1 server to clients such as Home Assistant's
`pjlink` integration (pypjlink2), and talks to the projector the way the probe
showed works. Stdlib only.

Projector quirks it handles:
  * one command per TCP connection: the projector closes after each reply
    -> a fresh upstream connection per command, serialized by one lock
  * error replies echo a 3-char body ("%1INS=ERR1"), which crashes pypjlink
    -> replies are rebuilt as "%1<BODY>=<param>" from the REQUEST body
  * "%1INPT ?" -> ERR1, but "%2INPT ?" -> "%2INPT=31"   -> upstream uses %2 for INPT ?
  * INST not implemented (%1 and %2)                     -> synthesized
  * AVMT returns class-2 values "10"/"20"                -> mapped to class-1 "30"
  * LAMP has a trailing space ("0 1 0 0 0 0 ")           -> trimmed
  * NAME contains U+00A0                                 -> replaced by a space
  * INF2 -> ERR1                                         -> synthesized
  * CLSS -> "2"                                          -> answered "1" (we only speak class 1)

Synthesized values (always logged as SYNTH):
  INST  = "31 32 33" (HDMI 1-3) + any other input seen at runtime
  INF2  = "Titan Noir Max"
  CLSS  = "1"
  When the projector is unreachable: POWR ? -> "0", POWR 0 -> "OK", INST still
  synthesized, NAME/INF1/INFO -> last value seen, everything else -> ERR3.

Configuration (environment):
  PJ_HOST   projector IP or hostname (required)
  PJ_PORT   projector PJLink port (default 4352)
  PJ_OFF_CACHE  seconds to reuse an "off" power reading before asking the
                projector again (default 30, 0 = ask every time). Commands
                (POWR/INPT/AVMT) always go through and clear the cache.
"""
import asyncio
import logging
import os
import re
import time

E = os.environ.get
PJ_HOST = E("PJ_HOST", "")
PJ_PORT = int(E("PJ_PORT", "4352"))
OFF_CACHE = float(E("PJ_OFF_CACHE", "30"))
# fixed settings (overridable only for tests)
LISTEN_HOST = E("LISTEN_HOST", "0.0.0.0")
LISTEN_PORT = int(E("LISTEN_PORT", "4352"))
PJ_TIMEOUT = 2.0
CACHE_TTL = 2.0          # short cache for repeated read-only queries while on
CLIENT_IDLE = 30.0       # PJLink §5.4 idle timeout
PJ_MODEL = "Titan Noir Max"

logging.basicConfig(level=E("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("pjproxy")

ERRS = ("ERR1", "ERR2", "ERR3", "ERR4")
CLASS1 = {"POWR", "INPT", "AVMT", "ERST", "LAMP", "INST", "NAME", "INF1", "INF2", "INFO", "CLSS"}
seen_inputs = {"31", "32", "33"}  # HDMI 1-3
last_known = {}  # static info served while the projector is unreachable


class Unreachable(Exception):
    pass


class Upstream:
    """One fresh TCP connection per command, serialized (the projector is single-shot)."""

    def __init__(self):
        self.lock = asyncio.Lock()
        self.cache = {}  # body -> (expires, param)

    async def _exchange(self, line: bytes) -> bytes:
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection(PJ_HOST, PJ_PORT), PJ_TIMEOUT)
        except (TimeoutError, OSError) as e:
            raise Unreachable(f"connect: {e!r}")
        try:
            greet = await asyncio.wait_for(r.readuntil(b"\r"), PJ_TIMEOUT)
            log.debug("UP   greet %r", greet)
            if greet.startswith(b"PJLINK 1"):
                raise Unreachable("projector requires a password (not supported)")
            w.write(line)
            await w.drain()
            log.info("UP > %r", line)
            resp = await asyncio.wait_for(r.readuntil(b"\r"), PJ_TIMEOUT)
            log.info("UP < %r", resp)
            return resp
        except (TimeoutError, OSError, asyncio.IncompleteReadError) as e:
            raise Unreachable(f"exchange: {e!r}")
        finally:
            w.close()
            try:
                await w.wait_closed()
            except OSError:
                pass

    async def query(self, body: str, param: str) -> str:
        """Send one command upstream; return the bare parameter (or ERRn)."""
        is_get = param == "?"
        now = time.monotonic()
        if is_get and body in self.cache and self.cache[body][0] > now:
            log.debug("CACHE %s=%s", body, self.cache[body][1])
            return self.cache[body][1]
        # INPT ? only works with the class-2 prefix on this firmware
        prefix = "%2" if (body == "INPT" and is_get) else "%1"
        line = f"{prefix}{body} {param}\r".encode()
        async with self.lock:
            resp = await self._exchange(line)
        m = re.match(rb"^%[12]([A-Za-z0-9]{3,4})=(.*)\r$", resp, re.S)
        if not m:
            log.warning("UP   unparseable reply %r -> ERR4", resp)
            return "ERR4"
        val = m.group(2).decode("utf-8", "replace")
        if is_get and val not in ERRS:
            ttl = OFF_CACHE if (body == "POWR" and val == "0") else CACHE_TTL
            if ttl > 0:
                self.cache[body] = (time.monotonic() + ttl, val)
        if not is_get:
            self.cache.clear()  # state changed
        return val


up = Upstream()


def normalize(body: str, param: str, val: str) -> str:
    """Rewrite projector values into class-1 spec form."""
    if val in ERRS:
        return val
    if body == "AVMT" and param == "?":
        # class-2 "x0" (mute off) values are not valid in class 1
        return {"10": "30", "20": "30"}.get(val, val)
    if body == "LAMP":
        return " ".join(val.split())
    if body == "NAME":
        return " ".join(val.replace(" ", " ").split())
    if body == "INPT" and param == "?":
        if re.fullmatch(r"[1-5][1-9]", val):
            seen_inputs.add(val)
        return val
    return val


async def handle_command(body: str, param: str) -> str:
    # --- pure synthesis, no upstream needed ---
    if body == "CLSS" and param == "?":
        log.info("SYNTH CLSS=1")
        return "1"
    if body == "INF2" and param == "?":
        log.info("SYNTH INF2=%s", PJ_MODEL)
        return PJ_MODEL
    if body not in CLASS1:
        return "ERR1"
    if body == "INST":
        if param != "?":
            return "ERR2"
        # opportunistically learn the current input; ignore failures
        try:
            if up.cache.get("POWR", (0, ""))[1] != "0":
                normalize("INPT", "?", await up.query("INPT", "?"))
        except Unreachable:
            pass
        val = " ".join(sorted(seen_inputs))
        log.info("SYNTH INST=%s", val)
        return val
    # --- upstream ---
    try:
        val = await up.query(body, param)
    except Unreachable as e:
        log.warning("UP   unreachable (%s)", e)
        if body == "POWR" and param == "?":
            log.info("SYNTH POWR=0 (unreachable)")
            return "0"
        if body == "POWR" and param == "0":
            # unreachable == standby / Wi-Fi down: already off, so don't make HA raise
            log.info("SYNTH POWR 0 -> OK (unreachable, treated as already off)")
            return "OK"
        if param == "?" and body in last_known:
            log.info("SYNTH %s=%s (last known, unreachable)", body, last_known[body])
            return last_known[body]
        return "ERR3"
    out = normalize(body, param, val)
    if param == "?" and body in ("NAME", "INF1", "INFO") and out not in ERRS:
        last_known[body] = out
    return out


async def client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
    peer = writer.get_extra_info("peername")
    log.info("CLI  connect %s", peer)
    try:
        writer.write(b"PJLINK 0\r")
        await writer.drain()
        buf = b""
        while True:
            try:
                chunk = await asyncio.wait_for(reader.read(512), CLIENT_IDLE)
            except TimeoutError:
                break
            if not chunk:
                break
            buf += chunk
            # accept \r, \n or \r\n terminators
            while True:
                m = re.search(rb"\r\n|\r|\n", buf)
                if not m:
                    break
                raw, buf = buf[:m.start()], buf[m.end():]
                if not raw:
                    continue
                log.info("CLI> %s %r", peer, raw)
                mm = re.fullmatch(rb"%([12])([A-Za-z0-9]{4})[ =](.{0,128})", raw, re.S)
                if not mm:
                    # can't echo a body we couldn't parse; answer with something parseable
                    body = raw[2:6].decode("ascii", "replace").upper().ljust(4, "_")
                    resp_param = "ERR1"
                else:
                    body = mm.group(2).decode("ascii").upper()
                    param = mm.group(3).decode("utf-8", "replace").strip()
                    resp_param = await handle_command(body, param)
                out = f"%1{body}={resp_param}\r".encode()
                log.info("CLI< %s %r", peer, out)
                writer.write(out)
                await writer.drain()
            if len(buf) > 1024:
                break
    except (ConnectionError, OSError) as e:
        log.info("CLI  %s error %r", peer, e)
    finally:
        log.info("CLI  close %s", peer)
        writer.close()
        try:
            await writer.wait_closed()
        except OSError:
            pass


async def main():
    if not PJ_HOST:
        raise SystemExit("PJ_HOST is required (projector IP or hostname)")
    srv = await asyncio.start_server(client, LISTEN_HOST, LISTEN_PORT)
    log.info("listening on %s:%d -> projector %s:%d (off cache %.0f s)",
             LISTEN_HOST, LISTEN_PORT, PJ_HOST, PJ_PORT, OFF_CACHE)
    async with srv:
        await srv.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass

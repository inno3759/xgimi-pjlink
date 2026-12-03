"""Tolerant asyncio PJLink client (stdlib only).

Works with spec-compliant projectors and with the XGIMI beta PJLink firmware, which:
  * closes the TCP connection after every reply  -> one connection per command
  * truncates the command in error replies       -> "%1INS=ERR1" is accepted
  * rejects "%1INPT ..." but accepts "%2INPT ..." -> automatic class-2 fallback
  * does not implement INST / INF2               -> caller falls back to configured inputs
  * only has picture mute (AVMT 11/10), no audio mute; reads "10" for "nothing muted"
  * answers "%2INPT=%2INPT=ERR3" when no input has a signal -> unwrapped to ERR3
  * answers "%2INPT ?" with the first input that has a signal, not the selected one
                                                 -> InputTracker
  * pads LAMP with a trailing space, NAME with U+00A0, SVER with a line feed -> normalised
  * writes the resolution as "3840X2160"         -> lower-cased
  * has a hidden "LKUP" query that returns the MAC address
  * answers a UDP search on the PJLink port of the sender, not on its source port
"""
from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass, field

DEFAULT_PORT = 4352
ERRORS = {
    "ERR1": "undefined command",
    "ERR2": "out of parameter",
    "ERR3": "unavailable time",
    "ERR4": "projector/display failure",
}
_REPLY = re.compile(r"^%([12])([A-Za-z0-9]{3,4})=(.*)$", re.S)
_RESOLUTION = re.compile(r"\d+x\d+")
_MAC = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")

POWER_OFF, POWER_ON, POWER_COOLING, POWER_WARMING = "0", "1", "2", "3"
INPUT_TYPES = {"1": "RGB", "2": "Video", "3": "HDMI", "4": "Storage", "5": "Network",
               "6": "Internal"}


class PJLinkError(Exception):
    """Base error."""


class PJLinkUnreachable(PJLinkError):
    """Connection failed or timed out."""


class PJLinkAuthError(PJLinkError):
    """Password required or rejected."""


class PJLinkCommandError(PJLinkError):
    """Projector answered ERR1..ERR4."""

    def __init__(self, body: str, code: str) -> None:
        super().__init__(f"{body}: {code} ({ERRORS.get(code, 'unknown')})")
        self.body = body
        self.code = code


def input_name(code: str) -> str:
    """'31' -> 'HDMI1', the way the projector itself names its inputs."""
    if len(code) == 2 and code[0] in INPUT_TYPES:
        return f"{INPUT_TYPES[code[0]]}{code[1]}"
    return code


def _clean(text: str) -> str:
    return " ".join(text.replace(" ", " ").split())


@dataclass
class PJLinkClient:
    host: str
    port: int = DEFAULT_PORT
    password: str | None = None
    timeout: float = 3.0
    # learned at runtime
    inpt_class: str = "1"
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    async def _exchange(self, cls: str, body: str, param: str) -> str:
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), self.timeout)
        except (TimeoutError, OSError) as err:
            raise PJLinkUnreachable(f"connect {self.host}:{self.port}: {err!r}") from err
        try:
            greeting = (await asyncio.wait_for(reader.readuntil(b"\r"), self.timeout)
                        ).decode("utf-8", "replace").strip()
            prefix = ""
            if greeting.startswith("PJLINK 1"):
                if not self.password:
                    raise PJLinkAuthError("projector requires a password")
                seed = greeting.split(" ", 2)[2]
                prefix = hashlib.md5((seed + self.password).encode()).hexdigest()
            elif not greeting.startswith("PJLINK 0"):
                raise PJLinkError(f"unexpected greeting {greeting!r}")
            writer.write(f"{prefix}%{cls}{body} {param}\r".encode())
            await writer.drain()
            raw = (await asyncio.wait_for(reader.readuntil(b"\r"), self.timeout)
                   ).decode("utf-8", "replace").rstrip("\r\n")
        except (TimeoutError, OSError, asyncio.IncompleteReadError) as err:
            raise PJLinkUnreachable(f"{body}: {err!r}") from err
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass
        if raw.upper().startswith("PJLINK ERRA"):
            raise PJLinkAuthError("password rejected")
        match = _REPLY.match(raw)
        if not match:
            raise PJLinkError(f"{body}: unparseable reply {raw!r}")
        value = match.group(3)
        while inner := _REPLY.match(value):      # "%2INPT=%2INPT=ERR3": header repeated
            value = inner.group(3)
        if value.upper() in ERRORS:
            raise PJLinkCommandError(body, value.upper())
        return value

    async def command(self, body: str, param: str = "?", cls: str = "1") -> str:
        """Send one command, return the reply parameter (raises on ERRn)."""
        async with self._lock:
            return await self._exchange(cls, body.upper(), param)

    # ---- queries -------------------------------------------------------
    async def get_power(self) -> str:
        return (await self.command("POWR")).strip()

    async def get_input(self) -> str:
        try:
            return (await self.command("INPT", cls=self.inpt_class)).strip()
        except PJLinkCommandError as err:
            if err.code != "ERR1" or self.inpt_class == "2":
                raise
        value = (await self.command("INPT", cls="2")).strip()
        self.inpt_class = "2"
        return value

    async def get_inputs(self) -> list[str]:
        return (await self.command("INST")).split()

    async def get_mute(self) -> tuple[bool, bool]:
        """(picture muted, audio muted). XGIMI answers 10/11: picture only."""
        value = (await self.command("AVMT")).strip()
        return value in ("11", "31"), value in ("21", "31")

    async def get_name(self) -> str:
        return _clean(await self.command("NAME"))

    async def get_manufacturer(self) -> str:
        return _clean(await self.command("INF1"))

    async def get_product(self) -> str:
        return _clean(await self.command("INF2"))

    async def get_info(self) -> str:
        return _clean(await self.command("INFO"))

    async def get_errors(self) -> str:
        return (await self.command("ERST")).strip()

    async def get_lamps(self) -> list[tuple[int, bool]]:
        nums = (await self.command("LAMP")).split()
        return [(int(nums[i]), nums[i + 1] == "1") for i in range(0, len(nums) - 1, 2)]

    async def get_serial(self) -> str:
        return _clean(await self.command("SNUM", cls="2"))

    async def get_software_version(self) -> str:
        return _clean(await self.command("SVER", cls="2"))

    async def get_input_name(self, code: str) -> str | None:
        """Name the projector gives an input (Class 2 INNM), or None."""
        try:
            return _clean(await self.command("INNM", f"?{code}", cls="2")) or None
        except PJLinkError:   # an error reply, or no reply at all
            return None

    async def get_resolution(self) -> str | None:
        """Input signal as '3840x2160', or None without a signal."""
        try:
            value = (await self.command("IRES", cls="2")).strip().lower()
        except PJLinkError:   # an error reply, or no reply at all
            return None
        return value if _RESOLUTION.fullmatch(value) else None

    async def get_mac(self) -> str | None:
        """MAC address from the firmware's hidden LKUP query, or None."""
        try:
            value = (await self.command("LKUP", cls="2")).strip().lower()
        except PJLinkError:   # an error reply, or no reply at all
            return None
        return value if _MAC.fullmatch(value) else None

    # ---- actions -------------------------------------------------------
    async def set_power(self, on: bool) -> None:
        await self.command("POWR", "1" if on else "0")

    async def set_input(self, code: str) -> None:
        try:
            await self.command("INPT", code, cls=self.inpt_class)
            return
        except PJLinkCommandError as err:
            if err.code != "ERR1" or self.inpt_class == "2":
                raise
        await self.command("INPT", code, cls="2")
        self.inpt_class = "2"

    async def set_picture_mute(self, mute: bool) -> None:
        await self.command("AVMT", "11" if mute else "10")

    async def volume_step(self, up: bool) -> None:
        """One step up or down (Class 2 SVOL). PJLink has no way to read the level."""
        await self.command("SVOL", "1" if up else "0", cls="2")


@dataclass(frozen=True)
class Discovered:
    host: str
    mac: str | None


async def search(addresses: list[str], wait: float = 2.0, port: int = DEFAULT_PORT,
                 listen_port: int | None = None) -> list[Discovered]:
    """PJLink Class 2 search: send "%2SRCH" to `addresses` (broadcast addresses), collect
    the "%2ACKN=<MAC>" replies.

    A projector answers to the PJLink port on the sender's IP, not to the source port of
    the search, so UDP `listen_port` (the PJLink port, 4352) must be free on this machine.
    When it is not, or nobody answers within `wait` seconds, the result is empty. It only
    reaches projectors on the same subnet.
    """
    found: dict[str, Discovered] = {}

    class Listener(asyncio.DatagramProtocol):
        def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
            text = data.decode("ascii", "replace").strip()
            if text[:7].upper() != "%2ACKN=":
                return                      # e.g. our own broadcast coming back
            mac = text[7:].strip().lower()
            found.setdefault(addr[0], Discovered(addr[0], mac if _MAC.fullmatch(mac) else None))

    try:
        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
            Listener, local_addr=("0.0.0.0", listen_port or port), allow_broadcast=True)
    except OSError:
        return []
    try:
        for address in addresses:
            transport.sendto(b"%2SRCH\r", (address, port))
        await asyncio.sleep(wait)
    finally:
        transport.close()
    return list(found.values())


class InputTracker:
    """Which input to show.

    The XGIMI firmware answers "%2INPT ?" with the first HDMI input that has a signal, not
    with the selected one. So an input selected through this client is what counts, until
    the projector goes off. Before any selection the projector's answer is the best guess.
    """

    def __init__(self) -> None:
        self._selected: str | None = None

    def selected(self, code: str) -> None:
        self._selected = code

    def reset(self) -> None:
        self._selected = None

    def resolve(self, reported: str | None) -> str | None:
        return self._selected or reported

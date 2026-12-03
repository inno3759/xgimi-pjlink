"""Tolerant asyncio PJLink client (stdlib only).

Works with spec-compliant projectors and with the XGIMI beta PJLink firmware, which:
  * closes the TCP connection after every reply  -> one connection per command
  * truncates the command in error replies       -> "%1INS=ERR1" is accepted
  * rejects "%1INPT ?" but accepts "%2INPT ?"     -> automatic class-2 fallback
  * does not implement INST / INF2               -> caller falls back to configured inputs
  * answers AVMT with class-2 values (10/20)     -> parsed by the last digit only
  * pads LAMP with a trailing space, NAME with U+00A0 -> normalised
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
    """'31' -> 'HDMI 1'."""
    if len(code) == 2 and code[0] in INPUT_TYPES:
        return f"{INPUT_TYPES[code[0]]} {code[1]}"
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

    async def get_mute(self) -> bool:
        """True if video or audio is muted (AVMT x1)."""
        return (await self.command("AVMT")).strip().endswith("1")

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

    # ---- actions -------------------------------------------------------
    async def set_power(self, on: bool) -> None:
        await self.command("POWR", "1" if on else "0")

    async def set_input(self, code: str) -> None:
        await self.command("INPT", code, cls=self.inpt_class)

    async def set_mute(self, mute: bool) -> None:
        await self.command("AVMT", "31" if mute else "30")

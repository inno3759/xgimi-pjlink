"""Fake PJLink projector reproducing the XGIMI beta-firmware quirks.

Captured from a Titan Noir Max, firmware v1.3.38:
one command per connection, 3-letter body in ERR1 replies, %1INPT ? -> ERR1,
INST/INF2 not implemented, AVMT=10, LAMP trailing space, NBSP in NAME,
ERR3 for most queries in standby.
"""
from __future__ import annotations

import asyncio


class FakeProjector:
    def __init__(self) -> None:
        self.power = "1"
        self.input = "31"
        self.avmt = "10"
        self.log: list[str] = []
        self.server: asyncio.base_events.Server | None = None
        self.port = 0

    def reply(self, line: str) -> str:
        cls, body, param = line[1], line[2:6], line[7:]
        on = self.power == "1"
        if body == body.lower() and body != body.upper():
            return f"%{cls}{body[:3]}=ERR1"          # lower case rejected
        if body == "POWR":
            if param == "?":
                return f"%1POWR={self.power}"
            self.power = "1" if param == "1" else "0"
            return "%1POWR=OK"
        if body == "INPT":
            if cls == "1" and param == "?":
                return "%1INP=ERR1" if on else "%2INPT=ERR3"
            if not on:
                return f"%{cls}INPT=ERR3"
            if param == "?":
                return f"%2INPT={self.input}"
            self.input = param
            return f"%{cls}INPT=OK"
        static = {"NAME": "My TITAN Noir Max", "INF1": "XGIMI", "INFO": "TITAN Noir Max",
                  "ERST": "001000", "LAMP": "0 1 0 0 0 0 ", "CLSS": "2"}
        if body == "AVMT":
            if not on:
                return "%1AVMT=ERR3"
            if param == "?":
                return f"%1AVMT={self.avmt}"
            self.avmt = param
            return "%1AVMT=OK"
        if body in static and param == "?":
            return f"%1{body}={static[body]}" if on else f"%1{body}=ERR3"
        if cls == "2" and body in ("SNUM", "SVER"):
            return f"%2{body}=ERR3" if not on else f"%2{body}={'SN0000' if body == 'SNUM' else '1.3.38'}"
        return f"%{cls}{body[:3]}=ERR1"               # truncated body, like the firmware

    async def _handle(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        w.write(b"PJLINK 0\r")
        await w.drain()
        try:
            line = (await asyncio.wait_for(r.readuntil(b"\r"), 3)).decode().rstrip("\r")
        except (TimeoutError, asyncio.IncompleteReadError):
            w.close()
            return
        self.log.append(line)
        w.write((self.reply(line) + "\r").encode())
        await w.drain()
        w.close()                                     # one command per connection

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> int:
        self.server = await asyncio.start_server(self._handle, host, port)
        self.port = self.server.sockets[0].getsockname()[1]
        return self.port

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            await self.server.wait_closed()


if __name__ == "__main__":
    import sys

    async def _main() -> None:
        fp = FakeProjector()
        port = await fp.start("127.0.0.1", int(sys.argv[1]) if len(sys.argv) > 1 else 14353)
        print(f"fake projector on 127.0.0.1:{port}", flush=True)
        await asyncio.Event().wait()

    asyncio.run(_main())

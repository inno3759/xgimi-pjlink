"""Fake PJLink projector reproducing the XGIMI beta-firmware behaviour.

Modelled on a Titan Noir Max, firmware v1.3.38: replies captured from the device, plus the
dispatch rules of its PJLink server.

  * one command per connection; lines shorter than 7 characters get no reply
  * the command name is case-sensitive; anything unknown answers with the first five
    characters of the request plus "=ERR1" ("%1INS=ERR1")
  * each command answers with a fixed class header, whatever the request used
  * INPT works only with "%2", AVMT only with "%1" and only as picture mute (10/11)
  * "%2INPT ?" answers the first HDMI input that has a signal (`connected`), not the
    selected one (`input`); with no signal anywhere it answers "%2INPT=%2INPT=ERR3\\r\\r"
  * SVER contains a line feed, IRES uses an upper-case X, LAMP ends with a space
  * a hidden "LKUP" command answers "%2ERST=<MAC>"
  * in standby only POWR works; every other known command answers ERR3
  * UDP search: any datagram is answered at once with "%2ACKN=<MAC>", sent to the sender's
    IP on the PJLink port itself, not to the datagram's source port (`start_search`)
  * around power and input changes some queries get no reply for a few seconds
    (set `unanswered`), and "%1POWR ?" keeps the old state for 5-8 s (`power_report_lag`)
"""
from __future__ import annotations

import asyncio

CLASS1_REPLY = {"POWR", "AVMT", "ERST", "LAMP", "NAME", "INF1", "INFO", "CLSS"}
CLASS2_REPLY = {"INPT", "INNM", "IRES", "RRES", "SNUM", "SVER", "SVOL", "LKUP"}
STATIC = {
    "NAME": "My TITAN Noir Max", "INF1": "XGIMI", "INFO": "TITAN Noir Max",
    "ERST": "001000", "CLSS": "2", "SNUM": "SN0000TEST",
    "SVER": "6.15.204.03_766\n(SH0063V1.3.38)", "RRES": "3840x2160",
}


class FakeProjector:
    def __init__(self) -> None:
        self.power = "1"
        self.input = "31"                    # the selected input
        self.connected = {"31"}              # inputs with a source; "%2INPT ?" answers the first
        self.picture_muted = False
        self.suspending = False              # going to standby: "%1POWR ?" answers ERR1
        self.power_report_lag = 0            # "%1POWR ?" answers the old state this many times
        self._lag: list[str] = []            # after a power command (real: 5-8 s)
        self.unanswered: set[str] = set()    # "INPT" or "%2INPT ?": left without a reply (busy)
        self.volume = 10
        self.mac = "AA:BB:CC:00:11:22"
        self.log: list[str] = []
        self.server: asyncio.base_events.Server | None = None
        self.port = 0
        self.searches: list[bytes] = []      # datagrams received by the search responder
        self._search: asyncio.DatagramTransport | None = None

    def reply(self, line: str) -> str | None:
        if len(line) < 7:
            return None
        head, body, param = line[:2], line[2:6], line[7:]
        if body in self.unanswered or line in self.unanswered:
            return None
        err1 = f"{line[:5]}=ERR1"                     # truncated body, like the firmware
        if body not in CLASS1_REPLY | CLASS2_REPLY:
            return err1
        cls = "1" if body in CLASS1_REPLY else "2"
        if self.power != "1":
            if body != "POWR":
                return f"%{cls}{body}=ERR3"
            if line == "%1POWR ?":
                return f"%1POWR={self._lag.pop() if self._lag else '0'}"
            if line.endswith("1"):
                self._lag = ["0"] * self.power_report_lag
                self.power = "1"
                return "%1POWR=OK"
            return "%1POWR=ERR3"
        if body == "POWR":
            if line == "%1POWR ?":
                if self.suspending:
                    return "%1POWR=ERR1"
                return f"%1POWR={self._lag.pop() if self._lag else '1'}"
            if param not in ("0", "1"):
                return "%1POWR=ERR1"
            if param == "0":
                self._lag = ["1"] * self.power_report_lag
            self.power = param
            return "%1POWR=OK"
        if body == "INPT":
            if head != "%2":
                return err1
            if param == "?":
                first = min(self.connected, default=None)
                return f"%2INPT={first}" if first else "%2INPT=%2INPT=ERR3\r"
            if param not in ("31", "32", "33"):
                return err1
            self.input = param
            return "%2INPT=OK"
        if body == "AVMT":
            if head == "%1" and param == "?":
                return f"%1AVMT=1{int(self.picture_muted)}"
            if head == "%1" and param in ("10", "11"):
                self.picture_muted = param == "11"
                return "%1AVMT=OK"
            return "%1AVMT=ERR1"
        if body == "LAMP":
            return "%1LAMP=0 1 0 0 0 0 " if line == "%1LAMP ?" else err1
        if body == "INNM":
            if head == "%2" and param in ("?31", "?32", "?33", "?34"):
                return f"%2INNM=HDMI{param[2]}"
            return err1
        if body == "IRES":
            return "%2IRES=3840X2160" if self.input in self.connected else "%2IRES=ERR1"
        if body == "SVOL":
            if head == "%2" and param in ("0", "1"):
                self.volume += 1 if param == "1" else -1
                return "%2SVOL=OK"
            return err1
        if body == "LKUP":
            return f"%2ERST={self.mac}"
        return f"%{cls}{body}={STATIC[body]}"

    async def _handle(self, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        w.write(b"PJLINK 0\r")
        await w.drain()
        try:
            line = (await asyncio.wait_for(r.readuntil(b"\r"), 3)).decode().rstrip("\r")
        except (TimeoutError, asyncio.IncompleteReadError):
            w.close()
            return
        self.log.append(line)
        answer = self.reply(line)
        if answer is not None:
            w.write((answer + "\r").encode())
            await w.drain()
        w.close()                                     # one command per connection

    async def start(self, host: str = "127.0.0.1", port: int = 0) -> int:
        self.server = await asyncio.start_server(self._handle, host, port)
        self.port = self.server.sockets[0].getsockname()[1]
        return self.port

    async def start_search(self, reply_port: int, host: str = "127.0.0.1", port: int = 0) -> int:
        """Answer searches on UDP `port`; replies go to `reply_port` on the sender's IP.

        On a real projector both are 4352. A test on one machine needs two numbers.
        """
        fake = self

        class Responder(asyncio.DatagramProtocol):
            def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
                fake.searches.append(data)
                fake._search.sendto(f"%2ACKN={fake.mac}\r".encode(), (addr[0], reply_port))

        loop = asyncio.get_running_loop()
        self._search, _ = await loop.create_datagram_endpoint(Responder, local_addr=(host, port))
        return self._search.get_extra_info("sockname")[1]

    async def stop(self) -> None:
        if self._search:
            self._search.close()
            self._search = None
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

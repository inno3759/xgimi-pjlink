"""End-to-end: pypjlink2 (the library HA's core pjlink integration uses) -> proxy -> fake projector."""
import asyncio
import os
import pathlib
import socket
import subprocess
import sys
import threading
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from fake_projector import FakeProjector  # noqa: E402

try:
    from pypjlink import Projector
except ImportError:  # pragma: no cover
    Projector = None


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_proxy(projector_port: int) -> tuple[subprocess.Popen, int]:
    """Run the proxy in front of a (fake) projector; returns (process, listening port)."""
    port = free_port()
    env = dict(os.environ, PJ_HOST="127.0.0.1", PJ_PORT=str(projector_port),
               LISTEN_HOST="127.0.0.1", LISTEN_PORT=str(port), PJ_OFF_CACHE="30",
               LOG_LEVEL="WARNING")
    proc = subprocess.Popen([sys.executable, str(ROOT / "proxy" / "pjlink_proxy.py")], env=env)
    for _ in range(50):
        try:
            socket.create_connection(("127.0.0.1", port), 0.2).close()
            break
        except OSError:
            time.sleep(0.1)
    return proc, port


@unittest.skipIf(Projector is None, "pip install pypjlink2")
class ProxyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loop = asyncio.new_event_loop()
        cls.fp = FakeProjector()
        threading.Thread(target=cls.loop.run_forever, daemon=True).start()
        fport = asyncio.run_coroutine_threadsafe(cls.fp.start(), cls.loop).result()
        cls.proc, cls.port = start_proxy(fport)

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(5)
        cls.loop.call_soon_threadsafe(cls.loop.stop)

    def test_off_cache(self):
        """While off, repeated POWR ? polls are answered from cache; a command clears it."""
        socket.setdefaulttimeout(3)
        self.fp.power = "0"
        try:
            polls = lambda: sum(1 for x in self.fp.log if x == "%1POWR ?")  # noqa: E731
            before = polls()
            for _ in range(3):
                with Projector.from_address("127.0.0.1", self.port, timeout=3) as p:
                    p.authenticate()
                    self.assertEqual(p.get_power(), "off")
            self.assertEqual(polls(), before + 1)
            with Projector.from_address("127.0.0.1", self.port, timeout=3) as p:
                p.authenticate()
                p.set_power("on")
                self.assertEqual(p.get_power(), "on")
        finally:
            self.fp.power = "1"

    def test_pypjlink_session(self):
        socket.setdefaulttimeout(3)
        with Projector.from_address("127.0.0.1", self.port, timeout=3) as p:
            p.authenticate()
            self.assertEqual(p.get_power(), "on")
            self.assertEqual(p.get_name(), "My TITAN Noir Max")
            self.assertEqual(p.get_input(), ("DIGITAL", 1))
            self.assertIn(("DIGITAL", 1), p.get_inputs())
            self.assertEqual(p.get_mute(), (False, False))
            self.assertEqual(p.get_manufacturer(), "XGIMI")
            self.assertEqual(len(p.get_lamps()), 3)


class QuirkTests(unittest.TestCase):
    """Raw Class 1 requests -> proxy -> fake projector. A fresh proxy per test, so no test
    sees another one's cache."""

    def setUp(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self.fp = FakeProjector()
        fport = asyncio.run_coroutine_threadsafe(self.fp.start(), self.loop).result()
        self.proc, self.port = start_proxy(fport)

    def tearDown(self):
        self.proc.terminate()
        self.proc.wait(5)
        asyncio.run_coroutine_threadsafe(self.fp.stop(), self.loop).result()
        self.loop.call_soon_threadsafe(self.loop.stop)

    def ask(self, command: str) -> str:
        """Send one command on a new connection; return the reply without the CR."""
        with socket.create_connection(("127.0.0.1", self.port), 3) as s:
            f = s.makefile("rwb")
            self.assertEqual(self._line(f), "PJLINK 0")
            f.write(command.encode() + b"\r")
            f.flush()
            return self._line(f)

    @staticmethod
    def _line(f) -> str:
        buf = b""
        while not buf.endswith(b"\r"):
            c = f.read(1)
            if not c:
                break
            buf += c
        return buf.decode().rstrip("\r")

    # ---- input switching --------------------------------------------------------------
    def test_input_set_goes_upstream_with_the_class2_prefix(self):
        self.assertEqual(self.ask("%1INPT 32"), "%1INPT=OK")
        self.assertEqual(self.fp.input, "32")
        self.assertIn("%2INPT 32", self.fp.log)

    @unittest.skipIf(Projector is None, "pip install pypjlink2")
    def test_pypjlink_can_switch_input(self):
        socket.setdefaulttimeout(3)
        with Projector.from_address("127.0.0.1", self.port, timeout=3) as p:
            p.authenticate()
            p.set_input("DIGITAL", 3)
        self.assertEqual(self.fp.input, "33")

    def test_input_the_projector_rejects_is_out_of_parameter(self):
        self.assertEqual(self.ask("%1INPT 34"), "%1INPT=ERR2")
        self.assertEqual(self.fp.input, "31")

    def test_no_signal_while_on_reports_an_input_not_an_error(self):
        """An error here makes Home Assistant's core integration show the projector as off."""
        self.fp.connected = set()
        self.assertEqual(self.ask("%1INPT ?"), "%1INPT=31")

    def test_no_signal_reports_the_last_input_the_projector_named(self):
        self.fp.connected = {"32"}
        self.assertEqual(self.ask("%1INPT ?"), "%1INPT=32")
        self.fp.connected = set()
        self.ask("%1AVMT 10")           # a command clears the proxy's short query cache
        self.assertEqual(self.ask("%1INPT ?"), "%1INPT=32")

    def test_input_query_in_standby_is_unavailable_time(self):
        self.fp.power = "0"
        self.assertEqual(self.ask("%1INPT ?"), "%1INPT=ERR3")

    def test_input_query_reports_the_input_that_was_set(self):
        """The projector answers the first input with a signal ("31"), not the selected one."""
        self.assertEqual(self.ask("%1INPT 32"), "%1INPT=OK")
        self.assertEqual(self.ask("%1INPT ?"), "%1INPT=32")

    def test_input_that_was_set_stays_when_the_projectors_answer_changes(self):
        """Its answer changes when sources wake up or sleep, not when the input changes."""
        self.ask("%1INPT 32")
        for connected in ({"33"}, set(), {"31"}):
            self.fp.connected = connected
            self.ask("%1AVMT 10")       # a command clears the proxy's short query cache
            self.assertEqual(self.ask("%1INPT ?"), "%1INPT=32")

    def test_input_switch_asks_the_projector_nothing_else(self):
        self.assertEqual(self.ask("%1INPT 32"), "%1INPT=OK")
        self.assertEqual(self.fp.log, ["%2INPT 32"])

    def test_seeing_the_power_off_forgets_the_input_that_was_set(self):
        self.ask("%1INPT 32")
        self.fp.power = "0"             # turned off with the remote
        self.assertEqual(self.ask("%1POWR ?"), "%1POWR=0")
        self.fp.power = "1"
        self.assertEqual(self.ask("%1INPT ?"), "%1INPT=31")

    def test_power_off_command_forgets_the_input_that_was_set(self):
        self.ask("%1INPT 32")
        self.assertEqual(self.ask("%1POWR 0"), "%1POWR=OK")
        self.assertEqual(self.ask("%1POWR 1"), "%1POWR=OK")
        self.assertEqual(self.ask("%1INPT ?"), "%1INPT=31")

    # ---- mute ---------------------------------------------------------------------------
    def test_picture_mute_passes_through(self):
        self.assertEqual(self.ask("%1AVMT 11"), "%1AVMT=OK")
        self.assertTrue(self.fp.picture_muted)
        self.assertEqual(self.ask("%1AVMT ?"), "%1AVMT=11")
        self.assertEqual(self.ask("%1AVMT 10"), "%1AVMT=OK")
        self.assertEqual(self.ask("%1AVMT ?"), "%1AVMT=30")

    def test_unmute_everything_is_sent_as_picture_unmute(self):
        self.fp.picture_muted = True
        self.assertEqual(self.ask("%1AVMT 30"), "%1AVMT=OK")
        self.assertFalse(self.fp.picture_muted)
        self.assertEqual(self.fp.log, ["%1AVMT 10"])

    def test_audio_unmute_is_answered_without_asking_the_projector(self):
        self.assertEqual(self.ask("%1AVMT 20"), "%1AVMT=OK")
        self.assertEqual(self.fp.log, [])

    def test_audio_mute_is_out_of_parameter(self):
        self.assertEqual(self.ask("%1AVMT 21"), "%1AVMT=ERR2")
        self.assertEqual(self.ask("%1AVMT 31"), "%1AVMT=ERR2")
        self.assertEqual(self.fp.log, [])
        self.assertFalse(self.fp.picture_muted)

    # ---- power --------------------------------------------------------------------------
    def test_power_query_while_suspending_is_unavailable_time(self):
        self.fp.suspending = True
        self.assertEqual(self.ask("%1POWR ?"), "%1POWR=ERR3")

    def test_power_off_while_already_in_standby_is_ok(self):
        """In standby the firmware answers 'power off' with ERR3: it is already off."""
        self.fp.power = "0"
        self.assertEqual(self.ask("%1POWR 0"), "%1POWR=OK")


if __name__ == "__main__":
    unittest.main()

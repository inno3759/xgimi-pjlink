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


@unittest.skipIf(Projector is None, "pip install pypjlink2")
class ProxyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.loop = asyncio.new_event_loop()
        cls.fp = FakeProjector()
        threading.Thread(target=cls.loop.run_forever, daemon=True).start()
        fport = asyncio.run_coroutine_threadsafe(cls.fp.start(), cls.loop).result()
        cls.port = free_port()
        env = dict(os.environ, PJ_HOST="127.0.0.1", PJ_PORT=str(fport), LISTEN_HOST="127.0.0.1",
                   LISTEN_PORT=str(cls.port), PJ_OFF_CACHE="30", LOG_LEVEL="WARNING")
        cls.proc = subprocess.Popen([sys.executable, str(ROOT / "proxy" / "pjlink_proxy.py")], env=env)
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", cls.port), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)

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


if __name__ == "__main__":
    unittest.main()

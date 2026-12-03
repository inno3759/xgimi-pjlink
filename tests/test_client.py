import importlib.util
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
_spec = importlib.util.spec_from_file_location(
    "pjlink", ROOT / "custom_components" / "xgimi_pjlink" / "pjlink.py")
pjlink = importlib.util.module_from_spec(_spec)
sys.modules["pjlink"] = pjlink
_spec.loader.exec_module(pjlink)

from fake_projector import FakeProjector  # noqa: E402


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fp = FakeProjector()
        port = await self.fp.start()
        self.c = pjlink.PJLinkClient("127.0.0.1", port, timeout=2)

    async def asyncTearDown(self):
        await self.fp.stop()

    async def test_queries_when_on(self):
        self.assertEqual(await self.c.get_power(), "1")
        self.assertEqual(await self.c.get_name(), "My TITAN Noir Max")
        self.assertEqual(await self.c.get_lamps(), [(0, True), (0, False), (0, False)])
        self.assertFalse(await self.c.get_mute())

    async def test_inpt_falls_back_to_class2(self):
        self.assertEqual(await self.c.get_input(), "31")
        self.assertEqual(self.c.inpt_class, "2")
        self.assertEqual(await self.c.get_input(), "31")
        self.assertEqual(self.fp.log[-1], "%2INPT ?")

    async def test_truncated_err1_is_parsed(self):
        with self.assertRaises(pjlink.PJLinkCommandError) as cm:
            await self.c.get_inputs()
        self.assertEqual(cm.exception.code, "ERR1")

    async def test_standby(self):
        self.fp.power = "0"
        self.assertEqual(await self.c.get_power(), "0")
        with self.assertRaises(pjlink.PJLinkCommandError) as cm:
            await self.c.get_input()
        self.assertEqual(cm.exception.code, "ERR3")

    async def test_actions(self):
        await self.c.set_mute(True)
        self.assertTrue(await self.c.get_mute())
        await self.c.set_power(False)
        self.assertEqual(await self.c.get_power(), "0")
        await self.c.set_power(True)
        await self.c.set_input("32")
        self.assertEqual(self.fp.input, "32")

    async def test_unreachable(self):
        await self.fp.stop()
        c = pjlink.PJLinkClient("127.0.0.1", 1, timeout=0.5)
        with self.assertRaises(pjlink.PJLinkUnreachable):
            await c.get_power()


if __name__ == "__main__":
    unittest.main()

import importlib.util
import pathlib
import socket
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
        self.assertEqual(await self.c.get_software_version(), "6.15.204.03_766 (SH0063V1.3.38)")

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

    async def test_power_off_and_on(self):
        await self.c.set_power(False)
        self.assertEqual(await self.c.get_power(), "0")
        await self.c.set_power(True)
        self.assertEqual(await self.c.get_power(), "1")

    async def test_unreachable(self):
        await self.fp.stop()
        c = pjlink.PJLinkClient("127.0.0.1", 1, timeout=0.5)
        with self.assertRaises(pjlink.PJLinkUnreachable):
            await c.get_power()

    # ---- mute: the firmware only has picture mute (AVMT 11/10) -------------------------
    async def test_mute_state_is_picture_and_audio(self):
        self.assertEqual(await self.c.get_mute(), (False, False))
        self.fp.picture_muted = True
        self.assertEqual(await self.c.get_mute(), (True, False))

    async def test_set_picture_mute(self):
        await self.c.set_picture_mute(True)
        self.assertTrue(self.fp.picture_muted)
        self.assertEqual(self.fp.log[-1], "%1AVMT 11")
        await self.c.set_picture_mute(False)
        self.assertFalse(self.fp.picture_muted)

    # ---- volume: SVOL steps, Class 2 ----------------------------------------------------
    async def test_volume_steps(self):
        await self.c.volume_step(up=True)
        self.assertEqual(self.fp.volume, 11)
        await self.c.volume_step(up=False)
        await self.c.volume_step(up=False)
        self.assertEqual(self.fp.volume, 9)

    # ---- inputs -------------------------------------------------------------------------
    async def test_set_input_without_a_prior_query(self):
        """The firmware rejects '%1INPT 32'; the client must retry with '%2'."""
        await self.c.set_input("32")
        self.assertEqual(self.fp.input, "32")
        self.assertEqual(self.c.inpt_class, "2")

    async def test_set_input_rejected_by_projector(self):
        with self.assertRaises(pjlink.PJLinkCommandError):
            await self.c.set_input("34")
        self.assertEqual(self.fp.input, "31")

    async def test_no_signal_reply_is_an_error_not_an_input(self):
        """'%2INPT=%2INPT=ERR3' (no input has a signal) must not come back as an input."""
        self.fp.connected = set()
        with self.assertRaises(pjlink.PJLinkCommandError) as cm:
            await self.c.get_input()
        self.assertEqual(cm.exception.code, "ERR3")

    async def test_input_names(self):
        self.assertEqual(await self.c.get_input_name("32"), "HDMI2")
        self.assertIsNone(await self.c.get_input_name("61"))

    # ---- extra information --------------------------------------------------------------
    async def test_resolution(self):
        self.assertEqual(await self.c.get_resolution(), "3840x2160")
        self.fp.connected = set()
        self.assertIsNone(await self.c.get_resolution())

    async def test_no_reply_to_an_optional_query_is_not_an_error(self):
        """A projector that ignores these Class 2 queries must still be usable."""
        self.fp.unanswered = {"LKUP", "INNM", "IRES"}
        self.assertIsNone(await self.c.get_mac())
        self.assertIsNone(await self.c.get_input_name("31"))
        self.assertIsNone(await self.c.get_resolution())

    async def test_mac_address(self):
        self.assertEqual(await self.c.get_mac(), "aa:bb:cc:00:11:22")
        self.fp.power = "0"
        self.assertIsNone(await self.c.get_mac())


class InputTrackerTests(unittest.TestCase):
    """'%2INPT ?' names the first input with a signal, not the selected one. So an input
    selected through this client is what counts, until the projector goes off."""

    def test_follows_the_projector_while_nothing_was_selected(self):
        t = pjlink.InputTracker()
        self.assertEqual(t.resolve("31"), "31")
        self.assertIsNone(t.resolve(None))

    def test_the_selected_input_wins_over_the_projectors_answer(self):
        t = pjlink.InputTracker()
        t.selected("32")
        self.assertEqual(t.resolve("31"), "32")

    def test_the_selected_input_stays_when_the_projectors_answer_changes(self):
        """The answer changes when sources wake up or sleep, not when the input changes."""
        t = pjlink.InputTracker()
        t.resolve("31")
        t.selected("32")
        self.assertEqual(t.resolve("33"), "32")
        self.assertEqual(t.resolve(None), "32")
        self.assertEqual(t.resolve("31"), "32")

    def test_reset_forgets_the_selection(self):
        t = pjlink.InputTracker()
        t.selected("32")
        t.reset()
        self.assertEqual(t.resolve("31"), "31")


def free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class SearchTests(unittest.IsolatedAsyncioTestCase):
    """UDP search. A projector answers to the PJLink port on the sender's IP, so the client
    listens on a fixed port (4352 in real use; two free ports here)."""

    async def asyncSetUp(self):
        self.fp = FakeProjector()
        self.listen = free_udp_port()
        self.port = await self.fp.start_search(reply_port=self.listen)

    async def asyncTearDown(self):
        await self.fp.stop()

    async def search(self, addresses, port=None):
        return await pjlink.search(addresses, wait=0.3, port=port or self.port,
                                   listen_port=self.listen)

    async def test_finds_a_projector_with_its_mac(self):
        found = await self.search(["127.0.0.1"])
        self.assertEqual(found, [pjlink.Discovered("127.0.0.1", "aa:bb:cc:00:11:22")])
        self.assertEqual(self.fp.searches, [b"%2SRCH\r"])

    async def test_a_projector_reached_twice_is_listed_once(self):
        found = await self.search(["127.0.0.1", "127.0.0.1"])
        self.assertEqual(len(found), 1)

    async def test_nobody_answers(self):
        self.assertEqual(await self.search(["127.0.0.1"], port=free_udp_port()), [])

    async def test_datagrams_that_are_not_a_search_reply_are_ignored(self):
        """A broadcast also comes back to the sender itself."""
        self.assertEqual(await self.search(["127.0.0.1"], port=self.listen), [])

    async def test_a_busy_listening_port_gives_no_results_instead_of_an_error(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as busy:
            busy.bind(("0.0.0.0", self.listen))
            self.assertEqual(await self.search(["127.0.0.1"]), [])


if __name__ == "__main__":
    unittest.main()

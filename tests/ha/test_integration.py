from datetime import timedelta
from ipaddress import IPv4Address
from unittest.mock import AsyncMock, patch

from conftest import DOMAIN, FakeProjector
from homeassistant.components.media_player import MediaPlayerEntityFeature
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.xgimi_pjlink.config_flow import async_discover as real_discover
from custom_components.xgimi_pjlink.pjlink import Discovered

PLAYER = "media_player.xgimi_titan_noir_max"
PICTURE_MUTE = "switch.xgimi_titan_noir_max_picture_mute"
RESOLUTION = "sensor.xgimi_titan_noir_max_input_resolution"


async def refresh(hass, entry):
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def player(hass, service, **data):
    await hass.services.async_call(
        "media_player", service, {"entity_id": PLAYER, **data}, blocking=True)
    await hass.async_block_till_done()


# ---- entities ---------------------------------------------------------------------------
async def test_entities_while_on(hass, entry):
    state = hass.states.get(PLAYER)
    assert state.state == "on"
    assert state.attributes["source"] == "HDMI1"
    assert state.attributes["source_list"] == ["HDMI1", "HDMI2", "HDMI3"]
    assert hass.states.get(PICTURE_MUTE).state == "off"
    assert hass.states.get(RESOLUTION).state == "3840x2160"


async def test_player_offers_volume_steps_but_no_mute(hass, entry):
    features = hass.states.get(PLAYER).attributes["supported_features"]
    assert features & MediaPlayerEntityFeature.VOLUME_STEP
    assert not features & MediaPlayerEntityFeature.VOLUME_MUTE


async def test_volume_up_and_down(hass, entry, projector):
    await player(hass, "volume_up")
    assert projector.volume == 11
    await player(hass, "volume_down")
    await player(hass, "volume_down")
    assert projector.volume == 9


async def test_selected_source_is_shown_although_the_projector_reports_another(
        hass, entry, projector):
    """The projector reports the first input with a signal, not the selected one."""
    await player(hass, "select_source", source="HDMI2")
    assert projector.input == "32"
    assert hass.states.get(PLAYER).attributes["source"] == "HDMI2"
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).attributes["source"] == "HDMI2"


async def test_selected_source_stays_when_sources_wake_up_or_sleep(hass, entry, projector):
    await player(hass, "select_source", source="HDMI2")
    for connected in ({"31", "32"}, {"32"}, set(), {"33"}, {"31"}):
        projector.connected = connected
        await refresh(hass, entry)
        assert hass.states.get(PLAYER).attributes["source"] == "HDMI2"


async def test_selected_source_is_forgotten_when_the_projector_goes_off(hass, entry, projector):
    await player(hass, "select_source", source="HDMI2")
    await player(hass, "turn_off")
    projector.input = "31"            # the projector may come back on another input
    await player(hass, "turn_on")
    assert hass.states.get(PLAYER).attributes["source"] == "HDMI1"


async def test_selected_source_shows_at_once_while_the_projector_is_busy_switching(
        hass, entry, projector):
    projector.unanswered = {"%2INPT ?"}
    await player(hass, "select_source", source="HDMI2")
    assert projector.input == "32"
    assert hass.states.get(PLAYER).attributes["source"] == "HDMI2"


async def test_selected_source_is_forgotten_when_the_projector_drops_off_the_network(
        hass, entry, projector):
    await player(hass, "select_source", source="HDMI2")
    projector.unanswered = {"POWR"}
    await refresh(hass, entry)
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "unavailable"
    projector.unanswered = set()
    projector.input = "31"
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).attributes["source"] == "HDMI1"


async def test_no_signal_on_any_input_shows_no_source(hass, entry, projector):
    projector.connected = set()
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).attributes.get("source") is None


async def test_picture_mute_switch(hass, entry, projector):
    await hass.services.async_call(
        "switch", "turn_on", {"entity_id": PICTURE_MUTE}, blocking=True)
    assert projector.picture_muted
    assert hass.states.get(PICTURE_MUTE).state == "on"
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": PICTURE_MUTE}, blocking=True)
    assert not projector.picture_muted
    assert hass.states.get(PICTURE_MUTE).state == "off"


async def test_no_signal_resolution_is_unknown(hass, entry, projector):
    projector.connected = set()
    await refresh(hass, entry)
    assert hass.states.get(RESOLUTION).state == "unknown"


async def test_turn_off_then_on(hass, entry, projector):
    await player(hass, "turn_off")
    assert projector.power == "0"
    assert hass.states.get(PLAYER).state == "off"
    assert hass.states.get(PICTURE_MUTE).state == "unavailable"
    assert hass.states.get(RESOLUTION).state == "unavailable"
    await player(hass, "turn_on")
    assert hass.states.get(PLAYER).state == "on"
    assert hass.states.get(PICTURE_MUTE).state == "off"


async def test_turn_off_while_already_in_standby_is_not_an_error(hass, entry, projector):
    """In standby the firmware answers 'power off' with ERR3."""
    projector.power = "0"
    await refresh(hass, entry)
    await player(hass, "turn_off")
    assert hass.states.get(PLAYER).state == "off"


async def test_polls_quickly_after_a_power_command_until_the_state_changes(
        hass, entry, projector):
    """Standby takes ~5 s and wake-up ~8 s to show; don't wait a full interval to notice."""
    projector.power_report_lag = 2
    await player(hass, "turn_off")
    assert hass.states.get(PLAYER).state == "on"
    assert entry.runtime_data.update_interval <= timedelta(seconds=3)
    await refresh(hass, entry)
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "off"
    assert entry.runtime_data.update_interval == timedelta(seconds=30)


async def test_only_the_power_state_is_polled_while_a_power_change_is_pending(
        hass, entry, projector):
    """The other queries time out during the change and would delay noticing it."""
    projector.power_report_lag = 3
    await player(hass, "turn_off")
    projector.log.clear()
    await refresh(hass, entry)
    assert projector.log == ["%1POWR ?"]


async def test_fast_polling_stops_when_the_projector_never_shows_the_power_change(
        hass, entry, projector):
    """Turned off, then gone from the network: don't keep polling every 2 s."""
    projector.power_report_lag = 9
    await player(hass, "turn_off")
    assert entry.runtime_data.update_interval <= timedelta(seconds=3)
    entry.runtime_data._power_deadline = 0.0      # the 20 s window is over
    projector.unanswered = {"POWR"}
    await refresh(hass, entry)
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "unavailable"
    assert entry.runtime_data.update_interval >= timedelta(seconds=10)


async def test_a_power_error_that_stays_makes_the_projector_unavailable(hass, entry, projector):
    projector.suspending = True
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "on"
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "unavailable"
    projector.suspending = False
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "on"


async def test_power_error_while_suspending_keeps_the_last_state(hass, entry, projector):
    projector.suspending = True
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "on"


async def test_queries_left_unanswered_keep_the_previous_values(hass, entry, projector):
    """Around power and input changes the projector answers POWR but not the rest."""
    projector.unanswered = {"INPT", "AVMT"}
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "on"
    assert hass.states.get(PLAYER).attributes["source"] == "HDMI1"
    assert hass.states.get(PICTURE_MUTE).state == "off"


async def test_one_missed_poll_is_tolerated_and_the_second_is_not(hass, entry, projector):
    projector.unanswered = {"POWR"}
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "on"
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "unavailable"
    projector.unanswered = set()
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "on"


async def test_missed_polls_right_after_a_power_command_are_tolerated(hass, entry, projector):
    """While waking up or going to standby the projector can ignore several polls."""
    projector.power_report_lag = 9
    await player(hass, "turn_off")
    projector.unanswered = {"POWR"}
    for _ in range(3):
        await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "on"
    projector.unanswered = set()
    projector.power_report_lag = 0
    projector._lag.clear()
    await refresh(hass, entry)
    assert hass.states.get(PLAYER).state == "off"


async def test_device_details(hass, entry):
    device = dr.async_get(hass).async_get_device(identifiers={(DOMAIN, entry.unique_id)})
    assert device.manufacturer == "XGIMI"
    assert device.model == "TITAN Noir Max"
    assert device.serial_number == "SN0000TEST"
    assert device.sw_version == "6.15.204.03_766 (SH0063V1.3.38)"


async def test_setup_while_in_standby(hass, projector):
    projector.power = "0"
    config_entry = MockConfigEntry(domain=DOMAIN, title="XGIMI Titan Noir Max",
                                   data={"host": "127.0.0.1", "port": projector.port},
                                   unique_id="standby")
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(PLAYER).state == "off"
    assert hass.states.get(PLAYER).attributes["source_list"] == ["HDMI1", "HDMI2", "HDMI3"]


# ---- diagnostics ------------------------------------------------------------------------
async def test_diagnostics_redact_serial_and_mac(hass, entry):
    from custom_components.xgimi_pjlink.diagnostics import async_get_config_entry_diagnostics

    data = await async_get_config_entry_diagnostics(hass, entry)
    assert data["state"]["power"] == "1"
    assert data["info"]["input_names"] == {"31": "HDMI1", "32": "HDMI2", "33": "HDMI3"}
    assert data["info"]["serial"] == "**REDACTED**"
    assert data["info"]["mac"] == "**REDACTED**"


# ---- config flow ------------------------------------------------------------------------
async def test_user_flow_creates_the_entry(hass, projector):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "port": projector.port})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"host": "127.0.0.1", "port": projector.port}


async def test_user_flow_reports_an_unreachable_projector(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "port": 1})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_reconfigure_moves_the_entry_to_a_new_address(hass, entry):
    moved = FakeProjector()
    await moved.start()
    try:
        entity_id_before = er.async_get(hass).async_get(PLAYER).id
        result = await entry.start_reconfigure_flow(hass)
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "127.0.0.1", "port": moved.port})
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reconfigure_successful"
        assert entry.data["port"] == moved.port
        assert entry.runtime_data.client.port == moved.port
        assert er.async_get(hass).async_get(PLAYER).id == entity_id_before
        assert hass.states.get(PLAYER).state == "on"
        assert moved.log.count("%1NAME ?") == 1, "the entry must be set up once, not twice"
    finally:
        await moved.stop()


async def test_reconfigure_revives_an_entry_whose_projector_moved(hass, projector):
    """The usual case: the old address stopped answering, so the entry never loaded."""
    config_entry = MockConfigEntry(domain=DOMAIN, title="XGIMI Titan Noir Max",
                                   data={"host": "127.0.0.1", "port": 1}, unique_id="moved")
    config_entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "port": projector.port})
    await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert hass.states.get(PLAYER).state == "on"


async def test_reconfigure_rejects_the_address_of_another_projector(hass, entry, projector):
    other = FakeProjector()
    await other.start()
    try:
        second = MockConfigEntry(domain=DOMAIN, title="Second projector",
                                 data={"host": "127.0.0.1", "port": other.port},
                                 unique_id=f"127.0.0.1:{other.port}")
        second.add_to_hass(hass)
        result = await second.start_reconfigure_flow(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "127.0.0.1", "port": projector.port})
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"
        assert second.data["port"] == other.port
    finally:
        await other.stop()


async def test_user_flow_rejects_an_address_an_entry_was_moved_to(hass, entry):
    """After a reconfigure the entry's unique ID still names the old address."""
    moved = FakeProjector()
    await moved.start()
    try:
        result = await entry.start_reconfigure_flow(hass)
        await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "127.0.0.1", "port": moved.port})
        await hass.async_block_till_done()
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "127.0.0.1", "port": moved.port})
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"
    finally:
        await moved.stop()


async def test_reconfigure_rejects_an_unreachable_address(hass, entry, projector):
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"host": "127.0.0.1", "port": 1})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}
    assert entry.data["port"] == projector.port


# ---- discovery --------------------------------------------------------------------------
def suggested(result, field):
    """The value a form pre-fills for a field."""
    for key in result["data_schema"].schema:
        if key == field:
            return (key.description or {}).get("suggested_value")
    return None


async def test_user_form_is_filled_with_a_projector_found_on_the_network(hass, discover):
    discover.return_value = [Discovered("192.0.2.10", "aa:bb:cc:00:11:22")]
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert suggested(result, "host") == "192.0.2.10"


async def test_user_form_skips_projectors_that_are_already_set_up(hass, entry, discover):
    discover.return_value = [Discovered("127.0.0.1", None), Discovered("192.0.2.11", None)]
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert suggested(result, "host") == "192.0.2.11"


async def test_user_form_is_blank_when_no_projector_answers(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert suggested(result, "host") is None


async def test_reconfigure_suggests_the_new_address_of_a_projector_that_answers(
        hass, entry, discover):
    discover.return_value = [Discovered("192.0.2.12", None)]
    result = await entry.start_reconfigure_flow(hass)
    assert suggested(result, "host") == "192.0.2.12"


async def test_reconfigure_keeps_the_current_address_when_nothing_new_answers(
        hass, entry, discover, projector):
    discover.return_value = [Discovered("127.0.0.1", None)]
    result = await entry.start_reconfigure_flow(hass)
    assert suggested(result, "host") == "127.0.0.1"
    assert suggested(result, "port") == projector.port


async def test_the_search_goes_to_the_broadcast_addresses_home_assistant_knows(hass):
    flow = "custom_components.xgimi_pjlink.config_flow"
    with (
        patch(f"{flow}.network.async_get_ipv4_broadcast_addresses",
              AsyncMock(return_value={IPv4Address("192.0.2.255")})),
        patch(f"{flow}.search", AsyncMock(return_value=[])) as search,
    ):
        assert await real_discover(hass) == []
    search.assert_awaited_once_with(["192.0.2.255"])

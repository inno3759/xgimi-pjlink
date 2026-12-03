"""XGIMI PJLink integration: tolerant PJLink client for XGIMI (and other) projectors."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant

from .coordinator import PJLinkCoordinator
from .pjlink import PJLinkClient

PLATFORMS = [Platform.MEDIA_PLAYER, Platform.SENSOR, Platform.SWITCH]

type PJLinkConfigEntry = ConfigEntry[PJLinkCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: PJLinkConfigEntry) -> bool:
    client = PJLinkClient(entry.data[CONF_HOST], entry.data[CONF_PORT])
    coordinator = PJLinkCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: PJLinkConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: PJLinkConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

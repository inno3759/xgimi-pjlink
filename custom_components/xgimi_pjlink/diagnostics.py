"""Diagnostics download: what the projector reported, without serial and MAC."""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import PJLinkConfigEntry

TO_REDACT = {"serial", "mac"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: PJLinkConfigEntry
) -> dict[str, Any]:
    coordinator = entry.runtime_data
    return {
        "entry": {"data": dict(entry.data), "options": dict(entry.options)},
        "info": async_redact_data(asdict(coordinator.info), TO_REDACT),
        "state": asdict(coordinator.data) if coordinator.data else None,
        "input_command_class": coordinator.client.inpt_class,
        "last_update_success": coordinator.last_update_success,
    }

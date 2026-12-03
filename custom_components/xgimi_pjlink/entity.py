"""Base entity: one device per projector."""
from __future__ import annotations

from collections.abc import Awaitable

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import PJLinkCoordinator
from .pjlink import PJLinkError


class PJLinkEntity(CoordinatorEntity[PJLinkCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: PJLinkCoordinator, entry: ConfigEntry,
                 key: str | None = None) -> None:
        super().__init__(coordinator)
        base = entry.unique_id or entry.entry_id
        self._attr_unique_id = f"{base}_{key}" if key else base
        if key:
            self._attr_translation_key = key
        info = coordinator.info
        device = DeviceInfo(identifiers={(DOMAIN, base)}, name=entry.title,
                            manufacturer=info.manufacturer or "XGIMI")
        # only what is known: the projector answers these while it is on
        if info.model:
            device["model"] = info.model
        if info.serial:
            device["serial_number"] = info.serial
        if info.sw_version:
            device["sw_version"] = info.sw_version
        self._attr_device_info = device

    async def _send(self, action: Awaitable[None]) -> None:
        """Run a command; a projector error becomes a Home Assistant error."""
        try:
            await action
        except PJLinkError as err:
            raise HomeAssistantError(f"PJLink: {err}") from err


class OnOnlyEntity(PJLinkEntity):
    """An entity the projector only answers for while it is on."""

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.is_on

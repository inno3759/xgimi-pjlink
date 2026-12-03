"""Media player entity for a PJLink projector."""
from __future__ import annotations

from homeassistant.components.media_player import (
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import PJLinkConfigEntry
from .const import DOMAIN
from .coordinator import PJLinkCoordinator
from .pjlink import PJLinkError, input_name


async def async_setup_entry(
    hass: HomeAssistant, entry: PJLinkConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([PJLinkProjector(entry.runtime_data, entry)])


class PJLinkProjector(CoordinatorEntity[PJLinkCoordinator], MediaPlayerEntity):
    _attr_has_entity_name = True
    _attr_name = None
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.SELECT_SOURCE
        | MediaPlayerEntityFeature.VOLUME_MUTE
    )

    def __init__(self, coordinator: PJLinkCoordinator, entry: PJLinkConfigEntry) -> None:
        super().__init__(coordinator)
        self._device_updated = False
        self._attr_unique_id = entry.unique_id or entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._attr_unique_id)}, name=entry.title,
            manufacturer="XGIMI",
        )

    @callback
    def _handle_coordinator_update(self) -> None:
        info = self.coordinator.info
        if info.fetched and not self._device_updated:
            dev = self.registry_entry and self.registry_entry.device_id
            if dev:
                self._device_updated = True
                dr.async_get(self.hass).async_update_device(
                    dev, manufacturer=info.manufacturer or "XGIMI", model=info.model,
                    serial_number=info.serial, sw_version=info.sw_version,
                )
        super()._handle_coordinator_update()

    @property
    def state(self) -> MediaPlayerState:
        return MediaPlayerState.ON if self.coordinator.is_on else MediaPlayerState.OFF

    @property
    def source_list(self) -> list[str]:
        return [input_name(c) for c in self.coordinator.info.inputs]

    @property
    def source(self) -> str | None:
        data = self.coordinator.data
        return input_name(data.input) if data and data.input and self.coordinator.is_on else None

    @property
    def is_volume_muted(self) -> bool | None:
        data = self.coordinator.data
        return data.muted if data and self.coordinator.is_on else None

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        return {"power_code": data.power if data else None,
                "lamp_hours": data.lamp_hours if data else None,
                "error_status": data.errors if data else None}

    async def _run(self, coro) -> None:
        try:
            await coro
        except PJLinkError as err:
            raise HomeAssistantError(f"PJLink: {err}") from err
        await self.coordinator.async_request_refresh()

    async def async_turn_on(self) -> None:
        await self._run(self.coordinator.client.set_power(True))

    async def async_turn_off(self) -> None:
        await self._run(self.coordinator.client.set_power(False))

    async def async_mute_volume(self, mute: bool) -> None:
        await self._run(self.coordinator.client.set_mute(mute))

    async def async_select_source(self, source: str) -> None:
        for code in self.coordinator.info.inputs:
            if input_name(code) == source:
                await self._run(self.coordinator.client.set_input(code))
                return
        raise HomeAssistantError(f"Unknown source {source}")

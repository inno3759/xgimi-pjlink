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
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PJLinkConfigEntry
from .coordinator import PJLinkCoordinator
from .entity import PJLinkEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: PJLinkConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([PJLinkProjector(entry.runtime_data, entry)])


class PJLinkProjector(PJLinkEntity, MediaPlayerEntity):
    _attr_name = None
    # No mute: the firmware has no audio mute. Picture mute is a separate switch.
    _attr_supported_features = (
        MediaPlayerEntityFeature.TURN_ON
        | MediaPlayerEntityFeature.TURN_OFF
        | MediaPlayerEntityFeature.SELECT_SOURCE
        | MediaPlayerEntityFeature.VOLUME_STEP
    )

    def __init__(self, coordinator: PJLinkCoordinator, entry: PJLinkConfigEntry) -> None:
        super().__init__(coordinator, entry)
        self._device_updated = coordinator.info.fetched

    @callback
    def _handle_coordinator_update(self) -> None:
        """Fill in the device details the first time the projector is seen on."""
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
        return [self.coordinator.source_name(c) for c in self.coordinator.info.inputs]

    @property
    def source(self) -> str | None:
        data = self.coordinator.data
        if not (data and data.input and self.coordinator.is_on):
            return None
        return self.coordinator.source_name(data.input)

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data
        return {"power_code": data.power if data else None,
                "lamp_hours": data.lamp_hours if data else None,
                "error_status": data.errors if data else None}

    async def async_turn_on(self) -> None:
        await self._send(self.coordinator.async_set_power(True))

    async def async_turn_off(self) -> None:
        await self._send(self.coordinator.async_set_power(False))

    async def async_volume_up(self) -> None:
        await self._send(self.coordinator.client.volume_step(up=True))

    async def async_volume_down(self) -> None:
        await self._send(self.coordinator.client.volume_step(up=False))

    async def async_select_source(self, source: str) -> None:
        for code in self.coordinator.info.inputs:
            if self.coordinator.source_name(code) == source:
                await self._send(self.coordinator.async_select_input(code))
                return
        raise HomeAssistantError(f"Unknown source {source}")


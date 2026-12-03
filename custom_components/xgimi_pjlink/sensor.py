"""Input resolution, as the projector reports it."""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import PJLinkConfigEntry
from .entity import OnOnlyEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: PJLinkConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([InputResolutionSensor(entry.runtime_data, entry, "input_resolution")])


class InputResolutionSensor(OnOnlyEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str | None:
        data = self.coordinator.data
        return data.resolution if data else None

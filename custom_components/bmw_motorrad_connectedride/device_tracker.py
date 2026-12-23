from __future__ import annotations

from homeassistant.components.device_tracker import TrackerEntity
from homeassistant.components.device_tracker.const import SourceType
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import BMWMotorradEntity
from .freshness import metadata


class BMWMotorradTracker(BMWMotorradEntity, TrackerEntity):
    _attr_translation_key = "tracker"
    _attr_icon = "mdi:map-marker"

    def __init__(self, coordinator, bike_id: str) -> None:
        super().__init__(coordinator, bike_id)
        self._attr_unique_id = f"v2_{self.bike_slug}_location"
        self._attr_suggested_object_id = f"{self.bike_slug}_location"

    @property
    def available(self) -> bool:
        return (super().available and self.latitude is not None and self.longitude is not None
                and metadata(self.bike, "location").get("freshness") in ("recent", "recent_connection_unverified"))

    @property
    def latitude(self):
        return self.bike.latitude

    @property
    def longitude(self):
        return self.bike.longitude

    @property
    def extra_state_attributes(self):
        return metadata(self.bike, "location")

    @property
    def source_type(self):
        return SourceType.GPS


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    async_add_entities([BMWMotorradTracker(coordinator, bike_id) for bike_id in coordinator.data])

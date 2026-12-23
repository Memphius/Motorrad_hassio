from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import BMWMotorradEntity
from .models import BikeData
from .freshness import metadata


@dataclass(frozen=True, kw_only=True)
class BMWMotorradBinarySensorDescription(BinarySensorEntityDescription):
    value_fn: Callable[[BikeData], bool | None]


BINARY_SENSORS: tuple[BMWMotorradBinarySensorDescription, ...] = (
    BMWMotorradBinarySensorDescription(
        key="low_fuel", translation_key="low_fuel",
        icon="mdi:fuel-alert",
        value_fn=lambda bike: None if bike.fuel_level is None else bike.fuel_level <= 20,
    ),
    BMWMotorradBinarySensorDescription(
        key="front_tire_pressure_low", translation_key="front_tire_pressure_low",
        icon="mdi:car-tire-alert",
        value_fn=lambda bike: None if bike.tire_pressure_front_bar is None else bike.tire_pressure_front_bar < 2.0,
    ),
    BMWMotorradBinarySensorDescription(
        key="rear_tire_pressure_low", translation_key="rear_tire_pressure_low",
        icon="mdi:car-tire-alert",
        value_fn=lambda bike: None if bike.tire_pressure_rear_bar is None else bike.tire_pressure_rear_bar < 2.3,
    ),
    BMWMotorradBinarySensorDescription(
        key="service_due_soon", translation_key="service_due_soon",
        icon="mdi:wrench",
        value_fn=lambda bike: None if bike.next_service_remaining_distance_km is None else bike.next_service_remaining_distance_km < 1000,
    ),
)


class BMWMotorradBinarySensor(BMWMotorradEntity, BinarySensorEntity):
    entity_description: BMWMotorradBinarySensorDescription

    def __init__(self, coordinator, bike_id: str, description: BMWMotorradBinarySensorDescription) -> None:
        super().__init__(coordinator, bike_id)
        self.entity_description = description
        self._attr_unique_id = f"v2_{self.bike_slug}_{description.key}"
        self._attr_suggested_object_id = f"{self.bike_slug}_{description.key}"

    @property
    def available(self) -> bool:
        return super().available and self.is_on is not None

    @property
    def extra_state_attributes(self):
        key = {"low_fuel": "fuel_level", "front_tire_pressure_low": "tire_pressure_front_bar",
               "rear_tire_pressure_low": "tire_pressure_rear_bar",
               "service_due_soon": "next_service_remaining_distance_km"}[self.entity_description.key]
        return metadata(self.bike, key) or None

    @property
    def is_on(self) -> bool | None:
        return self.entity_description.value_fn(self.bike)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    entities: list[BinarySensorEntity] = []
    for bike_id in coordinator.data:
        for description in BINARY_SENSORS:
            entities.append(BMWMotorradBinarySensor(coordinator, bike_id, description))
    async_add_entities(entities)

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfLength, UnitOfPressure, PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import BMWMotorradEntity
from .models import BikeData


@dataclass(frozen=True, kw_only=True)
class BMWMotorradSensorDescription(SensorEntityDescription):
    value_fn: Callable[[BikeData], object]


SENSORS: tuple[BMWMotorradSensorDescription, ...] = (
    BMWMotorradSensorDescription(key="tire_pressure_front_left", name="Tire pressure front left",
        device_class=SensorDeviceClass.PRESSURE, native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
        value_fn=lambda bike: bike.tire_pressure_front_left_bar),
    BMWMotorradSensorDescription(key="tire_pressure_front_right", name="Tire pressure front right",
        device_class=SensorDeviceClass.PRESSURE, native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
        value_fn=lambda bike: bike.tire_pressure_front_right_bar),
    BMWMotorradSensorDescription(key="tire_pressure_rear_left", name="Tire pressure rear left",
        device_class=SensorDeviceClass.PRESSURE, native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
        value_fn=lambda bike: bike.tire_pressure_rear_left_bar),
    BMWMotorradSensorDescription(key="tire_pressure_rear_right", name="Tire pressure rear right",
        device_class=SensorDeviceClass.PRESSURE, native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
        value_fn=lambda bike: bike.tire_pressure_rear_right_bar),
    BMWMotorradSensorDescription(key="fuel_liters", name="Fuel volume", icon="mdi:fuel",
        device_class=SensorDeviceClass.VOLUME, native_unit_of_measurement="L",
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda bike: bike.fuel_liters),
    BMWMotorradSensorDescription(key="battery_voltage", name="Battery voltage", icon="mdi:battery",
        device_class=SensorDeviceClass.VOLTAGE, native_unit_of_measurement="V",
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda bike: bike.battery_voltage),
    BMWMotorradSensorDescription(key="coolant_temperature", name="Coolant temperature", icon="mdi:thermometer",
        device_class=SensorDeviceClass.TEMPERATURE, native_unit_of_measurement="°C",
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda bike: bike.coolant_temperature),
    BMWMotorradSensorDescription(key="energy_level", name="Battery level", icon="mdi:battery",
        device_class=SensorDeviceClass.BATTERY, native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda bike: bike.energy_level),
    BMWMotorradSensorDescription(key="remaining_range_electric", name="Electric range",
        device_class=SensorDeviceClass.DISTANCE, native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda bike: bike.remaining_range_electric_km),
    BMWMotorradSensorDescription(key="data_timestamp", name="Data timestamp", icon="mdi:clock-check",
        device_class=SensorDeviceClass.TIMESTAMP, entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda bike: bike.data_timestamp),
    BMWMotorradSensorDescription(
        key="fuel_level",
        name="Fuel level",
        icon="mdi:fuel",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda bike: bike.fuel_level,
    ),
    BMWMotorradSensorDescription(
        key="remaining_range",
        suggested_display_precision=0,
        name="Remaining range",
        icon="mdi:map-marker-distance",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda bike: bike.remaining_range_km,
    ),
    BMWMotorradSensorDescription(
        key="total_mileage",
        suggested_display_precision=0,
        name="Total mileage",
        icon="mdi:speedometer",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda bike: bike.total_mileage_km,
    ),
    BMWMotorradSensorDescription(
        key="trip1",
        suggested_display_precision=0,
        name="Trip 1",
        icon="mdi:road-variant",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda bike: bike.trip1_km,
    ),
    BMWMotorradSensorDescription(
        key="tire_pressure_front",
        suggested_display_precision=1,
        name="Tire pressure front",
        icon="mdi:gauge",
        device_class=SensorDeviceClass.PRESSURE,
        native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda bike: bike.tire_pressure_front_bar,
    ),
    BMWMotorradSensorDescription(
        key="tire_pressure_rear",
        suggested_display_precision=1,
        name="Tire pressure rear",
        icon="mdi:gauge",
        device_class=SensorDeviceClass.PRESSURE,
        native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda bike: bike.tire_pressure_rear_bar,
    ),
    BMWMotorradSensorDescription(
        key="next_service_due_date",
        name="Next service due date",
        icon="mdi:wrench-clock",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda bike: bike.next_service_due_date,
    ),
    BMWMotorradSensorDescription(
        key="next_service_remaining_distance",
        suggested_display_precision=0,
        name="Next service remaining distance",
        icon="mdi:wrench-outline",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda bike: bike.next_service_remaining_distance_km,
    ),
    BMWMotorradSensorDescription(
        key="last_connected_time",
        name="Last connected time",
        icon="mdi:clock-check-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda bike: bike.last_connected_time,
    ),
    BMWMotorradSensorDescription(
        key="last_activated_time",
        name="Last activated time",
        icon="mdi:clock-start",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda bike: bike.last_activated_time,
    ),
)


class BMWMotorradSensor(BMWMotorradEntity, SensorEntity):
    entity_description: BMWMotorradSensorDescription

    def __init__(self, coordinator, bike_id: str, description: BMWMotorradSensorDescription) -> None:
        super().__init__(coordinator, bike_id)
        self.entity_description = description
        self._attr_unique_id = f"v2_{self.bike_slug}_{description.key}"
        self._attr_suggested_object_id = f"{self.bike_slug}_{description.key}"

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None

    @property
    def native_value(self):
        return self.entity_description.value_fn(self.bike)


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    added = set()
    optional = {"fuel_liters", "battery_voltage", "coolant_temperature", "energy_level",
                "remaining_range_electric", "data_timestamp", "tire_pressure_front_left", "tire_pressure_front_right",
                "tire_pressure_rear_left", "tire_pressure_rear_right"}

    def discover():
        entities = []
        for bike_id, bike in coordinator.data.items():
            for description in SENSORS:
                key = (bike_id, description.key)
                if key in added or (description.key in optional and description.value_fn(bike) is None):
                    continue
                added.add(key)
                entities.append(BMWMotorradSensor(coordinator, bike_id, description))
        if entities:
            async_add_entities(entities)

    discover()
    entry.async_on_unload(coordinator.async_add_listener(discover))

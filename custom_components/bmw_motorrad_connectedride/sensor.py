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
from .motorcycles import lookup
from .freshness import metadata, reference, location_diagnostic, LOCATION_STATES


@dataclass(frozen=True, kw_only=True)
class BMWMotorradSensorDescription(SensorEntityDescription):
    value_fn: Callable[[BikeData], object]


SENSORS: tuple[BMWMotorradSensorDescription, ...] = (
    BMWMotorradSensorDescription(key="last_api_update", translation_key="last_api_update",
        device_class=SensorDeviceClass.TIMESTAMP, entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda bike: bike.last_api_update),
    BMWMotorradSensorDescription(key="cardata_timestamp", translation_key="cardata_timestamp",
        device_class=SensorDeviceClass.TIMESTAMP, entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda bike: bike.cardata_timestamp),
    BMWMotorradSensorDescription(key="cloudsync_record_changed", translation_key="cloudsync_record_changed",
        device_class=SensorDeviceClass.TIMESTAMP, entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda bike: bike.cloudsync_record_changed),
    BMWMotorradSensorDescription(key="location_timestamp", translation_key="location_timestamp",
        device_class=SensorDeviceClass.TIMESTAMP, entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda bike: reference(bike, "location")[0]),
    BMWMotorradSensorDescription(key="total_connected_distance", translation_key="total_connected_distance", suggested_display_precision=0,
        device_class=SensorDeviceClass.DISTANCE, native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.TOTAL, value_fn=lambda bike: bike.total_connected_distance_km),
    BMWMotorradSensorDescription(key="total_connected_duration", translation_key="total_connected_duration",
        device_class=SensorDeviceClass.DURATION, native_unit_of_measurement="s",
        state_class=SensorStateClass.TOTAL, value_fn=lambda bike: bike.total_connected_duration_s),
    BMWMotorradSensorDescription(key="charging_time", translation_key="charging_time",
        device_class=SensorDeviceClass.DURATION, native_unit_of_measurement="min",
        value_fn=lambda bike: bike.charging_time_min),
    BMWMotorradSensorDescription(key="model", translation_key="model", icon="mdi:motorbike",
        entity_category=EntityCategory.DIAGNOSTIC, value_fn=lambda bike: lookup(bike.type_key).name if lookup(bike.type_key) else bike.name),
    BMWMotorradSensorDescription(key="type_code", translation_key="type_code", icon="mdi:identifier",
        entity_category=EntityCategory.DIAGNOSTIC, value_fn=lambda bike: bike.type_key),
    BMWMotorradSensorDescription(key="color_code", translation_key="color_code", icon="mdi:palette",
        entity_category=EntityCategory.DIAGNOSTIC, value_fn=lambda bike: bike.color),
    BMWMotorradSensorDescription(key="data_source", translation_key="data_source", icon="mdi:cloud",
        entity_category=EntityCategory.DIAGNOSTIC, value_fn=lambda bike: bike.source),
    BMWMotorradSensorDescription(key="tire_pressure_front_left", translation_key="tire_pressure_front_left",
        device_class=SensorDeviceClass.PRESSURE, native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
        value_fn=lambda bike: bike.tire_pressure_front_left_bar),
    BMWMotorradSensorDescription(key="tire_pressure_front_right", translation_key="tire_pressure_front_right",
        device_class=SensorDeviceClass.PRESSURE, native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
        value_fn=lambda bike: bike.tire_pressure_front_right_bar),
    BMWMotorradSensorDescription(key="tire_pressure_rear_left", translation_key="tire_pressure_rear_left",
        device_class=SensorDeviceClass.PRESSURE, native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
        value_fn=lambda bike: bike.tire_pressure_rear_left_bar),
    BMWMotorradSensorDescription(key="tire_pressure_rear_right", translation_key="tire_pressure_rear_right",
        device_class=SensorDeviceClass.PRESSURE, native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT, suggested_display_precision=1,
        value_fn=lambda bike: bike.tire_pressure_rear_right_bar),
    BMWMotorradSensorDescription(key="fuel_liters", translation_key="fuel_liters", icon="mdi:fuel",
        device_class=SensorDeviceClass.VOLUME, native_unit_of_measurement="L",
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda bike: bike.fuel_liters),
    BMWMotorradSensorDescription(key="battery_voltage", translation_key="battery_voltage", icon="mdi:battery",
        device_class=SensorDeviceClass.VOLTAGE, native_unit_of_measurement="V",
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda bike: bike.battery_voltage),
    BMWMotorradSensorDescription(key="coolant_temperature", translation_key="coolant_temperature", icon="mdi:thermometer",
        device_class=SensorDeviceClass.TEMPERATURE, native_unit_of_measurement="°C",
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda bike: bike.coolant_temperature),
    BMWMotorradSensorDescription(key="energy_level", translation_key="energy_level", icon="mdi:battery",
        device_class=SensorDeviceClass.BATTERY, native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda bike: bike.energy_level),
    BMWMotorradSensorDescription(key="remaining_range_electric", translation_key="remaining_range_electric", suggested_display_precision=0,
        device_class=SensorDeviceClass.DISTANCE, native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.MEASUREMENT, value_fn=lambda bike: bike.remaining_range_electric_km),
    BMWMotorradSensorDescription(key="data_timestamp", translation_key="data_timestamp", icon="mdi:clock-check",
        device_class=SensorDeviceClass.TIMESTAMP, entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda bike: bike.data_timestamp),
    BMWMotorradSensorDescription(
        key="fuel_level", translation_key="fuel_level",
        icon="mdi:fuel",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda bike: bike.fuel_level,
    ),
    BMWMotorradSensorDescription(
        key="remaining_range",
        suggested_display_precision=0,
        translation_key="remaining_range",
        icon="mdi:map-marker-distance",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda bike: bike.remaining_range_km,
    ),
    BMWMotorradSensorDescription(
        key="total_mileage",
        suggested_display_precision=0,
        translation_key="total_mileage",
        icon="mdi:speedometer",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda bike: bike.total_mileage_km,
    ),
    BMWMotorradSensorDescription(
        key="trip1",
        suggested_display_precision=0,
        translation_key="trip1",
        icon="mdi:road-variant",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda bike: bike.trip1_km,
    ),
    BMWMotorradSensorDescription(
        key="tire_pressure_front",
        suggested_display_precision=1,
        translation_key="tire_pressure_front",
        icon="mdi:gauge",
        device_class=SensorDeviceClass.PRESSURE,
        native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda bike: bike.tire_pressure_front_bar,
    ),
    BMWMotorradSensorDescription(
        key="tire_pressure_rear",
        suggested_display_precision=1,
        translation_key="tire_pressure_rear",
        icon="mdi:gauge",
        device_class=SensorDeviceClass.PRESSURE,
        native_unit_of_measurement=UnitOfPressure.BAR,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda bike: bike.tire_pressure_rear_bar,
    ),
    BMWMotorradSensorDescription(
        key="next_service_due_date", translation_key="next_service_due_date",
        icon="mdi:wrench-clock",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda bike: bike.next_service_due_date,
    ),
    BMWMotorradSensorDescription(
        key="next_service_remaining_distance",
        suggested_display_precision=0,
        translation_key="next_service_remaining_distance",
        icon="mdi:wrench-outline",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.KILOMETERS,
        entity_category=EntityCategory.DIAGNOSTIC,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda bike: bike.next_service_remaining_distance_km,
    ),
    BMWMotorradSensorDescription(
        key="last_connected_time", translation_key="last_connected_time",
        icon="mdi:clock-check-outline",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda bike: bike.last_connected_time,
    ),
    BMWMotorradSensorDescription(
        key="last_activated_time", translation_key="last_activated_time",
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
        if self.entity_description.key == "last_api_update":
            return self.native_value is not None
        return super().available and self.native_value is not None

    @property
    def extra_state_attributes(self):
        key = self.entity_description.key
        fields = {"total_connected_distance": "total_connected_distance_km",
                  "total_connected_duration": "total_connected_duration_s",
                  "charging_time": "charging_time_min", "remaining_range": "remaining_range_km",
                  "remaining_range_electric": "remaining_range_electric_km",
                  "total_mileage": "total_mileage_km", "trip1": "trip1_km",
                  "next_service_remaining_distance": "next_service_remaining_distance_km",
                  "location_timestamp": "location"}
        field = fields.get(key, key + "_bar" if key.startswith("tire_pressure_") else key)
        attrs = metadata(self.bike, field)
        if key == "total_mileage" and self.bike.odometer_regression:
            attrs["regression_rejected"] = True
        return attrs or None

    @property
    def native_value(self):
        return self.entity_description.value_fn(self.bike)


SOURCE_OPTIONS = ["not_tested", "not_configured", "success", "failed",
                  "authorization_failed", "quota_blocked"]
REFRESH_OPTIONS = ["not_tested", "success", "failed", "reauth_required"]
DIAGNOSTIC_SENSORS = (
    SensorEntityDescription(key="cloudsync_status", translation_key="cloudsync_status",
        device_class=SensorDeviceClass.ENUM, options=SOURCE_OPTIONS, entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:cloud-outline"),
    SensorEntityDescription(key="cardata_status", translation_key="cardata_status",
        device_class=SensorDeviceClass.ENUM, options=SOURCE_OPTIONS, entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:cloud-check-outline"),
    SensorEntityDescription(key="cardata_requests_today", translation_key="cardata_requests_today",
        entity_category=EntityCategory.DIAGNOSTIC, icon="mdi:counter"),
    SensorEntityDescription(key="cardata_budget_remaining", translation_key="cardata_budget_remaining",
        entity_category=EntityCategory.DIAGNOSTIC, icon="mdi:counter"),
    SensorEntityDescription(key="cardata_fields_available", translation_key="cardata_fields_available",
        entity_category=EntityCategory.DIAGNOSTIC, icon="mdi:database-check"),
    SensorEntityDescription(key="token_refresh_status", translation_key="token_refresh_status",
        device_class=SensorDeviceClass.ENUM, options=REFRESH_OPTIONS, entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:key-chain"),
    SensorEntityDescription(key="gps_status", translation_key="gps_status",
        device_class=SensorDeviceClass.ENUM, options=list(LOCATION_STATES),
        entity_category=EntityCategory.DIAGNOSTIC, icon="mdi:map-marker-question"),
)


class BMWMotorradDiagnosticSensor(BMWMotorradEntity, SensorEntity):
    """Report source failures independently of overall coordinator availability."""

    def __init__(self, coordinator, bike_id, description):
        super().__init__(coordinator, bike_id)
        self.entity_description = description
        self._attr_unique_id = f"v2_{self.bike_slug}_{description.key}"
        self._attr_suggested_object_id = f"{self.bike_slug}_{description.key}"

    @property
    def available(self):
        return True

    def _gps_diagnostic(self):
        current = self.coordinator.last_update_success and self._bike_id in (self.coordinator.data or {})
        return location_diagnostic(self.bike, self.coordinator.source_status, current)

    @property
    def native_value(self):
        key = self.entity_description.key
        client = self.coordinator.client
        if key == "cardata_requests_today":
            return client.usage()["requests"]
        if key == "cardata_budget_remaining":
            return client.usage()["remaining"]
        if key == "cardata_fields_available":
            report = client._last_cardata_report
            return sum(isinstance(value, str) and value.startswith("valid:") for value in report.values()) if report is not None else None
        if key == "token_refresh_status":
            return client.refresh_status
        if key == "gps_status":
            return self._gps_diagnostic()[0]
        return self.coordinator.source_status[key.removesuffix("_status")]

    @property
    def extra_state_attributes(self):
        key = self.entity_description.key
        client = self.coordinator.client
        if key in ("cardata_requests_today", "cardata_budget_remaining"):
            return {**client.usage(), "scope": "this_config_entry"}
        if key == "cardata_fields_available":
            report = client._last_cardata_report
            return {"returned": report["returned"], "unknown_count": report["unknown_count"],
                    "last_attempt": self.coordinator.source_status["cardata"]} if report is not None else None
        if key == "token_refresh_status":
            return {"http_status": client.http_status["refresh"],
                    "last_success_utc": client.last_refresh_success.isoformat() if client.last_refresh_success else None}
        if key == "gps_status":
            return self._gps_diagnostic()[1]
        source = key.removesuffix("_status")
        attempt = self.coordinator.source_attempt[source]
        attrs = {"http_status": self.coordinator.source_http[source],
                 "last_attempt_utc": attempt.isoformat() if attempt else None}
        if source == "cloudsync":
            from .cloudsync import BIKES_PATH, TRACKS_PATH
            attrs.update(bike_pages=client.cloud_pages.get(BIKES_PATH, 0),
                         journey_pages=client.cloud_pages.get(TRACKS_PATH, 0),
                         bike_retry_after=client.cloud_backoff().get(BIKES_PATH),
                         journey_retry_after=client.cloud_backoff().get(TRACKS_PATH))
        return attrs


JOURNEY_SENSORS = (
    SensorEntityDescription(key="journey_archive_status", translation_key="journey_archive_status",
        entity_category=EntityCategory.DIAGNOSTIC, icon="mdi:archive-clock"),
    SensorEntityDescription(key="journey_count", translation_key="journey_count",
        icon="mdi:counter"),
    SensorEntityDescription(key="journey_last_sync", translation_key="journey_last_sync",
        device_class=SensorDeviceClass.TIMESTAMP, entity_category=EntityCategory.DIAGNOSTIC),
    SensorEntityDescription(key="journey_last_distance", translation_key="journey_last_distance",
        device_class=SensorDeviceClass.DISTANCE, native_unit_of_measurement=UnitOfLength.KILOMETERS),
    SensorEntityDescription(key="journey_last_elapsed", translation_key="journey_last_elapsed",
        device_class=SensorDeviceClass.DURATION, native_unit_of_measurement="s"),
    SensorEntityDescription(key="journey_last_avg_speed", translation_key="journey_last_avg_speed",
        device_class=SensorDeviceClass.SPEED, native_unit_of_measurement="km/h"),
    SensorEntityDescription(key="journey_last_max_rpm", translation_key="journey_last_max_rpm",
        native_unit_of_measurement="rpm", icon="mdi:speedometer"),
    SensorEntityDescription(key="journey_last_max_speed", translation_key="journey_last_max_speed",
        device_class=SensorDeviceClass.SPEED, native_unit_of_measurement="km/h"),
)


class BMWJourneySensor(BMWMotorradEntity, SensorEntity):
    """Archive summaries never masquerade as fresh vehicle readings."""
    def __init__(self, coordinator, bike_id, description):
        super().__init__(coordinator, bike_id)
        self.entity_description = description
        self._attr_unique_id = f"v2_{self.bike_slug}_{description.key}"
        self._attr_suggested_object_id = f"{self.bike_slug}_{description.key}"

    @property
    def available(self):
        return self.native_value is not None

    @property
    def native_value(self):
        archive = self.coordinator.archive
        if self.entity_description.key == "journey_archive_status":
            return self.coordinator.archive_status
        if archive is None or not archive.loaded or archive.synced_at is None:
            return None
        last = archive.rides[0] if archive.rides else None
        return {"journey_count": len(archive.rides), "journey_last_sync": archive.synced_at,
                "journey_last_distance": last.distance_km if last else None,
                "journey_last_elapsed": last.elapsed_seconds if last else None,
                "journey_last_max_speed": last.maximum_speed_kmh if last else None,
                "journey_last_avg_speed": last.average_speed_kmh if last else None,
                "journey_last_max_rpm": last.maximum_engine_rpm if last else None}[self.entity_description.key]

    @property
    def extra_state_attributes(self):
        archive = self.coordinator.archive
        return {"data_source": "local_archive",
                "last_sync": archive.synced_at.isoformat() if archive and archive.synced_at else None}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator = entry.runtime_data.coordinator
    added = set()
    optional = {"fuel_liters", "battery_voltage", "coolant_temperature", "energy_level",
                "remaining_range_electric", "charging_time", "color_code", "tire_pressure_front_left", "tire_pressure_front_right",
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
            if coordinator.profile:
                for description in DIAGNOSTIC_SENSORS:
                    key = (bike_id, description.key)
                    if key not in added:
                        added.add(key)
                        entities.append(BMWMotorradDiagnosticSensor(coordinator, bike_id, description))
                if coordinator.archive is not None:
                    for description in JOURNEY_SENSORS:
                        key = (bike_id, description.key)
                        if key not in added:
                            added.add(key)
                            entities.append(BMWJourneySensor(coordinator, bike_id, description))
        if entities:
            async_add_entities(entities)

    discover()
    entry.async_on_unload(coordinator.async_add_listener(discover))

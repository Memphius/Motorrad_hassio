"""Explicit CarData mappings. Unknown or invalid values stay unavailable."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import math
from typing import Any

from .models import BikeData

CONTAINER_NAME = "Home Assistant Motorrad"
TEST_CONTAINER_NAME = "Home Assistant Motorrad Test"

# Candidate descriptors from BMW CarData's published passenger-vehicle catalogue.
# Motorcycle support is determined by the response, not assumed.
DISTANCE = "vehicle.vehicle.travelledDistance"
FUEL = "vehicle.drivetrain.fuelSystem.level"
FUEL_L = "vehicle.drivetrain.fuelSystem.remainingFuel"
RANGE = "vehicle.drivetrain.lastRemainingRange"
SERVICE = "vehicle.status.serviceDistance.next"
LAT = "vehicle.cabin.infotainment.navigation.currentLocation.latitude"
LON = "vehicle.cabin.infotainment.navigation.currentLocation.longitude"
VOLTAGE = "vehicle.electricalSystem.battery.voltage"
COOLANT = "vehicle.drivetrain.internalCombustionEngine.engine.ect"
ELECTRIC_LEVEL = "vehicle.drivetrain.batteryManagement.header"
ELECTRIC_RANGE = "vehicle.drivetrain.electricEngine.kombiRemainingElectricRange"
FRONT_LEFT = "vehicle.chassis.axle.row1.wheel.left.tire.pressure"
FRONT_RIGHT = "vehicle.chassis.axle.row1.wheel.right.tire.pressure"
REAR_LEFT = "vehicle.chassis.axle.row2.wheel.left.tire.pressure"
REAR_RIGHT = "vehicle.chassis.axle.row2.wheel.right.tire.pressure"
FIELD_MAP = {
    DISTANCE: "total_mileage_km", FUEL: "fuel_level", FUEL_L: "fuel_liters",
    RANGE: "remaining_range_km", SERVICE: "next_service_remaining_distance_km",
    LAT: "latitude", LON: "longitude", VOLTAGE: "battery_voltage",
    COOLANT: "coolant_temperature", ELECTRIC_LEVEL: "energy_level",
    ELECTRIC_RANGE: "remaining_range_electric_km", FRONT_LEFT: "tire_pressure_front_left_bar",
    FRONT_RIGHT: "tire_pressure_front_right_bar", REAR_LEFT: "tire_pressure_rear_left_bar",
    REAR_RIGHT: "tire_pressure_rear_right_bar",
}
DESCRIPTORS = tuple(FIELD_MAP)
_SAFE_UNITS = frozenset({"km", "m", "mi", "%", "percent", "degrees", "degree", "°", "deg",
                        "l", "liter", "litre", "v", "mv", "celsius", "°c", "c", "bar", "kpa", "psi"})


def descriptor_report(data: dict, bike: BikeData) -> dict[str, str | int]:
    """Describe only fixed schema fields, never log raw value, unknown key or unit."""
    report: dict[str, str | int] = {}
    report["returned"] = sum(key in data for key in DESCRIPTORS)
    report["unknown_count"] = sum(key not in FIELD_MAP for key in data)
    for key, name in FIELD_MAP.items():
        if key not in data:
            report[name] = "absent"
            continue
        item = data[key]
        if not isinstance(item, dict):
            report[name] = "invalid_shape"
            continue
        raw_unit = item.get("unit")
        unit = raw_unit.strip().lower() if isinstance(raw_unit, str) else ""
        unit = unit if unit in _SAFE_UNITS else "missing" if not unit else "other"
        if item.get("value") is None or item.get("value") == "":
            status = "empty"
        elif getattr(bike, name) is not None:
            status = "valid"
        else:
            status = "unmapped"
        report[name] = f"{status}:{unit}"
    return report


@dataclass(slots=True)
class Profile:
    vin: str = field(repr=False)
    name: str
    model_key: str | None
    container_id: str | None = field(repr=False)
    extended: bool = False

    def storage(self) -> dict:
        return {"vin": self.vin, "name": self.name, "model_key": self.model_key,
                "container_id": self.container_id, "extended": self.extended}


def number(data: dict, key: str, units: dict[str, float], lo: float = 0, hi: float = math.inf) -> float | None:
    item = data.get(key)
    if not isinstance(item, dict):
        return None
    try:
        # BMW's odometer sometimes has no unit in the catalogue. Do not guess.
        unit = item.get("unit")
        if not isinstance(unit, str) or unit.lower().strip() not in units:
            return None
        raw = item.get("value")
        if isinstance(raw, bool):
            return None
        value = float(raw) * units[unit.lower().strip()]
        return value if math.isfinite(value) and lo <= value <= hi else None
    except (ValueError, TypeError, OverflowError):
        return None


def timestamp(item: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(item["timestamp"].replace("Z", "+00:00"))
        return d.astimezone(UTC) if d.tzinfo and 2000 <= d.year <= 2100 and d <= datetime.now(UTC) + timedelta(minutes=5) else None
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


def parse(profile: Profile, data: dict) -> BikeData:
    km = {"km": 1, "m": .001, "mi": 1.609344}
    pct = {"%": 1, "percent": 1}
    degrees = {"degrees": 1, "degree": 1, "°": 1, "deg": 1}
    lat, lon = number(data, LAT, degrees, -90, 90), number(data, LON, degrees, -180, 180)
    if lat is None or lon is None:
        lat = lon = None
    bike = BikeData(
        bike_id=profile.vin, name=profile.name, vin=profile.vin, type_key=profile.model_key, color=None,
        fuel_level=number(data, FUEL, pct, 0, 100), energy_level=number(data, ELECTRIC_LEVEL, pct, 0, 100),
        remaining_range_km=number(data, RANGE, km), remaining_range_electric_km=number(data, ELECTRIC_RANGE, km),
        total_mileage_km=number(data, DISTANCE, km), trip1_km=None, total_connected_distance_km=None,
        next_service_remaining_distance_km=number(data, SERVICE, km, -100000),
        tire_pressure_front_bar=None, tire_pressure_rear_bar=None, next_service_due_date=None,
        last_connected_time=None, last_activated_time=None, latitude=lat, longitude=lon, raw={},
        fuel_liters=number(data, FUEL_L, {"l":1,"liter":1,"litre":1}),
        battery_voltage=number(data, VOLTAGE, {"v":1,"mv":.001}),
        coolant_temperature=number(data, COOLANT, {"celsius":1,"°c":1,"c":1}, -50, 250),
        data_timestamp=None, source="CarData",
        tire_pressure_front_left_bar=number(data, FRONT_LEFT, {"bar":1,"kpa":.01,"psi":.0689476}),
        tire_pressure_front_right_bar=number(data, FRONT_RIGHT, {"bar":1,"kpa":.01,"psi":.0689476}),
        tire_pressure_rear_left_bar=number(data, REAR_LEFT, {"bar":1,"kpa":.01,"psi":.0689476}),
        tire_pressure_rear_right_bar=number(data, REAR_RIGHT, {"bar":1,"kpa":.01,"psi":.0689476}),
    )

    # Timestamp corresponds to a usable measurement, not an empty or rejected field.
    for key, name in FIELD_MAP.items():
        if getattr(bike, name) is not None:
            bike.field_sources[name] = "CarData"
            if (stamp := timestamp(data.get(key))) is not None:
                bike.field_times[name] = stamp
    if bike.latitude is not None and bike.longitude is not None:
        # A location is a pair, not two independently selected measurements.
        stamps = [bike.field_times.get(key) for key in ("latitude", "longitude")]
        if None not in stamps and stamps[0] == stamps[1]:
            bike.field_times["location"] = stamps[0]
        else:
            bike.field_times.pop("latitude", None)
            bike.field_times.pop("longitude", None)
        bike.field_sources["location"] = "CarData"
    bike.data_timestamp = max(bike.field_times.values(), default=None)
    bike.cardata_timestamp = bike.data_timestamp
    return bike

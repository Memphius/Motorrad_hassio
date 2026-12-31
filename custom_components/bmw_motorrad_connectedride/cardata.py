"""Explicit CarData mappings. Unknown or invalid values stay unavailable."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
import math
import re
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


# Known catalogue placeholders are not measurements. Never echo arbitrary text.
_PLACEHOLDERS = frozenset({"-na-", "n/a", "na", "invalid", "unknown", "null", "none", "not_available", "unavailable"})
_EMBEDDED_UNITS = {
    FUEL_L: {"l":1, "liter":1, "litre":1, "liters":1, "litres":1},
    SERVICE: {"km":1, "m":.001, "mi":1.609344},
}


def value_kind(raw: Any) -> str:
    if raw is None:
        return "null"
    if isinstance(raw, bool):
        return "boolean"
    if isinstance(raw, (int, float)):
        try:
            return "number" if math.isfinite(float(raw)) else "nonfinite"
        except (OverflowError, ValueError):
            return "nonfinite"
    if not isinstance(raw, str):
        return "object" if isinstance(raw, dict) else "array" if isinstance(raw, list) else "other"
    value = raw.strip()
    if not value:
        return "blank"
    if value.lower() in _PLACEHOLDERS:
        return "placeholder"
    try:
        return "numeric_string" if math.isfinite(float(value)) else "nonfinite"
    except (ValueError, OverflowError):
        pass
    if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)\s*[A-Za-z%°]+", value):
        return "number_with_unit"
    if re.fullmatch(r"DIRECT_[+-]?(?:\d+(?:\.\d*)?|\.\d+)", value, re.I):
        return "encoded_numeric"
    return "text"


def embedded_measurement(key: str, item: dict) -> tuple[float,str] | None:
    """Only explicit units embedded in the value, never assume regional units."""
    raw, unit = item.get("value"), item.get("unit")
    if key not in _EMBEDDED_UNITS or (unit is not None and not (isinstance(unit, str) and not unit.strip())):
        return None
    if not isinstance(raw, str):
        return None
    match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*([A-Za-z]+)", raw.strip())
    if not match:
        return None
    unit = match[2].lower()
    if unit not in _EMBEDDED_UNITS[key]:
        return None
    value = float(match[1]) * _EMBEDDED_UNITS[key][unit]
    return (value, unit) if math.isfinite(value) else None


def descriptor_report(data: dict, bike: BikeData) -> dict[str, Any]:
    """Describe only fixed schema fields, never log raw value, unknown key or unit."""
    report: dict[str, Any] = {}
    details = {}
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
        kind = value_kind(item.get("value"))
        details[name] = {"value_kind": kind,
                         "timestamp": "valid" if timestamp(item) else "missing_or_invalid",
                         "unit_source": "embedded" if embedded_measurement(key, item) else "field" if unit not in ("missing","other") else unit}
        if kind in ("null", "blank", "placeholder"):
            status = "empty"
        elif getattr(bike, name) is not None:
            status = "valid"
        else:
            status = "unmapped"
        report[name] = f"{status}:{unit}"
    report["details"] = details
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
            embedded = embedded_measurement(key, item)
            if embedded is None:
                return None
            value, _ = embedded
            return value if lo <= value <= hi else None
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


def _coordinate_status(data, key, value, units):
    """Classify a descriptor without disclosing its raw value or unit."""
    if key not in data:
        return "absent"
    item = data[key]
    if not isinstance(item, dict):
        return "invalid_shape"
    if value_kind(item.get("value")) in ("null", "blank", "placeholder"):
        return "empty"
    if value is not None:
        return "valid"
    unit = item.get("unit")
    if unit is None or isinstance(unit, str) and not unit.strip():
        return "missing_unit"
    if not isinstance(unit, str) or unit.strip().lower() not in units:
        return "unsupported_unit"
    return "invalid"


def parse(profile: Profile, data: dict) -> BikeData:
    km = {"km": 1, "m": .001, "mi": 1.609344}
    pct = {"%": 1, "percent": 1}
    degrees = {"degrees": 1, "degree": 1, "°": 1, "deg": 1}
    lat, lon = number(data, LAT, degrees, -90, 90), number(data, LON, degrees, -180, 180)
    checks = {"latitude_field": _coordinate_status(data, LAT, lat, degrees),
              "longitude_field": _coordinate_status(data, LON, lon, degrees)}
    if lat is None or lon is None:
        checks["pair"] = "incomplete" if lat is not None or lon is not None else "unavailable"
        checks["reference"] = "not_applicable"
        lat = lon = None
    elif lat == 0 and lon == 0:
        # Same conservative sentinel policy as CloudSync; never map a placeholder.
        checks["pair"] = "zero_pair"
        checks["reference"] = "not_applicable"
        lat = lon = None
    else:
        checks["pair"] = "complete"
        a, b = timestamp(data[LAT]), timestamp(data[LON])
        checks["reference"] = ("missing_or_invalid" if a is None or b is None else
                               "matched" if a == b else "mismatched")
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
    bike.location_checks["CarData"] = checks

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

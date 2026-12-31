"""Validated CloudSync reads; no raw telemetry retained or logged."""
from __future__ import annotations

import hashlib
import math
from typing import Any

HOST = "https://api.connectedride.bmwgroup.com"
BIKES_PATH = "/cnrd/cloudsync/v2/bikes"
TRACKS_PATH = "/cnrd/cloudsync/v2/recordedTracks"
# Field reference: https://github.com/perstromqvist/bmw-ce04-ha/blob/main/custom_components/bmw_ce04/docs/cloudsync_fields.md
BIKE_FIELDS = {
    "_lastChangedAt": (1, math.inf),
    "fuelLevel": (0, 100), "energyLevel": (0, 100),
    "remainingRange": (0, 2_000_000), "remainingRangeElectric": (0, 2_000_000),
    "totalMileage": (0, math.inf), "trip1": (0, math.inf),
    "totalConnectedDistance": (0, math.inf), "totalConnectedDuration": (0, math.inf),
    "tirePressureFront": (0, 10), "tirePressureRear": (0, 10),
    "nextServiceRemainingDistance": (-math.inf, math.inf),
    "nextServiceDueDate": (1, math.inf), "lastConnectedTime": (1, math.inf),
    "lastActivatedTime": (1, math.inf), "lastConnectedLat": (-90, 90),
    "lastConnectedLon": (-180, 180), "chargingTimeEstimationElectric": (0, math.inf),
}
TRACK_FIELDS = ("rideDistance", "rideTime", "speedAverageKmh", "speedMaxKmh",
                "temperatureMaxC", "temperatureMinC", "elevationMaxM", "elevationMinM",
                "engineMaxRpm", "leanAngleLeftMax", "leanAngleRightMax", "accelerationMax",
                "decelerationMax", "startTimestamp", "endTimestamp", "startLat", "startLon",
                "endLat", "endLon")


def records(data: Any, keys: tuple[str, ...]) -> list[dict] | None:
    if isinstance(data, dict):
        if isinstance(data.get("bmcUserBikes"), dict):
            data = data["bmcUserBikes"]
        data = next((data[k] for k in keys if isinstance(data.get(k), list)), None)
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        return None
    return [item for item in data if not item.get("_deleted")]


def matches(item: dict, vin: str) -> bool:
    # Match the exact long VIN or a SHA-256 of that VIN; never infer identity from model/name.
    digest = hashlib.sha256(vin.encode("ascii")).hexdigest()
    plain = item.get("vin")
    long_hash = item.get("hashedLongVin")
    if plain not in (None, "", vin, vin[-7:]):
        return False
    if long_hash not in (None, "") and (not isinstance(long_hash, str) or long_hash.lower() != digest):
        return False
    if plain == vin:
        return True
    return any(isinstance(item.get(k), str) and item[k].lower() == digest
               for k in ("vehicleId", "hashedLongVin"))


def status(item: dict, field: str, bounds: tuple[float, float]) -> str:
    if field not in item:
        return "absent"
    value = item[field]
    if value is None or value == "":
        return "empty"
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "invalid"
    try:
        return "present" if math.isfinite(value) and bounds[0] <= value <= bounds[1] else "invalid"
    except (ValueError, OverflowError):
        return "invalid"


def parse(profile, item: dict):
    """Parse only documented fields from the uniquely matched motorcycle."""
    from datetime import UTC, datetime, timedelta
    from .models import BikeData
    from .motorcycles import lookup

    def num(key):
        return item[key] if status(item, key, BIKE_FIELDS[key]) == "present" else None

    def km(key):
        value = num(key)
        return value / 1000 if value is not None else None

    def time(key):
        value = num(key)
        if value is None:
            return None
        try:
            result = datetime.fromtimestamp(value / 1000 if value > 10_000_000_000 else value, UTC)
            return result if 2000 <= result.year <= 2100 else None
        except (ValueError, OverflowError, OSError):
            return None

    # Retain the CarData name and VIN so existing registry IDs do not change.
    type_key = profile.model_key
    reported = item.get("typeKey")
    if type_key is None and isinstance(reported, str) and lookup(reported):
        type_key = reported.upper()
    model = lookup(type_key)
    # A non-null energyLevel also occurs on confirmed combustion motorcycles.
    electric = model is not None and model.electric
    if model is None:
        electric = num("remainingRangeElectric") is not None and num("chargingTimeEstimationElectric") is not None
    lat, lon = num("lastConnectedLat"), num("lastConnectedLon")
    def coordinate_status(key):
        result = status(item, key, BIKE_FIELDS[key])
        return "valid" if result == "present" else result

    checks = {
        "latitude_field": coordinate_status("lastConnectedLat"),
        "longitude_field": coordinate_status("lastConnectedLon"),
        "pair": ("unavailable" if lat is None and lon is None else
                 "incomplete" if lat is None or lon is None else
                 "zero_pair" if lat == 0 and lon == 0 else "complete"),
    }
    if lat is None or lon is None or (lat == 0 and lon == 0):
        lat = lon = None
    color = item.get("color")
    import re
    if not isinstance(color, str) or not re.fullmatch(r"[A-Z0-9]{3,8}(?:-[A-Z0-9]{3,12})?", color):
        color = None
    bike = BikeData(
        bike_id=profile.vin, vin=profile.vin, name=profile.name, type_key=type_key, color=color,
        fuel_level=None if electric else num("fuelLevel"),
        energy_level=num("energyLevel") if electric else None,
        remaining_range_km=km("remainingRange"),
        remaining_range_electric_km=km("remainingRangeElectric") if electric else None,
        total_mileage_km=km("totalMileage"), trip1_km=km("trip1"),
        total_connected_distance_km=km("totalConnectedDistance"),
        total_connected_duration_s=num("totalConnectedDuration"),
        next_service_remaining_distance_km=km("nextServiceRemainingDistance"),
        tire_pressure_front_bar=num("tirePressureFront"), tire_pressure_rear_bar=num("tirePressureRear"),
        next_service_due_date=time("nextServiceDueDate"), last_connected_time=time("lastConnectedTime"),
        last_activated_time=time("lastActivatedTime"), latitude=lat, longitude=lon, raw={},
        source="CloudSync",
        charging_time_min=num("chargingTimeEstimationElectric") if electric else None,
    )
    # Record modification is not a measurement; use only for diagnostics.
    changed = time("_lastChangedAt")
    if changed is not None and changed <= datetime.now(UTC) + timedelta(minutes=5):
        bike.cloudsync_record_changed = changed
    if bike.last_connected_time is not None and bike.last_connected_time > datetime.now(UTC) + timedelta(minutes=5):
        bike.last_connected_time = None
    checks["reference"] = ("not_applicable" if checks["pair"] != "complete" else
                           "connection_hint" if bike.last_connected_time is not None else
                           "missing_or_invalid")
    bike.location_checks["CloudSync"] = checks
    from .freshness import TELEMETRY_FIELDS
    for name in TELEMETRY_FIELDS:
        if getattr(bike, name) is not None:
            bike.field_sources[name] = "CloudSync"
    if bike.latitude is not None and bike.longitude is not None:
        bike.field_sources["location"] = "CloudSync"
    return bike


def collection_page(payload, keys, limit):
    """Recognize only explicit pagination metadata; ignore arbitrary next URLs."""
    root = payload if isinstance(payload, dict) else {}
    inner = root.get("bmcUserBikes", root)
    meta = dict(root)
    if isinstance(inner, dict):
        meta.update(inner)
    if isinstance(payload, list):
        collection = payload
    elif isinstance(inner, list):
        collection = inner
    else:
        collection = next((inner[k] for k in keys if isinstance(inner.get(k), list)), None) if isinstance(inner, dict) else None
    if not isinstance(collection, list) or len(collection) > limit or any(not isinstance(row, dict) for row in collection):
        raise ValueError("Invalid collection")
    if "hasMore" in meta and type(meta["hasMore"]) is not bool:
        raise ValueError("Invalid pagination flag")
    cursors = [(name, meta.get(name)) for name in ("nextToken", "nextCursor") if meta.get(name) not in (None, "")]
    if len(cursors) > 1 or meta.get("next"):
        raise ValueError("Unsupported pagination")
    if cursors:
        name, value = cursors[0]
        if not isinstance(value, str) or not 1 <= len(value) <= 1024 or any(ord(c) < 32 for c in value) or meta.get("hasMore") is False:
            raise ValueError("Invalid cursor")
        cursor = ("nextToken" if name == "nextToken" else "cursor", value)
    else:
        if meta.get("hasMore") not in (None, False) or (len(collection) == limit and meta.get("hasMore") is not False and not any(k in meta for k in ("nextToken", "nextCursor"))):
            raise ValueError("Incomplete collection")
        cursor = None
    return [row for row in collection if not row.get("_deleted")], cursor

"""One-shot CloudSync schema discovery, with no raw telemetry retained or logged."""
from __future__ import annotations

import hashlib
import math
from typing import Any

HOST = "https://api.connectedride.bmwgroup.com"
BIKES_PATH = "/cnrd/cloudsync/v2/bikes"
TRACKS_PATH = "/cnrd/cloudsync/v2/recordedTracks"
# Field reference: https://github.com/perstromqvist/bmw-ce04-ha/blob/main/custom_components/bmw_ce04/docs/cloudsync_fields.md
BIKE_FIELDS = {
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
    if item.get("vin") == vin:
        return True
    digest = hashlib.sha256(vin.encode("ascii")).hexdigest()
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

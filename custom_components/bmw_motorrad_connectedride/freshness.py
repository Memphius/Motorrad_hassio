"""Conservative data reconciliation without treating API reads as measurements."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from math import isfinite

from .models import BikeData

TELEMETRY_FIELDS = (
    "fuel_level", "energy_level", "remaining_range_km", "remaining_range_electric_km",
    "total_mileage_km", "trip1_km", "total_connected_distance_km", "total_connected_duration_s",
    "next_service_remaining_distance_km", "tire_pressure_front_bar", "tire_pressure_rear_bar",
    "next_service_due_date", "last_connected_time", "last_activated_time", "charging_time_min",
    "fuel_liters", "battery_voltage", "coolant_temperature", "tire_pressure_front_left_bar",
    "tire_pressure_front_right_bar", "tire_pressure_rear_left_bar", "tire_pressure_rear_right_bar",
)
STALE_AFTER = timedelta(hours=24)
LOCATION_STATES = ("recent", "recent_connection_unverified", "stale",
                   "timestamp_unverified", "no_coordinates", "source_unavailable")


def reference(bike: BikeData, key: str):
    """Return a timestamp and its meaning; Bluetooth is only an age hint."""
    if stamp := bike.field_times.get(key):
        return stamp, "measurement"
    if bike.field_sources.get(key) == "CloudSync" and bike.last_connected_time:
        return bike.last_connected_time, "bluetooth_connection"
    return None, "unknown"


def metadata(bike: BikeData, key: str, now=None) -> dict:
    source = bike.field_sources.get(key)
    if key == "total_mileage_km" and bike.odometer_retained:
        attrs = {"data_source": source or "unknown", "freshness": "stale",
                 "timestamp_kind": bike.odometer_cached_kind, "retained": True}
        if bike.odometer_cached_reference:
            attrs["source_timestamp"] = bike.odometer_cached_reference.isoformat()
        return attrs
    if source is None:
        return {}
    stamp, kind = reference(bike, key)
    attrs = {"data_source": source, "timestamp_kind": kind,
             "freshness": "unknown" if stamp is None else
             "stale" if (now or datetime.now(UTC)) - stamp > STALE_AFTER else
             "recent" if kind == "measurement" else "recent_connection_unverified"}
    if stamp:
        attrs["source_timestamp"] = stamp.isoformat()
    return attrs


def location_state(bike: BikeData, now=None) -> str:
    """Keep the tracker and its diagnostic governed by the same freshness policy."""
    if bike.latitude is None or bike.longitude is None or (bike.latitude == 0 and bike.longitude == 0):
        return "no_coordinates"
    freshness = metadata(bike, "location", now).get("freshness")
    return freshness if freshness in LOCATION_STATES[:3] else "timestamp_unverified"


def location_diagnostic(bike: BikeData, source_status: dict, current: bool, now=None):
    """Expose only fixed status categories from the selected bike's existing reads."""
    state = location_state(bike, now) if current else "source_unavailable"
    attrs = {"snapshot_current": current}
    for source, key in (("CarData", "cardata"), ("CloudSync", "cloudsync")):
        attrs[f"{key}_last_poll"] = source_status.get(key, "not_tested")
        # Old values are not silently presented as current on an unsuccessful poll.
        checks = bike.location_checks.get(source, {}) if current else {}
        for field in ("latitude_field", "longitude_field", "pair", "reference"):
            attrs[f"{key}_{field}"] = checks.get(field, "not_observed")
    if current:
        source = bike.field_sources.get("location")
        if source in ("CarData", "CloudSync"):
            attrs["selected_source"] = source
    return state, attrs


def _choose(cloud, card, key):
    """Prefer a dated CarData measurement unless Bluetooth is demonstrably later."""
    c, d = reference(cloud, key)[0], reference(card, key)[0]
    if d is not None and (c is None or d >= c):
        return card
    if c is not None:
        return cloud
    # Neither has evidence of recency; keep the existing cloud preference.
    return cloud


def merge(cloud: BikeData | None, card: BikeData | None) -> BikeData:
    """Combine exact-identity snapshots; timestamps remain source-specific."""
    if cloud is None or card is None:
        bike = cloud or card
        if bike is None:
            raise ValueError("No bike data")
        return replace(bike, field_sources=dict(bike.field_sources), field_times=dict(bike.field_times),
                       location_checks={key: dict(value) for key, value in bike.location_checks.items()})
    if cloud.bike_id != card.bike_id:
        raise ValueError("Bike identity mismatch")
    result = replace(cloud, field_sources={}, field_times={}, cardata_timestamp=card.cardata_timestamp,
                     location_checks={key: dict(value) for source in (cloud, card)
                                      for key, value in source.location_checks.items()})

    def transfer(key, source):
        result.field_sources[key] = source.source
        if key in source.field_times:
            result.field_times[key] = source.field_times[key]

    for key in TELEMETRY_FIELDS:
        c, d = getattr(cloud, key), getattr(card, key)
        if c is None and d is None:
            continue
        if c is None:
            selected = card
        elif d is None:
            selected = cloud
        elif key == "total_mileage_km" and c != d:
            selected = cloud if c > d else card
        else:
            selected = _choose(cloud, card, key)
        setattr(result, key, getattr(selected, key))
        transfer(key, selected)

    cloud_loc = cloud.latitude is not None and cloud.longitude is not None
    card_loc = card.latitude is not None and card.longitude is not None
    if cloud_loc or card_loc:
        selected = _choose(cloud, card, "location") if cloud_loc and card_loc else cloud if cloud_loc else card
        result.latitude, result.longitude = selected.latitude, selected.longitude
        transfer("location", selected)
    sources = set(result.field_sources.values())
    result.source = "CloudSync + CarData" if len(sources) > 1 else next(iter(sources), cloud.source)
    result.data_timestamp = max(result.field_times.values(), default=None)
    return result


def guard_odometer(bike: BikeData, high_water) -> float | None:
    """Reject a lower odometer; do not make a reset look like travelled distance."""
    value = bike.total_mileage_km
    if isinstance(high_water, bool) or not isinstance(high_water, (int, float)) or not isfinite(high_water) or high_water < 0:
        high_water = None
    if value is None:
        return high_water
    if high_water is not None and value < high_water:
        bike.total_mileage_km = None
        bike.odometer_regression = True
        bike.field_sources.pop("total_mileage_km", None)
        bike.field_times.pop("total_mileage_km", None)
        bike.data_timestamp = max(bike.field_times.values(), default=None)
        return high_water
    return value

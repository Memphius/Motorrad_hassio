"""Opt-in local summaries; no raw responses, track points or credentials."""
from __future__ import annotations

import hashlib
import math
from datetime import UTC, datetime, timedelta
from dataclasses import dataclass, asdict
import re

MAX_RIDES = 500
PAGE_SIZE = 25
SYNC_INTERVAL = 6 * 3600


def _number(value, low, high):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return float(value) if math.isfinite(value) and low <= value <= high else None
    except (ValueError, OverflowError):
        return None


def _stamp(value):
    value = _number(value, 1, 5e12)
    if value is None:
        return None
    try:
        dt = datetime.fromtimestamp(value / 1000 if value > 10_000_000_000 else value, UTC)
        if datetime(2000, 1, 1, tzinfo=UTC) <= dt <= datetime.now(UTC) + timedelta(minutes=5):
            return dt
    except (ValueError, OverflowError, OSError):
        pass
    return None


@dataclass(frozen=True)
class Journey:
    key: str
    revision: int
    ended: str
    distance_km: float | None
    elapsed_seconds: int
    average_speed_kmh: float | None
    maximum_speed_kmh: float | None
    maximum_engine_rpm: float | None


def vehicle_key(vin: str) -> str:
    return hashlib.sha256(vin.encode("ascii")).hexdigest()


def parse_journeys(records: list[dict], vin: str, verified_id: str | None = None) -> list[Journey]:
    """Accept only completed, exactly matched journeys with stable identifiers."""
    result = {}
    identities = {vin, vehicle_key(vin)}
    if verified_id is not None:
        identities.add(verified_id)
    for item in records:
        identity = item.get("bikeId")
        if not isinstance(identity, str) or identity not in identities or item.get("recording") is True or item.get("_deleted"):
            continue
        identifier = item.get("itemId")
        if not isinstance(identifier, str) or not 1 <= len(identifier) <= 256:
            continue
        start, end = _stamp(item.get("startTimestamp")), _stamp(item.get("endTimestamp"))
        if start is None or end is None or not 0 <= (end-start).total_seconds() <= 7 * 86400:
            continue
        revision = item.get("_version", 0)
        if type(revision) is not int or not 0 <= revision <= 2**53:
            continue
        key = hashlib.sha256((vin + ":" + identifier).encode()).hexdigest()
        distance = _number(item.get("rideDistance"), 0, 10_000_000)
        ride = Journey(key, revision, end.isoformat(), round(distance / 1000, 3) if distance is not None else None,
            int((end-start).total_seconds()), _number(item.get("speedAverageKmh"), 0, 500),
            _number(item.get("speedMaxKmh"), 0, 500), _number(item.get("engineMaxRpm"), 0, 30000))
        if key in result and result[key].revision == revision and result[key] != ride:
            raise ValueError("Conflicting journey revisions")
        if key not in result or ride.revision > result[key].revision:
            result[key] = ride
    return list(result.values())


def _checked_row(raw):
    if not isinstance(raw, dict) or set(raw) != set(Journey.__dataclass_fields__):
        raise ValueError("Invalid journey archive row")
    ride = Journey(**raw)
    if not isinstance(ride.key, str) or not re.fullmatch(r"[a-f0-9]{64}", ride.key):
        raise ValueError("Invalid journey key")
    if type(ride.revision) is not int or not 0 <= ride.revision <= 2**53:
        raise ValueError("Invalid revision")
    if not isinstance(ride.ended, str):
        raise ValueError("Invalid journey time")
    end = datetime.fromisoformat(ride.ended)
    if end.tzinfo is None or _stamp(end.timestamp()) is None:
        raise ValueError("Invalid journey time")
    if type(ride.elapsed_seconds) is not int or not 0 <= ride.elapsed_seconds <= 7 * 86400:
        raise ValueError("Invalid duration")
    for value, maximum in ((ride.distance_km, 10000), (ride.average_speed_kmh, 500), (ride.maximum_speed_kmh, 500), (ride.maximum_engine_rpm, 30000)):
        if value is not None and _number(value, 0, maximum) is None:
            raise ValueError("Invalid journey value")
    return ride


class JourneyArchive:
    """Storage is injected; Home Assistant uses its private versioned Store."""
    def __init__(self, store, vin):
        self.store = store
        self.identity = vehicle_key(vin)
        self.rides: list[Journey] = []
        self.synced_at: datetime | None = None
        self.loaded = False

    async def load(self):
        raw = await self.store.async_load()
        if raw is not None:
            if not isinstance(raw, dict) or raw.get("vehicle") != self.identity:
                raise ValueError("Archive identity mismatch")
            rows = raw.get("rides")
            if not isinstance(rows, list) or len(rows) > MAX_RIDES:
                raise ValueError("Invalid archive")
            rides = [_checked_row(row) for row in rows]
            if len({ride.key for ride in rides}) != len(rides):
                raise ValueError("Duplicate archive keys")
            stamp = raw.get("synced_at")
            if not isinstance(stamp, str):
                raise ValueError("Invalid archive sync time")
            synced = datetime.fromisoformat(stamp)
            if synced.tzinfo is None or synced > datetime.now(UTC) + timedelta(minutes=5):
                raise ValueError("Invalid sync time")
            self.rides = sorted(rides, key=lambda ride: (ride.ended, ride.key), reverse=True)
            self.synced_at = synced
        self.loaded = True

    async def merge(self, incoming):
        if not self.loaded:
            raise ValueError("Archive not loaded")
        combined = {ride.key: ride for ride in self.rides}
        for ride in incoming:
            previous = combined.get(ride.key)
            if previous is None or ride.revision > previous.revision:
                combined[ride.key] = ride
        rows = sorted(combined.values(), key=lambda ride: (ride.ended, ride.key), reverse=True)[:MAX_RIDES]
        now = datetime.now(UTC)
        await self.store.async_save({"vehicle": self.identity, "synced_at": now.isoformat(),
                                     "rides": [asdict(ride) for ride in rows]})
        self.rides, self.synced_at = rows, now

    def page(self, page: int):
        # Never return the internal vehicle/ride identifiers.
        rows = []
        for ride in self.rides[page*PAGE_SIZE:(page+1)*PAGE_SIZE]:
            row = asdict(ride)
            row.pop("key")
            row.pop("revision")
            rows.append(row)
        return {"source": "local_archive", "last_sync": self.synced_at.isoformat() if self.synced_at else None,
                "count": len(self.rides), "page": page, "rides": rows}

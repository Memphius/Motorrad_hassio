from __future__ import annotations

from datetime import UTC, datetime, timedelta
from time import monotonic
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import BMWMotorradApiClient, BMWMotorradApiError, BMWMotorradAuthError
from .cardata import Profile
from .freshness import merge, guard_odometer, reference
from .const import CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL, DOMAIN
from .journeys import SYNC_INTERVAL

_LOGGER = logging.getLogger(__name__)


class BMWMotorradCoordinator(DataUpdateCoordinator[dict[str, object]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: BMWMotorradApiClient) -> None:
        self.profile = Profile(**entry.data["cardata_profile"]) if entry.data.get("cardata_profile") else None
        interval = entry.options.get(CONF_POLL_INTERVAL, entry.data.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL))
        # 24 reads/day in ordinary operation; quota is account-wide.
        if self.profile:
            interval = max(3600, interval)
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            config_entry=entry,
            update_interval=timedelta(seconds=interval),
        )
        self.entry = entry
        self.client = client
        self._cardata_attempt = None
        self._cardata_cache = None
        self._last_attempt = None
        self._odometer_high_water = entry.data.get("odometer_high_water_km")
        self.persist_odometer = None
        self._last_odometer = None
        self.archive = None
        self.archive_status = "disabled"
        self._journey_attempt = None
        self.source_status = {"cloudsync": "not_tested",
                              "cardata": "not_tested" if self.profile and self.profile.container_id else "not_configured"}
        self.source_http = {"cloudsync": None, "cardata": None}
        self.source_attempt = {"cloudsync": None, "cardata": None}

    def _record_source(self, source, status):
        old = self.source_status[source]
        self.source_status[source] = status
        self.source_http[source] = self.client.poll_http_status[source]
        self.source_attempt[source] = datetime.now(UTC)
        if old != status:
            _LOGGER.info("BMW %s source status=%s HTTP=%s", source, status, self.source_http[source])

    def _retain_odometer(self, bike):
        if self._last_odometer is None:
            return
        value, source, stamp, kind = self._last_odometer
        if self._odometer_high_water != value:
            return
        bike.total_mileage_km = value
        bike.odometer_retained = True
        bike.odometer_cached_reference = stamp
        bike.odometer_cached_kind = kind
        if source:
            bike.field_sources["total_mileage_km"] = source

    async def async_force_refresh(self):
        """Refresh BMW's cloud, not the motorcycle. Bound manual requests."""
        if self._last_attempt is not None and monotonic() - self._last_attempt < 300:
            _LOGGER.info("Manual refresh skipped: five-minute cooldown")
            return False
        await self.async_request_refresh()
        return True

    async def _sync_journeys(self):
        if not self.archive.loaded:
            return
        if self._journey_attempt is not None and monotonic() - self._journey_attempt < SYNC_INTERVAL:
            return
        if self.archive.synced_at and (datetime.now(UTC) - self.archive.synced_at).total_seconds() < SYNC_INTERVAL:
            self.archive_status = "cached"
            return
        self._journey_attempt = monotonic()
        try:
            records = await self.client.async_get_cloudsync_journeys(self.profile)
            await self.archive.merge(records)
            self.archive_status = "success"
        except Exception:
            # Optional archive failures must never interrupt ordinary telemetry.
            self.archive_status = "offline"
            _LOGGER.info("Journey synchronization incomplete; local archive retained")

    async def _async_update_data(self) -> dict[str, object]:
        self._last_attempt = monotonic()
        try:
            if self.profile:
                cloud = None
                card = None
                self.client.poll_http_status["cloudsync"] = None
                try:
                    cloud = await self.client.async_get_cloudsync_bike(self.profile)
                    self._record_source("cloudsync", "success")
                except BMWMotorradAuthError:
                    self._record_source("cloudsync", "authorization_failed")
                    raise
                except BMWMotorradApiError:
                    self._record_source("cloudsync", "failed")
                # One ordinary CarData read per hour, even on manual refresh.
                if self.profile.container_id and (self._cardata_attempt is None or
                        monotonic() - self._cardata_attempt >= 3600):
                    self._cardata_attempt = monotonic()
                    self._cardata_cache = None
                    self.client.poll_http_status["cardata"] = None
                    try:
                        card = await self.client.async_get_cardata_bike(self.profile)
                        self._cardata_cache = card
                        self._record_source("cardata", "success")
                    except BMWMotorradAuthError:
                        self._record_source("cardata", "authorization_failed")
                        if cloud is None:
                            raise
                        _LOGGER.debug("CarData authorization unavailable; CloudSync remains available")
                    except BMWMotorradApiError:
                        self._record_source("cardata", "quota_blocked" if (self.client.usage()["quota_blocked"] or not self.client.usage()["remaining"]) else "failed")
                elif cloud is not None:
                    card = self._cardata_cache
                if self.archive is not None:
                    if cloud is not None:
                        await self._sync_journeys()
                    elif self.archive.loaded:
                        self.archive_status = "offline"
                if cloud is None and card is None:
                    raise BMWMotorradApiError("No current BMW source available")
                bike = merge(cloud, card)
                high = guard_odometer(bike, self._odometer_high_water)
                if high is not None and high != self._odometer_high_water:
                    self._odometer_high_water = high
                    if self.persist_odometer is not None:
                        self.persist_odometer(high)
                if bike.total_mileage_km is not None:
                    stamp, kind = reference(bike, "total_mileage_km")
                    self._last_odometer = (bike.total_mileage_km,
                                           bike.field_sources.get("total_mileage_km"), stamp, kind)
                elif any(status in ("failed", "authorization_failed", "quota_blocked")
                         for status in self.source_status.values()):
                    self._retain_odometer(bike)
                bikes = [bike]
            else:
                bikes = await self.client.async_get_bikes()
        except BMWMotorradAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from None
        except BMWMotorradApiError as err:
            raise UpdateFailed(str(err)) from err
        for bike in bikes:
            bike.last_api_update = datetime.now(UTC)
        return {bike.bike_id: bike for bike in bikes}

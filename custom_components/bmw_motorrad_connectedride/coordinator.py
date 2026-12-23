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
from .freshness import merge, guard_odometer
from .const import CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL, DOMAIN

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

    async def async_force_refresh(self):
        """Refresh BMW's cloud, not the motorcycle. Bound manual requests."""
        if self._last_attempt is not None and monotonic() - self._last_attempt < 300:
            _LOGGER.info("Manual refresh skipped: five-minute cooldown")
            return False
        await self.async_request_refresh()
        return True

    async def _async_update_data(self) -> dict[str, object]:
        self._last_attempt = monotonic()
        try:
            if self.profile:
                cloud = None
                card = None
                try:
                    cloud = await self.client.async_get_cloudsync_bike(self.profile)
                except BMWMotorradAuthError:
                    raise
                except BMWMotorradApiError:
                    _LOGGER.debug("CloudSync unavailable")
                # One ordinary CarData read per hour, even on manual refresh.
                if self.profile.container_id and (self._cardata_attempt is None or
                        monotonic() - self._cardata_attempt >= 3600):
                    self._cardata_attempt = monotonic()
                    self._cardata_cache = None
                    try:
                        card = await self.client.async_get_cardata_bike(self.profile)
                        self._cardata_cache = card
                    except BMWMotorradAuthError:
                        if cloud is None:
                            raise
                        _LOGGER.debug("CarData authorization unavailable; CloudSync remains available")
                    except BMWMotorradApiError:
                        _LOGGER.debug("CarData unavailable")
                elif cloud is not None:
                    card = self._cardata_cache
                if cloud is None and card is None:
                    raise BMWMotorradApiError("No current BMW source available")
                bike = merge(cloud, card)
                high = guard_odometer(bike, self._odometer_high_water)
                if high is not None and high != self._odometer_high_water:
                    self._odometer_high_water = high
                    if self.persist_odometer is not None:
                        self.persist_odometer(high)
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

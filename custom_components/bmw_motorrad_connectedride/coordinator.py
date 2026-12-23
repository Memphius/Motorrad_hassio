from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import BMWMotorradApiClient, BMWMotorradApiError, BMWMotorradAuthError
from .cardata import Profile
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

    async def _async_update_data(self) -> dict[str, object]:
        try:
            if self.profile:
                try:
                    bike = await self.client.async_get_cloudsync_bike(self.profile)
                except BMWMotorradAuthError:
                    raise
                except BMWMotorradApiError:
                    _LOGGER.debug("CloudSync unavailable; using CarData")
                    bike = await self.client.async_get_cardata_bike(self.profile)
                bikes = [bike]
            else:
                bikes = await self.client.async_get_bikes()
        except BMWMotorradAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from None
        except BMWMotorradApiError as err:
            raise UpdateFailed(str(err)) from err
        return {bike.bike_id: bike for bike in bikes}

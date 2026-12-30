from __future__ import annotations

from dataclasses import dataclass
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_CLIENT_ID
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import BMWMotorradApiClient, BMWMotorradApiError, TokenData
from .const import (
    CONF_API_HOST,
    CONF_AUTH_HOST,
    CONF_COUNTRY,
    CONF_VERIFY_SSL,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import BMWMotorradCoordinator

_LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class RuntimeData:
    client: BMWMotorradApiClient
    coordinator: BMWMotorradCoordinator


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register a manually triggered, read-only experimental diagnostic."""
    async def probe(call) -> None:
        active = [entry.runtime_data for entry in hass.config_entries.async_entries(DOMAIN)
                  if isinstance(getattr(entry, "runtime_data", None), RuntimeData)
                  and entry.runtime_data.coordinator.profile is not None]
        if len(active) != 1:
            _LOGGER.warning("CloudSync diagnostic: exactly one loaded CarData profile required")
            return
        runtime = active[0]
        report = await runtime.client.async_probe_cloudsync(runtime.coordinator.profile)
        _LOGGER.warning("CloudSync diagnostic (read-only): %s", report)

    async def cardata_capabilities(call) -> None:
        active = [entry.runtime_data for entry in hass.config_entries.async_entries(DOMAIN)
                  if isinstance(getattr(entry, "runtime_data", None), RuntimeData)
                  and entry.runtime_data.coordinator.profile is not None]
        if len(active) != 1:
            _LOGGER.warning("CarData capabilities: exactly one loaded CarData profile required")
            return
        runtime = active[0]
        report = await runtime.client.async_probe_cardata_capabilities(runtime.coordinator.profile)
        _LOGGER.warning("CarData capabilities (read-only): %s",
                        {key: value for key, value in report.items() if key != "tyre_details"})
        for slot, details in report.get("tyre_details", {}).items():
            _LOGGER.warning("CarData tyre detail %s: %s", slot, details)

    async def force_update(call) -> None:
        for entry in hass.config_entries.async_entries(DOMAIN):
            runtime = getattr(entry, "runtime_data", None)
            if isinstance(runtime, RuntimeData):
                await runtime.coordinator.async_force_refresh()

    hass.services.async_register(DOMAIN, "cloudsync_probe", probe)
    hass.services.async_register(DOMAIN, "force_update", force_update)
    hass.services.async_register(DOMAIN, "cardata_capabilities", cardata_capabilities)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    session = async_get_clientsession(hass)
    @callback
    def persist_token(token: TokenData) -> None:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "token": token.as_storage_dict()}
        )

    try:
        client = BMWMotorradApiClient(
            session,
            client_id=entry.data[CONF_CLIENT_ID],
            api_host=entry.data[CONF_API_HOST],
            auth_host=entry.data[CONF_AUTH_HOST],
            country=entry.data[CONF_COUNTRY],
            verify_ssl=entry.data[CONF_VERIFY_SSL],
            token_updated=persist_token,
        )
    except BMWMotorradApiError as err:
        raise ConfigEntryNotReady(str(err)) from None

    if token_data := entry.data.get("token"):
        try:
            client.set_token(TokenData.from_token_response(token_data))
        except BMWMotorradApiError:
            raise ConfigEntryAuthFailed("Stored BMW token is invalid") from None
    else:
        raise ConfigEntryAuthFailed("No stored BMW token")

    client.restore_usage(entry.data.get("cardata_usage", {}))

    @callback
    def persist_usage(usage: dict) -> None:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "cardata_usage": usage}
        )

    client.persist_usage = persist_usage
    coordinator = BMWMotorradCoordinator(hass, entry, client)
    @callback
    def persist_odometer(value: float) -> None:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, "odometer_high_water_km": value}
        )

    coordinator.persist_odometer = persist_odometer
    await coordinator.async_config_entry_first_refresh()

    if coordinator.profile:
        from homeassistant.helpers import device_registry as dr
        registry = dr.async_get(hass)
        profile = coordinator.profile
        devices = dr.async_entries_for_config_entry(registry, entry.entry_id)
        if not any((DOMAIN, profile.vin) in device.identifiers for device in devices):
            matches = [device for device in devices if device.serial_number == profile.vin]
            if len(matches) == 1:
                registry.async_update_device(matches[0].id,
                    new_identifiers=matches[0].identifiers | {(DOMAIN, profile.vin)})
    entry.runtime_data = RuntimeData(client=client, coordinator=coordinator)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

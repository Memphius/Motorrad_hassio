from __future__ import annotations

import logging
import time
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_CLIENT_ID
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    BMWDeviceCodeError,
    BMWMotorradApiClient,
    BMWMotorradApiError,
    BMWMotorradAuthError,
    BMWMotorradForbiddenError,
    BMWMotorradNotMotorcycle,
    BMWMotorradVehicleSelectionRequired,
    BMWMotorradVehicleUnavailable,
    DeviceCodeData,
)
from .const import (
    CONF_API_HOST, CONF_AUTH_HOST, CONF_COUNTRY, CONF_POLL_INTERVAL, CONF_VERIFY_SSL, CONF_JOURNEY_ARCHIVE,
    DEFAULT_API_HOST, DEFAULT_AUTH_HOST, DEFAULT_COUNTRY, DEFAULT_POLL_INTERVAL, DOMAIN,
)


_LOGGER = logging.getLogger(__name__)


class BMWMotorradConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 2

    def __init__(self) -> None:
        self._user_input: dict[str, Any] | None = None
        self._client: BMWMotorradApiClient | None = None
        self._code: DeviceCodeData | None = None
        self._expires = 0.0
        self._next_poll = 0.0
        self._interval = 5
        self._reauth_entry = None
        self._probe_started = False
        self._create_offered = False
        self._create_started = False
        self._extended_started = False
        self._profile = None
        self._vehicle_choices: tuple[str, ...] = ()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return BMWMotorradOptionsFlow()

    async def _start_authorization(self, data: dict[str, Any]) -> None:
        client = BMWMotorradApiClient(
            async_get_clientsession(self.hass),
            client_id=data[CONF_CLIENT_ID],
            api_host=data[CONF_API_HOST],
            auth_host=data[CONF_AUTH_HOST],
            country=data[CONF_COUNTRY],
            verify_ssl=data[CONF_VERIFY_SSL],
        )
        if self._reauth_entry is not None:
            client.restore_usage(self._reauth_entry.data.get("cardata_usage", {}))
        code = await client.async_request_device_code()
        self._client = client
        self._code = code
        self._user_input = data
        self._interval = code.interval
        self._expires = time.monotonic() + code.expires_in
        self._next_poll = time.monotonic() + code.interval

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = dict(user_input)
            data[CONF_CLIENT_ID] = data[CONF_CLIENT_ID].strip()
            data[CONF_COUNTRY] = data[CONF_COUNTRY].strip()
            # Preserve the existing unique-ID normalization for installed entries.
            await self.async_set_unique_id(data[CONF_CLIENT_ID].lower())
            self._abort_if_unique_id_configured()
            try:
                await self._start_authorization(data)
            except BMWMotorradAuthError:
                errors["base"] = "authorization_rejected"
            except BMWMotorradApiError:
                errors["base"] = "cannot_connect"
            else:
                return await self.async_step_authorize()

        schema = vol.Schema({
            vol.Required(CONF_CLIENT_ID): str,
            vol.Required(CONF_COUNTRY, default=DEFAULT_COUNTRY): str,
            vol.Required(CONF_API_HOST, default=DEFAULT_API_HOST): str,
            vol.Required(CONF_AUTH_HOST, default=DEFAULT_AUTH_HOST): str,
            vol.Required(CONF_POLL_INTERVAL, default=DEFAULT_POLL_INTERVAL): vol.All(int, vol.Range(min=60)),
            vol.Required(CONF_VERIFY_SSL, default=True): bool,
        })
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> FlowResult:
        self._reauth_entry = self._get_reauth_entry()
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            data = dict(self._reauth_entry.data)
            # Retain all other settings; credentials are replaced only after
            # successful verification of the account and motorcycle endpoint.
            try:
                await self._start_authorization(data)
            except BMWMotorradAuthError:
                errors["base"] = "authorization_rejected"
            except BMWMotorradApiError:
                errors["base"] = "cannot_connect"
            else:
                return await self.async_step_authorize()
        return self.async_show_form(step_id="reauth_confirm", data_schema=vol.Schema({}), errors=errors)

    async def async_step_authorize(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        errors: dict[str, str] = {}
        client, code = self._client, self._code
        if client is None or code is None or self._user_input is None:
            return self.async_abort(reason="authorization_expired")

        if user_input is not None:
            try:
                if client.token is None:
                    if time.monotonic() >= self._expires:
                        return self.async_abort(reason="authorization_expired")
                    if time.monotonic() < self._next_poll:
                        raise BMWDeviceCodeError("authorization_pending")
                    self._next_poll = time.monotonic() + self._interval
                    await client.async_exchange_device_code(code.device_code, code.code_verifier)

                # If an exchange succeeded but a data request was transiently
                # unavailable, reuse the new token rather than the spent code.
                if client._auth_host == DEFAULT_AUTH_HOST:
                    token = client.token
                    if token is None:
                        raise BMWMotorradAuthError("Missing BMW token")
                    if self._reauth_entry is not None:
                        old = self._reauth_entry.data.get("token") or {}
                        if old.get("gcid") and old["gcid"] != token.gcid:
                            return self.async_abort(reason="account_mismatch")
                    # A stored CarData profile pins reauthorization to the same
                    # motorcycle. Additional mappings must not change its identity.
                    old_profile = self._reauth_entry.data.get("cardata_profile") if self._reauth_entry is not None else None
                    if old_profile is not None:
                        if not isinstance(old_profile, dict) or not isinstance(old_profile.get("vin"), str):
                            return self.async_abort(reason="account_mismatch")
                    try:
                        self._profile = await client.async_discover_cardata(
                            vin=old_profile["vin"] if old_profile is not None else None)
                    except BMWMotorradVehicleSelectionRequired as selection:
                        self._vehicle_choices = selection.vins
                        return await self.async_step_cardata_vehicle()
                    except BMWMotorradVehicleUnavailable:
                        if old_profile is not None:
                            return self.async_abort(reason="vehicle_changed")
                        return self.async_abort(reason="no_primary_vehicle")
                    except BMWMotorradNotMotorcycle:
                        if old_profile is not None:
                            return self.async_abort(reason="vehicle_changed")
                        return self.async_abort(reason="not_motorcycle")
                    return await self._after_cardata_discovery()
                bikes = await client.async_get_bikes()
                token = client.token
                if token is None:
                    raise BMWMotorradAuthError("Missing BMW token")
                if not bikes:
                    errors["base"] = "no_bikes"
                elif self._reauth_entry is not None:
                    old = self._reauth_entry.data.get("token") or {}
                    if old.get("gcid") and old["gcid"] != token.gcid:
                        return self.async_abort(reason="account_mismatch")
                    return self.async_update_reload_and_abort(
                        self._reauth_entry, data_updates={"token": token.as_storage_dict()}
                    )
                else:
                    return self.async_create_entry(
                        title="BMW Motorrad ConnectedRide",
                        data={**self._user_input, "token": token.as_storage_dict()},
                    )
            except BMWDeviceCodeError as err:
                if err.code in ("expired_token", "access_denied"):
                    return self.async_abort(reason="authorization_expired")
                if err.code == "slow_down":
                    self._interval += 5
                    self._next_poll = time.monotonic() + self._interval
                errors["base"] = "authorization_pending"
            except BMWMotorradForbiddenError:
                return await self.async_step_cardata_probe()
            except BMWMotorradAuthError:
                errors["base"] = "authorize_failed"
            except BMWMotorradApiError:
                errors["base"] = "cannot_connect"

        return self.async_show_form(
            step_id="authorize", data_schema=vol.Schema({}), errors=errors,
            description_placeholders={
                "verification_uri": code.verification_uri,
                "verification_uri_complete": code.verification_uri_complete or code.verification_uri,
                "user_code": code.user_code,
            },
        )


    async def _after_cardata_discovery(self) -> FlowResult:
        if self._profile.extended:
            return await self._finish_cardata()
        return await self.async_step_cardata_extended()

    async def async_step_cardata_vehicle(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        """Choose one primary mapping; only the selected vehicle is queried."""
        client = self._client
        if client is None or client.token is None or not self._vehicle_choices:
            return self.async_abort(reason="authorization_expired")
        errors: dict[str, str] = {}
        if user_input is not None:
            vin = user_input.get("vin")
            if not isinstance(vin, str) or vin not in self._vehicle_choices:
                errors["base"] = "vehicle_unavailable"
            else:
                try:
                    self._profile = await client.async_discover_cardata(vin=vin)
                except BMWMotorradVehicleUnavailable:
                    # Mappings may change while the confirmation form is open.
                    errors["base"] = "vehicle_unavailable"
                except BMWMotorradNotMotorcycle:
                    errors["base"] = "not_motorcycle"
                except BMWMotorradAuthError:
                    return self.async_abort(reason="authorization_expired")
                except BMWMotorradApiError:
                    errors["base"] = "cannot_connect"
                else:
                    self._vehicle_choices = ()
                    return await self._after_cardata_discovery()
        # The dropdown is local to HA; never log or publish these values.
        # Full VINs let owners distinguish old and current motorcycles exactly.
        return self.async_show_form(
            step_id="cardata_vehicle",
            data_schema=vol.Schema({vol.Required("vin"): vol.In(list(self._vehicle_choices))}),
            errors=errors,
        )

    async def async_step_cardata_probe(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is None:
            return self.async_show_form(step_id="cardata_probe", data_schema=vol.Schema({}))
        if self._client is None or self._probe_started:
            return self.async_abort(reason="authorization_expired")
        self._probe_started = True
        report = await self._client.async_probe_cardata()
        # Explicit one-shot diagnostic, available even without debug mode.
        # The report consists only of controlled labels, known schema keys and counts.
        _LOGGER.warning("CarData diagnostic (read-only): %s", report)
        if report["result"] == "no_active_container" and report["mapped"] == report["primary"] == report["motorcycles"] == 1:
            self._create_offered = True
            return await self.async_step_cardata_create_container()
        return self.async_abort(reason="cardata_probe_complete",
                                description_placeholders={key: str(value) for key, value in report.items()})

    async def async_step_cardata_create_container(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._client is None or not self._create_offered or self._create_started:
            return self.async_abort(reason="authorization_expired")
        if user_input is None:
            return self.async_show_form(step_id="cardata_create_container", data_schema=vol.Schema({}))
        self._create_started = True
        report = await self._client.async_probe_cardata(create_container=True)
        _LOGGER.warning("CarData diagnostic (one container authorized): %s", report)
        return self.async_abort(reason="cardata_probe_complete",
                                description_placeholders={key: str(value) for key, value in report.items()})

    async def async_step_cardata_extended(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if self._client is None or self._profile is None or self._extended_started:
            return self.async_abort(reason="authorization_expired")
        if user_input is None:
            return self.async_show_form(step_id="cardata_extended", data_schema=vol.Schema({
                vol.Required("expand", default=True): bool,
            }))
        self._extended_started = True
        if user_input.get("expand") is True:
            try:
                self._profile = await self._client.async_create_extended_cardata(vin=self._profile.vin)
            except (BMWMotorradVehicleUnavailable, BMWMotorradNotMotorcycle):
                return self.async_abort(reason="vehicle_changed")
            except BMWMotorradApiError:
                _LOGGER.warning("Extended CarData container not confirmed; no automatic retry")
                # The existing odometer container remains usable, if present.
                if not self._profile.container_id:
                    return self.async_abort(reason="cardata_expansion_failed")
        if not self._profile.container_id:
            return self.async_abort(reason="cardata_expansion_failed")
        return await self._finish_cardata()

    async def _finish_cardata(self) -> FlowResult:
        client, profile = self._client, self._profile
        if client is None or profile is None or not profile.container_id or self._user_input is None:
            return self.async_abort(reason="cardata_expansion_failed")
        try:
            bike = await client.async_get_cardata_bike(profile)
        except BMWMotorradApiError:
            return self.async_abort(reason="cardata_read_failed")
        if client.token is None:
            return self.async_abort(reason="authorization_expired")
        if self._reauth_entry is not None:
            old_profile = self._reauth_entry.data.get("cardata_profile")
            if old_profile and old_profile.get("vin") != profile.vin:
                return self.async_abort(reason="account_mismatch")
        _LOGGER.warning("CarData runtime verified: extended=%s, available=%s", profile.extended,
            ",".join(key for key in ("total_mileage_km","fuel_level","remaining_range_km",
                "next_service_remaining_distance_km","latitude","longitude","fuel_liters","battery_voltage",
                "coolant_temperature","energy_level","remaining_range_electric_km","data_timestamp",
                "tire_pressure_front_left_bar","tire_pressure_front_right_bar","tire_pressure_rear_left_bar","tire_pressure_rear_right_bar")
                if getattr(bike, key) is not None) or "none")
        updates = {"token": client.token.as_storage_dict(), "cardata_profile": profile.storage(),
                   "cardata_usage": client.usage()}
        if self._reauth_entry is not None:
            return self.async_update_reload_and_abort(self._reauth_entry, data_updates=updates)
        return self.async_create_entry(title="BMW Motorrad ConnectedRide", data={**self._user_input, **updates})


class BMWMotorradOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data={**self.config_entry.options, **user_input})
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Required(CONF_JOURNEY_ARCHIVE,
                         default=self.config_entry.options.get(CONF_JOURNEY_ARCHIVE, False)): bool,
        }))

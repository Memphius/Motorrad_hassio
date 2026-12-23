from __future__ import annotations

import logging
import time
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_CLIENT_ID
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    BMWDeviceCodeError,
    BMWMotorradApiClient,
    BMWMotorradApiError,
    BMWMotorradAuthError,
    BMWMotorradForbiddenError,
    DeviceCodeData,
)
from .const import (
    CONF_API_HOST, CONF_AUTH_HOST, CONF_COUNTRY, CONF_POLL_INTERVAL, CONF_VERIFY_SSL,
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

    async def _start_authorization(self, data: dict[str, Any]) -> None:
        client = BMWMotorradApiClient(
            async_get_clientsession(self.hass),
            client_id=data[CONF_CLIENT_ID],
            api_host=data[CONF_API_HOST],
            auth_host=data[CONF_AUTH_HOST],
            country=data[CONF_COUNTRY],
            verify_ssl=data[CONF_VERIFY_SSL],
        )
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

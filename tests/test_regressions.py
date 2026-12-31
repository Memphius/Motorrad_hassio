"""Offline regression harness: fake HA interfaces and HTTP responses, no BMW calls.

Run in an isolated Python environment with aiohttp:
    python -m unittest discover -s tests -v
"""
import asyncio
from datetime import UTC, datetime, timedelta
import importlib
import json
from pathlib import Path
import sys
import types
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

import aiohttp


def module(name, **attrs):
    result = types.ModuleType(name)
    result.__dict__.update(attrs)
    sys.modules[name] = result
    return result


class AuthFailed(Exception):
    pass


class UpdateFailed(Exception):
    pass


class Coordinator:
    @classmethod
    def __class_getitem__(cls, _):
        return cls

    def __init__(self, *args, **kwargs):
        self.kwargs = kwargs

    async def async_config_entry_first_refresh(self):
        self.data = await self._async_update_data()


class Flow:
    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__()

    async def async_set_unique_id(self, uid):
        self.unique_id = uid

    def _abort_if_unique_id_configured(self):
        pass

    def _get_reauth_entry(self):
        return self.target_entry

    def async_show_form(self, **kw):
        return {"type": "form", **kw}

    def async_create_entry(self, **kw):
        return {"type": "create_entry", **kw}

    def async_abort(self, **kw):
        return {"type": "abort", **kw}

    def async_update_reload_and_abort(self, entry, *, data_updates):
        entry.data.update(data_updates)
        return {"type": "abort", "reason": "reauth_successful"}


# Narrow interface doubles, not an installed HA Core.
ha = module("homeassistant")
ha.config_entries = module("homeassistant.config_entries", ConfigEntry=object, ConfigFlow=Flow, OptionsFlow=Flow)
module("homeassistant.core", HomeAssistant=object, callback=lambda fn: fn, SupportsResponse=types.SimpleNamespace(ONLY="only"))
module("homeassistant.const", CONF_CLIENT_ID="client_id")
module("homeassistant.exceptions", ConfigEntryAuthFailed=AuthFailed, ConfigEntryNotReady=UpdateFailed, HomeAssistantError=RuntimeError)
module("homeassistant.helpers")
module("homeassistant.helpers.aiohttp_client", async_get_clientsession=lambda hass: hass.session)
module("homeassistant.helpers.update_coordinator", DataUpdateCoordinator=Coordinator, UpdateFailed=UpdateFailed)
module("homeassistant.data_entry_flow", FlowResult=dict)
module("voluptuous", Schema=lambda x: x, Optional=lambda x, **kw: x, Required=lambda x, **kw: x, All=lambda *x: x, Range=lambda **kw: kw, In=lambda choices: choices)

PKG = "custom_components.bmw_motorrad_connectedride"
integration = importlib.import_module(PKG)
api = importlib.import_module(PKG + ".api")
flowmod = importlib.import_module(PKG + ".config_flow")
coordinator = importlib.import_module(PKG + ".coordinator")
BASE = dict(client_id="synthetic-client", api_host="https://example.invalid", auth_host="https://example.invalid",
            country="nl-NL", verify_ssl=True, poll_interval=300)
BIKES = {"bikes": [{"itemId": "synthetic-bike", "name": "Test", "totalMileage": 12345}]}
OLD = {"access_token": "old-access", "refresh_token": "old-refresh", "id_token": "old-id", "expires_in": 3600}
NEW = {"access_token": "new-access", "refresh_token": "new-refresh", "id_token": "new-id", "expires_in": 3600}


class Response:
    def __init__(self, status, data):
        self.status, self.data = status, data

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def json(self, **kwargs):
        if isinstance(self.data, Exception):
            raise self.data
        return self.data


class Session:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return Response(*response)


def client(session, callback=None, expired=False):
    c = api.BMWMotorradApiClient(session, **{k: v for k,v in BASE.items() if k != "poll_interval"}, token_updated=callback)
    token = api.TokenData.from_token_response(OLD)
    if expired:
        token.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    c.set_token(token)
    return c


def stored(expired=False):
    return client(Session(), expired=expired).token.as_storage_dict()


class ApiTests(IsolatedAsyncioTestCase):
    async def test_unexpired_token_no_refresh(self):
        s = Session((200, BIKES))
        c = client(s)
        self.assertEqual((await c.async_get_bikes())[0].bike_id, "synthetic-bike")
        self.assertEqual(len(s.calls), 1)
        self.assertEqual(s.calls[0][2]["headers"]["Authorization"], "Bearer old-access")

    async def test_refresh_payload_rotation_and_restart(self):
        records = []
        s = Session((200, NEW), (200, BIKES))
        c = client(s, records.append, expired=True)
        await c.async_get_bikes()
        self.assertEqual(s.calls[0][2]["data"], {"client_id": "synthetic-client", "refresh_token": "old-refresh", "grant_type": "refresh_token"})
        self.assertEqual(records[0].refresh_token, "new-refresh")
        saved = records[0].as_storage_dict()
        restarted = client(Session((200, BIKES)))
        restarted.set_token(api.TokenData.from_token_response(saved))
        await restarted.async_get_bikes()
        self.assertEqual(restarted.token.refresh_token, "new-refresh")

    async def test_refresh_persisted_even_when_bikes_forbidden(self):
        saved = []
        s = Session((200, NEW), (403, {"detail": "sensitive"}))
        c = client(s, saved.append, expired=True)
        with self.assertRaises(api.BMWMotorradForbiddenError):
            await c.async_get_bikes()
        self.assertEqual(len(saved), 1)
        self.assertEqual(saved[0].refresh_token, "new-refresh")
        self.assertEqual(len(s.calls), 2)

    async def test_401_one_refresh_retry(self):
        s = Session((401, {}), (200, NEW), (200, BIKES))
        c = client(s)
        await c.async_get_bikes()
        self.assertEqual([x[0] for x in s.calls], ["GET", "POST", "GET"])
        self.assertEqual(s.calls[-1][2]["headers"]["Authorization"], "Bearer new-access")

    async def test_second_401_stops(self):
        s = Session((401, {}), (200, NEW), (401, {}))
        with self.assertRaises(api.BMWMotorradAuthError):
            await client(s).async_get_bikes()
        self.assertEqual(len(s.calls), 3)

    async def test_403_does_not_refresh(self):
        s = Session((403, {"detail": "secret"}))
        with self.assertRaisesRegex(api.BMWMotorradForbiddenError, "403"):
            await client(s).async_get_bikes()
        self.assertEqual(len(s.calls), 1)

    async def test_refresh_400_auth_error(self):
        s = Session((400, {"error": "invalid_request", "secret": "never-log-me"}))
        with self.assertRaises(api.BMWMotorradAuthError) as err:
            await client(s, expired=True).async_get_bikes()
        self.assertNotIn("never-log-me", str(err.exception))

    async def test_refresh_503_is_transient(self):
        s = Session((503, {}))
        with self.assertRaises(api.BMWMotorradApiError) as err:
            await client(s, expired=True).async_get_bikes()
        self.assertNotIsInstance(err.exception, api.BMWMotorradAuthError)

    async def test_missing_refresh_token(self):
        c = client(Session(), expired=True)
        c.token.refresh_token = None
        with self.assertRaises(api.BMWMotorradAuthError):
            await c.async_get_bikes()

    async def test_refresh_without_rotated_value_preserves_old(self):
        s = Session((200, {"access_token": "new", "expires_in": 3600}), (200, BIKES))
        c = client(s, expired=True)
        await c.async_get_bikes()
        self.assertEqual(c.token.refresh_token, "old-refresh")

    async def test_parallel_refresh_single_rotation(self):
        s = Session((200, NEW))
        c = client(s, expired=True)
        stale = c.token
        a, b = await asyncio.gather(c.async_refresh_token(stale_token=stale), c.async_refresh_token(stale_token=stale))
        self.assertIs(a, b)
        self.assertEqual(len(s.calls), 1)

    async def test_request_conforms_to_device_doc(self):
        s = Session((200, dict(device_code="synthetic-code", user_code="fake", verification_uri="https://example.invalid")),
                    (200, NEW))
        c = client(s)
        code = await c.async_request_device_code()
        await c.async_exchange_device_code(code.device_code, code.code_verifier)
        p = s.calls[0][2]["data"]
        self.assertEqual(p["scope"], "authenticate_user openid cardata:api:read")
        self.assertEqual(p["response_type"], "device_code")
        self.assertEqual(p["code_challenge"], c._generate_code_challenge(code.code_verifier))
        self.assertNotIn("response_type", s.calls[1][2]["data"])

    async def test_pending_no_token(self):
        c = client(Session((400, {"error": "authorization_pending"})))
        c.set_token(None)
        with self.assertRaisesRegex(api.BMWDeviceCodeError, "authorization_pending"):
            await c.async_exchange_device_code("code", "verifier")
        self.assertIsNone(c.token)

    async def test_safe_logging_and_repr(self):
        c = client(Session((200, NEW), (403, {"secret": "private-bike-location"})), expired=True)
        with self.assertLogs(api._LOGGER, level="DEBUG") as logs:
            with self.assertRaises(api.BMWMotorradForbiddenError) as err:
                await c.async_get_bikes()
        combined = " ".join(logs.output) + str(err.exception) + repr(c.token)
        for value in ("old-refresh", "new-refresh", "new-access", "new-id", "private-bike-location", "synthetic-client"):
            self.assertNotIn(value, combined)

    async def test_network_timeout(self):
        c = client(Session(asyncio.TimeoutError()))
        with self.assertRaisesRegex(api.BMWMotorradApiError, "timed out"):
            await c.async_get_bikes()

    async def test_non_json_error_no_raw_body(self):
        c = client(Session((502, ValueError("private"))))
        with self.assertRaisesRegex(api.BMWMotorradApiError, "502"):
            await c.async_get_bikes()

    async def test_invalid_motor_payload_not_fabricated(self):
        c = client(Session((200, {"message": "unexpected"})))
        with self.assertRaises(api.BMWMotorradApiError):
            await c.async_get_bikes()

    def test_short_lived_token_not_extended(self):
        token = api.TokenData.from_token_response({"access_token": "a", "expires_in": 10})
        self.assertLess((token.expires_at-datetime.now(UTC)).total_seconds(), 10)


class IntegrationTests(IsolatedAsyncioTestCase):
    async def test_real_setup_callback_preserves_config_and_rotated_token(self):
        entry = types.SimpleNamespace(data={**BASE, "token": stored(True), "other_setting": "keep"}, options={})
        def update(e, *, data):
            e.data = data
        mgr = types.SimpleNamespace(async_update_entry=Mock(side_effect=update), async_forward_entry_setups=AsyncMock())
        hass = types.SimpleNamespace(session=Session((200, NEW), (200, BIKES)), config_entries=mgr)
        self.assertTrue(await integration.async_setup_entry(hass, entry))
        self.assertEqual(entry.data["token"]["refresh_token"], "new-refresh")
        self.assertEqual(entry.data["other_setting"], "keep")
        mgr.async_update_entry.assert_called_once()
        mgr.async_forward_entry_setups.assert_awaited_once()
        self.assertIn("synthetic-bike", entry.runtime_data.coordinator.data)

    async def test_coordinator_auth_failure_uses_native_exception(self):
        e = types.SimpleNamespace(data=BASE, options={})
        c = coordinator.BMWMotorradCoordinator(None, e, client(Session((400, {})), expired=True))
        with self.assertRaises(AuthFailed):
            await c._async_update_data()
        self.assertIs(c.kwargs["config_entry"], e)

    async def test_coordinator_403_is_update_failure(self):
        e = types.SimpleNamespace(data=BASE, options={})
        c = coordinator.BMWMotorradCoordinator(None, e, client(Session((403, {}))))
        with self.assertRaises(UpdateFailed):
            await c._async_update_data()

    def make_flow(self, *responses, reauth=False):
        f = flowmod.BMWMotorradConfigFlow()
        f.hass = types.SimpleNamespace(session=Session(*responses))
        if reauth:
            f.target_entry = types.SimpleNamespace(data={**BASE, "token": stored(), "keep": True})
        return f

    CODE = (200, dict(device_code="code", user_code="fake", verification_uri="https://example.invalid", interval=1))

    async def test_reauth_updates_same_entry_only_after_bike_check(self):
        f = self.make_flow(self.CODE, (200, NEW), (200, BIKES), reauth=True)
        result = await f.async_step_reauth(f.target_entry.data)
        self.assertEqual(result["step_id"], "reauth_confirm")
        result = await f.async_step_reauth_confirm({})
        self.assertEqual(result["step_id"], "authorize")
        f._next_poll = 0
        result = await f.async_step_authorize({})
        self.assertEqual(result["reason"], "reauth_successful")
        self.assertTrue(f.target_entry.data["keep"])
        self.assertEqual(f.target_entry.data["token"]["refresh_token"], "new-refresh")

    async def test_reauth_403_keeps_existing_entry(self):
        f = self.make_flow(self.CODE, (200, NEW), (403, {}), reauth=True)
        await f.async_step_reauth(f.target_entry.data)
        await f.async_step_reauth_confirm({})
        f._next_poll = 0
        result = await f.async_step_authorize({})
        self.assertEqual(result["step_id"], "cardata_probe")
        self.assertEqual(f.target_entry.data["token"]["refresh_token"], "old-refresh")

    async def test_setup_403_not_created(self):
        f = self.make_flow(self.CODE, (200, NEW), (403, {}))
        await f.async_step_user(BASE)
        f._next_poll = 0
        result = await f.async_step_authorize({})
        self.assertEqual(result["type"], "form")
        self.assertEqual(result["step_id"], "cardata_probe")

    async def test_pending_respects_interval(self):
        f = self.make_flow(self.CODE)
        await f.async_step_user(BASE)
        result = await f.async_step_authorize({})
        self.assertEqual(result["errors"]["base"], "authorization_pending")
        self.assertEqual(len(f.hass.session.calls), 1)

    async def test_transient_bike_retry_does_not_reexchange_spent_code(self):
        f = self.make_flow(self.CODE, (200, NEW), (502, {}), (200, BIKES))
        await f.async_step_user(BASE)
        f._next_poll = 0
        self.assertEqual((await f.async_step_authorize({}))["errors"]["base"], "cannot_connect")
        self.assertEqual((await f.async_step_authorize({}))["type"], "create_entry")
        self.assertEqual([c[0] for c in f.hass.session.calls], ["POST","POST","GET","GET"])


class SourceTests(TestCase):
    def test_sensor_precision_metadata_not_native_rounding(self):
        import ast
        tree = ast.parse(Path("custom_components/bmw_motorrad_connectedride/sensor.py").read_text())
        d = {}
        for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call)):
            kw = {k.arg: k.value for k in call.keywords}
            if "key" in kw and "suggested_display_precision" in kw:
                d[ast.literal_eval(kw["key"])] = ast.literal_eval(kw["suggested_display_precision"])
        self.assertEqual(d, {"total_connected_distance":0, "remaining_range_electric":0, "remaining_range": 0, "total_mileage": 0, "trip1": 0,
                            "next_service_remaining_distance": 0, "tire_pressure_front": 1, "tire_pressure_rear": 1,
                            "tire_pressure_front_left":1,"tire_pressure_front_right":1,
                            "tire_pressure_rear_left":1,"tire_pressure_rear_right":1})

    def test_translations_match(self):
        root = Path("custom_components/bmw_motorrad_connectedride")
        for p in (root/"strings.json", root/"translations/en.json", root/"translations/nl.json"):
            d = json.loads(p.read_text())["config"]
            self.assertIn("reauth_confirm", d["step"])
            self.assertIn("forbidden", d["error"])

class SecurityTests(TestCase):
    def test_insecure_hosts_and_ssl_rejected(self):
        for changes in ({"api_host": "http://example.invalid"}, {"auth_host": "https://u:p@example.invalid"}, {"verify_ssl": False}):
            values = {k:v for k,v in BASE.items() if k != "poll_interval"}
            values.update(changes)
            with self.assertRaises(api.BMWMotorradApiError):
                api.BMWMotorradApiClient(Session(), **values)

    def test_entity_payload_not_exposed(self):
        source = (Path(__file__).parents[1] / "custom_components/bmw_motorrad_connectedride/entity.py").read_text()
        self.assertNotIn("ATTR_RAW", source)
        self.assertNotIn("def extra_state_attributes", source)

    def test_no_id_token_in_storage(self):
        self.assertNotIn("id_token", api.TokenData.from_token_response(OLD).as_storage_dict())

    def test_raw_response_discarded(self):
        bike = api.BikeData.from_api({"itemId": "fake", "vin": "private", "secret": "private", "_version": 1})
        self.assertEqual(bike.raw, {"_version": 1})
        self.assertNotIn("private", repr(bike))

class CardataProbeTests(IsolatedAsyncioTestCase):
    VIN = "WB10A123456789012"
    MAPPING = [{"vin": VIN, "mappingType": "PRIMARY"}]
    def make_client(self, *responses):
        c = client(Session(*responses))
        c._auth_host = api.DEFAULT_AUTH_HOST
        return c

    async def test_official_mapping_forbidden(self):
        c = self.make_client((403, {"private": "credential"}))
        result = await c.async_probe_cardata()
        self.assertEqual(result["mapping_http"], 403)
        self.assertEqual(result["requests"], 1)
        self.assertNotIn("credential", repr(result))
        method, url, kwargs = c._session.calls[0]
        self.assertEqual(url, "https://api-cardata.bmwgroup.com/customers/vehicles/mappings")
        self.assertEqual(method, "GET")
        self.assertEqual(kwargs["headers"]["x-version"], "v1")
        self.assertFalse(kwargs["allow_redirects"])

    async def test_motorrad_data_existing_container(self):
        c = self.make_client((200, self.MAPPING), (200, {"brand":"BMW Motorrad"}),
          (200, {"containers":[{"state":"ACTIVE","containerId":"private-container"}]}),
          (200, {"telematicData":{"fuel":{"value":"private-value"},"empty":{"value":None}}}))
        result = await c.async_probe_cardata()
        self.assertEqual(result["result"], "telematics_present")
        self.assertEqual(result["telematics_fields"], 1)
        self.assertEqual(result["requests"], 4)
        for private in (self.VIN, "private-value", "private-container", "old-access"):
            self.assertNotIn(private, repr(result))
        self.assertTrue(all(call[0]=="GET" for call in c._session.calls))
        self.assertEqual(c._session.calls[-1][2]["params"], {"containerId":"private-container"})

    async def test_no_container_no_write(self):
        c = self.make_client((200, self.MAPPING), (200, {"brand":"BMW Motorrad"}), (200, {"containers":[]}))
        r = await c.async_probe_cardata()
        self.assertEqual(r["result"], "no_active_container")
        self.assertEqual(r["requests"], 3)

    async def test_secondary_invalid_and_nonmotor_no_telematics(self):
        c = self.make_client((200, self.MAPPING + [{"vin":"../bad","mappingType":"PRIMARY"},{"vin":"WB20A123456789012","mappingType":"SECONDARY"}]), (200, {"brand":"BMW"}))
        r = await c.async_probe_cardata()
        self.assertEqual(r["result"], "no_motorcycle_confirmed")
        self.assertEqual(r["requests"], 2)

    async def test_custom_authorization_host_not_sent_to_official(self):
        c = client(Session())
        r = await c.async_probe_cardata()
        self.assertEqual(r["result"], "unsupported_auth_host")
        self.assertEqual(r["requests"], 0)

    async def test_flow_explicit_probe_preserves_existing_entry(self):
        f = flowmod.BMWMotorradConfigFlow()
        f._client = self.make_client((403, {}))
        first = await f.async_step_cardata_probe()
        self.assertEqual(first["step_id"], "cardata_probe")
        self.assertEqual(len(f._client._session.calls), 0)
        result = await f.async_step_cardata_probe({})
        self.assertEqual(result["reason"], "cardata_probe_complete")
        self.assertEqual(result["description_placeholders"]["mapping_http"], "403")
        self.assertEqual((await f.async_step_cardata_probe({}))["reason"], "authorization_expired")
        self.assertEqual(len(f._client._session.calls), 1)

    async def test_quota_stops_even_after_motor_found(self):
        c = self.make_client((200, self.MAPPING + [{"vin":"WB20A123456789012","mappingType":"PRIMARY"}]), (200, {"brand":"BMW Motorrad"}), (429, {}))
        r = await c.async_probe_cardata()
        self.assertEqual(r["result"], "basic_authorization_or_quota")
        self.assertEqual(r["requests"], 3)
        self.assertEqual(r["motorcycles"], 1)

    async def test_wrapped_normalized_motor_brand(self):
        c = self.make_client((200, self.MAPPING), (200, {"basicData":{"brand":"BMW MOTORRAD","modelName":"private-model"}}), (200, {"containers":[]}))
        r = await c.async_probe_cardata()
        self.assertEqual(r["basic_brand"], "BMW_MOTORRAD")
        self.assertEqual(r["basic_shape"], "object:basicData")
        self.assertEqual(r["basic_known_fields"], "brand,modelName")
        self.assertEqual(r["motorcycles"], 1)
        self.assertEqual(r["result"], "no_active_container")
        self.assertNotIn("private-model", repr(r))

    async def test_explicit_report_logs_only_safe_values(self):
        f = flowmod.BMWMotorradConfigFlow()
        f._client = self.make_client((200, self.MAPPING), (200, {"brand":"SECRET-BRAND","modelName":"SECRET-MODEL","SECRET-KEY":"SECRET-VALUE"}))
        with self.assertLogs(flowmod._LOGGER, level="WARNING") as logs:
            result = await f.async_step_cardata_probe({})
        msg = " ".join(logs.output)
        self.assertIn("CarData diagnostic (read-only)", msg)
        self.assertIn("no_motorcycle_confirmed", msg)
        self.assertIn("brand,modelName", msg)
        for private in (self.VIN, "SECRET-BRAND", "SECRET-MODEL", "SECRET-KEY", "SECRET-VALUE", "old-access"):
            self.assertNotIn(private, msg)
            self.assertNotIn(private, repr(result))

    def empty_container_responses(self):
        return [(200, self.MAPPING), (200, {"brand":"BMW_MOTORRAD"}), (200, {"containers":[]})]

    async def test_create_once_explicit_json_and_redaction(self):
        c = self.make_client(*self.empty_container_responses(),
            (201, {"containerId":"private-id","state":"ACTIVE"}),
            (200, {"telematicData":{api._TEST_DESCRIPTOR:{"value":"private-mileage"}}}))
        r = await c.async_probe_cardata(create_container=True)
        self.assertEqual(r["container_created"], "yes")
        self.assertEqual(r["create_http"], 201)
        self.assertEqual(r["odometer_present"], "yes")
        self.assertEqual(r["requests"], 5)
        self.assertEqual([x[0] for x in c._session.calls], ["GET","GET","GET","POST","GET"])
        _, url, kwargs = c._session.calls[3]
        self.assertEqual(url, api._CARDATA_HOST + "/customers/containers")
        self.assertEqual(kwargs["json"]["technicalDescriptors"], [api._TEST_DESCRIPTOR])
        self.assertNotIn("data", kwargs)
        for private in (self.VIN, "private-id", "private-mileage", "old-access"):
            self.assertNotIn(private, repr(r))

    async def test_create_never_retries_timeout(self):
        c = self.make_client(*self.empty_container_responses(), asyncio.TimeoutError())
        r = await c.async_probe_cardata(create_container=True)
        self.assertEqual(r["container_created"], "unknown")
        self.assertEqual(r["result"], "creation_unconfirmed_check_list")
        self.assertEqual([x[0] for x in c._session.calls].count("POST"), 1)

    async def test_create_blocked_unexpected_container(self):
        c = self.make_client((200, self.MAPPING), (200, {"brand":"BMW_MOTORRAD"}),
            (200, {"containers":[{"state":"UNKNOWN"}]}))
        r = await c.async_probe_cardata(create_container=True)
        self.assertEqual(r["result"], "container_creation_blocked")
        self.assertEqual(len(c._session.calls), 3)

    async def test_create_reuses_existing(self):
        c = self.make_client((200, self.MAPPING), (200, {"brand":"BMW_MOTORRAD"}),
            (200, {"containers":[{"state":"ACTIVE","containerId":"existing"}]}),
            (200, {"telematicData":{}}))
        r = await c.async_probe_cardata(create_container=True)
        self.assertEqual(r["container_created"], "no")
        self.assertTrue(all(call[0] == "GET" for call in c._session.calls))

    async def test_create_flow_separate_consent_and_no_second_submission(self):
        f = flowmod.BMWMotorradConfigFlow()
        f._client = self.make_client(*self.empty_container_responses(),
            *self.empty_container_responses(), (201, {"containerId":"private-id","state":"ACTIVE"}),
            (200, {"telematicData":{}}))
        self.assertEqual((await f.async_step_cardata_create_container({}))["reason"], "authorization_expired")
        r = await f.async_step_cardata_probe({})
        self.assertEqual(r["step_id"], "cardata_create_container")
        self.assertEqual(len(f._client._session.calls), 3)
        r = await f.async_step_cardata_create_container({})
        self.assertEqual(r["description_placeholders"]["container_created"], "yes")
        self.assertEqual((await f.async_step_cardata_create_container({}))["reason"], "authorization_expired")
        self.assertEqual([x[0] for x in f._client._session.calls].count("POST"), 1)

    async def test_create_201_missing_id_does_not_retry(self):
        c = self.make_client(*self.empty_container_responses(), (201, {"state":"ACTIVE"}))
        r = await c.async_probe_cardata(create_container=True)
        self.assertEqual(r["result"], "creation_confirmed_check_list")
        self.assertEqual(r["container_created"], "yes")
        self.assertEqual(len(c._session.calls), 4)

    async def test_create_blocks_multiple_mapped_vehicles(self):
        c = self.make_client((200, self.MAPPING + [{"vin":"WB20A123456789012","mappingType":"SECONDARY"}]),
            (200, {"brand":"BMW_MOTORRAD"}), (200, {"containers":[]}))
        r = await c.async_probe_cardata(create_container=True)
        self.assertEqual(r["result"], "container_creation_blocked")
        self.assertEqual(len(c._session.calls), 3)


class CardataRuntimeTests(IsolatedAsyncioTestCase):
    VIN = CardataProbeTests.VIN
    BASIC = {"brand":"BMW_MOTORRAD", "modelName":"Test Bike", "modelKey":"X"}
    MAPPING = CardataProbeTests.MAPPING
    def profile_responses(self, extended=False):
        name = api.cardata.CONTAINER_NAME if extended else api.cardata.TEST_CONTAINER_NAME
        return [(200, self.MAPPING), (200, self.BASIC), (200, {"containers":[{"state":"ACTIVE","name":name,"containerId":"private-container"}]})]

    def make_client(self,*responses):
        c = client(Session(*responses))
        c._auth_host = api.DEFAULT_AUTH_HOST
        return c

    async def test_runtime_profile_uses_single_read_every_poll(self):
        c = self.make_client(*self.profile_responses(), (200, {"telematicData":{
            api.cardata.DISTANCE:{"value":"12345","unit":"km","timestamp":"2026-12-01T10:00:00Z"},
            api.cardata.FUEL:{"value":"0","unit":"%"},
            api.cardata.LAT:{"value":"52","unit":"degrees"},
            api.cardata.LON:{"value":"4","unit":"degrees"},
        }}))
        p = await c.async_discover_cardata()
        self.assertNotIn(self.VIN, repr(p))
        b = await c.async_get_cardata_bike(p)
        self.assertEqual(b.total_mileage_km, 12345)
        self.assertEqual(b.fuel_level, 0)
        self.assertEqual(b.latitude, 52)
        self.assertIsNotNone(b.data_timestamp)
        self.assertIsNone(b.last_connected_time)
        self.assertEqual(len(c._session.calls), 4)
        self.assertNotIn("private-container", repr(p))

    async def test_expanded_does_not_duplicate(self):
        c = self.make_client(*self.profile_responses(True))
        p = await c.async_create_extended_cardata()
        self.assertTrue(p.extended)
        self.assertTrue(all(call[0]=="GET" for call in c._session.calls))

    async def test_expanded_only_one_post_and_includes_location(self):
        c = self.make_client(*self.profile_responses(), (201, {"containerId":"private-new","state":"ACTIVE"}))
        p = await c.async_create_extended_cardata()
        self.assertTrue(p.extended)
        self.assertEqual(p.container_id, "private-new")
        self.assertEqual([x[0] for x in c._session.calls], ["GET","GET","GET","POST"])
        self.assertIn(api.cardata.LAT, c._session.calls[-1][2]["json"]["technicalDescriptors"])

    async def test_expanded_timeout_not_retried(self):
        c = self.make_client(*self.profile_responses(), asyncio.TimeoutError())
        with self.assertRaises(api.BMWMotorradApiError):
            await c.async_create_extended_cardata()
        self.assertEqual(sum(call[0]=="POST" for call in c._session.calls), 1)

    async def test_coordinator_cardata_min_hour_and_refresh_only(self):
        c = self.make_client((403, {}), (200, {"telematicData":{api.cardata.DISTANCE:{"value":"123","unit":"km"}}}))
        p = api.cardata.Profile(self.VIN,"Test Bike",None,"private-container")
        e = types.SimpleNamespace(data={**BASE,"cardata_profile":p.storage()},options={})
        co = coordinator.BMWMotorradCoordinator(None,e,c)
        self.assertEqual(co.kwargs["update_interval"],timedelta(hours=1))
        self.assertEqual((await co._async_update_data())[self.VIN].total_mileage_km,123)
        self.assertEqual(len(c._session.calls),2)
        self.assertIn("cloudsync", c._session.calls[0][1])

    async def test_401_refresh_persists_and_retries_once(self):
        saved=[]
        c=self.make_client((401,{}),(200,NEW),(200,{"telematicData":{}}))
        c._token_updated=saved.append
        p=api.cardata.Profile(self.VIN,"Test Bike",None,"private-container")
        await c.async_get_cardata_bike(p)
        self.assertEqual(len(saved),1)
        self.assertEqual(saved[0].refresh_token,"new-refresh")
        self.assertEqual(len(c._session.calls),3)

    def test_strict_units_and_incomplete_location(self):
        p=api.cardata.Profile(self.VIN,"Test Bike",None,"private-container")
        b=api.cardata.parse(p,{
            api.cardata.DISTANCE:{"value":"12","unit":"mi"},
            api.cardata.FUEL:{"value":"120","unit":"%"},
            api.cardata.LAT:{"value":"52","unit":"degrees"},
            api.cardata.VOLTAGE:{"value":"nan","unit":"V"},
            api.cardata.FRONT_LEFT:{"value":"250","unit":"kPa"},
        })
        self.assertAlmostEqual(b.total_mileage_km,19.312128)
        self.assertIsNone(b.fuel_level)
        self.assertIsNone(b.latitude)
        self.assertIsNone(b.battery_voltage)
        self.assertEqual(b.tire_pressure_front_left_bar,2.5)
        self.assertIsNone(b.tire_pressure_front_bar)

    async def test_cardata_reauth_saves_profile_without_old_endpoint(self):
        f=flowmod.BMWMotorradConfigFlow()
        f.hass=types.SimpleNamespace(session=Session(
            (200,dict(device_code="code",user_code="fake",verification_uri="https://example.invalid",interval=1)),
            (200, NEW), *self.profile_responses(True),
            (200,{"telematicData":{api.cardata.DISTANCE:{"value":"10","unit":"km"}}})))
        f.target_entry=types.SimpleNamespace(data={**BASE,"auth_host":api.DEFAULT_AUTH_HOST,"token":stored(),"keep":True})
        await f.async_step_reauth(f.target_entry.data)
        await f.async_step_reauth_confirm({})
        f._next_poll=0
        r=await f.async_step_authorize({})
        self.assertEqual(r["reason"],"reauth_successful")
        self.assertEqual(f.target_entry.data["cardata_profile"]["vin"],self.VIN)
        self.assertTrue(f.target_entry.data["keep"])
        self.assertEqual(f.target_entry.data["token"]["refresh_token"],"new-refresh")
        self.assertFalse(any("bmc-user-bikes" in x[1] for x in f.hass.session.calls))


class VehicleSelectionTests(IsolatedAsyncioTestCase):
    # Synthetic identifiers only; never use owner or reporter data.
    CURRENT = "WB10A123456789012"
    OLD_BIKE = "WB20A123456789012"
    SECONDARY = "WB30A123456789012"
    UNMAPPED = "WB40A123456789012"
    CODE = (200, dict(device_code="code", user_code="fake",
        verification_uri="https://example.invalid", interval=1))
    BASIC = (200, {"brand": "BMW_MOTORRAD", "modelName": "Synthetic bike"})
    TELEMETRY = (200, {"telematicData": {api.cardata.DISTANCE: {"value": "10", "unit": "km"}}})

    def mappings(self, *vins):
        return (200, [{"vin": vin, "mappingType": "PRIMARY"} for vin in vins])

    def containers(self, extended=True):
        name = api.cardata.CONTAINER_NAME if extended else api.cardata.TEST_CONTAINER_NAME
        return (200, {"containers": [{"state": "ACTIVE", "name": name, "containerId": "synthetic-container"}]})

    def make_client(self, *responses):
        c = client(Session(*responses))
        c._auth_host = api.DEFAULT_AUTH_HOST
        return c

    async def authorize(self, *responses, reauth_profile=None):
        f = flowmod.BMWMotorradConfigFlow()
        f.hass = types.SimpleNamespace(session=Session(self.CODE, (200, NEW), *responses))
        data = {**BASE, "auth_host": api.DEFAULT_AUTH_HOST}
        if reauth_profile is not None:
            f.target_entry = types.SimpleNamespace(data={
                **data, "token": stored(), "cardata_profile": reauth_profile, "keep": True})
            await f.async_step_reauth(f.target_entry.data)
            await f.async_step_reauth_confirm({})
        else:
            await f.async_step_user(data)
        f._next_poll = 0
        return f, await f.async_step_authorize({})

    def assert_only_selected(self, session, vin):
        paths = [call[1] for call in session.calls if "/customers/vehicles/" in call[1]
                 and not call[1].endswith("/mappings")]
        self.assertTrue(paths)
        self.assertTrue(all("/vehicles/" + vin + "/" in path for path in paths))
        self.assertEqual(len(session.responses), 0)

    async def test_multiple_primary_requires_choice_before_any_vehicle_read(self):
        c = self.make_client(self.mappings(self.OLD_BIKE, self.CURRENT))
        with self.assertRaises(api.BMWMotorradVehicleSelectionRequired) as ctx:
            await c.async_discover_cardata()
        self.assertEqual(ctx.exception.vins, (self.OLD_BIKE, self.CURRENT))
        self.assertNotIn(self.CURRENT, repr(ctx.exception))
        self.assertNotIn(self.OLD_BIKE, str(ctx.exception))
        self.assertEqual(len(c._session.calls), 1)

    async def test_single_primary_ignores_secondary_and_duplicate_mappings(self):
        mappings = self.mappings(self.CURRENT, self.CURRENT)[1]
        mappings.append({"vin": self.SECONDARY, "mappingType": "SECONDARY"})
        c = self.make_client((200, {"vehicleMappings": mappings}), self.BASIC, self.containers())
        profile = await c.async_discover_cardata()
        self.assertEqual(profile.vin, self.CURRENT)
        self.assert_only_selected(c._session, self.CURRENT)

    async def test_unmapped_or_secondary_vin_never_queried(self):
        mappings = self.mappings(self.CURRENT)[1]
        mappings.append({"vin": self.SECONDARY, "mappingType": "SECONDARY"})
        for invalid in (self.SECONDARY, self.UNMAPPED, "invalid"):
            with self.subTest(invalid=invalid):
                c = self.make_client((200, mappings))
                with self.assertRaises(api.BMWMotorradVehicleUnavailable):
                    await c.async_discover_cardata(vin=invalid)
                self.assertEqual(len(c._session.calls), 1)

    async def test_setup_selects_current_motorcycle_not_stale_mapping(self):
        mappings = self.mappings(self.OLD_BIKE, self.CURRENT)
        f, r = await self.authorize(mappings, mappings, self.BASIC, self.containers(), self.TELEMETRY)
        self.assertEqual(r["step_id"], "cardata_vehicle")
        self.assertEqual(r["data_schema"]["vin"], [self.OLD_BIKE, self.CURRENT])
        self.assertEqual(len(f.hass.session.calls), 3)
        r = await f.async_step_cardata_vehicle({"vin": self.CURRENT})
        self.assertEqual(r["type"], "create_entry")
        self.assertEqual(r["data"]["cardata_profile"]["vin"], self.CURRENT)
        self.assert_only_selected(f.hass.session, self.CURRENT)

    async def test_forged_form_value_does_not_send_request(self):
        f, r = await self.authorize(self.mappings(self.OLD_BIKE, self.CURRENT))
        calls = len(f.hass.session.calls)
        r = await f.async_step_cardata_vehicle({"vin": self.UNMAPPED})
        self.assertEqual(r["errors"]["base"], "vehicle_unavailable")
        self.assertEqual(len(f.hass.session.calls), calls)

    async def test_missing_mapping_after_selection_does_not_fallback(self):
        f, r = await self.authorize(self.mappings(self.OLD_BIKE, self.CURRENT), self.mappings(self.OLD_BIKE))
        r = await f.async_step_cardata_vehicle({"vin": self.CURRENT})
        self.assertEqual(r["errors"]["base"], "vehicle_unavailable")
        self.assertFalse(any("/basicData" in call[1] for call in f.hass.session.calls))

    async def test_car_selected_then_retry_with_motorcycle(self):
        mappings = self.mappings(self.OLD_BIKE, self.CURRENT)
        f, r = await self.authorize(mappings, mappings, (200, {"brand": "BMW"}),
                                  mappings, self.BASIC, self.containers(), self.TELEMETRY)
        r = await f.async_step_cardata_vehicle({"vin": self.OLD_BIKE})
        self.assertEqual(r["errors"]["base"], "not_motorcycle")
        self.assertFalse(any("/containers" in call[1] for call in f.hass.session.calls))
        r = await f.async_step_cardata_vehicle({"vin": self.CURRENT})
        self.assertEqual(r["data"]["cardata_profile"]["vin"], self.CURRENT)

    async def test_empty_primary_shows_actionable_error(self):
        f, r = await self.authorize((200, []))
        self.assertEqual(r["reason"], "no_primary_vehicle")
        self.assertEqual(len(f.hass.session.calls), 3)

    async def test_expansion_keeps_selected_motorcycle_and_one_explicit_post(self):
        mappings = self.mappings(self.OLD_BIKE, self.CURRENT)
        f, r = await self.authorize(mappings, mappings, self.BASIC, self.containers(False),
            mappings, self.BASIC, self.containers(False),
            (201, {"containerId": "synthetic-new", "state": "ACTIVE"}), self.TELEMETRY)
        r = await f.async_step_cardata_vehicle({"vin": self.CURRENT})
        self.assertEqual(r["step_id"], "cardata_extended")
        self.assertFalse(any("/containers" in call[1] and call[0] == "POST" for call in f.hass.session.calls))
        r = await f.async_step_cardata_extended({"expand": True})
        self.assertEqual(r["data"]["cardata_profile"]["vin"], self.CURRENT)
        self.assertEqual(sum(call[0] == "POST" and "/containers" in call[1] for call in f.hass.session.calls), 1)
        self.assert_only_selected(f.hass.session, self.CURRENT)

    async def test_expansion_denied_keeps_read_only_existing_container(self):
        mappings = self.mappings(self.OLD_BIKE, self.CURRENT)
        f, r = await self.authorize(mappings, mappings, self.BASIC, self.containers(False), self.TELEMETRY)
        await f.async_step_cardata_vehicle({"vin": self.CURRENT})
        r = await f.async_step_cardata_extended({"expand": False})
        self.assertEqual(r["data"]["cardata_profile"]["vin"], self.CURRENT)
        self.assertFalse(any(call[0] == "POST" and "/containers" in call[1] for call in f.hass.session.calls))
        self.assert_only_selected(f.hass.session, self.CURRENT)

    async def test_expansion_aborts_if_selected_mapping_disappears(self):
        mappings = self.mappings(self.OLD_BIKE, self.CURRENT)
        f, r = await self.authorize(mappings, mappings, self.BASIC, self.containers(False),
            self.mappings(self.OLD_BIKE))
        await f.async_step_cardata_vehicle({"vin": self.CURRENT})
        r = await f.async_step_cardata_extended({"expand": True})
        self.assertEqual(r["reason"], "vehicle_changed")
        self.assertFalse(any(call[0] == "POST" and "/containers" in call[1] for call in f.hass.session.calls))
        self.assert_only_selected(f.hass.session, self.CURRENT)

    async def test_reauth_pins_existing_profile_even_with_new_primary_mapping(self):
        profile = api.cardata.Profile(self.CURRENT, "Synthetic", None, "synthetic-container", True).storage()
        f, r = await self.authorize(self.mappings(self.OLD_BIKE, self.CURRENT), self.BASIC,
            self.containers(), self.TELEMETRY, reauth_profile=profile)
        self.assertEqual(r["reason"], "reauth_successful")
        self.assertEqual(f.target_entry.data["cardata_profile"]["vin"], self.CURRENT)
        self.assertTrue(f.target_entry.data["keep"])
        self.assert_only_selected(f.hass.session, self.CURRENT)

    async def test_reauth_missing_profile_mapping_preserves_existing_entry(self):
        profile = api.cardata.Profile(self.CURRENT, "Synthetic", None, "synthetic-container", True).storage()
        f, r = await self.authorize(self.mappings(self.OLD_BIKE), reauth_profile=profile)
        self.assertEqual(r["reason"], "vehicle_changed")
        self.assertEqual(f.target_entry.data["cardata_profile"], profile)
        self.assertEqual(f.target_entry.data["token"]["refresh_token"], OLD["refresh_token"])
        self.assertFalse(any("/basicData" in call[1] for call in f.hass.session.calls))


class LocalizationAndDiagnosticsTests(TestCase):
    def test_all_languages_complete_and_placeholders_match(self):
        import string
        root=Path("custom_components/bmw_motorrad_connectedride")
        def flatten(value, prefix=""):
            if isinstance(value,dict):
                return {k:v for key,item in value.items() for k,v in flatten(item,prefix+"."+key).items()}
            return {prefix:value}
        source=json.loads((root/"strings.json").read_text())
        self.assertEqual(source,json.loads((root/"translations/en.json").read_text()))
        english=flatten(source)
        for lang in ("nl","de","fr","es","en"):
            translated=flatten(json.loads((root/"translations"/f"{lang}.json").read_text()))
            self.assertEqual(english.keys(),translated.keys(),lang)
            for key, text in english.items():
                fields=lambda t: {field for _,field,_,_ in string.Formatter().parse(t) if field}
                self.assertEqual(fields(text),fields(translated[key]),(lang,key))
                self.assertTrue(translated[key].strip(),(lang,key))

    def test_entity_translation_keys_wired(self):
        import ast
        root=Path("custom_components/bmw_motorrad_connectedride")
        strings=json.loads((root/"strings.json").read_text())
        for domain in ("sensor","binary_sensor"):
            tree=ast.parse((root/f"{domain}.py").read_text())
            keys=set()
            for call in (n for n in ast.walk(tree) if isinstance(n,ast.Call)):
                kw={k.arg:k.value for k in call.keywords}
                if "key" in kw and "translation_key" in kw:
                    key=ast.literal_eval(kw["key"])
                    self.assertEqual(key,ast.literal_eval(kw["translation_key"]))
                    self.assertNotIn("name",kw)
                    keys.add(key)
            self.assertEqual(keys,set(strings["entity"][domain]))
        self.assertIn('_attr_translation_key = "tracker"',(root/"device_tracker.py").read_text())

    def test_safe_report_unknown_and_missing_units_no_leaks(self):
        c=api.cardata
        p=c.Profile("WB10A123456789012","Test",None,"private-container")
        data={
            c.DISTANCE:{"value":"12000","unit":"km","timestamp":"2026-10-25T10:00:00Z"},
            c.FUEL:{"value":"secret-value","unit":"secret-unit","timestamp":"2026-12-01T10:00:00Z"},
            c.LAT:{"value":None,"unit":"degrees"},
            c.VOLTAGE:"unexpected",
            "secret-key":{"value":"secret-value"},
        }
        bike=c.parse(p,data)
        report=c.descriptor_report(data,bike)
        self.assertEqual(report["returned"],4)
        self.assertEqual(report["unknown_count"],1)
        self.assertEqual(report["total_mileage_km"],"valid:km")
        self.assertEqual(report["fuel_level"],"unmapped:other")
        self.assertEqual(report["latitude"],"empty:degrees")
        self.assertEqual(report["battery_voltage"],"invalid_shape")
        self.assertEqual(report["longitude"],"absent")
        self.assertEqual(bike.data_timestamp.isoformat(),"2026-10-25T10:00:00+00:00")
        for private in ("secret-key","secret-value","secret-unit","12000",p.vin,p.container_id):
            self.assertNotIn(private,repr(report))
        self.assertNotIn(p.vin,repr(bike))

    def test_deprecated_ha_calls_removed(self):
        root=Path("custom_components/bmw_motorrad_connectedride")
        self.assertNotIn("registry.async_get_device(",(root/"__init__.py").read_text())
        self.assertIn("from homeassistant.components.device_tracker import TrackerEntity",(root/"device_tracker.py").read_text())


class CloudSyncProbeTests(IsolatedAsyncioTestCase):
    VIN = "WB10A123456789012"

    def make_client(self, *responses):
        c = client(Session(*responses))
        c._auth_host = api.DEFAULT_AUTH_HOST
        return c

    def profile(self):
        return api.cardata.Profile(self.VIN, "Test", None, "private-container")

    async def test_success_only_safe_summary_and_no_writes(self):
        import hashlib
        digest = hashlib.sha256(self.VIN.encode()).hexdigest()
        c = self.make_client((200, {"items": [{"hashedLongVin": digest, "fuelLevel": 40,
            "tirePressureFront": 2.4, "lastConnectedLat": 52.123456, "unknownPrivateKey": "private-value"}]}),
            (200, {"recordedTracks": [{"bikeId": digest, "rideDistance": 1000, "title": "private-title"}]}))
        r = await c.async_probe_cloudsync(self.profile())
        self.assertEqual(r["result"], "bike_schema_confirmed")
        self.assertEqual(r["fields"]["fuelLevel"], "present")
        self.assertEqual(r["matched_tracks"], 1)
        self.assertEqual(r["track_fields"], ["rideDistance"])
        self.assertEqual([x[0] for x in c._session.calls], ["GET", "GET"])
        for method,url,kw in c._session.calls:
            self.assertTrue(url.startswith(api.cloudsync.HOST + "/"))
            self.assertFalse(kw["allow_redirects"])
            self.assertTrue(kw["ssl"])
        for secret in (self.VIN, digest, "private-value", "private-title", "52.123456", "unknownPrivateKey", "old-access"):
            self.assertNotIn(secret, repr(r))

    async def test_access_denial_not_retried(self):
        for status in (401, 403, 429):
            c = self.make_client((status, {"unknown": "private"}))
            r = await c.async_probe_cloudsync(self.profile())
            self.assertEqual(r["bikes_http"], status)
            self.assertEqual(len(c._session.calls), 1)

    async def test_no_match_does_not_fetch_rides(self):
        c = self.make_client((200, {"bikes": [{"vin": "different"}]}))
        r = await c.async_probe_cloudsync(self.profile())
        self.assertEqual(r["result"], "identity_not_confirmed")
        self.assertEqual(len(c._session.calls), 1)

    async def test_expired_token_no_requests(self):
        c = self.make_client()
        c.token.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        r = await c.async_probe_cloudsync(self.profile())
        self.assertEqual(r["result"], "no_current_token")
        self.assertEqual(len(c._session.calls), 0)

    async def test_untrusted_auth_host_no_requests(self):
        c = client(Session())
        r = await c.async_probe_cloudsync(self.profile())
        self.assertEqual(r["result"], "unsupported_profile")
        self.assertEqual(len(c._session.calls), 0)


class CloudSyncRuntimeTests(IsolatedAsyncioTestCase):
    VIN = CloudSyncProbeTests.VIN
    make_client = CloudSyncProbeTests.make_client
    profile = CloudSyncProbeTests.profile

    async def test_cloudsync_primary_and_identity_preserved(self):
        p = api.cardata.Profile(self.VIN, "Existing name", "0M21", "private-container")
        c = self.make_client((200, {"items": [{"vin": self.VIN, "name": "other name",
             "totalMileage": 12345000, "fuelLevel": 42, "energyLevel": 99,
             "trip1": 201000, "tirePressureFront": 2.4, "tirePressureRear": 2.9,
             "totalConnectedDuration": 3600, "totalConnectedDistance": 125000,
             "lastConnectedTime": 1700000000, "lastActivatedTime": 0,
             "lastConnectedLat": 51.0, "lastConnectedLon": 4.0, "color": "P0TEST"}]}), (403, {}))
        e = types.SimpleNamespace(data={**BASE, "cardata_profile": p.storage()}, options={})
        co = coordinator.BMWMotorradCoordinator(None,e,c)
        bike = (await co._async_update_data())[self.VIN]
        self.assertEqual((bike.name, bike.source, bike.total_mileage_km), ("Existing name", "CloudSync", 12345))
        self.assertEqual((bike.fuel_level, bike.energy_level, bike.trip1_km), (42, None, 201))
        self.assertEqual((bike.total_connected_duration_s, bike.total_connected_distance_km), (3600, 125))
        self.assertEqual((bike.tire_pressure_front_bar, bike.tire_pressure_rear_bar), (2.4, 2.9))
        self.assertEqual((bike.latitude, bike.longitude), (51, 4))
        self.assertIsNone(bike.data_timestamp)
        self.assertIsNone(bike.last_activated_time)
        self.assertEqual(bike.last_connected_time.timestamp(), 1700000000)
        self.assertEqual(bike.raw, {})
        self.assertEqual(len(c._session.calls), 2)

    async def test_reject_duplicate_and_unmatched(self):
        for rows in ([{"vin": "other", "fuelLevel": 80}], [{"vin": self.VIN}]*2):
            c = self.make_client((200, {"items": rows}))
            with self.assertRaises(api.BMWMotorradApiError):
                await c.async_get_cloudsync_bike(self.profile())
            self.assertEqual(len(c._session.calls), 1)

    def test_electric_and_bad_values(self):
        p = api.cardata.Profile(self.VIN, "Test", "0C51", "private-container")
        b = api.cloudsync.parse(p, {"energyLevel": 80, "fuelLevel": 80,
            "remainingRangeElectric": 110000, "chargingTimeEstimationElectric": 45,
            "lastConnectedTime": 10**30, "lastConnectedLat": 92, "lastConnectedLon": 4,
            "tirePressureFront": True, "totalMileage": -1, "color": "../../private"})
        self.assertEqual((b.energy_level, b.fuel_level, b.remaining_range_electric_km, b.charging_time_min), (80,None,110,45))
        for value in (b.last_connected_time, b.latitude, b.longitude, b.tire_pressure_front_bar, b.total_mileage_km, b.color):
            self.assertIsNone(value)

    def test_catalogue_exact_match_and_photo_assets(self):
        catalog = importlib.import_module(PKG + ".motorcycles")
        self.assertEqual(catalog.lookup("0m21").name, "R 1300 GS")
        self.assertTrue(catalog.lookup("0C51").electric)
        self.assertIsNone(catalog.lookup("0M21-extra"))
        for model in set(catalog.MODELS.values()):
            if model.photo:
                self.assertTrue(model.author and model.license)
                photo = Path("custom_components/bmw_motorrad_connectedride/images") / model.photo
                self.assertTrue(photo.read_bytes().startswith(b"\xff\xd8"))


class FreshnessTests(TestCase):
    def setUp(self):
        self.p = api.cardata.Profile("WB10A123456789012", "Test", "0M21", "private-container")
        self.f = importlib.import_module(PKG + ".freshness")

    def cloud(self, **kw):
        return api.cloudsync.parse(self.p, {"lastConnectedTime": 1700000000,
            "fuelLevel": 81, "totalMileage": 10000000, "remainingRange": 244000,
            "lastConnectedLat": 51.0, "lastConnectedLon": 4.0, **kw})

    def card(self, **kw):
        return api.cardata.parse(self.p, {
            api.cardata.DISTANCE: {"value": "11000", "unit": "km", "timestamp": "2024-01-02T00:00:00Z"},
            api.cardata.RANGE: {"value": "144", "unit": "km", "timestamp": "2024-01-02T00:00:00Z"},
            **kw})

    def test_select_individual_fields(self):
        b = self.f.merge(self.cloud(), self.card())
        self.assertEqual((b.total_mileage_km, b.remaining_range_km, b.fuel_level), (11000,144,81))
        self.assertEqual(b.source, "CloudSync + CarData")
        self.assertEqual(b.field_sources["fuel_level"], "CloudSync")
        self.assertEqual(b.field_sources["remaining_range_km"], "CarData")
        self.assertEqual(self.f.metadata(b, "fuel_level")["timestamp_kind"], "bluetooth_connection")
        self.assertEqual(self.f.metadata(b, "fuel_level")["freshness"], "stale")
        self.assertEqual(self.f.metadata(b, "remaining_range_km")["timestamp_kind"], "measurement")

    def test_later_bluetooth_only_hint_not_api_measurement(self):
        b = self.f.merge(self.cloud(lastConnectedTime=1730000000), self.card())
        self.assertEqual(b.remaining_range_km, 244)
        self.assertEqual(b.total_mileage_km, 11000)
        self.assertNotIn("remaining_range_km", b.field_times)
        self.assertEqual(self.f.metadata(b, "remaining_range_km")["timestamp_kind"], "bluetooth_connection")

    def test_location_pair_and_staleness(self):
        b = self.f.merge(self.cloud(), self.card(**{
            api.cardata.LAT: {"value": "53", "unit": "deg", "timestamp": "2024-01-02T00:00:00Z"},
            api.cardata.LON: {"value": "5", "unit": "deg", "timestamp": "2024-01-02T00:00:00Z"}}))
        self.assertEqual((b.latitude,b.longitude),(53,5))
        self.assertEqual(self.f.metadata(b, "location")["freshness"], "stale")
        b = self.f.merge(self.cloud(), self.card(**{
            api.cardata.LAT: {"value": "53", "unit": "deg", "timestamp": "2024-01-02T00:00:00Z"}}))
        self.assertEqual((b.latitude,b.longitude),(51,4))

    def test_location_diagnostic_distinguishes_stale_and_recent(self):
        b = self.f.merge(self.cloud(), self.card(**{
            api.cardata.LAT: {"value": "53", "unit": "deg", "timestamp": "2024-01-02T00:00:00Z"},
            api.cardata.LON: {"value": "5", "unit": "deg", "timestamp": "2024-01-02T00:00:00Z"}}))
        poll_status = {"cardata": "success", "cloudsync": "success"}
        state, attrs = self.f.location_diagnostic(b, poll_status, True,
            now=datetime(2024, 1, 2, 1, tzinfo=UTC))
        self.assertEqual(state, "recent")
        self.assertEqual(attrs["selected_source"], "CarData")
        self.assertEqual(attrs["cardata_reference"], "matched")
        self.assertEqual(attrs["cloudsync_reference"], "connection_hint")
        self.assertEqual(self.f.location_state(b, datetime(2024, 1, 4, tzinfo=UTC)), "stale")
        self.assertNotIn("53", json.dumps(attrs))
        self.assertNotIn(self.p.vin, json.dumps(attrs))

    def test_location_diagnostic_cloud_connection_is_not_measurement(self):
        b = self.cloud()
        state, attrs = self.f.location_diagnostic(b, {"cloudsync": "success"}, True,
            now=datetime.fromtimestamp(1700000000 + 60, UTC))
        self.assertEqual(state, "recent_connection_unverified")
        self.assertEqual(attrs["cloudsync_pair"], "complete")
        self.assertEqual(attrs["cloudsync_latitude_field"], "valid")
        self.assertEqual(attrs["cardata_pair"], "not_observed")

    def test_location_diagnostic_mismatched_and_missing_timestamps(self):
        lat = {"value": 20, "unit": "deg", "timestamp": "2024-01-02T00:00:00Z"}
        for lon, expected in [
            ({"value": 30, "unit": "deg", "timestamp": "2024-01-02T00:00:01Z"}, "mismatched"),
            ({"value": 30, "unit": "deg"}, "missing_or_invalid"),
        ]:
            b = self.card(**{api.cardata.LAT:lat, api.cardata.LON:lon})
            state, attrs = self.f.location_diagnostic(b, {"cardata": "success"}, True)
            self.assertEqual(state, "timestamp_unverified")
            self.assertEqual(attrs["cardata_reference"], expected)
            self.assertNotIn("location", b.field_times)

    def test_location_diagnostic_incomplete_units_and_privacy(self):
        b = self.card(**{api.cardata.LAT: {"value": 20, "unit": "deg"},
                        api.cardata.LON: {"value": "private-coordinate", "unit": "private-unit"}})
        state, attrs = self.f.location_diagnostic(b, {"cardata": "success"}, True)
        self.assertEqual(state, "no_coordinates")
        self.assertEqual(attrs["cardata_pair"], "incomplete")
        self.assertEqual(attrs["cardata_longitude_field"], "unsupported_unit")
        self.assertNotIn("private", json.dumps(attrs))
        self.assertIsNone(b.latitude)
        self.assertIsNone(b.longitude)
        for item, expected in [({"value": 10}, "missing_unit"), ({"value": None}, "empty"),
                               ({"value": 181, "unit": "deg"}, "invalid"), ("bad", "invalid_shape")]:
            bike = self.card(**{api.cardata.LON:item})
            self.assertEqual(bike.location_checks["CarData"]["longitude_field"], expected)

    def test_location_zero_pairs_rejected_for_both_sources(self):
        for bike, source in (
            (self.cloud(lastConnectedLat=0, lastConnectedLon=0), "CloudSync"),
            (self.card(**{api.cardata.LAT:{"value":0,"unit":"deg"},
                          api.cardata.LON:{"value":0,"unit":"deg"}}), "CarData"),
        ):
            self.assertIsNone(bike.latitude)
            self.assertIsNone(bike.longitude)
            self.assertEqual(bike.location_checks[source]["pair"], "zero_pair")
            self.assertEqual(self.f.location_state(bike), "no_coordinates")
        # An individual zero degree is a valid coordinate, not a null sentinel.
        b = self.cloud(lastConnectedLat=0, lastConnectedLon=10)
        self.assertEqual(b.latitude, 0)
        self.assertEqual(b.location_checks["CloudSync"]["pair"], "complete")

    def test_location_diagnostic_never_combines_partial_cross_source_coordinates(self):
        b = self.f.merge(self.cloud(lastConnectedLon=None), self.card(**{
            api.cardata.LON: {"value": 5, "unit": "deg"}}))
        state, attrs = self.f.location_diagnostic(b, {"cardata": "success", "cloudsync": "success"}, True)
        self.assertEqual(state, "no_coordinates")
        self.assertEqual(attrs["cloudsync_pair"], "incomplete")
        self.assertEqual(attrs["cardata_pair"], "incomplete")
        self.assertNotIn("selected_source", attrs)

    def test_location_diagnostic_offline_does_not_report_old_snapshot_as_current(self):
        b = self.cloud()
        state, attrs = self.f.location_diagnostic(b, {"cloudsync": "failed", "cardata": "quota_blocked"}, False)
        self.assertEqual(state, "source_unavailable")
        self.assertFalse(attrs["snapshot_current"])
        self.assertEqual(attrs["cloudsync_pair"], "not_observed")
        self.assertEqual(attrs["cardata_last_poll"], "quota_blocked")
        self.assertNotIn("selected_source", attrs)

    def test_location_diagnostic_cloud_missing_reference(self):
        b = self.cloud(lastConnectedTime=None)
        state, attrs = self.f.location_diagnostic(b, {"cloudsync": "success"}, True)
        self.assertEqual(state, "timestamp_unverified")
        self.assertEqual(attrs["cloudsync_reference"], "missing_or_invalid")

    def test_location_checks_are_independent_copies_when_merging(self):
        cloud, card = self.cloud(), self.card()
        for b in (self.f.merge(cloud, card), self.f.merge(cloud, None)):
            b.location_checks["CloudSync"]["pair"] = "changed"
        self.assertEqual(cloud.location_checks["CloudSync"]["pair"], "complete")

    def test_persistent_guard_and_record_timestamp_not_measurement(self):
        b = self.cloud(_lastChangedAt=1730000000000)
        self.assertEqual(b.cloudsync_record_changed.timestamp(),1730000000)
        self.assertIsNone(b.data_timestamp)
        self.assertEqual(self.f.guard_odometer(b, 11000),11000)
        self.assertIsNone(b.total_mileage_km)
        self.assertTrue(b.odometer_regression)

    def test_mismatched_identity(self):
        c = self.card()
        c.bike_id = "other"
        with self.assertRaises(ValueError):
            self.f.merge(self.cloud(),c)


class RefreshRuntimeTests(IsolatedAsyncioTestCase):
    async def test_manual_refresh_does_not_repeat_cardata_within_hour(self):
        p = api.cardata.Profile(CloudSyncProbeTests.VIN, "Test", "0M21", "private-container")
        response = (200, {"items": [{"vin":p.vin, "fuelLevel": 42,"totalMileage":10000000}]})
        card = (200, {"telematicData":{api.cardata.DISTANCE:{"value":"11000","unit":"km"}}})
        c = CloudSyncProbeTests.make_client(self, response, card, response)
        e = types.SimpleNamespace(data={**BASE,"cardata_profile":p.storage()},options={})
        co = coordinator.BMWMotorradCoordinator(None,e,c)
        saved=[]
        co.persist_odometer=saved.append
        first = (await co._async_update_data())[p.vin]
        self.assertEqual(first.total_mileage_km,11000)
        second = (await co._async_update_data())[p.vin]
        self.assertEqual(second.total_mileage_km,11000)
        self.assertEqual(len(c._session.calls),3)
        self.assertEqual(saved,[11000])
        self.assertFalse(await co.async_force_refresh())


class CapabilitiesTests(IsolatedAsyncioTestCase):
    def make_client(self, *responses):
        c = client(Session(*responses))
        c._auth_host = api.DEFAULT_AUTH_HOST
        return c

    def profile(self):
        return api.cardata.Profile("WB10A123456789012", "Test", "0M21", "private-container")

    def container(self):
        return {"containerId": "private-container", "state": "ACTIVE",
                "technicalDescriptors": [api.cardata.DISTANCE, "private-unknown-key"],
                "name": "private-name"}

    async def test_three_reads_only_and_safe_summary(self):
        c = self.make_client((200, self.container()), (404, {"exveErrorId":"CU-126","exveErrorMsg":"private"}))
        c._probe_vehicle_image = AsyncMock(return_value=(200, "png_signature_confirmed"))
        r = await c.async_probe_cardata_capabilities(self.profile())
        self.assertEqual((r["requests"],r["result"],r["descriptor_count"]), (3,"complete",2))
        self.assertEqual(r["known_descriptors"],["total_mileage_km"])
        self.assertEqual(r["other_descriptor_count"],1)
        self.assertEqual(r["image_format"],"png_signature_confirmed")
        self.assertEqual([x[0] for x in c._session.calls],["GET","GET"])
        for secret in ("private", self.profile().vin, "old-access"):
            self.assertNotIn(secret, repr(r))
        self.assertEqual((await c.async_probe_cardata_capabilities(self.profile()))["result"],"cooldown")

    async def test_stop_on_quota_or_identity_mismatch(self):
        c = self.make_client((200, self.container()), (429, {"exveErrorId":"CU-429"}))
        c._probe_vehicle_image = AsyncMock()
        r = await c.async_probe_cardata_capabilities(self.profile())
        self.assertEqual(r["result"],"authorization_or_quota")
        c._probe_vehicle_image.assert_not_awaited()
        c = self.make_client((200, {**self.container(),"containerId":"other"}))
        self.assertEqual((await c.async_probe_cardata_capabilities(self.profile()))["result"],"unexpected_container")
        self.assertEqual(len(c._session.calls),1)

    async def test_no_expired_token_or_injected_path(self):
        c = self.make_client()
        c.token.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        self.assertEqual((await c.async_probe_cardata_capabilities(self.profile()))["result"],"no_current_token")
        p = self.profile()
        p.container_id = "../private"
        self.assertEqual((await c.async_probe_cardata_capabilities(p))["result"],"invalid_profile")
        self.assertEqual(c._session.calls,[])

    async def test_binary_image_request_and_bounded_format(self):
        class Binary:
            status = 200
            headers = {"Content-Type": "image/png"}
            def __init__(self):
                self.content = self
            async def __aenter__(self):
                return self
            async def __aexit__(self, *args):
                return False
            async def iter_chunked(self, size):
                yield b"\x89PNG\r\n\x1a\n"
                yield b"synthetic"
        c = self.make_client()
        c._session.request = Mock(return_value=Binary())
        status, kind = await c._probe_vehicle_image(self.profile().vin,"synthetic-access")
        self.assertEqual((status,kind),(200,"png_signature_confirmed"))
        self.assertEqual(c.usage()["requests"],1)
        self.assertIsNone(c.poll_http_status["cardata"])
        kw = c._session.request.call_args.kwargs
        self.assertFalse(kw["allow_redirects"])
        self.assertTrue(kw["ssl"])
        self.assertIn("image/png",kw["headers"]["Accept"])
        self.assertEqual(kw["headers"]["x-version"],"v1")

    async def test_quota_blocks_further_cardata_until_midnight(self):
        c = self.make_client((429, {"exveErrorId":"CU-429"}), (200, {}))
        self.assertEqual((await c._request("GET", api._CARDATA_HOST+"/customers/containers", cardata=True))[0],429)
        with self.assertRaises(api.BMWMotorradApiError):
            await c._request("GET", api._CARDATA_HOST+"/customers/containers", cardata=True)
        self.assertEqual(len(c._session.calls),1)
        c._cardata_quota_day = datetime.now(UTC).date() - timedelta(days=1)
        self.assertEqual((await c._request("GET", api._CARDATA_HOST+"/customers/containers", cardata=True))[0],200)

    async def test_image_validate_and_cache(self):
        from PIL import Image
        from io import BytesIO
        buf = BytesIO()
        Image.new("RGB",(2,2)).save(buf,format="PNG")
        payload = buf.getvalue()
        c = self.make_client()
        c._request_vehicle_image = AsyncMock(return_value=(200,"png_signature_confirmed",("image/png",payload)))
        image = await c.async_get_vehicle_image(self.profile())
        self.assertEqual(image[:2],("image/png",payload))
        self.assertEqual(await c.async_get_vehicle_image(self.profile()),image)
        c._request_vehicle_image.assert_awaited_once()
        self.assertFalse(c._valid_image("image/png",payload[:20]))
        self.assertFalse(c._valid_image("image/jpeg",payload))

    async def test_tyre_slot_summary_no_values(self):
        c = self.make_client((200,self.container()),(200, {
            "passengerCar":{"mountedTyres":{"frontLeft":{"tyreWear":{"value":"private"}}, "rearRight":{}}},
            "errors":[{"value":"private"}]}))
        c._probe_vehicle_image = AsyncMock(return_value=(200,"png_signature_confirmed"))
        r = await c.async_probe_cardata_capabilities(self.profile())
        self.assertEqual(r["mounted_tyre_slots"],["frontLeft"])
        self.assertEqual(r["tyre_error_count"],1)
        self.assertNotIn("private",repr(r))

    def test_explicit_embedded_units_and_missing_unit(self):
        c = api.cardata
        p = self.profile()
        data = {c.FUEL_L: {"value": "7.5 L", "unit": ""},
                c.SERVICE: {"value": "100 mi"},
                c.FUEL: {"value": "INVALID", "unit": "percent"},
                c.FRONT_LEFT: {"value": "-NA-", "unit": "kPa"}}
        bike = c.parse(p, data)
        self.assertEqual(bike.fuel_liters, 7.5)
        self.assertAlmostEqual(bike.next_service_remaining_distance_km, 160.9344)
        self.assertIsNone(bike.fuel_level)
        self.assertIsNone(bike.tire_pressure_front_left_bar)
        r = c.descriptor_report(data, bike)
        self.assertEqual(r["details"]["fuel_liters"]["unit_source"], "embedded")
        self.assertEqual(r["details"]["fuel_level"]["value_kind"], "placeholder")
        self.assertEqual(r["details"]["tire_pressure_front_left_bar"]["value_kind"], "placeholder")
        for raw in ("7.5", "DIRECT_7.5", "7.5 gal", "7.5 private"):
            data[c.FUEL_L] = {"value": raw}
            self.assertIsNone(c.parse(p, data).fuel_liters)
        data[c.FUEL_L] = {"value":"7.5 L","unit":"private"}
        self.assertIsNone(c.parse(p,data).fuel_liters)

    def test_tyre_templates_and_real_value_kinds(self):
        from custom_components.bmw_motorrad_connectedride.tyres import summarize
        r = summarize({"passengerCar":{"mountedTyres":{
            "frontLeft":{"label":"private", "dimension":{"label":"private","value":None},
                         "tyreWear":{"value":"-NA-", "dueMileage":0,"unit":"private"}},
            "rearRight":{"tread":{"manufacturer":"private"},"unknown":"private"},
            "private": {"data":"private"}}}, "errors":[{"id":"private"}]})
        self.assertEqual(r["mounted_tyre_slots"],["frontLeft","rearRight"])
        self.assertEqual(r["tyre_details"]["frontLeft"]["dimension"],{"value":"null"})
        self.assertEqual(r["tyre_details"]["frontLeft"]["tyreWear"]["value"],"placeholder")
        self.assertEqual(r["tyre_details"]["frontLeft"]["tyreWear"]["dueMileage"],"number")
        self.assertEqual(r["tyre_details"]["rearRight"],{"tread":{"manufacturer":"text"}})
        self.assertNotIn("private",repr(r))
        self.assertEqual(summarize(None)["tyre_details"],{})

class RuntimeDiagnosticsTests(IsolatedAsyncioTestCase):
    async def test_daily_counter_and_quota_survive_restart(self):
        c = CapabilitiesTests.make_client(self, (200, {}), (429, {}))
        stored = []
        c.persist_usage = stored.append
        url = api._CARDATA_HOST + "/customers/containers"
        await c._request("GET", url, cardata=True)
        await c._request("GET", url, cardata=True)
        self.assertEqual(stored[-1]["requests"], 2)
        self.assertTrue(stored[-1]["quota_blocked"])
        restarted = CapabilitiesTests.make_client(self)
        restarted.restore_usage(stored[-1])
        with self.assertRaises(api.BMWMotorradApiError):
            await restarted._request("GET", url, cardata=True)
        self.assertEqual(restarted.usage()["requests"], 2)
        self.assertEqual(restarted._session.calls, [])
        next_day = CapabilitiesTests.make_client(self, (200, {}))
        next_day.restore_usage({**stored[-1], "day": (datetime.now(UTC).date()-timedelta(days=1)).isoformat()})
        self.assertEqual(next_day.usage()["requests"], 0)
        self.assertFalse(next_day.usage()["quota_blocked"])
        await next_day._request("GET", url, cardata=True)
        self.assertEqual(next_day.usage()["requests"], 1)

    async def test_cloudsync_401_refresh_once(self):
        p = api.cardata.Profile(CloudSyncProbeTests.VIN, "Test", "0M21", "private-container")
        response = (200, {"items": [{"vin":p.vin, "fuelLevel":42}]})
        c = CloudSyncProbeTests.make_client(self, (401, {}), (200, NEW), response)
        await c.async_get_cloudsync_bike(p)
        self.assertEqual(len(c._session.calls), 3)
        self.assertEqual(c.refresh_status, "success")
        self.assertEqual(c.http_status["refresh"], 200)
        self.assertEqual(c.http_status["cloudsync"], 200)
        self.assertIsNotNone(c.last_refresh_success)
        self.assertEqual(c.usage()["requests"], 0)

    async def test_refresh_failure_diagnostic(self):
        c = client(Session((400, {})), expired=True)
        with self.assertRaises(api.BMWMotorradAuthError):
            await c.async_get_bikes()
        self.assertEqual(c.refresh_status, "reauth_required")
        self.assertEqual(c.http_status["refresh"],400)
        self.assertIsNone(c.last_refresh_success)

    async def test_odometer_retention_on_quota_and_timestamp_not_advanced(self):
        f = importlib.import_module(PKG+".freshness")
        p = api.cardata.Profile(CloudSyncProbeTests.VIN, "Test", "0M21", "private-container")
        response = (200, {"items": [{"vin":p.vin, "fuelLevel":42,"totalMileage":10000000}]})
        card = (200, {"telematicData":{api.cardata.DISTANCE:{"value":"11000","unit":"km","timestamp":"2026-01-01T10:00:00Z"}}})
        c = CloudSyncProbeTests.make_client(self, response, card, response, (429, {}))
        e = types.SimpleNamespace(data={**BASE,"cardata_profile":p.storage()},options={})
        co = coordinator.BMWMotorradCoordinator(None,e,c)
        first = (await co._async_update_data())[p.vin]
        stamp = f.metadata(first,"total_mileage_km")["source_timestamp"]
        co._cardata_attempt -= 3601
        second = (await co._async_update_data())[p.vin]
        self.assertEqual(second.total_mileage_km,11000)
        self.assertTrue(second.odometer_regression)
        self.assertTrue(second.odometer_retained)
        meta=f.metadata(second,"total_mileage_km")
        self.assertEqual(meta["freshness"],"stale")
        self.assertEqual(meta["source_timestamp"],stamp)
        self.assertIsNone(second.data_timestamp)
        self.assertEqual(co.source_status, {"cloudsync":"success","cardata":"quota_blocked"})
        self.assertEqual(co.source_http["cardata"],429)
        self.assertEqual(c.usage()["requests"],2)


class Beta011Tests(IsolatedAsyncioTestCase):
    VIN = CloudSyncProbeTests.VIN
    make_client = CloudSyncProbeTests.make_client
    profile = CloudSyncProbeTests.profile

    async def test_daily_budget_counts_failed_attempts_and_survives_reload(self):
        c = self.make_client((200, {}), (200, {}))
        c.restore_usage({"day": datetime.now(UTC).date().isoformat(), "requests": 39})
        snapshots = []
        c.persist_usage = snapshots.append
        await c._request("GET", api._CARDATA_HOST + "/customers/containers", cardata=True)
        self.assertEqual(c.usage()["remaining"], 0)
        with self.assertRaises(api.BMWMotorradApiError):
            await c._request("GET", api._CARDATA_HOST + "/customers/containers", cardata=True)
        self.assertEqual(len(c._session.calls), 1)
        restarted = self.make_client()
        restarted.restore_usage(snapshots[-1])
        self.assertEqual(restarted.usage()["remaining"], 0)

    async def test_optional_budget_preserves_ordinary_reads(self):
        c = self.make_client((200, {}), (200, {}))
        c.restore_usage({"day": datetime.now(UTC).date().isoformat(), "requests": 29, "optional_requests": 5})
        url = api._CARDATA_HOST + "/customers/containers"
        await c._request("GET", url, cardata=True, optional=True)
        with self.assertRaises(api.BMWMotorradApiError):
            await c._request("GET", url, cardata=True, optional=True)
        await c._request("GET", url, cardata=True)
        self.assertEqual(c.usage()["optional_requests"], 6)
        self.assertEqual(c.usage()["requests"], 31)

    async def test_pagination_requires_exact_identity_across_pages(self):
        c = self.make_client((200, {"items": [{"vin":"other"}], "nextToken":"opaque"}),
                             (200, {"items": [{"vin":self.VIN,"fuelLevel":42}], "hasMore":False}))
        b = await c.async_get_cloudsync_bike(self.profile())
        self.assertEqual(b.fuel_level,42)
        self.assertEqual(c._session.calls[1][2]["params"], {"limit":200,"nextToken":"opaque"})
        self.assertEqual(c.cloud_pages[api.cloudsync.BIKES_PATH],2)
        self.assertTrue(all(call[1] == api.cloudsync.HOST + api.cloudsync.BIKES_PATH for call in c._session.calls))

    async def test_pagination_rejects_duplicate_vehicle_across_pages(self):
        one = {"vin":self.VIN,"fuelLevel":42}
        c = self.make_client((200, {"items":[one], "nextCursor":"opaque"}),
                             (200, {"items":[one]}))
        with self.assertRaises(api.BMWMotorradApiError):
            await c.async_get_cloudsync_bike(self.profile())

    async def test_cycle_and_unrecognized_next_url_stop(self):
        for page in ({"items": [],"nextToken":"opaque"}, {"items": [],"next":"https://example.invalid"}):
            c = self.make_client((200,page),(200,page))
            with self.assertRaises(api.BMWMotorradApiError):
                await c.async_get_cloudsync_bike(self.profile())
            self.assertLessEqual(len(c._session.calls),2)
            self.assertIn(api.cloudsync.BIKES_PATH,c.cloud_backoff())

    async def test_pagination_cap_and_unconfirmed_full_page(self):
        rows = [(200, {"items": [], "nextToken":f"cursor-{i}"}) for i in range(10)]
        c = self.make_client(*rows)
        with self.assertRaises(api.BMWMotorradApiError):
            await c.async_get_cloudsync_bike(self.profile())
        self.assertEqual(len(c._session.calls), api._CLOUD_PAGE_LIMIT)
        with self.assertRaises(ValueError):
            api.cloudsync.collection_page([{}]*200,("items",),200)

    async def test_backoff_persisted_and_blocks_both_cloud_resources(self):
        c = self.make_client((429,{}))
        saved = []
        c.persist_cloud_backoff = saved.append
        with self.assertRaises(api.BMWMotorradApiError):
            await c.async_get_cloudsync_bike(self.profile())
        self.assertEqual(set(saved[-1]), {api.cloudsync.BIKES_PATH,api.cloudsync.TRACKS_PATH})
        restarted = self.make_client()
        restarted.restore_cloud_backoff(saved[-1])
        with self.assertRaises(api.BMWMotorradApiError):
            await restarted.async_get_cloudsync_journeys(self.profile())
        self.assertEqual(restarted._session.calls,[])

    async def test_retry_after_numeric_and_http_date(self):
        from email.utils import format_datetime
        c = self.make_client()
        path = api.cloudsync.BIKES_PATH
        c._pause_cloud(path, 60, "7200")
        self.assertGreater((c._cloud_retry_at[path]-datetime.now(UTC)).total_seconds(),7190)
        c._pause_cloud(path, 60, format_datetime(datetime.now(UTC)+timedelta(hours=3),usegmt=True))
        self.assertGreater((c._cloud_retry_at[path]-datetime.now(UTC)).total_seconds(),10790)

    async def test_journey_401_does_not_refresh(self):
        c = self.make_client((401,{}))
        with self.assertRaises(api.BMWMotorradApiError):
            await c.async_get_cloudsync_journeys(self.profile())
        self.assertEqual(len(c._session.calls),1)
        self.assertEqual(c._session.calls[0][0],"GET")

    def ride(self, **kw):
        return {"bikeId":self.VIN,"itemId":"synthetic-ride","_version":1,
                "startTimestamp":1700000000000,"endTimestamp":1700003600000,
                "rideDistance":42000,"speedMaxKmh":80,"startLat":51,"endLon":4,
                "title":"private-title",**kw}

    def test_journey_filter_and_no_sensitive_data(self):
        from custom_components.bmw_motorrad_connectedride.journeys import parse_journeys
        rows = parse_journeys([self.ride(), self.ride(bikeId="some-other-bike"),
                               self.ride(itemId="incomplete",recording=True)],self.VIN)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0].distance_km,42)
        self.assertEqual(rows[0].elapsed_seconds,3600)
        self.assertNotIn("private-title",repr(rows))
        self.assertNotIn(self.VIN,repr(rows))

    async def test_archive_survives_restart_and_keeps_old_on_empty_or_failed_save(self):
        from custom_components.bmw_motorrad_connectedride.journeys import JourneyArchive, parse_journeys
        store = types.SimpleNamespace(async_load=AsyncMock(return_value=None),async_save=AsyncMock())
        a = JourneyArchive(store,self.VIN)
        await a.load()
        await a.merge(parse_journeys([self.ride()],self.VIN))
        await a.merge([])
        snapshot = store.async_save.call_args.args[0]
        self.assertEqual(len(snapshot["rides"]),1)
        self.assertNotIn(self.VIN,str(snapshot))
        store.async_load.return_value = snapshot
        restarted = JourneyArchive(store,self.VIN)
        await restarted.load()
        self.assertEqual(restarted.page(0)["rides"][0]["distance_km"],42)
        store.async_save.side_effect = OSError("synthetic storage failure")
        with self.assertRaises(OSError):
            await restarted.merge(parse_journeys([self.ride(_version=2,rideDistance=50000)],self.VIN))
        self.assertEqual(restarted.page(0)["rides"][0]["distance_km"],42)
        other = JourneyArchive(store,"OTHER")
        with self.assertRaises(ValueError):
            await other.load()

    async def test_archive_dedup_and_older_revision(self):
        from custom_components.bmw_motorrad_connectedride.journeys import JourneyArchive, parse_journeys
        store = types.SimpleNamespace(async_load=AsyncMock(return_value=None),async_save=AsyncMock())
        a = JourneyArchive(store,self.VIN)
        await a.load()
        await a.merge(parse_journeys([self.ride(_version=2,rideDistance=50000)],self.VIN))
        await a.merge(parse_journeys([self.ride()],self.VIN))
        self.assertEqual(a.page(0)["count"],1)
        self.assertEqual(a.page(0)["rides"][0]["distance_km"],50)

    async def test_disabled_archive_does_not_read_tracks(self):
        p = self.profile()
        c = self.make_client((200, {"items":[{"vin":p.vin,"fuelLevel":42}]}),
                             (200, {"telematicData":{}}))
        entry = types.SimpleNamespace(data={**BASE,"cardata_profile":p.storage()},options={})
        co = coordinator.BMWMotorradCoordinator(None,entry,c)
        await co._async_update_data()
        self.assertEqual(len(c._session.calls),2)
        self.assertFalse(any(api.cloudsync.TRACKS_PATH in url for _,url,_ in c._session.calls))

    async def test_dedicated_archive_sync_is_bounded_and_keeps_old_when_cloud_fails(self):
        from custom_components.bmw_motorrad_connectedride.journeys import JourneyArchive, parse_journeys
        p = self.profile()
        e = types.SimpleNamespace(data={**BASE,"cardata_profile":p.storage()},options={})
        c = self.make_client()
        co = coordinator.BMWMotorradCoordinator(None,e,c)
        store = types.SimpleNamespace(async_load=AsyncMock(return_value=None),async_save=AsyncMock())
        a = JourneyArchive(store,self.VIN)
        await a.load()
        co.archive = a
        c.async_get_cloudsync_journeys = AsyncMock(return_value=parse_journeys([self.ride()],self.VIN))
        await co._sync_journeys()
        await co._sync_journeys()
        c.async_get_cloudsync_journeys.assert_awaited_once()
        self.assertEqual(a.page(0)["count"],1)
        co._journey_attempt -= 6*3600+1
        a.synced_at -= timedelta(hours=7)
        c.async_get_cloudsync_journeys.side_effect = api.BMWMotorradApiError("synthetic 503")
        await co._sync_journeys()
        self.assertEqual(co.archive_status,"offline")
        self.assertEqual(a.page(0)["count"],1)
        store.async_save.assert_awaited_once()

    async def test_archive_has_bounded_retention_and_admin_page_not_ids(self):
        from custom_components.bmw_motorrad_connectedride.journeys import JourneyArchive, parse_journeys, MAX_RIDES
        store = types.SimpleNamespace(async_load=AsyncMock(return_value=None),async_save=AsyncMock())
        a = JourneyArchive(store,self.VIN)
        await a.load()
        rides = [self.ride(itemId=f"test-{n}",endTimestamp=1700003600000+n*1000) for n in range(MAX_RIDES+10)]
        await a.merge(parse_journeys(rides,self.VIN))
        self.assertEqual(a.page(0)["count"],MAX_RIDES)
        self.assertEqual(len(a.page(0)["rides"]),25)
        self.assertNotIn("key",a.page(0)["rides"][0])
        self.assertNotIn("revision",a.page(0)["rides"][0])

    async def test_archive_conflicting_duplicate_pages_fail_closed(self):
        from custom_components.bmw_motorrad_connectedride.journeys import parse_journeys
        with self.assertRaises(ValueError):
            parse_journeys([self.ride(),self.ride(rideDistance=1234)],self.VIN)

    async def test_optional_archive_storage_error_does_not_break_telemetry(self):
        from custom_components.bmw_motorrad_connectedride.journeys import JourneyArchive, parse_journeys
        p = self.profile()
        c = self.make_client((200, {"items":[{"vin":p.vin,"fuelLevel":42}]}),
                             (200, {"telematicData":{}}))
        entry = types.SimpleNamespace(data={**BASE,"cardata_profile":p.storage()},options={})
        co = coordinator.BMWMotorradCoordinator(None,entry,c)
        store = types.SimpleNamespace(async_load=AsyncMock(return_value=None),
                                      async_save=AsyncMock(side_effect=RuntimeError("storage unavailable")))
        co.archive = JourneyArchive(store, self.VIN)
        await co.archive.load()
        c.async_get_cloudsync_journeys = AsyncMock(return_value=parse_journeys([self.ride()],self.VIN))
        bikes = await co._async_update_data()
        self.assertEqual(bikes[p.vin].fuel_level,42)
        self.assertEqual(co.archive_status,"offline")

    async def test_local_service_admin_only_and_no_cloud_calls(self):
        from custom_components.bmw_motorrad_connectedride.journeys import JourneyArchive, parse_journeys
        handlers = {}
        def register(domain, name, handler, **kwargs):
            handlers[name] = handler
        p = self.profile()
        entry = types.SimpleNamespace(entry_id="test", domain=integration.DOMAIN,
            data={"cardata_profile":p.storage()},options={integration.CONF_JOURNEY_ARCHIVE:True})
        user = types.SimpleNamespace(is_admin=False)
        hass = types.SimpleNamespace(services=types.SimpleNamespace(async_register=register),
            auth=types.SimpleNamespace(async_get_user=AsyncMock(return_value=user)),
            config_entries=types.SimpleNamespace(async_entries=lambda _: [entry], async_get_entry=lambda _: entry))
        await integration.async_setup(hass,{})
        store = types.SimpleNamespace(async_load=AsyncMock(return_value=None),
            async_save=AsyncMock(), async_remove=AsyncMock())
        archive = JourneyArchive(store,self.VIN)
        await archive.load()
        await archive.merge(parse_journeys([self.ride()],self.VIN))
        store.async_load.return_value = store.async_save.call_args.args[0]
        call = types.SimpleNamespace(context=types.SimpleNamespace(user_id="test-user"),data={"config_entry_id":"test","confirm":True})
        with patch.object(integration,"_journey_store",return_value=store):
            with self.assertRaises(RuntimeError):
                await handlers["local_journeys"](call)
            with self.assertRaises(RuntimeError):
                await handlers["clear_journeys"](call)
            user.is_admin = True
            response = await handlers["local_journeys"](call)
            self.assertEqual(response["count"],1)
            self.assertEqual(response["source"],"local_archive")
            with self.assertRaises(RuntimeError):
                await handlers["clear_journeys"](call)
            entry.options = {}
            await handlers["clear_journeys"](call)
            store.async_remove.assert_awaited_once()

    async def test_exact_verified_vehicle_id_used_for_rides_without_exposing_id(self):
        tracks = {"items":[self.ride(bikeId="synthetic-linked-id",engineMaxRpm=6900,speedAverageKmh=40),
                            self.ride(bikeId="synthetic-other-id",itemId="other")]}
        c = self.make_client((200, {"items":[{"vin":self.VIN,"vehicleId":"synthetic-linked-id","fuelLevel":42}]}),
                             (200, tracks))
        await c.async_get_cloudsync_bike(self.profile())
        rides = await c.async_get_cloudsync_journeys(self.profile())
        self.assertEqual(len(rides),1)
        self.assertEqual(rides[0].maximum_engine_rpm,6900)
        self.assertEqual(rides[0].average_speed_kmh,40)
        self.assertNotIn("synthetic-linked-id",repr(rides))

    async def test_shared_vehicle_id_not_used_for_rides(self):
        c = self.make_client((200, {"items":[{"vin":self.VIN,"vehicleId":"shared-id","fuelLevel":42},
                                            {"vin":"OTHER","vehicleId":"shared-id"}]}),
                             (200, {"items":[self.ride(bikeId="shared-id")]}))
        await c.async_get_cloudsync_bike(self.profile())
        self.assertEqual(await c.async_get_cloudsync_journeys(self.profile()),[])

    def test_conflicting_explicit_identity_rejected(self):
        self.assertFalse(api.cloudsync.matches({"vin":self.VIN,"hashedLongVin":"incorrect"},self.VIN))
        self.assertFalse(api.cloudsync.matches({"vin":"OTHER","hashedLongVin":api.hashlib.sha256(self.VIN.encode()).hexdigest()},self.VIN))

    def test_engine_rpm_bounds_and_missing_values_not_inferred(self):
        from custom_components.bmw_motorrad_connectedride.journeys import parse_journeys
        for val in (None,-1,30001,True,"7000"):
            self.assertIsNone(parse_journeys([self.ride(engineMaxRpm=val)],self.VIN)[0].maximum_engine_rpm)

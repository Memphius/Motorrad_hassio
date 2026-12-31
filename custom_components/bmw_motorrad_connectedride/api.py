from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
import hashlib
from io import BytesIO
import logging
import re
from urllib.parse import urlsplit
import secrets
from time import monotonic
from typing import Any, Callable

import aiohttp

from .const import BIKES_ENDPOINT_TMPL, DEFAULT_AUTH_HOST, DEVICE_CODE_ENDPOINT, SCOPES, TOKEN_ENDPOINT
from .models import BikeData
from . import cardata, cloudsync, tyres

_LOGGER = logging.getLogger(__name__)
_TIMEOUT = aiohttp.ClientTimeout(total=30)
_CARDATA_HOST = "https://api-cardata.bmwgroup.com"
_TEST_CONTAINER_NAME = "Home Assistant Motorrad Test"
_TEST_DESCRIPTOR = "vehicle.vehicle.travelledDistance"
# Conservative local safety policy, not BMW's account-wide entitlement.
_CARDATA_DAILY_LIMIT = 40
_CARDATA_OPTIONAL_LIMIT = 6
_CLOUD_PAGE_LIMIT = 8
_CLOUD_PAGE_SIZE = 200
_CLOUD_PATHS = (cloudsync.BIKES_PATH, cloudsync.TRACKS_PATH)



class BMWMotorradApiError(Exception):
    """API or transport failure; safe to display in Home Assistant."""


class BMWMotorradVehicleSelectionRequired(BMWMotorradApiError):
    """Several primary mappings require an explicit local selection."""

    def __init__(self, vins: list[str]) -> None:
        super().__init__("Select a primary mapped vehicle")
        self.vins = tuple(vins)


class BMWMotorradVehicleUnavailable(BMWMotorradApiError):
    """Selected or stored vehicle is not currently a valid primary mapping."""


class BMWMotorradNotMotorcycle(BMWMotorradApiError):
    """Selected mapping is not confirmed as BMW Motorrad."""


class BMWMotorradAuthError(BMWMotorradApiError):
    """Credentials must be renewed."""


class BMWMotorradForbiddenError(BMWMotorradApiError):
    """BMW refused access to the motorcycle endpoint."""


class BMWDeviceCodeError(BMWMotorradAuthError):
    """Device authorization not complete (or expired)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(slots=True)
class DeviceCodeData:
    device_code: str = field(repr=False)
    user_code: str = field(repr=False)
    verification_uri: str = field(repr=False)
    verification_uri_complete: str | None = field(repr=False)
    expires_in: int
    interval: int
    code_verifier: str = field(repr=False)
    code_challenge: str = field(repr=False)


@dataclass(slots=True)
class TokenData:
    access_token: str = field(repr=False)
    refresh_token: str | None = field(repr=False)
    id_token: str | None = field(repr=False)
    expires_at: datetime
    scope: str | None = None
    gcid: str | None = field(default=None, repr=False)

    @classmethod
    def from_token_response(
        cls, data: dict[str, Any], previous: TokenData | None = None
    ) -> TokenData:
        try:
            access = data["access_token"]
            if not isinstance(access, str) or not access:
                raise ValueError
            if "expires_at" in data:
                expires_at = datetime.fromisoformat(data["expires_at"])
                if expires_at.tzinfo is None:
                    expires_at = expires_at.replace(tzinfo=UTC)
            else:
                expires_in = int(data.get("expires_in", 3600))
                if expires_in <= 0:
                    raise ValueError
                # Renew shortly before expiry, even for short-lived tokens.
                expires_at = datetime.now(tz=UTC) + timedelta(
                    seconds=expires_in - min(60, expires_in / 10)
                )
            return cls(
                access_token=access,
                refresh_token=data.get("refresh_token") or (previous.refresh_token if previous else None),
                id_token=data.get("id_token") or (previous.id_token if previous else None),
                expires_at=expires_at,
                scope=data.get("scope") or (previous.scope if previous else None),
                gcid=data.get("gcid") or (previous.gcid if previous else None),
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            raise BMWMotorradApiError("Invalid BMW token response") from None

    def as_storage_dict(self) -> dict[str, Any]:
        return {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at.isoformat(),
            "scope": self.scope,
            "gcid": self.gcid,
        }


class BMWMotorradApiClient:
    """BMW Motorrad / CarData API client."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        client_id: str,
        api_host: str,
        auth_host: str,
        country: str,
        verify_ssl: bool,
        token_updated: Callable[[TokenData], None] | None = None,
    ) -> None:
        # Do not transmit credentials over insecure or redirected connections.
        for host in (api_host, auth_host):
            try:
                url = urlsplit(host)
                valid = url.scheme == "https" and url.hostname and not (
                    url.username or url.password or url.query or url.fragment
                ) and url.path in ("", "/")
            except ValueError:
                valid = False
            if not valid:
                raise BMWMotorradApiError("BMW endpoints must be HTTPS origins")
        if not verify_ssl:
            raise BMWMotorradApiError("BMW requires TLS certificate verification")
        self._session = session
        self._client_id = client_id.strip()
        self._api_host = api_host.rstrip("/")
        self._auth_host = auth_host.rstrip("/")
        self._country = country
        self._verify_ssl = verify_ssl
        self._token: TokenData | None = None
        self._token_updated = token_updated
        self._refresh_lock = asyncio.Lock()
        self._last_cardata_report: dict | None = None
        self._capabilities_attempt: float | None = None
        self._cloud_probe_attempt: float | None = None
        self._cardata_quota_day = None
        self._counter_day = datetime.now(UTC).date()
        self._counter_requests = 0
        self._counter_optional = 0
        self._cloud_retry_at: dict[str, datetime] = {}
        self.cloud_pages: dict[str, int] = {}
        self._verified_journey_ids: dict[str, str] = {}
        self.persist_cloud_backoff = None
        self._cloud_locks = {path: asyncio.Lock() for path in _CLOUD_PATHS}
        self.persist_usage = None
        self.http_status = {"cardata": None, "cloudsync": None, "refresh": None}
        self.poll_http_status = {"cardata": None, "cloudsync": None}
        self.refresh_status = "not_tested"
        self.last_refresh_success = None
        self._image_lock = asyncio.Lock()
        self._image_attempt = None
        self._vehicle_image = None

    def restore_usage(self, data: dict) -> None:
        """Restore only the current UTC day's local request count and 429 guard."""
        if not isinstance(data, dict) or data.get("day") != datetime.now(UTC).date().isoformat():
            return
        count = data.get("requests")
        if type(count) is int and count >= 0:
            self._counter_requests = count
        optional = data.get("optional_requests")
        if type(optional) is int and 0 <= optional <= self._counter_requests:
            self._counter_optional = optional
        if data.get("quota_blocked") is True:
            self._cardata_quota_day = self._counter_day

    def usage(self) -> dict:
        today = datetime.now(UTC).date()
        if self._counter_day != today:
            self._counter_day, self._counter_requests, self._counter_optional = today, 0, 0
        blocked = self._cardata_quota_day == today
        return {"day": today.isoformat(), "requests": self._counter_requests,
                "optional_requests": self._counter_optional,
                "quota_blocked": blocked,
                "local_limit": _CARDATA_DAILY_LIMIT,
                "remaining": 0 if blocked else max(0, _CARDATA_DAILY_LIMIT - self._counter_requests),
                "optional_remaining": 0 if blocked else max(0, min(_CARDATA_OPTIONAL_LIMIT - self._counter_optional,
                                                   30 - self._counter_requests))}

    def _record_cardata_attempt(self, *, optional=False) -> None:
        usage = self.usage()
        if usage["quota_blocked"] or not usage["remaining"]:
            raise BMWMotorradApiError("CarData local quota exhausted until UTC midnight")
        if optional and not usage["optional_remaining"]:
            raise BMWMotorradApiError("CarData optional request budget exhausted")
        self._counter_requests += 1
        self._counter_optional += int(optional)
        if self.persist_usage is not None:
            self.persist_usage(self.usage())

    def _record_response(self, source: str | None, status: int) -> None:
        if source is None:
            return
        self.http_status[source] = status
        if source == "cardata" and status == 429:
            self._cardata_quota_day = datetime.now(UTC).date()
            if self.persist_usage is not None:
                self.persist_usage(self.usage())

    def cloud_backoff(self) -> dict[str, str]:
        now = datetime.now(UTC)
        return {path: stamp.isoformat() for path, stamp in self._cloud_retry_at.items() if stamp > now}

    def restore_cloud_backoff(self, data) -> None:
        if not isinstance(data, dict):
            return
        now = datetime.now(UTC)
        for path in _CLOUD_PATHS:
            try:
                stamp = datetime.fromisoformat(data[path])
                if now < stamp <= now + timedelta(days=7):
                    self._cloud_retry_at[path] = stamp
            except (KeyError, ValueError, TypeError):
                continue

    def _pause_cloud(self, path: str, delay: int, retry_after=None) -> None:
        now = datetime.now(UTC)
        if isinstance(retry_after, str):
            try:
                if retry_after.isdecimal() and len(retry_after) <= 10:
                    delay = max(delay, int(retry_after))
                else:
                    date = parsedate_to_datetime(retry_after)
                    if date.tzinfo is not None:
                        delay = max(delay, int((date - now).total_seconds()))
            except (ValueError, TypeError, OverflowError):
                pass
        until = now + timedelta(seconds=min(delay, 7 * 86400))
        for target in _CLOUD_PATHS if path == "*" else (path,):
            self._cloud_retry_at[target] = max(until, self._cloud_retry_at.get(target, now))
        if self.persist_cloud_backoff:
            self.persist_cloud_backoff(self.cloud_backoff())

    @property
    def token(self) -> TokenData | None:
        return self._token

    def set_token(self, token: TokenData | None) -> None:
        self._token = token

    @staticmethod
    def _generate_code_verifier() -> str:
        return secrets.token_urlsafe(64)

    @staticmethod
    def _generate_code_challenge(verifier: str) -> str:
        digest = hashlib.sha256(verifier.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest).decode("utf-8").rstrip("=")

    async def _request(
        self, method: str, url: str, *, payload: dict | None = None, bearer: str | None = None,
        cardata: bool = False, params: dict | None = None, json_payload: dict | None = None,
        poll_source: str | None = None, optional: bool = False
    ) -> tuple[int, Any]:
        headers = {"Accept": "application/json"}
        kwargs: dict[str, Any] = {}
        if cardata:
            if self._cardata_quota_day == datetime.now(UTC).date():
                raise BMWMotorradApiError("CarData quota exhausted until UTC midnight")
            if not url.startswith(_CARDATA_HOST + "/"):
                raise BMWMotorradApiError("Invalid CarData host")
            headers["x-version"] = "v1"
        if json_payload is not None:
            if not cardata or payload is not None or method != "POST":
                raise BMWMotorradApiError("Invalid CarData JSON request")
            kwargs["json"] = json_payload
        if params is not None:
            kwargs["params"] = params
        if payload is not None:
            headers["Content-Type"] = "application/x-www-form-urlencoded"
            kwargs["data"] = payload
        if bearer is not None:
            headers["Authorization"] = f"Bearer {bearer}"
        source = ("cardata" if cardata else "cloudsync" if url.startswith(cloudsync.HOST + "/")
                  else "refresh" if payload and payload.get("grant_type") == "refresh_token" else None)
        cloud_path = url.removeprefix(cloudsync.HOST) if source == "cloudsync" else None
        if cloud_path in _CLOUD_PATHS and cloud_path in self.cloud_backoff():
            raise BMWMotorradApiError("CloudSync temporarily paused")
        if cardata:
            self._record_cardata_attempt(optional=optional)
        if source:
            self.http_status[source] = None
        try:
            async with self._session.request(
                method, url, headers=headers, ssl=self._verify_ssl,
                timeout=_TIMEOUT, allow_redirects=False, **kwargs,
            ) as resp:
                status = resp.status
                self._record_response(source, status)
                if cloud_path in _CLOUD_PATHS:
                    delay = {403: 3600, 404: 3600, 429: 3600}.get(status, 900 if status >= 500 else 0)
                    if delay:
                        self._pause_cloud("*" if status == 429 else cloud_path, delay,
                                          getattr(resp, "headers", {}).get("Retry-After"))
                if poll_source is not None:
                    self.poll_http_status[poll_source] = status
                try:
                    data = await resp.json(content_type=None)
                except (ValueError, aiohttp.ContentTypeError):
                    if 200 <= status < 300:
                        raise BMWMotorradApiError("BMW returned invalid JSON") from None
                    data = None
                # Never log URLs, token/device-code payloads, response bodies or VINs.
                _LOGGER.debug("BMW API %s status=%s", method, status)
                return status, data
        except (aiohttp.ClientError, asyncio.TimeoutError):
            if cloud_path in _CLOUD_PATHS:
                self._pause_cloud(cloud_path, 900)
            raise BMWMotorradApiError("BMW connection failed or timed out") from None

    @staticmethod
    def _check_oauth(status: int, data: Any, *, device_exchange: bool = False) -> dict:
        if 200 <= status < 300 and isinstance(data, dict):
            return data
        if device_exchange and isinstance(data, dict):
            code = data.get("error")
            if code in ("authorization_pending", "slow_down", "expired_token", "access_denied"):
                raise BMWDeviceCodeError(code)
        if status in (400, 401, 403):
            raise BMWMotorradAuthError(f"BMW authorization rejected (HTTP {status})")
        raise BMWMotorradApiError(f"BMW authorization service failed (HTTP {status})")

    async def async_request_device_code(self) -> DeviceCodeData:
        verifier = self._generate_code_verifier()
        challenge = self._generate_code_challenge(verifier)
        status, data = await self._request("POST", f"{self._auth_host}{DEVICE_CODE_ENDPOINT}", payload={
            "client_id": self._client_id,
            "response_type": "device_code",
            "scope": " ".join(SCOPES),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        })
        data = self._check_oauth(status, data)
        try:
            return DeviceCodeData(
                device_code=data["device_code"], user_code=data["user_code"],
                verification_uri=data["verification_uri"],
                verification_uri_complete=data.get("verification_uri_complete"),
                expires_in=max(1, int(data.get("expires_in", 600))),
                interval=max(1, int(data.get("interval", 5))),
                code_verifier=verifier, code_challenge=challenge,
            )
        except (KeyError, TypeError, ValueError):
            raise BMWMotorradApiError("Invalid BMW device-code response") from None

    async def async_exchange_device_code(self, device_code: str, code_verifier: str) -> TokenData:
        status, data = await self._request("POST", f"{self._auth_host}{TOKEN_ENDPOINT}", payload={
            "client_id": self._client_id,
            "device_code": device_code,
            "code_verifier": code_verifier,
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        })
        self._token = TokenData.from_token_response(self._check_oauth(status, data, device_exchange=True))
        return self._token

    async def async_refresh_token(self, *, stale_token: TokenData | None = None) -> TokenData:
        async with self._refresh_lock:
            previous = self._token
            if previous is None or not previous.refresh_token:
                self.refresh_status = "reauth_required"
                raise BMWMotorradAuthError("No refresh token available")
            # Another caller may already have renewed this token.
            if stale_token is not None and previous is not stale_token:
                return previous
            try:
                status, data = await self._request("POST", f"{self._auth_host}{TOKEN_ENDPOINT}", payload={
                    "client_id": self._client_id,
                    "refresh_token": previous.refresh_token,
                    "grant_type": "refresh_token",
                })
                token = TokenData.from_token_response(self._check_oauth(status, data), previous)
            except BMWMotorradAuthError:
                self.refresh_status = "reauth_required"
                raise
            except BMWMotorradApiError:
                self.refresh_status = "failed"
                raise
            self._token = token
            # Persist the new (possibly rotated) refresh token before the next
            # API call. A failed bike request must not lose a successful renewal.
            if self._token_updated is not None:
                self._token_updated(token)
            self.refresh_status = "success"
            self.last_refresh_success = datetime.now(UTC)
            return token

    async def _ensure_token(self) -> TokenData:
        token = self._token
        if token is None:
            raise BMWMotorradAuthError("Not authenticated")
        if token.expires_at <= datetime.now(tz=UTC):
            return await self.async_refresh_token(stale_token=token)
        return token

    async def async_get_bikes(self) -> list[BikeData]:
        token = await self._ensure_token()
        url = f"{self._api_host}{BIKES_ENDPOINT_TMPL.format(country=self._country)}"
        status, data = await self._request("GET", url, bearer=token.access_token)
        if status == 401:
            token = await self.async_refresh_token(stale_token=token)
            status, data = await self._request("GET", url, bearer=token.access_token)
        if status == 401:
            raise BMWMotorradAuthError("BMW rejected the renewed access token (HTTP 401)")
        if status == 403:
            raise BMWMotorradForbiddenError(
                "BMW motorcycle endpoint denied access (HTTP 403); check ConnectedRide, "
                "CarData API subscription, account and region"
            )
        if not 200 <= status < 300:
            raise BMWMotorradApiError(f"Bike fetch failed (HTTP {status})")
        return self._parse_bikes(data)

    async def _cardata_get(self, path: str, params: dict | None = None) -> Any:
        if self._auth_host != DEFAULT_AUTH_HOST:
            raise BMWMotorradApiError("CarData requires official authorization host")
        token = await self._ensure_token()
        poll_source = "cardata" if path.endswith("/telematicData") else None
        status, data = await self._request("GET", _CARDATA_HOST + path, bearer=token.access_token,
                                           cardata=True, params=params, poll_source=poll_source)
        if status == 401:
            token = await self.async_refresh_token(stale_token=token)
            status, data = await self._request("GET", _CARDATA_HOST + path, bearer=token.access_token,
                                               cardata=True, params=params, poll_source=poll_source)
        if status == 401:
            raise BMWMotorradAuthError("CarData authorization rejected")
        if status != 200:
            raise BMWMotorradApiError(f"CarData read failed (HTTP {status})")
        return data

    async def async_discover_cardata(self, *, vin: str | None = None) -> cardata.Profile:
        mappings = await self._cardata_get("/customers/vehicles/mappings")
        if isinstance(mappings, dict):
            mappings = mappings.get("mappings", mappings.get("vehicleMappings", [mappings]))
        if not isinstance(mappings, list) or not all(isinstance(m, dict) for m in mappings):
            raise BMWMotorradApiError("Invalid CarData mappings")
        primary = list(dict.fromkeys(m["vin"] for m in mappings
            if m.get("mappingType") == "PRIMARY"
            and isinstance(m.get("vin"), str) and re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", m["vin"])))
        if vin is None:
            if not primary:
                raise BMWMotorradVehicleUnavailable("No valid primary mapped vehicle")
            if len(primary) > 1:
                raise BMWMotorradVehicleSelectionRequired(primary)
            vin = primary[0]
        elif not isinstance(vin, str) or vin not in primary:
            # Never query an arbitrary or no-longer-authorized VIN or fall back
            # to a different motorcycle during reauthorization.
            raise BMWMotorradVehicleUnavailable("Selected primary mapping is unavailable")
        basic = await self._cardata_get(f"/customers/vehicles/{vin}/basicData")
        if not isinstance(basic, dict) or re.sub(r"[^a-z0-9]", "", str(basic.get("brand", "")).lower()) not in ("bmwmotorrad", "motorrad"):
            raise BMWMotorradNotMotorcycle("CarData vehicle is not confirmed as Motorrad")
        containers = await self._cardata_get("/customers/containers")
        if not isinstance(containers, dict) or not isinstance(containers.get("containers"), list):
            raise BMWMotorradApiError("Invalid CarData container list")
        records = containers["containers"]
        if not all(isinstance(c, dict) and c.get("state") in ("ACTIVE", "DELETED") for c in records):
            raise BMWMotorradApiError("Invalid CarData container state")
        for name in (cardata.CONTAINER_NAME, cardata.TEST_CONTAINER_NAME):
            matches = [c for c in records if c.get("state") == "ACTIVE" and c.get("name") == name]
            if len(matches) > 1:
                raise BMWMotorradApiError("Ambiguous Home Assistant containers")
            if matches:
                cid = matches[0].get("containerId")
                if not isinstance(cid, str) or not 0 < len(cid) <= 128:
                    raise BMWMotorradApiError("Invalid CarData container")
                break
        else:
            cid, name = None, None
        model = basic.get("modelName")
        model_key = basic.get("modelKey")
        return cardata.Profile(vin, model if isinstance(model, str) and model else "BMW Motorrad",
            model_key if isinstance(model_key, str) else None, cid, name == cardata.CONTAINER_NAME)

    async def async_create_extended_cardata(self, *, vin: str | None = None) -> cardata.Profile:
        """Only called on explicit confirmation, never from periodic updates."""
        profile = await self.async_discover_cardata(vin=vin)
        if profile.extended:
            return profile
        token = await self._ensure_token()
        # Never retry this POST; an uncertain result needs a fresh listing.
        status, created = await self._request("POST", _CARDATA_HOST + "/customers/containers",
            bearer=token.access_token, cardata=True, json_payload={
                "name": cardata.CONTAINER_NAME, "purpose": "Home Assistant motorcycle telemetry",
                "technicalDescriptors": list(cardata.DESCRIPTORS),
            })
        if status != 201 or not isinstance(created, dict) or created.get("state") != "ACTIVE":
            raise BMWMotorradApiError("Extended container not confirmed; check list before retry")
        cid = created.get("containerId")
        if not isinstance(cid, str) or not 0 < len(cid) <= 128:
            raise BMWMotorradApiError("Extended container ID not confirmed; check list")
        profile.container_id, profile.extended = cid, True
        return profile

    async def async_get_cardata_bike(self, profile: cardata.Profile) -> BikeData:
        if not profile.container_id or not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", profile.vin):
            raise BMWMotorradApiError("Invalid stored CarData profile")
        data = await self._cardata_get(f"/customers/vehicles/{profile.vin}/telematicData",
                                       {"containerId": profile.container_id})
        if not isinstance(data, dict) or not isinstance(data.get("telematicData"), dict):
            raise BMWMotorradApiError("Invalid CarData telematics response")
        telematics = data["telematicData"]
        bike = cardata.parse(profile, telematics)
        report = cardata.descriptor_report(telematics, bike)
        if report != self._last_cardata_report:
            # One schema summary at startup and when availability changes.
            _LOGGER.warning("CarData field availability: %s", {k: v for k, v in report.items() if k != "details"})
            for field, detail in report["details"].items():
                _LOGGER.warning("CarData field detail %s: %s", field, detail)
            self._last_cardata_report = report
        return bike

    async def _cloud_collection(self, path: str, keys: tuple[str, ...], *, renew: bool) -> list[dict]:
        """Limit the total duration, not just individual requests."""
        if path not in _CLOUD_PATHS:
            raise BMWMotorradApiError("Unsupported CloudSync resource")
        try:
            async with asyncio.timeout(60):
                async with self._cloud_locks[path]:
                    return await self._cloud_pages(path, keys, renew=renew)
        except TimeoutError:
            self._pause_cloud(path, 900)
            raise BMWMotorradApiError("CloudSync collection timed out") from None

    async def _cloud_pages(self, path, keys, *, renew):
        """Only fixed endpoints and opaque cursor parameters; never follow URLs."""
        if path in self.cloud_backoff():
            raise BMWMotorradApiError("CloudSync temporarily paused")
        self.cloud_pages[path] = 0
        token = await self._ensure_token() if renew else self._token
        if token is None or token.expires_at <= datetime.now(UTC):
            raise BMWMotorradApiError("No current CloudSync token")
        params = {"limit": _CLOUD_PAGE_SIZE}
        seen = set()
        records = []
        retried = False
        for _ in range(_CLOUD_PAGE_LIMIT):
            code, payload = await self._request("GET", cloudsync.HOST + path,
                bearer=token.access_token, params=params,
                poll_source="cloudsync" if path == cloudsync.BIKES_PATH else None)
            if code == 401 and renew and not retried:
                retried = True
                token = await self.async_refresh_token(stale_token=token)
                code, payload = await self._request("GET", cloudsync.HOST + path,
                    bearer=token.access_token, params=params,
                    poll_source="cloudsync" if path == cloudsync.BIKES_PATH else None)
            if code != 200:
                if code == 401:
                    self._pause_cloud(path, 900)
                raise BMWMotorradApiError(f"CloudSync read failed (HTTP {code})")
            try:
                page, cursor = cloudsync.collection_page(payload, keys, _CLOUD_PAGE_SIZE)
            except ValueError:
                self._pause_cloud(path, 900)
                raise BMWMotorradApiError("CloudSync pagination not confirmed") from None
            self.cloud_pages[path] += 1
            records.extend(page)
            if cursor is None:
                return records
            name, value = cursor
            if value in seen:
                break
            seen.add(value)
            params = {"limit": _CLOUD_PAGE_SIZE, name: value}
        self._pause_cloud(path, 900)
        raise BMWMotorradApiError("CloudSync pagination limit or repeated cursor")

    async def async_get_cloudsync_journeys(self, profile: cardata.Profile):
        if self._auth_host != DEFAULT_AUTH_HOST or not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", profile.vin):
            raise BMWMotorradApiError("Unsupported CloudSync profile")
        from .journeys import parse_journeys
        records = await self._cloud_collection(cloudsync.TRACKS_PATH,
            ("items", "recordedTracks", "recordedtracks"), renew=False)
        return parse_journeys(records, profile.vin, self._verified_journey_ids.get(profile.vin))

    async def async_get_cloudsync_bike(self, profile: cardata.Profile) -> BikeData:
        """Read the authorized bike only. No raw fields or location in logs."""
        if self._auth_host != DEFAULT_AUTH_HOST or not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", profile.vin):
            raise BMWMotorradApiError("Unsupported CloudSync profile")
        self._verified_journey_ids.pop(profile.vin, None)
        items = await self._cloud_collection(cloudsync.BIKES_PATH, ("items", "bikes"), renew=True)
        matched = [item for item in (items or []) if cloudsync.matches(item, profile.vin)]
        if len(matched) != 1:
            raise BMWMotorradApiError("CloudSync bike identity not confirmed")
        bike = cloudsync.parse(profile, matched[0])
        if all(value is None for value in (bike.total_mileage_km, bike.fuel_level, bike.energy_level,
                                           bike.remaining_range_km, bike.remaining_range_electric_km,
                                           bike.tire_pressure_front_bar, bike.tire_pressure_rear_bar)):
            raise BMWMotorradApiError("CloudSync returned no usable bike status")
        # A non-VIN vehicleId can identify rides only after a unique bike
        # match across the complete collection, and must not be shared by rows.
        identity = matched[0].get("vehicleId")
        if (isinstance(identity, str) and 1 <= len(identity) <= 128
                and all(c.isascii() and (c.isalnum() or c in "-_") for c in identity)
                and sum(row.get("vehicleId") == identity for row in items) == 1):
            self._verified_journey_ids[profile.vin] = identity
        return bike

    async def async_probe_cloudsync(self, profile: cardata.Profile) -> dict:
        """Explicit diagnostic only; at most two GETs, no fallback on access denial."""
        report = {"bikes_http": "not_tested", "tracks_http": "not_tested", "matched": 0,
                  "requests": 0, "result": "not_tested"}
        if self._auth_host != DEFAULT_AUTH_HOST or not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", profile.vin):
            report["result"] = "unsupported_profile"
            return report
        if self._cloud_probe_attempt is not None and monotonic() - self._cloud_probe_attempt < 900:
            report["result"] = "cooldown"
            return report
        self._cloud_probe_attempt = monotonic()
        try:
            # Do not refresh solely for this experimental source, or send an expired token.
            token = self._token
            if token is None or token.expires_at <= datetime.now(tz=UTC):
                report["result"] = "no_current_token"
                return report
            async def get(path: str):
                report["requests"] += 1
                return await self._request("GET", cloudsync.HOST + path,
                    bearer=token.access_token, params={"limit": 200})
            code, payload = await get(cloudsync.BIKES_PATH)
            report["bikes_http"] = code
            if code != 200:
                report["result"] = "access_denied" if code in (401, 403) else "read_failed"
                return report
            items = cloudsync.records(payload, ("items", "bikes"))
            if items is None:
                report["result"] = "unexpected_schema"
                return report
            matched = [item for item in items if cloudsync.matches(item, profile.vin)]
            report["matched"] = len(matched)
            if len(matched) != 1:
                report["result"] = "identity_not_confirmed"
                return report
            report["fields"] = {key: cloudsync.status(matched[0], key, bounds)
                                for key, bounds in cloudsync.BIKE_FIELDS.items()}
            report["result"] = "bike_schema_confirmed"
            code, payload = await get(cloudsync.TRACKS_PATH)
            report["tracks_http"] = code
            if code == 200:
                tracks = cloudsync.records(payload, ("items", "recordedTracks", "recordedtracks"))
                if tracks is not None:
                    digest = hashlib.sha256(profile.vin.encode("ascii")).hexdigest()
                    own = [item for item in tracks if item.get("bikeId") in (profile.vin, digest)]
                    report["matched_tracks"] = len(own)
                    report["track_fields"] = [key for key in cloudsync.TRACK_FIELDS if any(
                        cloudsync.status(item, key, (-float("inf"), float("inf"))) == "present" for item in own)]
            return report
        except BMWMotorradApiError:
            report["result"] = "transport_or_schema_error"
            return report

    async def _request_vehicle_image(self, vin: str, bearer: str, *, capture=False):
        """Read a bounded binary response, with no image retention in probe mode."""
        if not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", vin):
            raise BMWMotorradApiError("Invalid vehicle identifier")
        if self._cardata_quota_day == datetime.now(UTC).date():
            raise BMWMotorradApiError("CarData quota exhausted until UTC midnight")
        headers = {"Authorization": f"Bearer {bearer}", "x-version": "v1",
                   "Accept": "image/png, image/jpeg, */*;q=0.1"}
        self._record_cardata_attempt(optional=True)
        self.http_status["cardata"] = None
        try:
            async with self._session.request(
                "GET", f"{_CARDATA_HOST}/customers/vehicles/{vin}/image",
                headers=headers, ssl=True, timeout=_TIMEOUT, allow_redirects=False,
            ) as resp:
                self._record_response("cardata", resp.status)
                if resp.status != 200:
                    return resp.status, "not_available", None
                mime = resp.headers.get("Content-Type", "").split(";")[0].strip().lower()
                if mime not in ("image/png", "image/jpeg"):
                    return resp.status, "unexpected_content_type", None
                size = 0
                prefix = bytearray()
                content = bytearray() if capture else None
                async for chunk in resp.content.iter_chunked(16384):
                    size += len(chunk)
                    if size > 5 * 1024 * 1024:
                        return resp.status, "too_large", None
                    if len(prefix) < 8:
                        prefix.extend(chunk[:8-len(prefix)])
                    if content is not None:
                        content.extend(chunk)
                if mime == "image/png" and prefix.startswith(b"\x89PNG\r\n\x1a\n"):
                    kind = "png_signature_confirmed"
                elif mime == "image/jpeg" and prefix.startswith(b"\xff\xd8\xff"):
                    kind = "jpeg_signature_confirmed"
                else:
                    return resp.status, "invalid_signature", None
                return resp.status, kind, (mime, bytes(content)) if content is not None else None
        except (aiohttp.ClientError, asyncio.TimeoutError):
            raise BMWMotorradApiError("BMW image connection failed or timed out") from None

    async def _probe_vehicle_image(self, vin: str, bearer: str) -> tuple[int, str]:
        status, kind, _ = await self._request_vehicle_image(vin, bearer)
        return status, kind

    @staticmethod
    def _valid_image(mime: str, content: bytes) -> bool:
        """Verify format and limit decoded dimensions; never log content."""
        from PIL import Image
        try:
            with Image.open(BytesIO(content)) as img:
                if img.format != {"image/png": "PNG", "image/jpeg": "JPEG"}.get(mime):
                    return False
                if img.width * img.height > 16_000_000 or img.width <= 0 or img.height <= 0:
                    return False
                img.verify()
            with Image.open(BytesIO(content)) as img:
                img.load()
            return True
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
            return False

    async def async_get_vehicle_image(self, profile: cardata.Profile):
        """On-demand official image; at most one attempt per 24h per client."""
        if self._auth_host != DEFAULT_AUTH_HOST or not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", profile.vin):
            return None
        async with self._image_lock:
            if self._image_attempt is not None and monotonic() - self._image_attempt < 86400:
                return self._vehicle_image
            self._image_attempt = monotonic()
            token = self._token
            if token is None or token.expires_at <= datetime.now(UTC):
                return self._vehicle_image
            try:
                status, _, result = await self._request_vehicle_image(profile.vin, token.access_token, capture=True)
                if status == 200 and result and await asyncio.to_thread(self._valid_image, *result):
                    self._vehicle_image = (*result, datetime.now(UTC))
                elif status in (401, 403, 404):
                    self._vehicle_image = None
            except BMWMotorradApiError:
                pass
            return self._vehicle_image

    async def async_probe_cardata_capabilities(self, profile: cardata.Profile) -> dict:
        """One authorized, read-only check of documented endpoints, no raw data."""
        report = {"result": "not_tested", "requests": 0, "container_http": "not_tested",
                  "tyre_http": "not_tested", "image_http": "not_tested"}
        if (self._auth_host != DEFAULT_AUTH_HOST or
                not re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", profile.vin) or
                not isinstance(profile.container_id, str) or
                not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", profile.container_id)):
            report["result"] = "invalid_profile"
            return report
        if self._capabilities_attempt is not None and monotonic() - self._capabilities_attempt < 3600:
            report["result"] = "cooldown"
            return report
        self._capabilities_attempt = monotonic()
        # Do not refresh solely for diagnostics or retry a refusal.
        token = self._token
        if token is None or token.expires_at <= datetime.now(UTC):
            report["result"] = "no_current_token"
            return report

        def error_code(data):
            known = {"CU-100", "CU-101", "CU-102", "CU-103", "CU-104", "CU-105", "CU-120",
                     "CU-121", "CU-126", "CU-400", "CU-401", "CU-402", "CU-429"}
            code = data.get("exveErrorId") if isinstance(data, dict) else None
            return code if isinstance(code, str) and code in known else "not_reported"

        try:
            report["requests"] += 1
            status, data = await self._request("GET", _CARDATA_HOST + f"/customers/containers/{profile.container_id}",
                                               cardata=True, bearer=token.access_token, optional=True)
            report["container_http"] = status
            if status != 200:
                report["container_error"] = error_code(data)
                report["result"] = "container_not_confirmed"
                return report
            if not isinstance(data, dict) or data.get("state") != "ACTIVE" or data.get("containerId") != profile.container_id:
                report["result"] = "unexpected_container"
                return report
            descriptors = data.get("technicalDescriptors")
            if not isinstance(descriptors, list) or not all(isinstance(item, str) for item in descriptors):
                report["result"] = "unexpected_descriptors"
                return report
            configured = set(descriptors)
            report["descriptor_count"] = len(configured)
            report["known_descriptors"] = [cardata.FIELD_MAP[key] for key in cardata.DESCRIPTORS if key in configured]
            report["other_descriptor_count"] = len(configured - set(cardata.DESCRIPTORS))

            report["requests"] += 1
            status, data = await self._request("GET", _CARDATA_HOST + f"/customers/vehicles/{profile.vin}/smartMaintenanceTyreDiagnosis",
                                               cardata=True, bearer=token.access_token, optional=True)
            report["tyre_http"] = status
            if status != 200:
                report["tyre_error"] = error_code(data)
            else:
                report["tyre_schema"] = [key for key in ("passengerCar", "errors") if isinstance(data, dict) and key in data]
                report.update(tyres.summarize(data))
            if status in (401, 429) or report.get("tyre_error") in ("CU-103", "CU-104", "CU-429"):
                report["result"] = "authorization_or_quota"
                return report
            report["requests"] += 1
            status, kind = await self._probe_vehicle_image(profile.vin, token.access_token)
            report["image_http"] = status
            report["image_format"] = kind
            report["result"] = "complete"
            return report
        except BMWMotorradApiError:
            report["result"] = "transport_or_schema_error"
            return report

    async def async_probe_cardata(self, *, create_container: bool = False) -> dict[str, int | str]:
        """Bounded diagnosis; one opt-in container POST, never expose response values."""
        report: dict[str, int | str] = {
            "mapping_http": "not_tested", "mapped": 0, "primary": 0,
            "basic_http": "not_tested", "basic_brand": "not_tested",
            "basic_shape": "not_tested", "basic_known_fields": "not_tested",
            "motorcycles": 0,
            "containers_http": "not_tested", "telematics_http": "not_tested",
            "telematics_fields": 0, "odometer_present": "not_tested",
            "create_http": "not_attempted", "container_created": "no",
            "requests": 0, "result": "not_tested",
        }
        if self._auth_host != DEFAULT_AUTH_HOST:
            report["result"] = "unsupported_auth_host"
            return report
        try:
            token = await self._ensure_token()

            async def get(path: str, params: dict | None = None):
                report["requests"] += 1
                return await self._request("GET", _CARDATA_HOST + path,
                    bearer=token.access_token, cardata=True, params=params)

            status, data = await get("/customers/vehicles/mappings")
            report["mapping_http"] = status
            if status != 200:
                report["result"] = "mapping_failed"
                return report
            if isinstance(data, dict):
                if "vin" in data:
                    data = [data]
                elif "mappings" in data:
                    data = data["mappings"]
                elif "vehicleMappings" in data:
                    data = data["vehicleMappings"]
            if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
                report["result"] = "unexpected_mapping"
                return report
            report["mapped"] = len(data)
            primary = list(dict.fromkeys(item["vin"] for item in data
                if item.get("mappingType") == "PRIMARY"
                and isinstance(item.get("vin"), str)
                and re.fullmatch(r"[A-HJ-NPR-Z0-9]{17}", item["vin"])))
            report["primary"] = len(primary)
            if not primary:
                report["result"] = "no_primary_vehicle"
                return report
            motors = []
            basic_statuses = []
            basic_brands = []
            basic_shapes = []
            basic_fields = []
            for vin in primary[:3]:
                status, basic = await get(f"/customers/vehicles/{vin}/basicData")
                basic_statuses.append(str(status))
                if status == 200:
                    shape = "object" if isinstance(basic, dict) else "array" if isinstance(basic, list) else "other"
                    if isinstance(basic, list) and len(basic) == 1 and isinstance(basic[0], dict):
                        basic = basic[0]
                    if isinstance(basic, dict):
                        for wrapper in ("basicData", "vehicleData", "vehicle"):
                            if isinstance(basic.get(wrapper), dict) and "brand" not in basic:
                                basic = basic[wrapper]
                                shape += ":" + wrapper
                                break
                    brand = basic.get("brand") if isinstance(basic, dict) else None
                    normalized = re.sub(r"[^a-z0-9]", "", brand.lower()) if isinstance(brand, str) else ""
                    # Only emit fixed classifications and known schema keys.
                    category = {"bmwmotorrad": "BMW_MOTORRAD", "motorrad": "MOTORRAD",
                                "bmw": "BMW", "bmwi": "BMWi", "mini": "MINI",
                                "rollsroyce": "ROLLS_ROYCE", "toyotasupra": "TOYOTA_SUPRA"}.get(
                                    normalized, "other" if brand else "missing")
                    fields = ",".join(key for key in ("brand", "series", "modelName", "modelKey", "bodyType", "propulsionType",
                        "manufacturer", "vehicleType") if isinstance(basic, dict) and key in basic) or "none"
                    basic_brands.append(category)
                    basic_shapes.append(shape)
                    basic_fields.append(fields)
                    report["basic_brand"] = ";".join(basic_brands)
                    report["basic_shape"] = ";".join(basic_shapes)
                    report["basic_known_fields"] = ";".join(basic_fields)
                    if category in ("BMW_MOTORRAD", "MOTORRAD"):
                        motors.append(vin)
                if status in (401, 429):
                    report["basic_http"] = ",".join(basic_statuses)
                    report["motorcycles"] = len(motors)
                    report["result"] = "basic_authorization_or_quota"
                    return report
            report["basic_http"] = ",".join(basic_statuses)
            report["motorcycles"] = len(motors)
            if not motors:
                report["result"] = "no_motorcycle_confirmed"
                return report
            # Existing containers are never altered. Creation is opt-in only.
            status, data = await get("/customers/containers")
            report["containers_http"] = status
            if status != 200 or not isinstance(data, dict) or not isinstance(data.get("containers"), list):
                report["result"] = "container_list_failed"
                return report
            active = next((item["containerId"] for item in data["containers"]
                if isinstance(item, dict) and item.get("state") == "ACTIVE"
                and isinstance(item.get("containerId"), str)
                and 0 < len(item["containerId"]) <= 128), None)
            if active is None:
                if not create_container:
                    report["result"] = "no_active_container"
                    return report
                # Fail closed: the test applies only to a single mapped motor.
                if len(data["containers"]) and not all(
                    isinstance(item, dict) and item.get("state") == "DELETED"
                    and isinstance(item.get("name"), str)
                    and item["name"] != _TEST_CONTAINER_NAME
                    for item in data["containers"]
                ):
                    report["result"] = "container_creation_blocked"
                    return report
                if report["mapped"] != 1 or len(primary) != 1 or len(motors) != 1:
                    report["result"] = "container_creation_blocked"
                    return report
                report["requests"] += 1
                report["container_created"] = "unknown"
                try:
                    status, created = await self._request("POST", _CARDATA_HOST + "/customers/containers",
                        bearer=token.access_token, cardata=True, json_payload={
                            "name": _TEST_CONTAINER_NAME,
                            "purpose": "Home Assistant read-only motorcycle odometer diagnostic",
                            "technicalDescriptors": [_TEST_DESCRIPTOR],
                        })
                except BMWMotorradApiError:
                    report["result"] = "creation_unconfirmed_check_list"
                    return report
                report["create_http"] = status
                if status != 201:
                    report["container_created"] = "no" if 400 <= status < 500 else "unknown"
                    report["result"] = "creation_failed_check_list"
                    return report
                report["container_created"] = "yes"
                if not isinstance(created, dict) or created.get("state") != "ACTIVE" or not isinstance(
                    created.get("containerId"), str
                ) or not 0 < len(created["containerId"]) <= 128:
                    report["result"] = "creation_confirmed_check_list"
                    return report
                active = created["containerId"]
            status, data = await get(f"/customers/vehicles/{motors[0]}/telematicData",
                                     {"containerId": active})
            report["telematics_http"] = status
            if status != 200 or not isinstance(data, dict) or not isinstance(data.get("telematicData"), dict):
                report["result"] = "telematics_failed"
                return report
            report["telematics_fields"] = sum(
                isinstance(value, dict) and value.get("value") is not None
                for value in data["telematicData"].values())
            odometer = data["telematicData"].get(_TEST_DESCRIPTOR)
            report["odometer_present"] = "yes" if isinstance(odometer, dict) and odometer.get("value") not in (None, "") else "no"
            report["result"] = "telematics_present" if report["telematics_fields"] else "telematics_empty"
        except BMWMotorradApiError:
            report["result"] = "request_failed"
        return report

    def _parse_bikes(self, data: Any) -> list[BikeData]:
        # Preserve the existing supported response shapes, but never treat an
        # error object as a real motorcycle.
        if isinstance(data, dict):
            if isinstance(data.get("bmcUserBikes"), dict):
                items = data["bmcUserBikes"].get("bikes")
            elif "items" in data:
                items = data["items"]
            elif "bikes" in data:
                items = data["bikes"]
            elif any(data.get(key) for key in ("itemId", "vehicleId", "vin", "hashedShortVin", "typeKey")):
                items = [data]
            else:
                raise BMWMotorradApiError("Unexpected BMW motorcycle response")
        else:
            items = data
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise BMWMotorradApiError("Unexpected BMW motorcycle list")
        try:
            return [BikeData.from_api(item) for item in items]
        except (TypeError, ValueError, OverflowError, OSError):
            raise BMWMotorradApiError("Invalid BMW motorcycle data") from None

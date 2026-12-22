from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import slugify

from .const import DOMAIN


class BMWMotorradEntity(CoordinatorEntity):
    """Base entity for BMW Motorrad ConnectedRide."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, bike_id: str) -> None:
        super().__init__(coordinator)
        self._bike_id = bike_id
        self._last_bike = coordinator.data[bike_id]

    @property
    def bike(self):
        self._last_bike = (self.coordinator.data or {}).get(self._bike_id, self._last_bike)
        return self._last_bike

    @property
    def bike_name(self) -> str:
        return self.bike.name or "BMW Motorrad"

    @property
    def bike_slug(self) -> str:
        return slugify(self.bike_name)

    @property
    def device_info(self) -> DeviceInfo:
        bike = self.bike

        model_parts: list[str] = []
        if bike.name:
            model_parts.append(bike.name)
        if bike.type_key:
            model_parts.append(f"Type {bike.type_key}")

        model = " - ".join(model_parts) if model_parts else "ConnectedRide bike"

        sw_version = None
        if bike.raw.get("_version") is not None:
            sw_version = str(bike.raw.get("_version"))

        serial_number = bike.vin or self._bike_id

        return DeviceInfo(
            identifiers={(DOMAIN, self._bike_id)},
            manufacturer="BMW Motorrad",
            name=self.bike_name,
            model=model,
            serial_number=serial_number,
            sw_version=sw_version,
        )

    @property
    def available(self) -> bool:
        return self._bike_id in (self.coordinator.data or {}) and self.coordinator.last_update_success

    # Do not expose raw API responses, VIN or duplicate GPS data in recorder.

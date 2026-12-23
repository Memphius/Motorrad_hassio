"""Locally bundled, licensed model reference photographs (not the user's bike)."""
from datetime import UTC, datetime
from pathlib import Path

from homeassistant.components.image import ImageEntity
from homeassistant.core import callback

from .entity import BMWMotorradEntity
from .motorcycles import lookup

_IMAGE_DIR = Path(__file__).parent / "images"


class BMWModelImage(BMWMotorradEntity, ImageEntity):
    _attr_translation_key = "model_photo"
    _attr_content_type = "image/jpeg"

    def __init__(self, hass, coordinator, bike_id, model, content):
        BMWMotorradEntity.__init__(self, coordinator, bike_id)
        ImageEntity.__init__(self, hass)
        self._attr_unique_id = f"v2_{self.bike_slug}_model_photo"
        self._attr_suggested_object_id = f"{self.bike_slug}_model_photo"
        self._attr_image_last_updated = datetime.now(UTC)
        self._model = model
        self._content = content

    @property
    def available(self):
        return super().available and lookup(self.bike.type_key) == self._model

    @property
    def extra_state_attributes(self):
        return {
            "model": self._model.name,
            "photo_author": self._model.author,
            "photo_license": self._model.license,
            "photo_source": f"https://commons.wikimedia.org/wiki/File:{self._model.photo}",
            "photo_scope": "model_reference",
        }

    async def async_image(self):
        return self._content if self.available else None


class BMWOfficialVehicleImage(BMWMotorradEntity, ImageEntity):
    """BMW-provided vehicle image, retrieved on demand and cached in memory."""
    _attr_translation_key = "vehicle_photo"
    _attr_content_type = "image/png"

    def __init__(self, hass, coordinator, bike_id):
        BMWMotorradEntity.__init__(self, coordinator, bike_id)
        ImageEntity.__init__(self, hass)
        self._attr_unique_id = f"v2_{self.bike_slug}_vehicle_photo"
        self._attr_suggested_object_id = f"{self.bike_slug}_vehicle_photo"

    @property
    def extra_state_attributes(self):
        return {"photo_source": "BMW CarData", "photo_scope": "BMW_vehicle_image"}

    async def async_image(self):
        if not self.available or self.coordinator.profile is None:
            return None
        result = await self.coordinator.client.async_get_vehicle_image(self.coordinator.profile)
        if result is None:
            return None
        self._attr_content_type, content, updated = result
        if getattr(self, "_attr_image_last_updated", None) != updated:
            self._attr_image_last_updated = updated
            self.async_write_ha_state()
        return content


async def async_setup_entry(hass, entry, async_add_entities):
    coordinator = entry.runtime_data.coordinator
    # Catalogue filenames are hardcoded, never derived from API/user strings.
    added = set()
    profile = coordinator.profile
    if profile is not None and profile.vin in coordinator.data:
        async_add_entities([BMWOfficialVehicleImage(hass, coordinator, profile.vin)])

    async def discover():
        for bike_id, bike in list(coordinator.data.items()):
            if bike_id in added:
                continue
            model = lookup(bike.type_key)
            if model is None or model.photo is None:
                continue
            added.add(bike_id)
            try:
                content = await hass.async_add_executor_job((_IMAGE_DIR / model.photo).read_bytes)
            except OSError:
                added.remove(bike_id)
                continue
            async_add_entities([BMWModelImage(hass, coordinator, bike_id, model, content)])

    @callback
    def changed():
        entry.async_create_background_task(hass, discover(), "BMW model image discovery")

    await discover()
    entry.async_on_unload(coordinator.async_add_listener(changed))

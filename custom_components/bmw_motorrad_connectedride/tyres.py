"""Allowlisted Smart Maintenance tyre schema availability (not pressure readings)."""
from .cardata import value_kind

SLOTS = ("frontLeft", "frontRight", "rearLeft", "rearRight")
FIELDS = {
    "dimension": ("aspectRatio", "constructionType", "loadIndex", "rimDiameter", "sectionWidth", "speedRating", "value"),
    "mountingDate": ("value",),
    "optimizedForOem": ("value",),
    "partNumber": ("value",),
    "qualityStatus": ("qualityStatus", "value"),
    "runFlat": ("value",),
    "season": ("value",),
    "tread": ("carcass", "manufacturer", "treadDesign", "value"),
    "tyreDefect": ("value", "status", "statusColor"),
    "tyreProductionDate": ("value", "statusColor"),
    "tyreWear": ("value", "status", "statusColor", "dueMileage", "unit"),
}


def summarize(data: object) -> dict:
    """Distinguish labels/templates from real field content without logging values."""
    if not isinstance(data, dict):
        return {"mounted_tyre_slots": [], "tyre_details": {}, "tyre_error_count": 0}
    passenger = data.get("passengerCar")
    mounted = passenger.get("mountedTyres") if isinstance(passenger, dict) else None
    errors = data.get("errors")
    slots = {}
    if isinstance(mounted, dict):
        for slot in SLOTS:
            tyre = mounted.get(slot)
            if not isinstance(tyre, dict) or not tyre:
                continue
            detail = {}
            for field, names in FIELDS.items():
                entry = tyre.get(field)
                if isinstance(entry, dict):
                    # Only fixed schema keys and types; never actual status, dimensions, or identifiers.
                    detail[field] = {name: value_kind(entry[name]) for name in names if name in entry}
            slots[slot] = detail
    return {"mounted_tyre_slots": list(slots), "tyre_details": slots,
            "tyre_error_count": len(errors) if isinstance(errors, list) else 0}

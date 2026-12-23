"""Conservative model catalogue: exact type codes only, not VIN guesses."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Motorcycle:
    name: str
    electric: bool
    photo: str | None = None
    author: str | None = None
    license: str | None = None

_R1300GS = Motorcycle("R 1300 GS", False, "BMW_R1300GS_-_Barcelona_1.jpg",
                       "Herodotptlomeu", "CC BY-SA 4.0")
_CE04 = Motorcycle("CE 04", True, "BMW_CE_04_in_Munich.jpg", "AuHaidhausen", "CC BY 4.0")
# Sources and photo credits are documented in README.
MODELS = {
    **dict.fromkeys(("0M20", "0M21", "0M23", "0M24"), _R1300GS),
    **dict.fromkeys(("0M30", "0M31", "0M33", "0M34"), Motorcycle("R 1300 GS Adventure", False)),
    **dict.fromkeys(("0M51", "0M53"), Motorcycle("R 1300 R", False)),
    **dict.fromkeys(("0M11", "0M13"), Motorcycle("R 1250 GS Adventure", False)),
    **dict.fromkeys(("0J71", "0J73", "0M71", "0M73"), Motorcycle("R 1250 R", False)),
    **dict.fromkeys(("0J81", "0J83", "0M81", "0M83"), Motorcycle("R 1250 RS", False)),
    **dict.fromkeys(("0J61", "0J63", "0L01", "0L03"), Motorcycle("R 1250 RT", False)),
    "0C51": _CE04,
}

def lookup(type_key):
    return MODELS.get(type_key.upper()) if isinstance(type_key, str) else None

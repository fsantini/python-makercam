"""Explicit unit model: inches and millimetres.

This replaces the AS3 ``"cm"`` legacy.  The document works natively in one unit
(``"in"`` or ``"mm"``); switching units rescales *all* geometry and parameters
so physical size is preserved (like AS3 ``inchToCm`` / ``cmToInch``).

A number of constants are unit-relative and MUST travel with the unit, not stay
at their inch-scale defaults (over-tessellation / wrong facet density / absurd
G-code precision otherwise).  They live here on :class:`UnitProfile` so there is
one source of truth:

  * ``tolerance``  — linearization / arc-flattening deviation
  * ``precision``  — G-code decimal places
  * ``grid``       — canvas major grid spacing
  * ``clipper_scale`` — pyclipper integer scale factor
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class UnitProfile:
    name: str            # "in" | "mm"
    gword: str           # G20 (inch) | G21 (mm)
    per_inch: float      # how many of this unit make one inch (1 or 25.4)
    tolerance: float     # linearization deviation, in this unit
    precision: int       # G-code decimals sensible for this unit
    grid: float          # canvas major grid spacing, in this unit
    clipper_scale: float  # pyclipper integer scale factor


INCH = UnitProfile("in", "G20", per_inch=1.0,
                   tolerance=0.001, precision=4, grid=1.0, clipper_scale=1e5)
MM = UnitProfile("mm", "G21", per_inch=25.4,
                 tolerance=0.025, precision=3, grid=10.0, clipper_scale=1e4)

PROFILES: dict[str, UnitProfile] = {"in": INCH, "mm": MM}


def profile(unit: str) -> UnitProfile:
    try:
        return PROFILES[unit]
    except KeyError:
        raise ValueError(f"unknown unit {unit!r}; use 'in' or 'mm'") from None


def conversion_factor(from_unit: str, to_unit: str) -> float:
    """Multiplier to convert a length from ``from_unit`` to ``to_unit``."""
    return profile(to_unit).per_inch / profile(from_unit).per_inch


# fields of CutParams that are lengths (scale with unit conversion)
_LENGTH_FIELDS = (
    "safetyheight", "stocksurface", "targetdepth", "stepdown",
    "tooldiameter", "roughingclearance", "spacing",
)
# feed/plunge are per-minute rates in length units — they scale too
_RATE_FIELDS = ("feedrate", "plungerate")
# stepover is a dimensionless fraction; outside/center/dir/name are not lengths


def convert_params(params, to_unit: str):
    """Return a copy of a CutParams expressed in ``to_unit``.

    All length/rate fields are scaled; ``stepover`` (a fraction) and the
    non-numeric fields are left untouched.
    """
    from dataclasses import replace
    factor = conversion_factor(params.unit, to_unit)
    return replace(params, unit=to_unit,
                   **{f: getattr(params, f) * factor for f in _LENGTH_FIELDS + _RATE_FIELDS})

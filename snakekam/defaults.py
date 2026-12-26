"""Every default size and rate in the app, in millimetres and inches side by side.

This is the only place for such numbers: a value that exists in one unit only,
or that was copied across units unconverted, is easy to miss anywhere else.
The two columns are round numbers in their own unit rather than conversions of
each other, but must be physically similar (checked by ``tests/test_defaults.py``).
"""

from __future__ import annotations

DEFAULTS: dict[str, dict[str, float]] = {
    #                       mm              inches
    # new toolpaths (AS3 dialog defaults, Main.as menuSelect)
    "safetyheight":   {"mm": 15.0,    "in": 0.125},
    "targetdepth":    {"mm": -10.0,   "in": -0.76},
    "stepdown":       {"mm": 1.5,     "in": 0.03125},
    "feedrate":       {"mm": 1500.0,  "in": 30.0},      # per minute
    "plungerate":     {"mm": 800.0,   "in": 10.0},      # per minute
    "tooldiameter":   {"mm": 5.0,     "in": 0.125},
    # holding tabs
    "tab_spacing":    {"mm": 100.0,   "in": 5.0},
    "tab_width":      {"mm": 5.0,     "in": 0.25},
    "tab_height":     {"mm": 2.0,     "in": 0.25},
    # inserted shapes (the AS3 numbers are inches or centimetres)
    "shape_size":     {"mm": 10.0,    "in": 1.0},
    "corner_radius":  {"mm": 2.0,     "in": 0.2},
    # tools added to the library
    "new_tool_diameter":     {"mm": 3.0,     "in": 0.125},
    "new_tool_feedrate":     {"mm": 1000.0,  "in": 30.0},
    "new_tool_plungerate":   {"mm": 300.0,   "in": 10.0},
    "new_tool_stepdown":     {"mm": 1.0,     "in": 0.03125},
    "new_tool_safetyheight": {"mm": 5.0,     "in": 0.125},
    # G-code viewer: drawn tool, as files don't state its size
    "viewer_tool":    {"mm": 3.0,     "in": 0.125},
}


def default(name: str, unit: str) -> float:
    """The default called ``name`` in ``unit`` ("mm" or "in")."""
    return DEFAULTS[name][unit]

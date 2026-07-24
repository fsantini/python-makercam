"""MakerCAM — Python port of the MakerCAM/PartKAM Flash CAM application.

Pipeline:  SVG import -> Path model -> CAM operations -> G-code.

See ``CONTRACTS.md`` for the frozen conventions (coordinate frame, units,
loop-tree interface) that every module must respect.
"""

__version__ = "0.1.0"

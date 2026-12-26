"""SnakeKAM — Python port of the MakerCAM/PartKAM Flash CAM application.

Pipeline:  SVG import -> Path model -> CAM operations -> G-code.

See ``CONTRACTS.md`` for the frozen conventions (coordinate frame, units,
loop-tree interface) that every module must respect.
"""

__version__ = "0.1.0"
__copyright__ = "Copyright (C) 2026 Francesco Santini"
__authors__ = (     # (name, email, contribution); keep in step with NOTICE and pyproject.toml
    ("Francesco Santini", "francesco.santini@gmail.com", "SnakeKAM"),
    ("Claude (Anthropic)", "", "SnakeKAM"),
    ("Jack Qiao", "", "PartKAM, the original program"),
)

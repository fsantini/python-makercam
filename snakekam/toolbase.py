"""Local tool library (new feature — not in the AS3 original).

A :class:`Tool` is a cutter with a diameter and the default machining values
that come with it (feed, plunge, stepover, stepdown, safety height).  The
library is persisted as JSON in the user's configuration directory and edited
from the GUI.  Loading a tool into a toolpath *copies* its values into the
toolpath's :class:`~snakekam.cam.params.CutParams` (see :func:`apply_tool`),
so they can then be changed per toolpath without touching the library.

Each tool stores its own ``unit`` ("in" or "mm"); values are converted to the
document unit when applied, so one library serves both inch and mm documents.

Location: ``$SNAKEKAM_TOOLS`` if set, else ``$XDG_CONFIG_HOME/snakekam/tools.json``
(``~/.config/snakekam/tools.json``; ``%APPDATA%\\snakekam\\tools.json`` on Windows).
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from dataclasses import asdict, dataclass, field, fields, replace
from pathlib import Path as FsPath

from .cam.params import CutParams
from .units import conversion_factor

FORMAT_VERSION = 1


@dataclass
class Tool:
    name: str
    diameter: float
    unit: str = "mm"            # unit of every length/rate below
    feedrate: float = 1000.0    # unit/min
    plungerate: float = 300.0   # unit/min
    stepover: float = 0.4       # fraction of the diameter ("overlap")
    stepdown: float = 1.0       # single-pass depth
    safetyheight: float = 5.0
    kind: str = "end mill"      # free text: end mill, ball nose, v-bit, drill...
    flutes: int = 2
    notes: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])

    def converted(self, unit: str) -> "Tool":
        """A copy with lengths/rates expressed in ``unit``."""
        if unit == self.unit:
            return replace(self)
        f = conversion_factor(self.unit, unit)
        return replace(self, unit=unit, diameter=self.diameter * f,
                       feedrate=self.feedrate * f, plungerate=self.plungerate * f,
                       stepdown=self.stepdown * f, safetyheight=self.safetyheight * f)

    def label(self, unit: str | None = None) -> str:
        t = self.converted(unit) if unit else self
        d = f"{t.diameter:.4g} {t.unit}"
        return f"{self.name} (Ø {d})"


def apply_tool(params: CutParams, tool: Tool) -> CutParams:
    """Return ``params`` with the tool's values (converted to the unit of ``params``) loaded.

    Depth/stock surface/direction/name and op-specific fields are kept; the
    result remembers ``tool_id``.  Every value stays editable per toolpath.
    """
    t = tool.converted(params.unit)
    return replace(params, tooldiameter=t.diameter, feedrate=t.feedrate,
                   plungerate=t.plungerate, stepover=t.stepover,
                   stepdown=t.stepdown, safetyheight=t.safetyheight,
                   tool_id=tool.id)


def tool_from_params(params: CutParams, name: str = "") -> Tool:
    """Create a library tool from a toolpath's current values ("save as tool")."""
    return Tool(name=name or f"Ø{params.tooldiameter:.4g} {params.unit}",
                diameter=params.tooldiameter, unit=params.unit, feedrate=params.feedrate,
                plungerate=params.plungerate, stepover=params.stepover,
                stepdown=params.stepdown, safetyheight=params.safetyheight)


def default_tools() -> list[Tool]:
    """Starter library used when no file exists yet (common hobby-CNC cutters)."""
    return [
        Tool("1/8\" flat end mill", 0.125, "in", feedrate=30, plungerate=10,
             stepover=0.4, stepdown=0.03125, safetyheight=0.125),
        Tool("1/4\" flat end mill", 0.25, "in", feedrate=40, plungerate=12,
             stepover=0.45, stepdown=0.0625, safetyheight=0.125),
        Tool("3 mm flat end mill", 3.0, "mm", feedrate=800, plungerate=250,
             stepover=0.4, stepdown=1.0, safetyheight=5),
        Tool("6 mm flat end mill", 6.0, "mm", feedrate=1500, plungerate=500,
             stepover=0.45, stepdown=2.0, safetyheight=5),
        Tool("3 mm drill", 3.0, "mm", feedrate=300, plungerate=200,
             stepover=0.4, stepdown=1.5, safetyheight=5, kind="drill"),
    ]


def default_path() -> FsPath:
    env = os.environ.get("SNAKEKAM_TOOLS")
    if env:
        return FsPath(env)
    if sys.platform.startswith("win"):
        base = FsPath(os.environ.get("APPDATA", FsPath.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = FsPath.home() / "Library" / "Application Support"
    else:
        base = FsPath(os.environ.get("XDG_CONFIG_HOME", FsPath.home() / ".config"))
    return base / "snakekam" / "tools.json"


class ToolLibrary:
    """An ordered collection of tools backed by a JSON file."""

    def __init__(self, tools: list[Tool] | None = None, path: FsPath | str | None = None):
        self.tools: list[Tool] = list(tools or [])
        self.path = FsPath(path) if path else None

    # -- persistence ---------------------------------------------------------
    @classmethod
    def load(cls, path: FsPath | str | None = None) -> "ToolLibrary":
        """Load the library; a missing file yields :func:`default_tools`.

        A corrupt file raises ``ValueError`` (the GUI reports it and keeps the
        file untouched rather than silently overwriting the user's tools).
        """
        p = FsPath(path) if path else default_path()
        if not p.exists():
            return cls(default_tools(), p)
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            known = {f.name for f in fields(Tool)}
            tools = [Tool(**{k: v for k, v in t.items() if k in known})
                     for t in data.get("tools", [])]
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            raise ValueError(f"Could not read tool library '{p}': {exc}") from exc
        return cls(tools, p)

    def save(self, path: FsPath | str | None = None) -> FsPath:
        p = FsPath(path) if path else (self.path or default_path())
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps({"version": FORMAT_VERSION,
                                   "tools": [asdict(t) for t in self.tools]}, indent=2),
                       encoding="utf-8")
        os.replace(tmp, p)
        self.path = p
        return p

    # -- editing -------------------------------------------------------------
    def __iter__(self):
        return iter(self.tools)

    def __len__(self) -> int:
        return len(self.tools)

    def get(self, tool_id: str | None) -> Tool | None:
        for t in self.tools:
            if t.id == tool_id:
                return t
        return None

    def add(self, tool: Tool) -> Tool:
        self.tools.append(tool)
        return tool

    def update(self, tool: Tool) -> None:
        for i, t in enumerate(self.tools):
            if t.id == tool.id:
                self.tools[i] = tool
                return
        raise KeyError(tool.id)

    def remove(self, tool_id: str) -> None:
        self.tools = [t for t in self.tools if t.id != tool_id]

    def duplicate(self, tool_id: str) -> Tool:
        src = self.get(tool_id)
        if src is None:
            raise KeyError(tool_id)
        copy_ = replace(src, id=uuid.uuid4().hex[:12], name=src.name + " (copy)")
        self.tools.insert(self.tools.index(src) + 1, copy_)
        return copy_

    def move(self, tool_id: str, delta: int) -> None:
        t = self.get(tool_id)
        if t is None:
            return
        i = self.tools.index(t)
        j = max(0, min(len(self.tools) - 1, i + delta))
        self.tools.insert(j, self.tools.pop(i))

    def sorted_by_diameter(self, unit: str = "mm") -> list[Tool]:
        return sorted(self.tools, key=lambda t: t.converted(unit).diameter)

# SnakeKAM user manual

SnakeKAM turns 2D vector drawings into **G-code** for hobby CNC routers
(GRBL, Shapeoko, Mach and similar). You draw or import outlines, create
**toolpaths** (profile, pocket, follow path, drill) for them, check the result
with the built-in simulation, and export a G-code file for your machine.

This is the Python edition of MakerCAM (derived from PartKAM). It does
everything the original Flash version did, and adds a tool library, undo/redo,
G2/G3 arc output and a modern dark/light interface.

---

## Contents

1. [Installing and starting](#1-installing-and-starting)
2. [The window](#2-the-window)
3. [Typical workflow](#3-typical-workflow)
4. [Units, grid and coordinates](#4-units-grid-and-coordinates)
5. [Files: open, import, save, export](#5-files-open-import-save-export)
6. [Drawing tools](#6-drawing-tools)
7. [Inserting shapes](#7-inserting-shapes)
8. [Editing paths](#8-editing-paths)
9. [Toolpaths (CAM operations)](#9-toolpaths-cam-operations)
10. [Holding tabs](#10-holding-tabs)
11. [The tool library](#11-the-tool-library)
12. [Managing toolpaths](#12-managing-toolpaths)
13. [Nesting](#13-nesting)
14. [Simulation](#14-simulation)
15. [Exporting G-code](#15-exporting-g-code)
16. [Preferences](#16-preferences)
17. [Background image (tracing)](#17-background-image-tracing)
18. [Command-line use](#18-command-line-use)
19. [Keyboard shortcuts](#19-keyboard-shortcuts)
20. [Tips and troubleshooting](#20-tips-and-troubleshooting)

---

## 1. Installing and starting

SnakeKAM needs Python 3.10 or newer.

```bash
cd python-makercam
python -m venv venv && source venv/bin/activate
pip install -e .
snakekam-gui                 # or: python -m snakekam.app
snakekam-gui design.svg      # open a file directly
snakekam-viewer part.nc      # only the 3D G-code viewer (section 14)
```

All dependencies (PySide6, pyclipper, shapely, svgelements, numpy) are
installed automatically.

## 2. The window

| Area | What it is for |
|---|---|
| **Menu bar** (top) | Every command: File, Edit, Insert, CAM, Nesting, View, Help. **Help → About SnakeKAM** shows the version, authors and license. |
| **Command bar** (below the menus) | The most used commands: New/Open/Save, Undo/Redo, *Insert* shapes, the four CAM operations, *Add tabs*, *Start nesting*, tool library, **Export G-code**, *Simulate*. At the right: the **in / mm** unit switch, snapping, cut-width display and the dark/light theme switch. |
| **Tool palette** (left) | Drawing and view tools: Select, Node, Pen, Sketch, Pan, Tabs, then zoom in / zoom out / fit. |
| **Canvas** (center) | Your drawing and its toolpaths on an infinite grid. The red line is the X axis, the green line the Y axis; their crossing is the machine origin (X0 Y0). |
| **Toolpaths panel** (right) | The list of toolpaths, in the order they will be cut. |
| **Properties panel** (right) | Size and position of the selected paths, or document information and quick preferences when nothing is selected. |
| **Status bar** (bottom) | Hint for the active tool, cursor X/Y, selection summary, zoom level and unit. |

When the window is narrow, the command bar wraps onto extra rows and the tool
palette onto extra columns, so no command is ever hidden. Panels can be shown
or hidden from **View** and rearranged by dragging their title bars; the layout
and theme are remembered between sessions.

## 3. Typical workflow

1. **Choose the unit** (in / mm) in the command bar.
2. **Open or import** an SVG (`Ctrl+O` / `Ctrl+I`), or draw with the tools
   and *Insert* shapes.
3. **Select** the paths to machine (click; Shift-click to add).
4. Pick a **CAM operation** (Profile, Pocket, Follow path, Drill), choose a
   tool from the library or enter its values, set the depth, press OK.
5. Optionally **add tabs** to profiles so parts don't come loose.
6. **Simulate** (`Ctrl+R`) to watch the tool move in 3D.
7. **Export G-code** (`Ctrl+E`) and run it on your machine.
8. **Save** the project (`Ctrl+S`) to keep drawing *and* toolpaths together.

## 4. Units, grid and coordinates

- The document works in **millimetres** (the default) or **inches**, switched with the
  **in / mm** buttons or **View → Units**. Switching converts everything — the
  drawing, every toolpath parameter and tab — so physical sizes stay the same.
  The switch can be undone.
- The G-code is written in the document unit (`G20` for inches, `G21` for mm).
- Coordinates are **Y-up**, like on the machine: X grows to the right, Y grows
  upward. X0 Y0 in the G-code is the origin on the canvas.
- **Edit → Move to origin** moves the selection (or everything, if nothing is
  selected) so its lower-left corner sits on the origin.
- The grid adapts to the zoom level. Toggle it with **View → Show grid** (`G`).

## 5. Files: open, import, save, export

| Command | What it does |
|---|---|
| **File → New** (`Ctrl+N`) | Empty document (asks to save unsaved changes). |
| **File → Open…** (`Ctrl+O`) | Opens a SnakeKAM project, or any SVG as a new document. |
| **File → Import SVG…** (`Ctrl+I`) | Adds an SVG's paths to the current document (one undo step). |
| **File → Open Recent** | Recently opened projects. |
| **File → Save / Save As…** (`Ctrl+S` / `Ctrl+Shift+S`) | Saves a **project**. |
| **File → Export selection as SVG…** | Writes only the selected paths as a plain SVG. |
| **File → Export G-code…** (`Ctrl+E`) | See [Exporting G-code](#15-exporting-g-code). |

**Project files** are ordinary SVG files with the toolpaths, tabs, unit,
preferences and nesting boundary embedded in metadata. They open in any SVG
viewer or in Inkscape, and they use the same toolpath metadata as the original
Flash MakerCAM, so files can be exchanged with it. Opening a plain SVG does not
adopt its name as the project file, so *Save* will never overwrite your
original artwork; you are asked for a new name.

**Import resolution.** SVG files measured in plain pixels need a pixels-per-inch
value to get their real size: 96 for Inkscape 0.92+ and browsers (the default),
72 for Illustrator, 90 for Inkscape 0.91 and older. Set it in
[Preferences](#16-preferences). Files that state real units (mm, in) always
import at their true size.

## 6. Drawing tools

Choose a tool in the left palette or with its key. In every tool you can **pan**
by holding **Space** and dragging, or by dragging with the **middle mouse
button**, and **zoom** with the mouse wheel (towards the cursor).

### Select (`V`)
- **Click** a path to select it; **Shift/Ctrl-click** adds or removes it.
  Click empty space to clear the selection.
- **Drag a box** on empty space to select every path inside it
  (Shift/Ctrl adds to the selection).
- **Drag a selected path** to move the selection. It snaps to the grid and to
  other paths' points when snapping is on.
- **Arrow keys** nudge the selection by a tenth of a grid step
  (**Shift + arrow** = a full grid step).
- **Delete/Backspace** deletes, **Esc** clears the selection, **Ctrl+A**
  selects everything.

### Node (`A`)
Edits the points of a path.
- Click a path to show its **anchor points** (squares) and **curve handles**
  (circles).
- **Drag** an anchor or handle. On a smooth point the opposite handle mirrors
  the one you drag; hold **Alt** to move one handle alone (make a corner).
- **Click** an anchor and press **Delete** to remove it.
- **Double-click** on a segment to insert a new point there.

### Pen (`P`)
Draws paths point by point.
- **Click** for a corner point, **click and drag** for a smooth curve point.
- **Click the first point** to close the shape.
- **Enter** or **double-click** finishes an open path, **Backspace** removes the
  last point, **Esc** cancels.

### Sketch (`S`)
Draw freehand with the mouse. The stroke is smoothed into lines and curves when
you release the button. A stroke that ends near its start becomes closed.

### Pan (`H`)
Drag to move the view.

### Tabs (`T`)
Places and moves holding tabs on profile toolpaths. See
[Holding tabs](#10-holding-tabs).

### View commands
Zoom in (`+`), zoom out (`-`), fit everything in the window (`0`).

## 7. Inserting shapes

**Insert** menu, or the *Insert* button in the command bar. Each shape asks for
its size (in the document unit) and is placed in the middle of the visible
canvas, already selected.

| Shape | Parameters (default in mm; in inches, sizes are a tenth of these numbers) |
|---|---|
| Circle | Diameter (10) |
| Ellipse | Width, height (10 × 10) |
| Rectangle | Width, height (10 × 10) |
| Rounded rectangle | Width, height, corner radius (10 × 10, 2) |
| Polygon | Number of sides, radius (6, 10) |
| Star | Number of points, radius, pointiness % (6, 10, 50) |

## 8. Editing paths

| Command | What it does |
|---|---|
| **Undo / Redo** (`Ctrl+Z` / `Ctrl+Shift+Z` or `Ctrl+Y`) | Undoes any change: drawing, editing, toolpaths, tabs, unit switch, nesting. The menu names the step ("Undo Move"). |
| **Cut / Copy / Paste** (`Ctrl+X/C/V`) | Paste places the copy at the mouse pointer when it is over the canvas. |
| **Duplicate** (`Ctrl+D`) | Copy and paste in one step, slightly offset. |
| **Delete** (`Del`) | Removes the selection. Toolpaths left without any path are removed too. |
| **Scale…** | Scale X/Y in %, optionally locked together; about the selection's center. |
| **Rotate…** | Rotate by degrees (counter-clockwise) about the selection's center. |
| **Skew…** | Skew X/Y in %. |
| **Mirror horizontally / vertically** | Flip the selection. |
| **Separate** | Splits a path made of several disconnected pieces into separate paths. |
| **Reverse direction** | Reverses the drawing direction of the selected paths. |
| **Move to origin** | Puts the selection's lower-left corner at X0 Y0. |

The **Properties panel** shows the selection's X, Y (lower-left corner), width
and height. Type a new X/Y to move it exactly, or a new W/H to resize it (the
lock button keeps the proportions).

Toolpaths follow their paths: moving, scaling or editing a path recalculates
its toolpaths automatically.

## 9. Toolpaths (CAM operations)

Select the paths, then choose an operation from the command bar or the **CAM**
menu. A dialog asks for the parameters; the **Tool** list at the top fills in
the tool values from your [tool library](#11-the-tool-library).

### The operations

- **Profile** — cuts around the outline of closed paths. *Outside* cuts around
  the part (the part keeps its drawn size); *Inside* cuts within the line
  (the hole keeps its drawn size). Paths inside other paths are treated as
  holes: for an outside profile of a plate with holes, the plate edge is cut
  outside and each hole inside.
- **Pocket** — clears all material inside closed paths, in concentric passes.
  Paths inside the selected outline are left standing as **islands**.
- **Follow path** — the tool centre follows the line exactly, without offset.
  Works on open paths too (engraving, V-carving lines, slots).
- **Drill** — plunges holes, either one at the **centre** of each selected path,
  or a **fill pattern** of holes at a given spacing inside each closed path.

Profile and pocket need at least one **closed** selected path; open ones are
ignored. Follow path needs at least one selected path.

### Parameters

| Field | Meaning |
|---|---|
| Name | Label in the toolpath list and as a comment in the G-code. |
| Tool | A tool from the library, or *Custom*. |
| Tool diameter | Cutter diameter. Offsets are half of it. |
| Target depth | Z of the bottom of the cut (e.g. −10 mm when the top of the material is Z0). |
| Inside / outside | Profile only. |
| Safety height | Z for rapid moves. Must be above the stock surface and any clamps. |
| Stock surface | Z of the top of the material, where cutting starts. Leave it at 0 if you zero the tool on top of the material. |
| Step over | Pocket only: distance between passes, as % of the tool diameter. |
| Step down | Depth of each pass (*peck distance* for drilling). |
| Roughing clearance | Pocket only: extra material left on the walls for a finishing pass. |
| Feed rate | Cutting speed (unit/min). |
| Plunge rate | Vertical entry speed (unit/min). |
| Direction | Profile and pocket: counter-clockwise or clockwise travel (whether that is climb or conventional milling depends on the side and the spindle direction). |
| Drill location / hole spacing | Drill only: centre or fill pattern, and the spacing for the pattern. |

All heights are measured from the Z0 you set on the machine, not from the stock
surface. For example, if you zero on the machine bed under an 18 mm board, use
stock surface 18, target depth 0 to cut through, and a safety height above 18.

The defaults are the original MakerCAM's: in inches a 1/8" tool, −0.76"
depth, 1/32" step down, 30 in/min feed, 10 in/min plunge; in mm a 5 mm tool,
−10 mm depth, 1.5 mm step down, 1500 mm/min feed, 800 mm/min plunge. The values
you last used for each operation are remembered.

Curved toolpaths are written with **G2/G3 arcs** where possible (smaller files,
smoother motion). This can be turned off in [Preferences](#16-preferences).

## 10. Holding tabs

Tabs are small bridges left uncut on a profile so the part stays attached to
the stock on the final passes.

- **Add tabs…** (command bar or CAM menu): places tabs along every outline of
  the selected profile toolpaths (all profiles if none is selected). Choose the
  **spacing** between tabs, the **width** of material each tab leaves, and the
  tab **height** above the final depth. Defaults: 100 / 5 / 2 mm, or
  5" / 0.25" / 0.25".
  - The tool diameter is added to the width automatically, so on screen a tab is
    drawn longer than the width you enter. If you change the tool later, the
    tabs are resized to leave the same material.
  - Every outline gets at least two tabs, even if it is shorter than the
    spacing. A very small one gets a single tab; if none fits, you are warned.
  - Tabs are added to the ones already there. To start over, use *Remove tabs*
    first.
- **Tabs tool** (`T`): drag a tab along its cut to move it; click a profile
  line to add a tab there (the same size as the existing tabs, or two tool
  diameters long if there are none); click a tab and press **Delete** to remove it.
  Overlapping tabs are merged.
- **Remove tabs** (CAM menu) clears all tabs from the selected profiles.

Only passes deeper than the top of a tab lift over it.

## 11. The tool library

**CAM → Tool library…** (or the wrench button) manages your cutters. The
library is shared by all your projects and stored in
`~/.config/snakekam/tools.json` (Windows: `%APPDATA%\snakekam\tools.json`,
macOS: `~/Library/Application Support/snakekam/tools.json`). Set the
`SNAKEKAM_TOOLS` environment variable to use another file.

Each tool has a name, kind (end mill, drill, V-bit…), flutes, notes, and:

- **diameter**,
- **feed rate** and **plunge rate**,
- **step over** (overlap between pocket passes),
- **step down** (single-pass depth),
- **safety height**.

Each tool keeps its own unit, and values are converted automatically when used
in a document of the other unit. In the editor you can add, duplicate, delete
and reorder tools, change a tool's unit (its values are converted), and
**Import from toolpath** to turn a toolpath's settings into a new tool.
Changes are saved when you press OK.

**Using a tool.** Choose it in the **Tool** list at the top of any CAM dialog:
its values are copied into the toolpath. You can still change any of them for
that toolpath only; the dialog then shows *• modified*, and the library itself
is never changed by editing a toolpath. **Save as new tool…** in the dialog
adds the current values to the library. Editing an existing toolpath
preselects the tool it was made with.

## 12. Managing toolpaths

The **Toolpaths panel** lists every toolpath with its operation, name, tool,
diameter and depth.

- The **eye** button hides/shows a toolpath. Hidden toolpaths are not drawn
  and not included in the simulation.
- **Double-click** (or the pencil button) edits a toolpath's parameters.
- **Up/down** buttons change the order; G-code is cut **in list order**.
- Right-click for *Edit*, *Duplicate*, *Delete*, *Move up/down*,
  *Show/Hide*.
- Select several rows (Shift/Ctrl-click) for the batch commands below.
  Selecting a row highlights the toolpath on the canvas.

CAM menu commands:

- **Recalculate all / Recalculate selected** — regenerate toolpaths (normally
  automatic; useful after changing preferences such as tolerance).
- **Batch edit selected…** — change some parameters of all selected toolpaths at
  once. Only the fields you tick are changed.

**View → Show toolpaths** hides all toolpaths from the canvas; **View → Show
cut width** toggles the shaded band that shows the full width of the cutter.

## 13. Nesting

Nesting arranges your parts automatically inside a sheet of material to save
stock.

1. Draw or import the **outline of the material** (e.g. a rectangle the size of
   your sheet), select it, and choose **Nesting → Set material boundary** (also
   in the drop-down of the *Start nesting* button). It is drawn dashed.
2. Create **toolpaths** for the parts. Each toolpath, with the space its cutter
   needs, is one part.
3. Choose **Start nesting…** and set:
   - **Angles** — how many rotations to try (4 = 0°, 90°, 180°, 270°;
     1 = no rotation);
   - **Space between objects** — extra gap between parts;
   - **Group overlapping toolpaths** — toolpaths that overlap (e.g. a pocket
     inside a profile) move together as one part;
   - **Group profile operations** — also merge overlapping profiles.
4. A progress window runs the search (you can stop it early and keep the best
   result so far). The parts' paths are then moved into place, the status bar
   reports how much of the sheet is used and which parts did not fit, and
   **one Undo** puts everything back.

The *Nesting bitmap size* preference trades accuracy for speed.

## 14. Simulation

**Simulate** (`Ctrl+R`) opens a separate window that plays the G-code of the
visible toolpaths in 3D. Cuts already made are red, cuts still to come are teal
and rapid moves are dashed blue. The tool is drawn at its real diameter, with a
dot at its tip. The grid lies at Z0.

**Moving the view**

| Action | Effect |
|---|---|
| Drag | Rotate |
| Shift + drag, middle- or right-drag | Pan |
| Mouse wheel | Zoom at the cursor |
| Double-click, `0` | Fit everything |
| `I` `T` `F` `R` | Iso, top, front, right view |
| `M` | Show/hide rapid moves |

**Playback** — the bar at the bottom has play/pause (`Space`), rewind, a speed
control and a scrubber to jump to any point.

At **1 ×** the simulation runs in real machine time: cuts move at the
toolpath's feed rate, plunges at its plunge rate, and rapid moves at an assumed
3000 mm/min (118 in/min), because the G-code does not state the machine's rapid
speed. The **1× / 5× / 20× / 100×** buttons set common speeds; the *Speed* field
accepts anything from 0.1 to 500.

The readout shows the move type, the current X, Y, Z, the distance travelled,
and the elapsed and total machine time. The times are estimates: they ignore
acceleration, so expect the real job to take somewhat longer. The line below
shows the X/Y/Z range of the cutting moves, including plunges.

You can keep the window open while you work: when the toolpaths change, it
updates and rewinds.

### Viewing any G-code file

The same window works as a standalone G-code viewer:

```bash
snakekam-viewer part.nc      # or: python -m snakekam.app.viewer part.nc
```

Use **Open…** (`Ctrl+O`) or drop a file on the window to show another file, and
**Reload** (`F5`) after the file has changed. **Theme** (`Ctrl+T`) switches
between dark and light. A G-code file does not state the tool size, so set
**Tool Ø** yourself; it only affects how the tool is drawn. You can also open a
file in the simulation window; *Simulate* brings your own toolpaths back.

The viewer reads files from other programs too: absolute and relative moves,
and arcs in the XY plane. Anything it cannot show, such as canned drilling
cycles, subprograms or `G28` moves, is reported at the lower right. If the file
does not state its unit, millimetres are assumed. The 3D view needs OpenGL.

## 15. Exporting G-code

**Export G-code…** (`Ctrl+E`, the highlighted button) opens a list of the
calculated toolpaths with their tool diameters. The toolpaths selected in the
Toolpaths panel are pre-ticked (all of them if none is selected). Tick the ones
to export, check the line count, and press **Save…**.

The file:
- starts with `G20` (inches) or `G21` (mm), absolute coordinates;
- cuts the toolpaths in list order and inserts a tool change (`Tn M6`, tools
  numbered by diameter, largest first) whenever the diameter changes — order
  the list so toolpaths with the same tool are together;
- uses `G0` rapids at the safety height, `G1` cuts, `G2/G3` arcs;
- ends with the spindle stop (`M5`) and program end (`M30`);
- uses Windows line endings (`\r\n`) and a limited number of decimals, for
  compatibility with Mach and GRBL.

## 16. Preferences

**Edit → Preferences…** (`Ctrl+,`). Preferences are saved with the project.

| Setting | Meaning |
|---|---|
| SVG import resolution | Pixels per inch for SVG files measured in pixels: 96 for Inkscape 0.92+ and web (default), 72 for Illustrator, 90 for Inkscape 0.91 and older. |
| Snap to local points | Snap to other paths' points while drawing and moving. |
| Snap to grid | Snap to the grid. (The magnet button toggles both.) |
| Output precision | Decimals in the G-code (default: 4 for inches, 3 for mm). Fewer decimals keep lines short for GRBL. |
| Machining tolerance | How closely curves are approximated (default: 0.001 in / 0.025 mm). |
| Nesting bitmap size | Raster resolution used by nesting (higher = more accurate, slower). |
| Separate toolpaths by boundary | Create one toolpath per separate part, instead of one for the whole selection. |
| Arc fitting | Write curves as G2/G3 arcs. Turn off for controllers that don't support arcs. |

Some settings are also in the Properties panel when nothing is selected.

## 17. Background image (tracing)

**File → Background image…** puts a picture (photo, scan, sketch) behind your
drawing so you can trace over it with the Pen or Sketch tools. Choose the
file, its **resolution** in pixels per document unit (this sets its real size)
and its **visibility** in %. The image sits with its lower-left corner at the
origin and is saved with the project (as a link to the image file).

## 18. Command-line use

The `snakekam` command generates G-code without the window:

```bash
snakekam design.svg --op profile -o design.gcode    # one operation on all paths
snakekam project.svg -o project.gcode               # a saved project: its own toolpaths
snakekam project.svg --list                         # list a project's toolpaths
snakekam --help                                     # all options (tool, depth, feeds, unit, dpi, ...)
```

Values are in millimetres unless you give `--unit in`; a saved project keeps its
own unit. Options you leave out use the same defaults as the app
([section 9](#parameters)).

## 19. Keyboard shortcuts

| Keys | Action |
|---|---|
| `V` `A` `P` `S` `H` `T` | Select, Node, Pen, Sketch, Pan, Tabs tool |
| Space + drag, middle-drag | Pan (any tool) |
| Mouse wheel | Zoom at the cursor |
| `+` / `-` / `0` | Zoom in / out / fit |
| `G` | Show/hide grid |
| `Ctrl+N` / `Ctrl+O` / `Ctrl+I` | New / Open / Import SVG |
| `Ctrl+S` / `Ctrl+Shift+S` | Save / Save As |
| `Ctrl+E` | Export G-code |
| `Ctrl+R` | Simulate |
| `Space`; `I` `T` `F` `R`; `0`; `M` | Simulation window: play/pause; views; fit; rapid moves |
| `Ctrl+O` / `F5` | Simulation window: open / reload a G-code file |
| `Ctrl+T` | Standalone viewer: switch theme |
| `Ctrl+Z` / `Ctrl+Shift+Z`, `Ctrl+Y` | Undo / Redo |
| `Ctrl+X` / `Ctrl+C` / `Ctrl+V` / `Ctrl+D` | Cut / Copy / Paste / Duplicate |
| `Del`, `Backspace` | Delete selection (or selected node/tab) |
| `Ctrl+A`, `Esc` | Select all, clear selection |
| Arrow keys (+ Shift) | Nudge selection |
| `Enter`, `Esc`, `Backspace` | Pen: finish, cancel, remove last point |
| `Alt` + drag handle | Node: move one handle independently |
| `Ctrl+,` | Preferences |
| `Ctrl+Q` | Quit |

Single-letter shortcuts don't fire while you are typing in a field.

## 20. Tips and troubleshooting

- **"Please select at least one closed path"** — profile and pocket need closed
  shapes. Use the Node tool to join the ends, or *Follow path* for open lines.
- **A shape imports at the wrong size** — check the SVG import resolution in
  Preferences (96 for modern Inkscape, 72 for Illustrator).
- **Holes are cut as parts (or not at all)** — select the outer shape *and*
  the holes together for one profile/pocket; nested paths are treated as holes
  and islands automatically.
- **The controller rejects arcs** — turn off *Arc fitting* in Preferences.
- **GRBL complains about long lines** — lower the *Output precision*.
- **Nothing happens on Start nesting** — set the material boundary first and
  create toolpaths for the parts.
- **Always run the simulation and an air cut** (spindle off, Z raised) before
  cutting real material, and double-check the target depth sign (negative =
  into the material).

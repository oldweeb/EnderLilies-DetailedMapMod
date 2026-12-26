# Map tools (optional)

These Python scripts made the map data in `DetailedMap/rooms`: the room pictures, the layout and the routes of the lines. **You do not need them to play with the mod.** They are here so the map can be rebuilt or changed.

They are the author's working tools, not a polished program:

- **Paths are hard-coded** (`D:\Ender Lilies modding\...` and the Steam game folder). Look for them at the top of `level.py`, `render_area.py`, `render_multi.py`, `render_room.py`, `gamemap.py`, `export_mod.py`, `export_overview.py`, `preview_mod.py` and `versions.py`, and change them to your folders.
- **Python 3 only**, standard library only. Run the scripts with `python -I`.
- **Game data.** The scripts read the game's `.pak` file directly, plus level and UI assets converted to legacy `.uasset` files with [retoc](https://github.com/trumank/retoc) (`retoc to-legacy --version UE4_26 ...`) into a folder named `extracted`.

## How the map is built

1. **Automatic base map.** `versions.py build NAME RULES "description"` draws every room from its level geometry (walkable space, platforms, lifts, hidden zones behind fake walls) and makes an automatic layout. The current map was built with the rules `shafts,seam,seamcap,axis,doorz`. Each version goes into `mod/versions/NAME`; versions are never overwritten.
2. **Arrange by hand.** `make_editor.py BASE --layout=LAYOUT.json --routes=VERSION` writes `editor/map_editor.html`. Open it in a browser and:
   - drag rooms (or parts of a split room with Alt);
   - move the end points of the connection lines;
   - bend lines (double-click a line to add a bend, double-click a bend to remove it, right-click a line to go back to the automatic route).

   Then save the layout as JSON.
3. **Build a version from the layout.** `build_from_layout.py LAYOUT.json NAME "description"` runs all the steps in order:
   - `apply_layout.py` puts the rooms at their places and applies the moved line ends and the hand-bent lines;
   - `clean_pictures.py` erases drawing artifacts listed in `picture_cleanup.json`;
   - `link_zones.py` finds the line ends that sit inside hidden zones;
   - `route_links.py` routes the lines around rooms;
   - `rest_shapes.py` records the respite room shapes;
   - `shift_layout.py` moves the whole map away from negative coordinates;
   - `fog_data.py` writes the pixels of every room picture as `.pix` files, from which the mod draws partly explored rooms.
4. **Pictures of the rooms.** One picture per room, taken in the game with a small capture mod (not included), goes into `pictures/rooms` as `<room>.png` with a `<room>.csv` that says which part of the level it shows. `picture_layout.py VERSION` works out where each picture goes, and `photo_rooms.ps1 -Base VERSION -Name NEW` (PowerShell 7) cuts the pictures by the room shapes and writes a new version: `<room>.png`, `done/<room>.png` (outline of a complete room) and the `.pix` files. `overview_photos.ps1` draws the whole map.
5. **Install.** `versions.py install NAME` copies the version into the game's mod folder (the game must be closed).

Other helpers:

- `export_overview.py` draws a picture of the whole map. `--secrets` marks the hidden zones, `--hide-secrets` leaves them out, and `--no-text` leaves out the names.
- `lua_check.py` checks a script (`main.lua`, `fog.lua`) for Lua syntax errors and for Lua's limit of 200 local variables, without needing Lua.
- `check_overlaps.py` reports rooms that overlap.

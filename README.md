# Detailed Map for ENDER LILIES

An unofficial [UE4SS](https://github.com/UE4SS-RE/RE-UE4SS) Lua mod for **ENDER LILIES: Quietus of the Knights** (Steam, Windows). It replaces the plain rectangles of the in-game map with **pictures of the actual rooms**, cut to their real shape: the corridors, shafts, branches and platforms of every room.

![The mod in the game: the map and the minimap while playing](docs/demo.gif)

*The mod in the game: the whole map of a finished save (a spoiler), then the minimap while playing (sped up, the second part zoomed in).*

![The whole map in the mod's layout (no hidden areas shown)](docs/full_map.png)

> The picture above shows **every room of the game** (a spoiler if you have not finished it). In the game you only see the rooms you have visited, and only the parts of them you have explored.
>
> The map's shapes with every hidden area (behind fake walls) marked in violet: [docs/full_map_with_hidden.png](docs/full_map_with_hidden.png). **Big spoiler**: it shows where all the secrets are.

## What the mod does

- **Rooms as they look in the game.** Each room on the map is a picture of the room itself, in its real shape instead of a rectangle. The outline has the game's colours: teal while incomplete, orange once complete. This works on the pause menu map, the minimap and the fast travel map.
- **The map draws itself as you explore.** Entering a room does not show all of it: only the parts that have been on your screen are drawn, and the rest is added as you go. Connection lines appear once you have seen the doors at both ends, and respite icons once you have seen the respite. You can make the unexplored parts faint instead, or turn this off: see [Settings](#settings).
- **A readable layout.** The rooms were rearranged so that rooms joined by a door sit next to each other. Lines between rooms go around other rooms instead of crossing them, with rounded corners. A few lines were bent by hand.

  The layout is not perfect. Some lines still cross each other, a few rooms touch or slightly overlap, and some rooms are not placed ideally. I arranged them as well as I could, but the rooms differ a lot in size and shape, so they cannot all fit together without any crossings.
- **Exact position.** The "you are here" icon shows where in the room you are, not just which room, and is drawn on top of the picture (instead of the game's blue frame around the room). The minimap is a little bigger and keeps you in its centre.
- **Hidden areas stay hidden.** Parts of a room behind breakable fake walls are not drawn until you find them, so the map does not spoil secrets. On a playthrough started before the mod was installed, you may have to visit hidden areas again (see [Notes](#notes-and-known-limits)).
- **Your own markers.** On the map, a semi-transparent pin in the middle of the view shows where a marker would go:
  - **R2** (PlayStation) / **RT** (Xbox) or **M** (keyboard): place a marker, or remove the one under the pin;
  - **L2** / **LT** or **N**: change the colour (red, yellow, green, violet).
  Markers appear on the big map and the minimap, the button hints are shown in the map's footer, and the legend gets a "Custom Markers" row.
- **Respite names.** Hover the pin over a respite room to see the respite's name, in the game's font and language.

## What the mod does not change

The mod only changes **how the map looks**. Everything the map shows is still decided by the game:

- **Which rooms you can see** is the game's: unvisited rooms stay hidden. The mod only holds back the parts of a visited room you have not explored yet.
- **Room completion** is the game's: the game still decides when a room is fully explored (all items collected) and turns it orange. The mod only reads that state and uses the same colour for the outline of its picture.
- **Doors and routes** are the game's: locked doors, unexplored routes (red dots) and opened routes look and behave as before. The mod only waits to show them until you have seen the doors.
- **Your save files are not touched.** The mod keeps its own small files in its folder (see below).
- **No game files are modified.** Nothing in the game's `.pak` files changes. Remove the mod and the map is exactly the original one again.
- **Gameplay, fast travel, items and progress** are not affected.

## Requirements

- ENDER LILIES on **Steam, Windows**. Tested with Steam build 8834157 (Unreal Engine 4.26).
- **UE4SS v4.0.0**: the file `UE4SS_v4.0.0.zip` from the [UE4SS v4.0.0 release page](https://github.com/UE4SS-RE/RE-UE4SS/releases/tag/v4.0.0).

## Installation

1. **Find the game folder.** In Steam, right-click ENDER LILIES → *Manage* → *Browse local files*. Open `EnderLilies\Binaries\Win64` (the folder with `EnderLiliesSteam-Win64-Shipping.exe`).
2. **Install UE4SS.** Extract `UE4SS_v4.0.0.zip` into that `Win64` folder. You should now have `dwmapi.dll` and a `ue4ss` folder next to the game's `.exe`. The default UE4SS settings work, nothing to change.
3. **Install the mod.** Download `DetailedMap-<version>.zip` from this repository's *Releases* (or take the `DetailedMap` folder from this repository; about 90 MB because of the room pictures) and put the `DetailedMap` folder into `Win64\ue4ss\Mods`.
4. **Start the game** and open the map.

Afterwards the folders should look like this:

```
EnderLilies\Binaries\Win64\
├── EnderLiliesSteam-Win64-Shipping.exe
├── dwmapi.dll                      (UE4SS)
└── ue4ss\
    ├── UE4SS.dll
    ├── UE4SS-settings.ini
    └── Mods\
        ├── mods.txt
        └── DetailedMap\
            ├── enabled.txt         (this file switches the mod on)
            ├── settings.txt        (see Settings)
            ├── Scripts\            (main.lua, fog.lua)
            ├── fog\                (pictures of partly explored rooms, made by the mod)
            ├── rooms\              (room pictures and the layout)
            └── ui\
```

To check that it works, open `Win64\ue4ss\UE4SS.log` after starting the game. It should contain the line `[DetailedMap] v36 loaded, rooms with pictures: 168`.

### Optional

- **UE4SS console window.** If a console window opens with the game, set `ConsoleEnabled = 0` and `GuiConsoleEnabled = 0` in `ue4ss\UE4SS-settings.ini`.
- **Other UE4SS mods.** UE4SS comes with a few mods of its own (console and cheat helpers, listed in `ue4ss\Mods\mods.txt`). Detailed Map does not need them: set them to `0` there if you don't want them.

## Settings

The settings are in `ue4ss\Mods\DetailedMap\settings.txt`. Open it in Notepad, and restart the game after a change.

| Setting | Values |
|---|---|
| `fog` | How the parts of a room you have not explored yet look: `hide` = not drawn, `dim` = faint, `off` = the whole room is drawn as soon as you enter it (as in version 1.0). |
| `dim` | Only for `fog = dim`: how faint, from `0` (not drawn) to `1` (as bright as the explored parts). |
| `old_rooms` | Rooms you had found before the mod started keeping track of what you explore: `full` = drawn whole, `fog` = drawn again as you explore them. You can change it at any time. |

### Recommended for a new game

```
fog = hide
dim = 0.3
old_rooms = full
```

These are the settings the mod comes with, so there is nothing to change. The map fills in as you play. Each save slot has its own map, so a new game starts with an empty one.

Two things to know if you have already played with the mod: a new game in a slot you used before continues that slot's map (delete its `explored_<slot>.txt`, see [below](#files-the-mod-writes)), and the hidden areas you have found are shared by all slots (delete `revealed.txt` to have them hidden again). Do this while the game is closed.

### Recommended for an existing playthrough

```
fog = hide
dim = 0
old_rooms = fog
```

The map starts out empty, and every room is drawn again as you walk through it, including rooms you had already found.

If you would rather keep the rooms you have already found on the map, leave `old_rooms = full`: then only rooms you find from now on are drawn as you go.

## Files the mod writes

The mod keeps a few small files in its own folder:

| File | What is in it |
|---|---|
| `markers.txt` | your markers and their colours |
| `revealed.txt` | the hidden areas you have found |
| `explored_0.txt`, `explored_1.txt`, ... | the parts of each room you have explored, one file per save slot (0 is the first slot) |
| `fog\*.png` | pictures of the rooms you have explored in part; the mod makes them again when needed |

The explored parts are kept for each save slot; markers and found hidden areas are shared by all slots. To start the map of a slot over, delete its `explored_<slot>.txt` while the game is closed. (`explored.txt` is the file of version 1.1; it is only read, to carry your map over.) Keep the text files when you update the mod to keep your markers and your map.

## Updating and uninstalling

- **Update.** Close the game and extract the new zip into `ue4ss\Mods`, replacing the files. Your markers and your map (`markers.txt`, `revealed.txt`, `explored*.txt`) are not in the zip, so they stay. `settings.txt` is replaced: if you changed it, set it again.
- **Update from 1.1.** What you have explored is carried over from `explored.txt` the first time you load each save.
- **Update from 1.0.** Rooms you have already found stay drawn whole; new ones are drawn as you explore. To have the whole map drawn again, see [Recommended for an existing playthrough](#recommended-for-an-existing-playthrough).
- **Switch the mod off.** Delete (or rename) `ue4ss\Mods\DetailedMap\enabled.txt`.
- **Remove it.** Delete the `ue4ss\Mods\DetailedMap` folder.
- **Remove UE4SS too.** Delete `dwmapi.dll` and the `ue4ss` folder from `Win64`. The game is then exactly as installed by Steam.

Your saves are not affected by any of these.

## Notes and known limits

- **Installing on an existing playthrough.** Hidden areas you found before installing the mod may not appear on the map: you may have to visit them again. The mod has no way to know which hidden areas you have already visited, because the game does not keep that information. Sometimes entering the room is enough: when the game removes a fake wall you broke earlier, the mod notices it and draws the area.
- **Some rooms are dark.** The pictures were taken in the game and brightened a little, but a few rooms are almost black there, too; their dark parts show as plain dark shapes. A few pictures caught an enemy's attack or a poison cloud.
- **The map follows you with a short delay.** The picture of the room you are in is updated about once a second.
- **Lines may flash.** Right after loading, or when you open the map, a few connection lines you have not discovered yet may show for a moment before the mod hides them.
- **Pictures load gradually.** Right after the game loads, the room pictures are read in gradually over a few seconds (the closest rooms first) so that the game does not stutter. Until then a room may briefly show its original rectangle.
- **Names follow the game's language.** Respite names come from the game itself and follow its language; if that fails, English names are used.
- **Only the Steam version was tested.** Other versions (other stores, other game builds) were not tested.
- **Linux / Steam Deck (not tested).** UE4SS under Proton usually needs the launch option `WINEDLLOVERRIDES="dwmapi=n,b" %command%`.
- **Conflicts.** Other mods that change the map screen may conflict with this one.
- **Diagnostics.** `F6` while the map is open writes diagnostics (room and view positions) to `UE4SS.log`. It is only useful for bug reports.

## Troubleshooting

- **The map is almost empty.** That is how `fog = hide` with `old_rooms = fog` looks at first: rooms are drawn as you walk through them. Set `old_rooms = full` to see the rooms you had found before, or `fog = off` to draw whole rooms again (see [Settings](#settings)).
- **Rooms are still drawn whole as soon as you enter them.** Check `fog` in `settings.txt`. On an existing playthrough, rooms you had already found stay whole unless you set `old_rooms = fog`.
- **The minimap is gone.** The game has its own minimap button (by default a click of the right stick, or **Q** on the keyboard) that changes the minimap's size and can hide it. Press it until the minimap is back.
- **The map looks like the original one.** Open `ue4ss\UE4SS.log` and search for `DetailedMap`.
  - `Mod 'DetailedMap' has enabled.txt, starting mod.` followed by `v36 loaded` means the mod is running.
  - An `Error loading script` line names the problem.
  - No `DetailedMap` lines at all means UE4SS did not find the mod folder (check the folder tree above), or UE4SS itself is not running (no `UE4SS.log` at all: check that `dwmapi.dll` is next to the game's `.exe`).
- **The game crashes at start after installing UE4SS.** Make sure you used UE4SS **v4.0.0** and extracted it into `Binaries\Win64`, not into the game's root folder.

## How the map was made

The shapes of the rooms, the layout and the routing of the lines were generated from the game's level data by the Python scripts in [`tools/`](tools/README.md). The pictures of the rooms were taken in the game, one per room, and cut out by those shapes. They are not needed to play with the mod.

## License

The mod's code and the tools are released under the MIT License (see [LICENSE](LICENSE)). This does not cover the game's own content: the room pictures show the game's art, which belongs to its owners.

# Changelog

## 1.2.0

The rooms on the map are now pictures of the actual rooms (mod script v36).

- Every room is shown as it looks in the game, cut to its real shape, on the big map, the minimap and the fast travel map. The outline tells whether the room is complete (teal: not yet, orange: complete).
- Rooms still open as you explore them, and hidden areas stay hidden until found.
- Every save slot now has its own explored parts (`explored_0.txt`, `explored_1.txt`, ...). What you explored with 1.1 is carried over. Markers and found hidden areas are still shared by all slots.
- A new game opens from its very first room.
- The player icon is drawn on top of the room's picture; the blue frame around the current room is gone.
- The download is much bigger (about 90 MB) because of the pictures. The layout is the same as before.

## 1.1.0

The map now draws itself as you explore (mod script v35, map data v38).

- Only the parts of a room that have been on your screen are drawn; the rest is added as you go, on the big map and the minimap.
- Connection lines appear once you have seen the doors at both ends; respite icons and names once you have seen the respite.
- New `settings.txt`: `fog = hide`, `dim` or `off`, and `old_rooms` for rooms found before this version. The README has recommended settings for a new game and for an existing playthrough.
- What you have explored is kept in `explored.txt`. When you update from 1.0, rooms you have already found stay drawn whole.
- The layout and the room pictures are the same as in 1.0.0.

## 1.0.0

First public release (mod script v34, map data v37).

- Detailed room shapes on the pause menu map, the minimap and the fast travel map, in the game's colours.
- A hand-arranged layout: rooms joined by doors sit next to each other.
  - Lines go around rooms, with rounded corners, and some were bent by hand.
  - Drawing artifacts were cleaned up.
- The player icon shows the exact position in the room; the minimap is bigger and follows the player.
- The respite icon sits where the respite is.
- Hidden areas behind fake walls stay hidden until found.
- Custom markers: R2 / RT / M to place or remove, L2 / LT / N to change colour. They show on the map and the minimap, with a legend row and footer hints.
- Respite names on hover; the connection line under the pin is highlighted.

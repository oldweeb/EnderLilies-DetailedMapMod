"""Build a playable map version from a layout saved in the map editor, all steps in order.

Usage: python -I build_from_layout.py LAYOUT.json NEW_NAME ["what changed"] [--base=AUTO_BASE]
  1 apply_layout   rooms to their places, link ends (moved by hand too), hand-bent lines
  1b clean_pictures  drawing artifacts erased (tools/picture_cleanup.json)
  2 link_zones     link ends inside hidden zones
  3 route_links    lines around rooms (the user's bends first)
  4 rest_shapes    respite room shapes (name under the marker ghost)
  5 shift_layout   whole map right/down of the origin (the game can't scroll to negative places)
  6 fog_data       pixel runs of every picture (rooms/*.pix) for the mod's explored-parts fog
Then: python -I versions.py install NEW_NAME   (and copy mod/DetailedMap/Scripts/main.lua + fog.lua)
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def run(*args):
    print('>>', ' '.join(args[1:]))
    subprocess.run([sys.executable, '-I', os.path.join(HERE, args[0])] + list(args[1:]), check=True)


def main():
    layout, name = sys.argv[1], sys.argv[2]
    rest = sys.argv[3:]
    base = next((a for a in rest if a.startswith('--base=')), '--base=v23-base')
    desc = next((a for a in rest if not a.startswith('--')), 'розкладка з редактора')
    run('apply_layout.py', layout, name, desc, base)
    for tool in ('clean_pictures.py', 'link_zones.py', 'route_links.py', 'rest_shapes.py', 'shift_layout.py',
                 'fog_data.py'):
        run(tool, name)
    sys.path.insert(0, HERE)
    from versions import overview
    overview(os.path.join(os.path.dirname(HERE), 'mod', 'versions', name))
    print('done:', name)


if __name__ == '__main__':
    main()

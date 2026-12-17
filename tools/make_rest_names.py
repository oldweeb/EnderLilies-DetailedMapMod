"""Write ui/restnames.lua: English names of the rooms that have a respite (the name fast travel shows).

The mod reads the names from the game in its current language; this file is only the fallback.
Usage: python -I make_rest_names.py [ROOMS_LUA] [OUT]
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(__file__))
import locres  # noqa: E402
from pak import Pak  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAK = os.path.join(BASE, 'ENDER LILIES', 'EnderLilies', 'Content', 'Paks', 'EnderLilies-WindowsNoEditor.pak')


def main():
    rooms_lua = sys.argv[1] if len(sys.argv) > 1 else os.path.join(BASE, 'mod', 'DetailedMap', 'rooms', 'rooms.lua')
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(BASE, 'mod', 'DetailedMap', 'ui', 'restnames.lua')
    rows = [m[1] for m in re.finditer(r'^\s*(\w+) = \{.*\brest = \{', open(rooms_lua, encoding='utf-8').read(), re.M)]
    texts = locres.parse(Pak(PAK).read('../../../EnderLilies/Content/Localization/StringTables/en-US/StringTables.locres'))
    names = texts['ST_GameMap']
    with open(out, 'w', encoding='utf-8') as f:
        f.write('-- English names of the rooms with a respite (fallback; the mod asks the game first)\nreturn {\n')
        for row in sorted(rows):
            name = names.get(row, row).replace('\\', '\\\\').replace('"', '\\"')
            f.write(f'    {row} = "{name}",\n')
        f.write('}\n')
    print(len(rows), 'respites ->', out)


if __name__ == '__main__':
    main()

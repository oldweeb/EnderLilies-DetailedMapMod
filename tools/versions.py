"""Saved versions of the map data, so any layout can be brought back.

    python -I versions.py list
    python -I versions.py build  NAME RULES "what changed"   # RULES: comma list or "" (see render_area.RULES)
    python -I versions.py save   NAME "what changed"         # copy mod/DetailedMap/rooms as it is now
    python -I versions.py install NAME                       # put that version into the game (game must be closed)

A version is a folder mod/versions/NAME with rooms/ (PNGs + rooms.lua + links.lua),
map.svg (picture of the whole map) and info.txt.
"""
import datetime
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
VERSIONS = os.path.join(ROOT, 'mod', 'versions')
WORK = os.path.join(ROOT, 'mod', 'DetailedMap', 'rooms')
GAME = r'D:\SteamLibrary\steamapps\common\ENDER LILIES\EnderLilies\Binaries\Win64\ue4ss\Mods\DetailedMap\rooms'


def write_info(folder, name, rules, desc):
    with open(os.path.join(folder, 'info.txt'), 'w', encoding='utf-8') as f:
        f.write(f'version: {name}\ncreated: {datetime.datetime.now():%Y-%m-%d %H:%M}\n'
                f'layout rules: {rules}\nchanges: {desc}\n')


def overview(folder):
    subprocess.run([sys.executable, '-I', os.path.join(HERE, 'export_overview.py'), os.path.join(folder, 'map.svg'), '0.3',
                    os.path.join(folder, 'rooms')], check=True)


def build(name, rules, desc):
    folder = os.path.join(VERSIONS, name)
    if os.path.exists(folder):
        sys.exit(f'{folder} exists already')
    os.makedirs(folder)
    env = dict(os.environ, DM_RULES=rules)
    subprocess.run([sys.executable, '-I', os.path.join(HERE, 'export_mod.py'), folder], check=True, env=env)
    write_info(folder, name, rules or '(none)', desc)
    overview(folder)
    print('built', folder)


def save(name, desc):
    folder = os.path.join(VERSIONS, name)
    if os.path.exists(folder):
        sys.exit(f'{folder} exists already')
    shutil.copytree(WORK, os.path.join(folder, 'rooms'))
    write_info(folder, name, os.environ.get('DM_RULES', 'default'), desc)
    overview(folder)
    print('saved', folder)


def game_running():
    out = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq EnderLiliesSteam-Win64-Shipping.exe'],
                         capture_output=True, text=True).stdout
    return 'EnderLiliesSteam' in out


def install(name):
    src = os.path.join(VERSIONS, name, 'rooms')
    if not os.path.isdir(src):
        sys.exit(f'no such version: {name}')
    if game_running():
        sys.exit('the game is running: close it first')
    if os.path.isdir(GAME):
        shutil.rmtree(GAME)
    shutil.copytree(src, GAME)
    with open(os.path.join(VERSIONS, 'INSTALLED.txt'), 'w', encoding='utf-8') as f:
        f.write(f'{name}\n{datetime.datetime.now():%Y-%m-%d %H:%M}\n')
    print('installed', name, '->', GAME)


def listing():
    cur = ''
    p = os.path.join(VERSIONS, 'INSTALLED.txt')
    if os.path.exists(p):
        cur = open(p, encoding='utf-8').read().split('\n')[0]
    for n in sorted(os.listdir(VERSIONS)) if os.path.isdir(VERSIONS) else []:
        info = os.path.join(VERSIONS, n, 'info.txt')
        if os.path.exists(info):
            ch = [line for line in open(info, encoding='utf-8') if line.startswith('changes:')]
            print(('* ' if n == cur else '  ') + n + '  ' + (ch[0][8:].strip() if ch else ''))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'list'
    if cmd == 'build':
        build(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else '')
    elif cmd == 'save':
        save(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else '')
    elif cmd == 'install':
        install(sys.argv[2])
    else:
        listing()

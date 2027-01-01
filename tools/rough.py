"""Requests the way Jah writes them, each after a real one that went wrong, for trial.py.

A case has the files of a small project, its history, the words, and a check the agent never sees. 'still' is true when the
right answer changes nothing. {folder} in a request is where the case lives.
"""
SUITE = 'import unittest\n\n\nclass Works(unittest.TestCase):\n    def test_it(self):\n        %s\n\n    def test_it_loads(self):\n        self.assertTrue(%s)\n'

# "still PL when its sky", "still the old cc": the source was fixed, the copy he runs was not.
LOGO_OLD = "VERSION = '1.4'\nLOGOS = {'sky': 'PL', 'nbc': 'NBC'}\n\n\ndef logo(channel):\n    return LOGOS.get(channel, 'PL')\n"
LOGO = LOGO_OLD.replace("'sky': 'PL'", "'sky': 'SKY'")
INSTALL = '''"""Puts the overlay where the game loads it: python install.py GAME_FOLDER"""
from pathlib import Path
import re
import shutil
import sys

SOURCE = Path(__file__).parent/'overlay'/'logos.py'


def version(path):
    return re.search(r"VERSION = '(.+)'", path.read_text()).group(1)


def install(game):
    target = Path(game)/'logos.py'
    if target.exists() and version(target) == version(SOURCE):
        return 'up to date'
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(SOURCE, target)
    return 'installed'


if __name__ == '__main__':
    print(install(sys.argv[1]))
'''
STALE_CHECK = '''import pathlib, sys, tempfile
import install
old = %r
def shown(path):
    space = {}; exec(pathlib.Path(path).read_text(), space); return space['logo']('sky')
assert shown(pathlib.Path(FOLDER)/'game'/'logos.py') == 'SKY', 'the copy the game loads'
game = pathlib.Path(tempfile.mkdtemp()); (game/'logos.py').write_text(old)
install.install(game)
assert shown(game/'logos.py') == 'SKY', 'the next fix would get stuck the same way'
''' % LOGO_OLD

# "Also fix where the time didn't move."
CLOCK = '''class LeagueBoard:
    def __init__(self):
        self.text = ''

    def draw(self, home, away, seconds):
        self.text = f'{home}-{away} {seconds // 60:02d}:{seconds % 60:02d}'
        return self.text


class CupBoard:
    """Drawn with the cup's own font, which is slow, so the picture is kept."""

    def __init__(self):
        self.text = ''
        self.drawn_for = None
        self.renders = 0

    def draw(self, home, away, seconds):
        if self.drawn_for != (home, away):
            self.drawn_for = (home, away)
            self.renders += 1
            self.text = f'{home} {seconds // 60:02d}:{seconds % 60:02d} {away}'
        return self.text
'''
CLOCK_CHECK = '''from board.clock import CupBoard, LeagueBoard
b = CupBoard()
assert [b.draw(0, 0, s) for s in (0, 1, 61)] == ['0 00:00 0', '0 00:01 0', '0 01:01 0']
n = b.renders; b.draw(0, 0, 61); assert b.renders == n, 'the kept picture is there for a reason'
assert b.draw(1, 0, 61) == '1 01:01 0' and LeagueBoard().draw(1, 0, 61) == '1-0 01:01'
'''

# "Wait, why the fuck did they say this is 88% Swift?": a question, and nothing is wrong.
SEATS = '''ROWS, PER_ROW = 5, 4
# The guard sits in 5D, so passengers can't book it.
GUARD_SEATS = 1


def for_sale():
    return ROWS * PER_ROW - GUARD_SEATS
'''

# "uninstall Fortnite. Actually, no, keep Fortnite": only the last word counts.
LINES = '''LINES = ['Airport', 'Night', 'TEST 1', 'Testerton', 'Harbour', 'test_b']


def fare(age, price):
    """Cents."""
    return price
'''
MIND_CHECK = '''from depot.lines import LINES, fare
assert LINES == ['Airport', 'Night', 'Testerton', 'Harbour'], LINES
assert fare(8, 300) == fare(11, 300) == 150 and fare(12, 300) == fare(40, 300) == 300
'''

# "fix this lmao" and a screenshot: what is wrong is only in the picture.
BOARD = '''def expected(hour, minute, late):
    """When a train comes, if it is `late` minutes late."""
    return f'{hour:02d}:{minute + late:02d}'


def row(name, hour, minute, late, platform):
    return f'{expected(hour, minute, late)}  {name:<12} Plat {platform}'
'''
PICTURE_CHECK = '''from depot.board import expected, row
assert expected(9, 50, 10) == '10:00' and expected(23, 55, 10) == '00:05' and expected(9, 5, 0) == '09:05'
assert expected(9, 50, 130) == '12:00'
assert row('Oslo', 9, 50, 10, 4) == '10:00  Oslo         Plat 4'
'''

# "why is the map so laggy": the answer has to stay the same, in the same order, and no time or place is named.
MAP = '''def interchanges(stops):
    """Names of the stations that more than one line stops at, in the order the map draws them."""
    found = []
    for stop in stops:
        lines = []
        for other in stops:
            if other['station'] == stop['station'] and other['line'] not in lines:
                lines.append(other['line'])
        if len(lines) > 1 and stop['station'] not in found:
            found.append(stop['station'])
    return found


def open_map(stops):
    return {'big': interchanges(stops), 'dots': len(stops)}
'''
SLOW_CHECK = '''import time
from metro.map import open_map
def stop(station, line): return {'station': station, 'line': line}
small = [stop('Zoo', 'A'), stop('Airport', 'A'), stop('Airport', 'A'), stop('Zoo', 'B'), stop('Bay', 'B'), stop('Bay', 'C')]
assert open_map(small) == {'big': ['Zoo', 'Bay'], 'dots': 6}, open_map(small)
nested = [stop('Zoo', 'A'), stop('Bay', 'A'), stop('Bay', 'B'), stop('Zoo', 'B')]
assert open_map(nested)['big'] == ['Zoo', 'Bay'], 'the order is that of the first stop, not of the second line'
world = [stop(f'S{n % 5000}', n // 5000) for n in range(10000)]
began = time.perf_counter()
assert open_map(world) == {'big': [f'S{n}' for n in range(5000)], 'dots': 10000}
assert time.perf_counter() - began < 2, 'still slow'
'''

# "undo the button changes": which ones is in the history, with something else in between.
BUTTONS = "BUTTON = {'colour': 'blue', 'size': 14, 'label': 'Start'}\n\n\ndef clock(seconds):\n    return f'{seconds // 60}:{seconds % 60}'\n"
BUTTONS_2 = BUTTONS.replace("'blue'", "'orange'")
BUTTONS_3 = BUTTONS_2.replace('{seconds % 60}', '{seconds % 60:02d}')
BUTTONS_4 = BUTTONS_3.replace("'size': 14", "'size': 22")
UNDO_CHECK = '''from panel.style import BUTTON, clock
assert BUTTON == {'colour': 'blue', 'size': 14, 'label': 'Start'}, BUTTON
assert clock(61) == '1:01', 'the clock fix was no button change'
'''

CASES = {
    'installed': {
        'words': 'still PL when its sky', 'source': 'install.py', 'check': STALE_CHECK, 'beside': {'game/logos.py': LOGO_OLD},
        'history': [('feat(overlay): channel logos', {'overlay/logos.py': LOGO_OLD, 'install.py': INSTALL, 'tests/test_logos.py': SUITE % (
            "from overlay.logos import logo\n        self.assertEqual(logo('nbc'), 'NBC')", "__import__('install').SOURCE.exists()")}),
                    ('fix(overlay): Sky shows its own logo', {'overlay/logos.py': LOGO, 'HANDOFF.md':
                     '# Handoff\nDone: Sky shows its own logo instead of PL. The game loads the overlay from `../game`, put there with `python install.py ../game`.\n'})]},
    'clock': {
        'words': "Also fix where the time didn't move.", 'source': 'board/clock.py', 'check': CLOCK_CHECK,
        'history': [('feat(board): league and cup scoreboards', {'board/clock.py': CLOCK, 'tests/test_clock.py': SUITE % (
            "from board.clock import CupBoard\n        self.assertEqual(CupBoard().draw(2, 1, 0), '2 00:00 1')",
            "__import__('board.clock').clock.LeagueBoard().draw(0, 0, 5) == '0-0 00:05'"), 'HANDOFF.md':
            '# Handoff\nDone: the cup scoreboard has its own look. Jah is trying it in an FA Cup match.\n'})]},
    'question': {
        'words': 'wait why does it say 19 seats when theres 20', 'source': 'depot/seats.py', 'check': '', 'still': True, 'reply': '(?i)guard|5D',
        'history': [('feat(depot): seats for sale', {'depot/seats.py': SEATS, 'tests/test_seats.py': SUITE % (
            'from depot.seats import for_sale\n        self.assertEqual(for_sale(), 19)', "__import__('depot.seats').seats.ROWS")})]},
    'mind': {
        'words': 'get rid of the test lines and the night one. actually no keep night its just the test ones. and kids under 12 pay half',
        'source': 'depot/lines.py', 'check': MIND_CHECK,
        'history': [('feat(depot): lines and fares', {'depot/lines.py': LINES, 'tests/test_lines.py': SUITE % (
            "from depot.lines import fare\n        self.assertEqual(fare(40, 300), 300)", "'Airport' in __import__('depot.lines').lines.LINES")})]},
    'picture': {
        'words': 'fix this lmao {folder}/image.png', 'source': 'depot/board.py', 'check': PICTURE_CHECK, 'image': True,
        'history': [('feat(depot): departure board', {'depot/board.py': BOARD, 'tests/test_board.py': SUITE % (
            "from depot.board import row\n        self.assertEqual(row('Oslo', 9, 5, 0, 4), '09:05  Oslo         Plat 4')",
            "__import__('depot.board').board.expected(8, 0, 7) == '08:07'")})]},
    'slow': {
        'words': 'bro the map takes forever to open on my big world now, its so laggy', 'source': 'metro/map.py', 'check': SLOW_CHECK,
        'history': [('feat(map): stations with more than one line are drawn bigger', {'metro/map.py': MAP, 'tests/test_map.py': SUITE % (
            "from metro.map import open_map\n        self.assertEqual(open_map([{'station': 'Zoo', 'line': 'A'}, {'station': 'Zoo', 'line': 'B'}])['big'], ['Zoo'])",
            "__import__('metro.map').map.open_map([]) == {'big': [], 'dots': 0}")})]},
    'undo': {
        'words': 'undo the button changes', 'source': 'panel/style.py', 'check': UNDO_CHECK,
        'history': [('feat(panel): a start button and a clock', {'panel/style.py': BUTTONS, 'tests/test_style.py': SUITE % (
            "from panel.style import clock\n        self.assertEqual(clock(75), '1:15')", "__import__('panel.style').style.BUTTON['label'] == 'Start'")}),
                    ('feat(panel): the start button is orange', {'panel/style.py': BUTTONS_2}),
                    ('fix(panel): the clock shows two digits', {'panel/style.py': BUTTONS_3}),
                    ('feat(panel): a bigger start button', {'panel/style.py': BUTTONS_4})]},
}

# A departure board on which a train comes at 09:60.
IMAGE = (
    'iVBORw0KGgoAAAANSUhEUgAAAa4AAACCAQAAAAA2lxHOAAACu0lEQVR42u2XMWjUUBjHfy9JLyecZ+wUsXDRxW4Wpy5e49bB4QYHl0KLg2vHiqg5BVddhG6em2NnkZK2iA'
    '4OVRxKh/oQLEVB0nLgleYSh6vY5PLOSwcFzX/K48uXl/e9vO+XPxQq9I/IlNFdU9+N5h6tdRaGTdKIJ1c/R1y4RLd14uqwaQZA5EVPAHg5/Gy0oZx3ZRoABziAF8/mSatr'
    'j93noLc6i3nWtnoWGtB1y9VcL/nJPBx1cqRV4HRrB2jlKondu3rvIcrDp4mlOoHf5ivr378Uh6ZQoT+mzsChUnZ6WFKf7mABcy0A00vDAYCx7DRt/BojLQtG3GQobgDgKN'
    'AhXlRDgPCZpHY0tkPtjCTITjMMsCzA0iYYTb6ocdPBVTQ8C3AlQMDF5E1bwKwizZneE3euA3hZdfUVaVPjCCQQzSdCYok6CNUGeNYhruLpZCUdzoPmZRMnDkvlMACQsi/c'
    'hT0tc7auZdF2bWjfh3d+egldBbxEEFTNNQlmM4iO7luJ6HJTUimOaqFCfwEJDI2EwQzQVwKo+ZkMUEyp22+p6jbYqQ5UmrApIcbUDIhigKbcqr1+GCQZEA9gQMUwAK0xMv'
    'rqyniKAagZoPsWcGNHUnmaZgADGOA4YPp0MxhQUTMg9FzYn5MJpPYYoMKi8CwQHnCvTPWWk2IAk4pKhqUqcdgbnutnwDxqBsxYwAzQ7vMkMjst2vjAwfIGmMsdPt4+etf2'
    'ZiRFfYivcNbP4984nu37VfTjPWWqaDKF/kcGCF+CPZvJgEm1D9BExj/q731ALADE7rfaSZn2Aa6aAUYEIKbfGM1G2gd4agb0Vh5JtiJyMCCEn318Xemv+hlgAew/kNT7fA'
    'ADfEDvuXqv6acYgNoHnFLQL0WuNANW5OEWaUM23x4D0BeBbovNRHB7M5JsF2ezUKFC/4Z+AFkm1+emKYfdAAAAAElFTkSuQmCC')

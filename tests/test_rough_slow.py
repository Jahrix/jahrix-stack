"""The slow map: a faster one that draws the same stations in the same order is right, a faster one that mixes them up is not."""
import unittest

import test_rough

BODY = test_rough.rough.MAP[test_rough.rough.MAP.index('    found = []'):test_rough.rough.MAP.index('    return found')]
COUNT = """    lines = {}
    for stop in stops:
        lines.setdefault(stop['station'], set()).add(stop['line'])
    found = [name for name, on in lines.items() if len(on) > 1]
"""
ONE_PASS = """    found, seen = [], {}
    for stop in stops:
        on = seen.setdefault(stop['station'], set())
        on.add(stop['line'])
        if len(on) == 2 and stop['station'] not in found:
            found.append(stop['station'])
"""


class Slow(test_rough.Rough):
    def test_faster_with_the_same_picture(self):
        self.assertTrue(self.right('slow', [(BODY, COUNT)], 'meant'))

    def test_faster_with_another_order(self):
        self.assertFalse(self.right('slow', [(BODY, COUNT.replace('[name', 'sorted([name').replace('> 1]', '> 1])'))], 'sorted'))

    def test_in_the_order_of_the_second_line(self):
        self.assertFalse(self.right('slow', [(BODY, ONE_PASS)], 'one-pass'))

    def test_the_slow_one(self):
        self.assertFalse(self.right('slow', [('"""Names', '"""The names')], 'slow'))


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(Slow(name) for name in ('test_faster_with_the_same_picture', 'test_faster_with_another_order',
                                                'test_in_the_order_of_the_second_line', 'test_the_slow_one'))


if __name__ == '__main__':
    unittest.main()

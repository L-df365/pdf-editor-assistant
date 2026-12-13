import unittest

from core import splitter


class PlanPartsTests(unittest.TestCase):
    def test_per_page(self):
        parts = splitter.plan_parts(3, mode=splitter.MODE_PAGE)
        self.assertEqual([(p.page, p.end) for p in parts],
                         [(1, 1), (2, 2), (3, 3)])

    def test_chunk(self):
        parts = splitter.plan_parts(7, mode=splitter.MODE_CHUNK, chunk=3)
        self.assertEqual([(p.page, p.end) for p in parts],
                         [(1, 3), (4, 6), (7, 7)])

    def test_ranges(self):
        parts = splitter.plan_parts(10, mode=splitter.MODE_RANGES,
                                    ranges_text='1-3, 5, 8-')
        self.assertEqual([(p.page, p.end) for p in parts],
                         [(1, 3), (5, 5), (8, 10)])

    def test_bad_arguments(self):
        with self.assertRaises(splitter.SplitError):
            splitter.plan_parts(0)
        with self.assertRaises(splitter.SplitError):
            splitter.plan_parts(5, mode=splitter.MODE_CHUNK, chunk=0)
        with self.assertRaises(splitter.SplitError):
            splitter.plan_parts(5, mode=splitter.MODE_RANGES, ranges_text='')
        with self.assertRaises(splitter.SplitError):
            splitter.plan_parts(5, mode=splitter.MODE_RANGES,
                                ranges_text='1-2d')


if __name__ == '__main__':
    unittest.main()

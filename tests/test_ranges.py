import unittest

from core.print_core import ranges


class RangeParsingTests(unittest.TestCase):
    def test_single_and_open_ended(self):
        self.assertEqual(ranges.parse('5', 10), [(5, 5, None)])
        self.assertEqual(ranges.parse('10-', 12), [(10, 12, None)])
        self.assertEqual(ranges.parse('-3', 12), [(1, 3, None)])

    def test_all_and_combined(self):
        self.assertEqual(ranges.parse('*', 6), [(1, 6, None)])
        self.assertEqual(
            ranges.parse('1-3, 7', 12),
            [(1, 3, None), (7, 7, None)])

    def test_clamps_to_document_length(self):
        self.assertEqual(ranges.parse('9-20', 10), [(9, 10, None)])
        self.assertEqual(ranges.parse('20-30', 10), [(10, 10, None)])

    def test_mode_suffix(self):
        parsed = ranges.parse('1-3d, 5s', 10)
        self.assertEqual(parsed[0][2], ranges.DUPLEX)
        self.assertEqual(parsed[1][2], ranges.SIMPLEX)
        self.assertTrue(ranges.has_mixed_modes(parsed))

    def test_invalid_input(self):
        with self.assertRaises(ranges.RangeError):
            ranges.parse('abc', 10)
        with self.assertRaises(ranges.RangeError):
            ranges.parse('0', 10)
        with self.assertRaises(ranges.RangeError):
            ranges.parse(123, 10)


class RangeOutputTests(unittest.TestCase):
    def test_to_cups_value(self):
        segments = ranges.parse('1-3, 5, 7-', 10)
        self.assertEqual(ranges.to_cups_value(segments), '1-3,5,7-10')

    def test_count_pages(self):
        self.assertEqual(ranges.count_pages(ranges.parse('1-3,5', 10)), 4)

    def test_describe_includes_mode(self):
        segments = ranges.parse('1-3d, 5s', 10)
        self.assertIn('双面', ranges.describe(segments))
        self.assertIn('单面', ranges.describe(segments))


if __name__ == '__main__':
    unittest.main()

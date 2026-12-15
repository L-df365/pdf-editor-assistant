import datetime
import unittest

from core.formats import natural_key
from core.naming import Namer, clean_stem, compact_pages, extract_name


class CleanStemTests(unittest.TestCase):
    def test_illegal_characters(self):
        self.assertEqual(clean_stem('a/b:c*'), 'a_b_c_')

    def test_trailing_dot_and_empty(self):
        self.assertEqual(clean_stem(' 报告. '), '报告')
        self.assertEqual(clean_stem('   '), 'file')

    def test_reserved_name(self):
        self.assertTrue(clean_stem('CON').startswith('_'))


class NamerTests(unittest.TestCase):
    def test_tokens_and_template(self):
        namer = Namer(template='{name}_{n}', start=3, step=2, digits=3,
                      now=datetime.datetime(2026, 12, 13))
        self.assertEqual(namer.tokens(1, 4, 5, 6)['n'], '005')
        names = namer.build_names('report.pdf', [(1, 1), (2, 3), (4, 4)])
        self.assertEqual(names[0], 'report_003.pdf')
        self.assertEqual(names[1], 'report_005.pdf')
        self.assertEqual(names[2], 'report_007.pdf')

    def test_name_list_overrides_template(self):
        namer = Namer(names=['张三.pdf', '   ', '李四'])
        names = namer.build_names('report.pdf', [(1, 1), (2, 2), (3, 3)])
        self.assertEqual(names, ['张三.pdf', 'report_2.pdf', '李四.pdf'])

    def test_reserved_names_get_serial(self):
        namer = Namer(template='固定')
        names = namer.build_names('a.pdf', [(1, 1), (2, 2), (3, 3)],
                                  reserved=['固定.pdf', '固定 (2).pdf'])
        self.assertEqual(names, ['固定 (3).pdf', '固定 (4).pdf',
                                 '固定 (5).pdf'])

    def test_unknown_token(self):
        namer = Namer(template='{unknown}')
        with self.assertRaises(Exception):
            namer.build_names('a.pdf', [(1, 1)])


class PageNameTests(unittest.TestCase):
    def test_compact_pages(self):
        self.assertEqual(compact_pages([1, 2, 3, 5]), '1-3, 5')

    def test_extract_name(self):
        self.assertEqual(extract_name('/tmp/报告.pdf', [2, 3, 4]),
                         '报告 第2-4页.pdf')


class NaturalSortTests(unittest.TestCase):
    def test_numbers_compare_numerically(self):
        names = ['7.10.pdf', '7.2.pdf', '7.1.pdf']
        self.assertEqual(sorted(names, key=natural_key),
                         ['7.1.pdf', '7.2.pdf', '7.10.pdf'])

    def test_dates_compare_numerically(self):
        names = ['2026-12-10.pdf', '2026-12-9.pdf', '2026-2-1.pdf']
        self.assertEqual(sorted(names, key=natural_key),
                         ['2026-2-1.pdf', '2026-12-9.pdf',
                          '2026-12-10.pdf'])


if __name__ == '__main__':
    unittest.main()

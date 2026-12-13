import unittest

from core import converter
from core.backends.base import ConversionBackend


class FirstBackend:
    name = 'first'

    def convert_to_pdf(self, path, output_dir=None):
        raise RuntimeError('first backend failed')


class SecondBackend:
    name = 'second'
    available = True

    def convert_to_pdf(self, path, output_dir=None):
        return '/tmp/fallback.pdf'


class SecondClass:
    name = 'second'

    def is_available(self):
        return SecondBackend.available

    def convert_to_pdf(self, path, output_dir=None):
        return '/tmp/fallback.pdf'


class FallbackTests(unittest.TestCase):
    def setUp(self):
        self.original = converter._BACKEND_CLASSES
        converter._BACKEND_CLASSES = (FirstBackend, SecondClass)

    def tearDown(self):
        converter._BACKEND_CLASSES = self.original

    def make_converter(self):
        obj = converter.DocumentConverter.__new__(
            converter.DocumentConverter)
        obj._requested = 'first'
        obj._backend = FirstBackend()
        return obj

    def test_falls_back_when_first_fails(self):
        obj = self.make_converter()
        self.assertEqual(obj.convert_to_pdf('in.docx'), '/tmp/fallback.pdf')

    def test_raises_original_error_without_fallback(self):
        SecondBackend.available = False
        try:
            obj = self.make_converter()
            with self.assertRaisesRegex(RuntimeError, 'first backend failed'):
                obj.convert_to_pdf('in.docx')
        finally:
            SecondBackend.available = True


class DefaultBatchTests(unittest.TestCase):
    """ConversionBackend.convert_to_pdfs 默认实现的契约。"""

    def setUp(self):
        class Backend(ConversionBackend):
            def convert_to_pdf(self, path, output_dir=None):
                if 'bad' in path:
                    raise RuntimeError('cannot convert')
                return '/tmp/out/' + path + '.pdf'

        self.backend = Backend()

    def test_length_and_order_match_input(self):
        pairs = self.backend.convert_to_pdfs(['a.docx', 'b.xlsx'])
        self.assertEqual(len(pairs), 2)
        self.assertEqual(pairs[0][0], '/tmp/out/a.docx.pdf')
        self.assertEqual(pairs[1][0], '/tmp/out/b.xlsx.pdf')

    def test_single_failure_does_not_break_batch(self):
        pairs = self.backend.convert_to_pdfs(['a.docx', 'bad.doc', 'b.xlsx'])
        self.assertTrue(pairs[0][0])
        self.assertIsNone(pairs[1][0])
        self.assertIn('cannot convert', pairs[1][1])
        self.assertTrue(pairs[2][0])

    def test_pdf_passes_through(self):
        pairs = self.backend.convert_to_pdfs(['/some/file.pdf'])
        self.assertEqual(pairs[0][0], '/some/file.pdf')
        self.assertEqual(pairs[0][1], '')


if __name__ == '__main__':
    unittest.main()

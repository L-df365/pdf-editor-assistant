import unittest

from core import converter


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


if __name__ == '__main__':
    unittest.main()

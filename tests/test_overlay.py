import io
import os
import tempfile
import unittest
from unittest.mock import patch

import pymupdf
from PIL import Image

import core.overlay as overlay_mod
from core.overlay import (DPI_DEFAULT, DPI_MAX, DPI_MIN, Overlay, OverlayStore,
                          _selection_bytes, apply_overlays, clamp_dpi,
                          clipboard_image, fit_image_rect, flatten_document,
                          load_overlays, save_overlays)
from core.pdf_document import PDFDocument


def make_pdf(path, text='原始文字 KEEP_ME'):
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), text, fontsize=14)
    doc.save(path)
    doc.close()
    return path


def make_image(path, color=(255, 0, 0)):
    img = Image.new('RGBA', (40, 30), color)
    img.save(path)
    img.close()
    return path


class OverlayStoreTests(unittest.TestCase):

    def test_add_image_from_file_and_pil(self):
        store = OverlayStore()
        with tempfile.TemporaryDirectory() as tmp:
            path = make_image(os.path.join(tmp, 'stamp.png'))
            with Image.open(path) as img:
                first = store.add_image(0, (10, 10, 50, 40), path=path)
                second = store.add_image(0, (60, 10, 100, 40), image=img)
        self.assertEqual(len(store), 2)
        self.assertEqual(first.kind, 'image')
        self.assertEqual(first.image_size, (40, 30))
        self.assertEqual(second.label, '截图')
        self.assertTrue(second.image_bytes.startswith(b'\x89PNG'))

    def test_missing_image_raises(self):
        store = OverlayStore()
        with self.assertRaises(FileNotFoundError):
            store.add_image(0, (0, 0, 10, 10), path='/no/such/image.png')

    def test_add_watermark_defaults(self):
        store = OverlayStore()
        item = store.add_watermark(1, (50, 50, 300, 100), '内部资料')
        self.assertEqual(item.kind, 'text')
        self.assertEqual(item.text, '内部资料')
        self.assertLess(item.opacity, 1.0)
        self.assertGreater(item.rotation, 0)

    def test_page_numbers_cover_all_pages(self):
        doc = pymupdf.open()
        doc.new_page()
        doc.new_page()
        store = OverlayStore()
        added = store.add_page_numbers(doc, start=5, position='bottom-left')
        self.assertEqual(len(added), 2)
        self.assertEqual([o.text for o in added], ['5', '6'])
        self.assertEqual([o.page for o in added], [0, 1])
        self.assertLess(added[0].rect.x0, added[0].rect.x1)
        self.assertGreater(added[0].rect.y0, 700)
        doc.close()

    def test_page_number_rejects_bad_position(self):
        doc = pymupdf.open()
        doc.new_page()
        store = OverlayStore()
        with self.assertRaises(ValueError):
            store.add_page_numbers(doc, position='middle')
        doc.close()

    def test_remove_and_update(self):
        store = OverlayStore()
        item = store.add_text(0, (0, 0, 100, 50), 'x')
        self.assertTrue(store.remove(item.id))
        self.assertFalse(store.remove(item.id))
        item = store.add_text(0, (0, 0, 100, 50), 'y')
        changed = store.update(item.id, rect=(5, 5, 50, 25), text='z')
        self.assertEqual(changed.text, 'z')
        self.assertEqual(round(changed.rect.x0), 5)
        self.assertEqual(len(store), 1)

    def test_bad_rect_rejected(self):
        store = OverlayStore()
        with self.assertRaises(ValueError):
            store.add_text(0, (10, 10, 10, 10), 'x')
        with self.assertRaises(ValueError):
            store.add_text(0, (0, 0, 10), 'x')

    def test_serialization_roundtrip_with_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_image(os.path.join(tmp, 'a.png'))
            store = OverlayStore()
            store.add_image(0, (1, 2, 41, 32), path=path)
            store.add_watermark(0, (10, 10, 200, 60), '草稿')
            payload = store.to_json()
            restored = OverlayStore.from_json(payload)
        self.assertEqual(len(restored), 2)
        image = restored.for_page(0)[0]
        self.assertEqual(image.image_size, (40, 30))
        self.assertTrue(image.image_bytes.startswith(b'\x89PNG'))
        text = [o for o in restored if o.kind == 'text'][0]
        self.assertEqual(text.text, '草稿')


class PersistenceTests(unittest.TestCase):

    def test_overlays_survive_pdf_save_and_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_pdf(os.path.join(tmp, 'a.pdf'))
            image_path = make_image(os.path.join(tmp, 'stamp.png'))
            doc = PDFDocument()
            try:
                doc.open(path)
                doc.add_image_overlay(0, (100, 100, 140, 130), path=image_path)
                doc.add_watermark(0, (80, 400, 400, 450), '内部')
                doc.save()
                doc.close()
                doc.open(path)
                self.assertEqual(len(doc.overlays), 2)
                self.assertEqual(doc.overlays.for_page(0)[0].label, 'stamp.png')
            finally:
                doc.dispose()

    def test_load_on_plain_pdf_returns_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_pdf(os.path.join(tmp, 'plain.pdf'))
            doc = pymupdf.open(path)
            self.assertEqual(len(load_overlays(doc)), 0)
            doc.close()

    def test_corrupt_attachment_is_ignored(self):
        doc = pymupdf.open()
        doc.new_page()
        doc.embfile_add('pdf-editor-overlays.json', b'not json')
        try:
            self.assertEqual(len(load_overlays(doc)), 0)
        finally:
            doc.close()


class UndoTests(unittest.TestCase):

    def test_overlay_add_and_remove_undo(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_pdf(os.path.join(tmp, 'a.pdf'))
            image_path = make_image(os.path.join(tmp, 's.png'))
            doc = PDFDocument()
            try:
                doc.open(path)
                doc.add_image_overlay(0, (0, 0, 30, 30), path=image_path)
                self.assertEqual(len(doc.overlays), 1)
                doc.undo()
                self.assertEqual(len(doc.overlays), 0)
                doc.redo()
                self.assertEqual(len(doc.overlays), 1)
                doc.remove_overlay(list(doc.overlays)[0].id)
                self.assertEqual(len(doc.overlays), 0)
                doc.undo()
                self.assertEqual(len(doc.overlays), 1)
            finally:
                doc.dispose()


class FlattenTests(unittest.TestCase):

    def test_flatten_removes_text_layer_and_keeps_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_pdf(os.path.join(tmp, 'a.pdf'))
            doc = PDFDocument()
            try:
                doc.open(path)
                self.assertIn('KEEP_ME', doc.doc[0].get_text())
                out = os.path.join(tmp, 'flat.pdf')
                doc.flatten(out, dpi=150)
                flat = pymupdf.open(out)
                try:
                    self.assertEqual('KEEP_ME' in flat[0].get_text(), False)
                    self.assertEqual(flat[0].get_text().strip(), '')
                    self.assertAlmostEqual(flat[0].rect.width, 595, places=0)
                    self.assertAlmostEqual(flat[0].rect.height, 842, places=0)
                finally:
                    flat.close()
            finally:
                doc.dispose()

    def test_flatten_bakes_overlay_into_pixels(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_pdf(os.path.join(tmp, 'a.pdf'))
            image_path = make_image(os.path.join(tmp, 'green.png'),
                                    color=(0, 255, 0))
            doc = PDFDocument()
            try:
                doc.open(path)
                doc.add_image_overlay(0, (100, 100, 200, 180), path=image_path)
                out = os.path.join(tmp, 'flat.pdf')
                doc.flatten(out, dpi=DPI_MIN)
                flat = pymupdf.open(out)
                try:
                    pix = flat[0].get_pixmap(dpi=72)
                    # 覆盖区域中心应该是绿色（被贴图盖住了）
                    x = int(150 / 595 * pix.width)
                    y = int(140 / 842 * pix.height)
                    idx = (y * pix.width + x) * pix.n
                    self.assertGreater(pix.samples[idx + 1],
                                       pix.samples[idx] + 60)
                finally:
                    flat.close()
                # 工程版没有被压平，覆盖层还在，原文字也还在
                self.assertEqual(len(doc.overlays), 1)
                self.assertIn('KEEP_ME', doc.doc[0].get_text())
            finally:
                doc.dispose()

    def test_dpi_affects_file_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_pdf(os.path.join(tmp, 'a.pdf'))
            doc = PDFDocument()
            sizes = {}
            try:
                doc.open(path)
                for dpi in (72, 200):
                    out = os.path.join(tmp, 'flat-{}.pdf'.format(dpi))
                    doc.flatten(out, dpi=dpi)
                    sizes[dpi] = os.path.getsize(out)
                self.assertGreater(sizes[200], sizes[72])
            finally:
                doc.dispose()

    def test_clamp_dpi(self):
        self.assertEqual(clamp_dpi(None), DPI_DEFAULT)
        self.assertEqual(clamp_dpi('abc'), DPI_DEFAULT)
        self.assertEqual(clamp_dpi(0), DPI_MIN)
        self.assertEqual(clamp_dpi(99999), DPI_MAX)
        self.assertEqual(clamp_dpi(150), 150)

    def test_fit_image_rect_keeps_aspect_ratio(self):
        """宽图装进方框：按宽度缩放、垂直居中，不拉变形。"""
        rect = fit_image_rect((100, 100, 400, 400), 800, 200)
        self.assertAlmostEqual(rect.width / rect.height, 4.0, places=3)
        self.assertAlmostEqual((rect.y0 + rect.y1) / 2, 250, places=3)
        self.assertEqual(rect.x0, 100)
        self.assertEqual(rect.x1, 400)

    def test_fit_image_rect_tall_image(self):
        rect = fit_image_rect((100, 100, 400, 400), 100, 400)
        self.assertAlmostEqual(rect.width / rect.height, 0.25, places=3)
        self.assertAlmostEqual((rect.x0 + rect.x1) / 2, 250, places=3)

    def test_add_image_defaults_to_aspect_ratio(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_pdf(os.path.join(tmp, 'a.pdf'))
            png = os.path.join(tmp, 'wide.png')
            Image.new('RGB', (800, 200), (255, 0, 0)).save(png)
            doc = PDFDocument()
            doc.open(path)
            try:
                overlay = doc.add_image_overlay(0, (100, 100, 400, 400),
                                               path=png)
                self.assertAlmostEqual(overlay.rect.width / overlay.rect.height,
                                       4.0, places=3)
            finally:
                doc.dispose()

    def test_selection_bytes_variants(self):
        """Tk 交回二进制的形式不止一种，尤其本机实测的 0x89 0x50 十六进制串。"""
        data = b'\x89PNG\r\n\x1a\n\x00\xff'
        self.assertEqual(_selection_bytes(data), data)
        self.assertEqual(_selection_bytes(bytearray(data)), data)
        self.assertEqual(_selection_bytes(data.decode('latin-1')), data)
        hex_text = ' '.join('0x{:02x}'.format(b) for b in data)
        self.assertEqual(_selection_bytes(hex_text), data)
        surrogate = data.decode('utf-8', 'surrogateescape')
        self.assertEqual(_selection_bytes(surrogate), data)

    @patch.object(overlay_mod, '_qt_clipboard_image', return_value=None)
    def test_clipboard_image_from_tk_selection(self, _qt):
        """本机 Tk 把 image/png 读成 '0x89 0x50 ...'，必须还原回字节。"""
        class FakeRoot:
            def __init__(self, data, targets):
                self._data = data
                self._targets = targets

            def selection_get(self, selection, type):
                if type == 'TARGETS':
                    return self._targets
                if type == 'image/png' and self._data:
                    # 真实 Tk 8.6 在 Python 3 下给的就是十六进制文本
                    return ' '.join('0x{:02x}'.format(b) for b in self._data)
                raise RuntimeError('no such target')

        buffer = io.BytesIO()
        Image.new('RGB', (120, 60), (20, 120, 200)).save(buffer, format='PNG')
        image = clipboard_image(FakeRoot(buffer.getvalue(), 'TARGETS image/png'))
        self.assertIsNotNone(image)
        self.assertEqual(image.size, (120, 60))
        self.assertEqual(image.getpixel((10, 10)), (20, 120, 200))

    @patch.object(overlay_mod, '_qt_clipboard_image')
    def test_clipboard_image_prefers_qt(self, qt):
        """Qt 截图工具的图片优先走 Qt 通道，不必再碰 Tk selection。"""
        expected = Image.new('RGB', (8, 6), (7, 8, 9))
        qt.return_value = expected

        class BrokenRoot:
            def selection_get(self, *args, **kwargs):
                raise AssertionError('Qt 已拿到图片时不应再读 Tk 通道')

        self.assertIs(clipboard_image(BrokenRoot()), expected)

    @patch.object(overlay_mod, '_qt_clipboard_image', return_value=None)
    def test_clipboard_image_returns_none_when_empty(self, _qt):
        class FakeRoot:
            def selection_get(self, selection, type):
                raise RuntimeError('no clipboard')

        # 没有图片时也要返回 None 而不是抛异常
        self.assertIsNone(clipboard_image(FakeRoot()))

    def test_apply_overlays_does_not_modify_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = make_pdf(os.path.join(tmp, 'a.pdf'))
            doc = pymupdf.open(path)
            store = OverlayStore()
            store.add_text(0, (50, 300, 300, 350), '附加内容')
            apply_overlays(doc, store)
            self.assertEqual('附加内容' in doc[0].get_text(), True)
            # 原文件仍不含覆盖层文字
            doc.close()
            reopened = pymupdf.open(path)
            self.assertNotIn('附加内容', reopened[0].get_text())
            reopened.close()


if __name__ == '__main__':
    unittest.main()

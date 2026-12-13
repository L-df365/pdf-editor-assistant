import itertools
import os
import shutil
import pymupdf
import tempfile
from .converter import DocumentConverter
from .formats import IMAGE_EXTS
from .log import record
from .overlay import (DPI_DEFAULT, OverlayStore, apply_overlays,
                      flatten_document, load_overlays, render_page_with_overlays,
                      save_overlays)

#: 文档实例编号：同一个 PDFDocument 换文件时 revision 会重新数，
#: 光看 revision 会让新文件的页图沿用旧文件的缓存。
_SERIALS = itertools.count(1)


class ChangeHistory:
    """基于快照的撤销/重做。

    页面级操作（插入/删除/移动/旋转）在 PDF 里没有稳定的逆操作，
    统一用「操作前后各存一份快照」实现，代价是每次改动写一次临时文件。
    """

    def __init__(self, limit=5, temp_dir=None):
        self.limit = limit
        self.temp_dir = temp_dir or tempfile.mkdtemp(prefix='pdf_hist_')
        self._states = []
        self._index = -1
        self._serial = 0

    def reset(self):
        self._clear_files()
        self._states = []
        self._index = -1

    def _clear_files(self):
        for path in self._states:
            try:
                os.remove(path)
            except OSError:
                pass

    def _write(self, doc):
        self._serial += 1
        path = os.path.join(self.temp_dir, 'state-{}.pdf'.format(self._serial))
        doc.save(path)
        return path

    def capture(self, doc):
        """记录当前状态（打开文档或首次操作时调用）。"""
        if self._index < 0:
            self._states = [self._write(doc)]
            self._index = 0

    def commit(self, doc):
        """提交一次改动，成为新的可回退状态。"""
        self.capture(doc)
        # 丢掉重做分支：快照文件也要一起删，别在临时目录里攒垃圾
        for stale in self._states[self._index + 1:]:
            try:
                os.remove(stale)
            except OSError:
                pass
        del self._states[self._index + 1:]
        self._states.append(self._write(doc))
        self._index = len(self._states) - 1
        while len(self._states) > self.limit + 1:
            stale = self._states.pop(0)
            try:
                os.remove(stale)
            except OSError:
                pass
            self._index -= 1

    @property
    def can_undo(self):
        return self._index > 0

    @property
    def can_redo(self):
        return 0 <= self._index < len(self._states) - 1

    @property
    def undo_steps(self):
        return max(self._index, 0)

    @property
    def redo_steps(self):
        return max(len(self._states) - 1 - self._index, 0)

    def _restore(self, doc, path):
        doc.close()
        return pymupdf.open(path)

    def undo(self, doc):
        if not self.can_undo:
            return None
        self._index -= 1
        return self._restore(doc, self._states[self._index])

    def redo(self, doc):
        if not self.can_redo:
            return None
        self._index += 1
        return self._restore(doc, self._states[self._index])


class PDFDocument:
    """PDF 文档操作封装。"""

    def __init__(self):
        self.doc = None
        self.filepath = None
        self.converter = DocumentConverter()
        self.overlays = OverlayStore()
        self._temp_dir = tempfile.mkdtemp(prefix='pdf_edit_')
        self._modified = False
        #: 文档内容的版本号：每次改动 +1。预览要拿它判断缓存是否过期 ——
        #: 旋转 / 排序之后页图会变，光看页码是看不出来的。
        self._revision = 0
        self._serial = next(_SERIALS)
        #: 页面尺寸缓存：瀑布流每次滚动都要算全文档的页高，
        #: 几百页的 PDF 每次都 load_page 会明显拖慢滚动。
        #: 值带上版本号，改动后自动失效。
        self._size_cache = {}
        self.history = ChangeHistory(limit=5, temp_dir=self._temp_dir)

    @property
    def page_count(self):
        return self.doc.page_count if self.doc is not None else 0

    @property
    def is_modified(self):
        return self._modified

    @property
    def revision(self):
        """内容版本号（改动一次 +1；预览缓存用它判断要不要重画）。"""
        return self._revision

    @property
    def serial(self):
        """实例编号（同一个对象换文件后也不会重复，缓存要一起看它）。"""
        return self._serial

    def _touch(self):
        self._revision += 1
        self._size_cache.clear()

    def open(self, filepath):
        self.close()
        doc = pymupdf.open(filepath)
        self.doc = doc
        self.filepath = filepath
        self.overlays = load_overlays(doc)
        self._modified = False
        self._touch()
        self.history.reset()
        # 注意：这里**不做快照**。几百 MB 的 PDF 在打开时整份复制一遍
        # 要占掉好几百 MB 磁盘和好几秒，打开大文件会像卡死。
        # 第一次真正改动前再快照（见 _ensure_history_base）。

    def close(self):
        # 注意：不能写 `if self.doc:` —— 已关闭的文档 bool() 会抛
        # ValueError(document closed)，这里一律用 `is not None` 判断。
        if self.doc is not None:
            try:
                self.doc.close()
            except Exception as exc:
                record('pdf', '关闭文档时出错', exc)
            self.doc = None
            self.filepath = None
            self.overlays = OverlayStore()
            self._touch()

    def dispose(self):
        """退出时清理临时文件（历史快照、转换出来的 PDF）。"""
        self.close()
        shutil.rmtree(self._temp_dir, ignore_errors=True)

    def _ensure_history_base(self):
        """第一次改动前记下原始状态（撤销用）。

        打开时不拍快照：只读大文件不该付出复制整份 PDF 的代价。
        真正要改之前再拍，这时用户已经在写操作了，慢一点可以接受。
        """
        if self.doc is not None:
            self.history.capture(self.doc)

    def thumbnail_for_width(self, page_num, target_width):
        """按目标像素宽度渲染缩略图（避免固定缩放导致裁切）。"""
        page = self.doc.load_page(page_num)
        rect = page.rect
        zoom = target_width / rect.width if rect.width else 0.2
        mat = pymupdf.Matrix(zoom, zoom)
        return page.get_pixmap(matrix=mat, alpha=False)

    def get_page_size(self, page_num):
        cached = self._size_cache.get(page_num)
        if cached and cached[0] == self._revision:
            return cached[1], cached[2]
        page = self.doc.load_page(page_num)
        width, height = page.rect.width, page.rect.height
        self._size_cache[page_num] = (self._revision, width, height)
        return width, height

    def insert_files(self, filepaths, position):
        """按给定顺序批量插入文件。

        所有需要转换的文件在**一个**转换会话里批量转好，再按原顺序插入 ——
        N 个 Word 从 N 次 WPS 冷启动压成 1 次。PDF 和图片不需要转换，
        直接插入。单个文件失败不会回滚已插入的文件。
        """
        self._ensure_history_base()
        filepaths = list(filepaths)
        from .formats import needs_conversion

        # 先把需要转换的文件一次性转好；PDF/图片留到插入阶段原样处理
        convert_indexes = [i for i, path in enumerate(filepaths)
                           if needs_conversion(path)]
        converted = {}
        convert_errors = {}
        if convert_indexes:
            try:
                pairs = self.converter.convert_to_pdfs(
                    [filepaths[i] for i in convert_indexes],
                    output_dir=self._temp_dir)
            except Exception as exc:
                # 批量整体失败时退回逐个转换，保证单次插入的语义不变
                record('insert', '批量转换失败，改为逐个转换', exc)
                for index in convert_indexes:
                    try:
                        pdf = self.converter.convert_to_pdf(
                            filepaths[index], output_dir=self._temp_dir)
                        converted[index] = pdf
                    except Exception as single_exc:
                        convert_errors[index] = str(single_exc)
            else:
                # convert_to_pdfs 返回的是另一个后端的结果时，长度可能不同
                for offset_index, index in enumerate(convert_indexes):
                    if offset_index >= len(pairs):
                        convert_errors[index] = '转换结果不完整'
                        continue
                    pdf_path, error = pairs[offset_index]
                    if pdf_path:
                        converted[index] = pdf_path
                    else:
                        convert_errors[index] = error or '转换失败'

        results = []
        offset = position
        inserted = 0
        for index, filepath in enumerate(filepaths):
            before = self.page_count
            try:
                if index in convert_errors:
                    raise RuntimeError(convert_errors[index])
                if index in converted:
                    src_doc = pymupdf.open(converted[index])
                    try:
                        self.doc.insert_pdf(src_doc, start_at=offset)
                    finally:
                        src_doc.close()
                else:
                    self.insert_file(filepath, offset, record=False)
            except Exception as exc:
                results.append({
                    'path': filepath,
                    'ok': False,
                    'error': str(exc),
                    'pages': 0,
                })
                continue
            added = self.page_count - before
            offset += added
            inserted += 1
            results.append({
                'path': filepath,
                'ok': True,
                'error': '',
                'pages': added,
            })
        # 一个都没插进去时不要记撤销：否则撤销一次看到的还是原样
        if inserted:
            self.commit_change()
        return results

    def insert_file(self, filepath, position, record=True):
        self._ensure_history_base()
        ext = os.path.splitext(filepath)[1].lower()

        if ext == '.pdf':
            src_doc = pymupdf.open(filepath)
            try:
                self.doc.insert_pdf(src_doc, start_at=position)
            finally:
                src_doc.close()
        elif ext in IMAGE_EXTS:
            self._insert_image(filepath, position)
        else:
            pdf_path = self.converter.convert_to_pdf(
                filepath, output_dir=self._temp_dir
            )
            src_doc = pymupdf.open(pdf_path)
            try:
                self.doc.insert_pdf(src_doc, start_at=position)
            finally:
                src_doc.close()

        if record:
            self.commit_change()

    def _insert_image(self, image_path, position):
        from PIL import Image
        img = Image.open(image_path)
        w, h = img.size
        img.close()

        if self.page_count == 0:
            raise ValueError('文档里还没有页面，无法确定图片尺寸')

        ref_page = self.doc.load_page(0)
        page_w = ref_page.rect.width
        page_h = ref_page.rect.height

        new_doc = pymupdf.open()
        try:
            new_page = new_doc.new_page(width=page_w, height=page_h)

            scale = min(page_w / w, page_h / h) * 0.9
            new_w = w * scale
            new_h = h * scale
            x = (page_w - new_w) / 2
            y = (page_h - new_h) / 2

            rect = pymupdf.Rect(x, y, x + new_w, y + new_h)
            new_page.insert_image(rect, filename=image_path)

            self.doc.insert_pdf(new_doc, start_at=position)
        finally:
            new_doc.close()

    def commit_change(self):
        """把当前状态记入撤销历史。

        覆盖层描述存在 PDF 的内嵌附件里，所以提交快照前先同步写进去 ——
        否则撤销恢复的文档里还是旧附件，覆盖层会跟着丢。
        """
        if self.doc is None:
            return
        save_overlays(self.doc, self.overlays)
        self.history.commit(self.doc)
        self._modified = True
        self._touch()

    def _restore_history(self, restored):
        if restored is None:
            return False
        self.doc = restored
        self.overlays = load_overlays(restored)
        self._modified = True
        self._touch()
        return True

    def undo(self):
        if self.doc is None:
            return False
        return self._restore_history(self.history.undo(self.doc))

    def redo(self):
        if self.doc is None:
            return False
        return self._restore_history(self.history.redo(self.doc))

    def _select_pages(self, order):
        """重排页面，同时保住 PDF 大纲（书签）。

        PyMuPDF 的 select() 会把大纲清空 —— 用户的书签不该因为
        删了一页就消失，所以先取出来、按新顺序重算页码再写回去。
        """
        toc = self.doc.get_toc() or []
        self.doc.select(order)
        if not toc:
            return
        old_to_new = {}
        for new_index, old_index in enumerate(order):
            old_to_new[old_index + 1] = new_index + 1
        count = len(order)
        remapped = []
        for entry in toc:
            level, title, page = entry[0], entry[1], entry[2]
            new_page = old_to_new.get(page)
            if new_page is None:
                new_page = min(max(page, 1), count)
            remapped.append([level, title, new_page])
        try:
            self.doc.set_toc(remapped)
        except Exception as exc:
            record('pdf', '重算书签页码失败', exc)

    def delete_page(self, page_num):
        if self.page_count <= 1:
            return
        if not 0 <= page_num < self.page_count:
            return
        self._ensure_history_base()
        new_order = [
            i for i in range(self.page_count) if i != page_num
        ]
        self._select_pages(new_order)
        self.commit_change()

    def move_page(self, from_pos, to_pos):
        if from_pos == to_pos:
            return
        if not 0 <= from_pos < self.page_count:
            return
        self._ensure_history_base()
        pages = list(range(self.page_count))
        page = pages.pop(from_pos)
        pages.insert(max(0, min(to_pos, len(pages))), page)
        self._select_pages(pages)
        self.commit_change()

    def rotate_page(self, page_num, angle=90):
        if not 0 <= page_num < self.page_count:
            return
        self._ensure_history_base()
        page = self.doc.load_page(page_num)
        current = page.rotation
        page.set_rotation((current + angle) % 360)
        self.commit_change()

    # ------------------------------------------------------------------
    # 覆盖层（贴图 / 水印 / 页码）与压平
    # ------------------------------------------------------------------

    def _ensure_page(self, page_num):
        if self.doc is None or not 0 <= page_num < self.page_count:
            raise ValueError('第 {} 页不存在'.format(page_num + 1))

    def add_image_overlay(self, page_num, rect, path=None, image=None,
                          label='', opacity=1.0, rotation=0,
                          keep_aspect=True):
        """贴图：支持文件路径（导入）或 PIL Image（截图粘贴）。

        keep_aspect=True（默认）：按原图宽高比居中装入 rect，不会拉变形。
        """
        self._ensure_page(page_num)
        self._ensure_history_base()
        overlay = self.overlays.add_image(page_num, rect, path=path,
                                          image=image, label=label,
                                          opacity=opacity, rotation=rotation,
                                          keep_aspect=keep_aspect)
        self.commit_change()
        return overlay

    def add_text_overlay(self, page_num, rect, text, font_size=36,
                         color=(0.5, 0.5, 0.5), opacity=1.0, rotation=0,
                         label=''):
        """文字覆盖层：水印、页码共用。"""
        self._ensure_page(page_num)
        self._ensure_history_base()
        overlay = self.overlays.add_text(page_num, rect, text,
                                         font_size=font_size, color=color,
                                         opacity=opacity, rotation=rotation,
                                         label=label)
        self.commit_change()
        return overlay

    def add_watermark(self, page_num, rect, text, **kwargs):
        self._ensure_page(page_num)
        self._ensure_history_base()
        overlay = self.overlays.add_watermark(page_num, rect, text, **kwargs)
        self.commit_change()
        return overlay

    def add_page_numbers(self, position='bottom-center', start=1,
                         font_size=12, color=(0.3, 0.3, 0.3), **kwargs):
        self._ensure_history_base()
        added = self.overlays.add_page_numbers(self.doc, position=position,
                                               start=start,
                                               font_size=font_size,
                                               color=color, **kwargs)
        if added:
            self.commit_change()
        return added

    def remove_overlay(self, overlay_id):
        if not self.overlays.remove(overlay_id):
            return False
        self.commit_change()
        return True

    def update_overlay(self, overlay_id, **changes):
        overlay = self.overlays.update(overlay_id, **changes)
        if overlay is None:
            return None
        self.commit_change()
        return overlay

    def flatten(self, filepath, dpi=DPI_DEFAULT):
        """压平交付：覆盖层画进页面 + 整页栅格化，输出不可编辑 PDF。

        工程版（self.doc）一点不动 —— 压平前还能继续改覆盖层，
        压平后的文件是全新的、文字层已经消失的交付件。
        """
        if self.doc is None:
            raise ValueError('还没有打开的 PDF')
        flattened = flatten_document(self.doc, dpi=dpi, store=self.overlays)
        try:
            flattened.save(filepath, garbage=4, deflate=True)
        finally:
            flattened.close()
        return filepath

    def save(self, filepath=None):
        if filepath is None:
            filepath = self.filepath
        if not filepath:
            raise ValueError('没有指定保存路径，请先「另存为」')

        save_overlays(self.doc, self.overlays)

        if filepath == self.filepath:
            # 覆盖保存：先写临时文件再换名，中途失败不会把原文件写坏
            tmp = filepath + '.tmp'
            try:
                self.doc.save(tmp, garbage=4, deflate=True)
                self.doc.close()
                shutil.move(tmp, filepath)
            except Exception as exc:
                record('pdf', '保存 PDF 失败', exc)
                if os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except OSError:
                        pass
                # 文档可能已经被关掉了，重新打开一份保证还能继续用
                if self.doc is not None:
                    try:
                        if self.doc.is_closed:
                            self.doc = pymupdf.open(filepath)
                    except Exception as reopen_exc:
                        record('pdf', '保存失败后重新打开文档失败', reopen_exc)
                        self.doc = None
                raise
            self.doc = pymupdf.open(filepath)
        else:
            self.doc.save(filepath, garbage=4, deflate=True)

        self.filepath = filepath
        self._modified = False

    def snapshot(self, path):
        """把当前内存状态另存一份（打印用）。

        不碰文档自己的保存状态：不改 filepath，也不清"已修改"标记。
        打印只读这份副本，不需要重压缩 / 清理垃圾对象 —— 几百 MB 的
        PDF 做一遍 garbage+deflate 要好几秒，直接原样写更快。
        """
        self.doc.save(path)
        return path

    def extract_pages(self, pages, path):
        """把指定页（按给定顺序）另存成一个新 PDF。

        只读当前内存里的状态：拆出去的可能是还没保存的改动，
        原文档一点不动（不删除、不清"已修改"标记）。
        """
        pages = [int(page) for page in pages]
        if not pages:
            raise ValueError('没有选中页面')
        for page in pages:
            if not 0 <= page < self.page_count:
                raise ValueError('第 {} 页不存在'.format(page + 1))
        out = pymupdf.open()
        try:
            for page in pages:
                out.insert_pdf(self.doc, from_page=page, to_page=page)
            out.save(path, garbage=4, deflate=True)
        finally:
            out.close()
        return len(pages)

    def export_page_image(self, page_num, path, dpi=150):
        """把某一页导出为图片（含覆盖层，所见即所得）。"""
        pix = render_page_with_overlays(self.doc, page_num, dpi=dpi,
                                        overlays=self.overlays)
        pix.save(path)
        return path

    def get_page_at_zoom(self, page_num, zoom):
        """按指定缩放比渲染页面（1.0 ≈ 72dpi），含覆盖层。"""
        mat = pymupdf.Matrix(zoom, zoom)
        return render_page_with_overlays(self.doc, page_num, matrix=mat,
                                         alpha=False, overlays=self.overlays)

    def get_page_image(self, page_num, max_width=800, max_height=600,
                        fit_width=False):
        page = self.doc.load_page(page_num)
        rect = page.rect
        if not rect.width or not rect.height:
            raise ValueError('页面尺寸异常')
        if fit_width:
            zoom = max_width / rect.width
        else:
            zoom = min(max_width / rect.width, max_height / rect.height)
        mat = pymupdf.Matrix(zoom, zoom)
        pix = render_page_with_overlays(self.doc, page_num, matrix=mat,
                                        alpha=False, overlays=self.overlays)
        return pix, zoom

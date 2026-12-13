"""PDF 覆盖层与压平。

设计原则（和整个项目一致）：不编辑 PDF 内部结构。

- 贴图 / 水印 / 页码都是「追加一层绘制」，原页面内容一个字节不改。
- 覆盖层描述存在 PDF 的内嵌附件里：工程版仍是单个 PDF，可继续编辑覆盖层。
- 压平时才真正把覆盖层画进页面并栅格化，文字层彻底消失，得到不可编辑的交付版。

图片来源支持两种：
- 文件路径（用户「导入图片」）
- PIL Image / 剪贴板截图（用户「粘贴截图」）

压平是不可逆操作，本模块只提供纯函数，不碰文档当前状态。
"""

import base64
import io
import json
import os
import uuid

import pymupdf

from .log import record

#: 内嵌附件的名字。固定一个名字，重开时按名字读回来。
OVERLAY_ATTACHMENT = 'pdf-editor-overlays.json'
#: 附件说明，PDF 阅读器里能看到
OVERLAY_ATTACHMENT_DESC = '可编辑的覆盖层描述（贴图/水印/页码）'
#: 支持的覆盖层类型
KINDS = ('image', 'text')
#: 压平 DPI 的合法范围与默认值
DPI_MIN, DPI_MAX, DPI_DEFAULT = 72, 600, 200
#: 中文字体：优先项目内置查找，找不到交给 PyMuPDF 用内置 CJK 字体兜底
_CJK_FONT_CANDIDATES = (
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc',
    '/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf',
)


def _selection_bytes(raw):
    """把 Tk ``selection_get`` 的返回值还原成原始二进制。

    Tk 8.6 在 Python 3 下交回二进制 selection 的形式不统一，本机实测是
    ``'0x89 0x50 0x4e ...'`` 这种十六进制文本；旧代码直接 ``encode('latin-1')``
    得到的是这串 ASCII 字符而不是 PNG，PIL 自然打不开，于是「剪贴板有图却
    提示没有图片」。同时兼容另外两种常见形式，避免换机器又坏。
    """
    if isinstance(raw, (bytes, bytearray, memoryview)):
        return bytes(raw)
    if not isinstance(raw, str):
        return None
    parts = raw.split()
    if len(parts) >= 4 and all(p.startswith('0x') for p in parts[:8]):
        try:
            return bytes(int(p, 16) for p in parts)
        except ValueError:
            pass  # 长得像十六进制但不是，继续走下面的文本路径
    try:
        return raw.encode('latin-1')
    except UnicodeEncodeError:
        # 带 surrogateescape 的字节（UTF-8 解不出来的那部分）
        return raw.encode('utf-8', 'surrogateescape')


def _qt_clipboard_image():
    """用 Qt 读剪贴板图片，返回 PIL Image；不可用/无图片返回 None。

    UKUI、WPS 等 Qt 截图工具只提供 ``application/x-qt-image``，而且是
    序列化后的 QImage（不是 PNG），Tk 通道既拿不到也解不开。Qt 自己读最
    可靠。QApplication 可以和 Tk 共存（本机验证过），只在需要时创建一次。
    """
    try:
        from PyQt5.QtWidgets import QApplication
        from PyQt5.QtGui import QImage
        from PyQt5.QtCore import QBuffer, QByteArray, QIODevice
    except ImportError:
        return None
    try:
        app = QApplication.instance() or QApplication([])
        mime = app.clipboard().mimeData()
        if mime is None or not mime.hasImage():
            return None
        qimg = app.clipboard().image()
        if qimg.isNull():
            return None
        # QImage 没有直接的 PIL 构造器，借 QBuffer 写一个内存 PNG 再交给 PIL
        ba = QByteArray()
        buffer = QBuffer(ba)
        buffer.open(QIODevice.WriteOnly)
        qimg.save(buffer, 'PNG')
        buffer.close()
        from PIL import Image
        image = Image.open(io.BytesIO(bytes(ba)))
        image.load()
        return image
    except Exception as exc:
        record('overlay', 'Qt 剪贴板读取跳过', exc)
        return None


def clipboard_image(root=None):
    """从系统剪贴板读取图片，返回 PIL Image；没有图片返回 None。

    读取顺序按本机实测的可靠性排：

    1. Qt 通道：UKUI/WPS 等截图工具给 ``application/x-qt-image``，
       Tk 连 selection owner 都连不上，只有 Qt 自己能读。
    2. Tk CLIPBOARD selection：GTK 等工具给的 ``image/png``、``image/bmp``
       走这里，不依赖 xclip / wl-paste（本机两个都没装）。
    3. PIL ImageGrab：有 xclip / wl-paste 的机器上的兜底。
    """
    from PIL import Image

    image = _qt_clipboard_image()
    if image is not None:
        return image

    if root is not None:
        # 按剪贴板实际提供的类型挑，别每次都盲试、刷一堆失败日志。
        # 有些应用只给 image/bmp（如截图工具），有些给 image/png。
        targets = ()
        try:
            got = root.selection_get(selection='CLIPBOARD', type='TARGETS')
            targets = tuple(str(got).split()) if got else ()
        except Exception:
            pass  # TARGETS 拿不到也没关系，下面照常逐个试
        preferred = ('image/png', 'image/bmp', 'image/jpeg', 'image/tiff',
                     'PNG', 'image/x-png', 'CF_DIB')
        kinds = [k for k in preferred if k in targets] or list(preferred)

        for kind in kinds:
            try:
                raw = root.selection_get(selection='CLIPBOARD', type=kind)
            except Exception as exc:
                record('overlay', '剪贴板读取 {} 跳过'.format(kind), exc)
                continue
            data = _selection_bytes(raw)
            if not data:
                continue
            try:
                image = Image.open(io.BytesIO(data))
                image.load()          # 提前解码，坏图在这里暴露
                return image
            except Exception as exc:
                record('overlay', '剪贴板 {} 解码失败'.format(kind), exc)
                continue

    # 最后试 PIL（有 xclip / wl-paste 的机器上通常能拿到富格式）
    try:
        from PIL import ImageGrab
        image = ImageGrab.grabclipboard()
        if isinstance(image, Image.Image):
            return image
        # 有些系统复制文件后返回的是路径列表
        if isinstance(image, (list, tuple)):
            for item in image:
                if isinstance(item, str) and os.path.isfile(item):
                    return Image.open(item).copy()
    except Exception as exc:
        record('overlay', 'ImageGrab 读取剪贴板失败', exc)
    return None


def fit_image_rect(rect, image_width, image_height):
    """按原图宽高比把图片装进矩形，返回居中、不变形的矩形。

    用户指定的矩形是「可用区域」：贴图不能把截图拉成另一个形状。
    等比缩放后居中，留白留在区域内，这样拖动时仍按整个区域操作，
    松手后视觉位置符合预期。
    """
    if not image_width or not image_height:
        return rect
    # 调用方可能传 tuple（PDFDocument 入口还没归一化），先转成 Rect
    if not isinstance(rect, pymupdf.Rect):
        rect = _list_to_rect(rect)
    area_w, area_h = float(rect.width), float(rect.height)
    if area_w <= 0 or area_h <= 0:
        return rect
    scale = min(area_w / float(image_width), area_h / float(image_height))
    width, height = image_width * scale, image_height * scale
    cx, cy = (rect.x0 + rect.x1) / 2.0, (rect.y0 + rect.y1) / 2.0
    return pymupdf.Rect(cx - width / 2.0, cy - height / 2.0,
                        cx + width / 2.0, cy + height / 2.0)


def clamp_dpi(dpi):
    """把 DPI 收敛到合法区间，非法输入回落到默认值。"""
    try:
        value = int(dpi)
    except (TypeError, ValueError):
        return DPI_DEFAULT
    return max(DPI_MIN, min(DPI_MAX, value))


def _find_cjk_font():
    for path in _CJK_FONT_CANDIDATES:
        if os.path.isfile(path):
            return path
    return None


def _new_id():
    return uuid.uuid4().hex


def _image_to_png_bytes(image):
    """PIL Image → PNG 字节。保留 alpha 通道（水印需要半透明）。"""
    from PIL import Image
    if not isinstance(image, Image.Image):
        raise TypeError('image 必须是 PIL Image')
    buffer = io.BytesIO()
    mode = image.mode
    if mode not in ('RGBA', 'RGB', 'L'):
        image = image.convert('RGBA')
    image.save(buffer, format='PNG')
    return buffer.getvalue(), image.width, image.height


def _rect_to_list(rect):
    """pymupdf.Rect → [x0, y0, x1, y1]，JSON 可序列化。"""
    return [round(float(v), 3) for v in (rect.x0, rect.y0, rect.x1, rect.y1)]


def _list_to_rect(values):
    if not isinstance(values, (list, tuple)) or len(values) != 4:
        raise ValueError('位置必须是 4 个数字 [x0, y0, x1, y1]')
    rect = pymupdf.Rect(*[float(v) for v in values])
    if rect.is_empty or rect.width <= 0 or rect.height <= 0:
        raise ValueError('覆盖层区域不能为空')
    return rect


class Overlay:
    """一个覆盖层的描述。只存数据，不持有 PyMuPDF 对象。

    坐标一律用 PDF 点（页面坐标系），和页面尺寸、缩放无关：
    预览放大缩小只是渲染倍率变了，覆盖层位置不会跟着漂。
    """

    def __init__(self, page, kind, rect, **kwargs):
        if kind not in KINDS:
            raise ValueError('不支持的覆盖层类型: {}'.format(kind))
        self.id = kwargs.pop('id', None) or _new_id()
        self.page = int(page)
        self.kind = kind
        self.rect = _list_to_rect(rect) if not isinstance(rect, pymupdf.Rect) else rect
        self.opacity = float(kwargs.pop('opacity', 1.0))
        self.rotation = int(kwargs.pop('rotation', 0) or 0) % 360
        self.label = kwargs.pop('label', '')
        # image 专用：PNG 字节 + 原始宽高
        self.image_bytes = kwargs.pop('image_bytes', None)
        self.image_width = int(kwargs.pop('image_width', 0) or 0)
        self.image_height = int(kwargs.pop('image_height', 0) or 0)
        # text 专用：水印 / 页码
        self.text = kwargs.pop('text', '')
        self.font_size = float(kwargs.pop('font_size', 36))
        self.color = kwargs.pop('color', (0.5, 0.5, 0.5))
        if kwargs:
            raise ValueError('未知参数: {}'.format(', '.join(sorted(kwargs))))

    @property
    def image_size(self):
        return self.image_width, self.image_height

    def to_dict(self):
        """序列化：图片用 base64 内嵌，单个 PDF 就能带走全部覆盖层。"""
        data = {
            'id': self.id,
            'page': self.page,
            'kind': self.kind,
            'rect': _rect_to_list(self.rect),
            'opacity': self.opacity,
            'rotation': self.rotation,
            'label': self.label,
        }
        if self.kind == 'image':
            data.update({
                'image': base64.b64encode(self.image_bytes or b'').decode('ascii'),
                'image_width': self.image_width,
                'image_height': self.image_height,
            })
        else:
            data.update({
                'text': self.text,
                'font_size': self.font_size,
                'color': list(self.color),
            })
        return data

    @classmethod
    def from_dict(cls, data):
        values = dict(data)
        if 'image' in values:
            values['image_bytes'] = base64.b64decode(values.pop('image'))
        color = values.get('color')
        if isinstance(color, list):
            values['color'] = tuple(float(c) for c in color[:3])
        return cls(**values)

    def draw(self, doc):
        """把这一层真正画进 PDF 文档（压平前一步）。

        只往页面内容流末尾追加绘制指令，不动原内容。
        """
        if not 0 <= self.page < doc.page_count:
            record('overlay', '覆盖层页码越界，已跳过',
                   RuntimeError('page={}, count={}'.format(self.page, doc.page_count)))
            return
        page = doc.load_page(self.page)
        if self.kind == 'image':
            if not self.image_bytes:
                return
            # keep_proportion=False：用户拖出来的框就是最终形状，不替他改
            page.insert_image(self.rect, stream=self.image_bytes,
                              overlay=True, keep_proportion=False,
                              rotate=self.rotation)
        else:
            if not self.text:
                return
            fontname, fontfile = 'china-s', None
            font_path = _find_cjk_font()
            if font_path:
                fontname, fontfile = 'cjk', font_path
                try:
                    page.insert_font(fontname=fontname, fontfile=fontfile)
                except Exception as exc:
                    record('overlay', '嵌入中文字体失败，改用内置字体', exc)
                    fontname, fontfile = 'china-s', None
            point = (self.rect.x0, self.rect.y1 - self.font_size * 0.2)
            try:
                page.insert_text(point, self.text, fontname=fontname,
                                 fontfile=fontfile, fontsize=self.font_size,
                                 color=tuple(self.color), overlay=True,
                                 fill_opacity=self.opacity,
                                 rotate=self.rotation)
            except Exception as exc:
                record('overlay', '绘制文字覆盖层失败', exc)


class OverlayStore:
    """覆盖层集合。增删查改 + 序列化，纯数据操作，不碰 PDF 文档。

    撤销/重做由外层 PDFDocument 的 ChangeHistory 负责：
    每次改动调一次 commit_change()，整份文档连同附件一起进快照。
    """

    def __init__(self, overlays=None):
        self.overlays = list(overlays or [])

    def __len__(self):
        return len(self.overlays)

    def __iter__(self):
        return iter(self.overlays)

    def get(self, overlay_id):
        for item in self.overlays:
            if item.id == overlay_id:
                return item
        return None

    def for_page(self, page):
        return [item for item in self.overlays if item.page == page]

    def add(self, overlay):
        if not isinstance(overlay, Overlay):
            raise TypeError('overlay 必须是 Overlay 实例')
        self.overlays.append(overlay)
        return overlay

    def add_image(self, page, rect, path=None, image=None, label='',
                  opacity=1.0, rotation=0, keep_aspect=True):
        """贴图：支持文件路径或 PIL Image（截图）两种来源。

        keep_aspect=True（默认）：rect 当作可用区域，按原图宽高比居中装入，
        截图不会被拉变形。需要强行铺满指定形状时传 False。
        """
        if path is not None:
            if not os.path.isfile(path):
                raise FileNotFoundError('图片不存在: {}'.format(path))
            from PIL import Image
            with Image.open(path) as img:
                image_bytes, width, height = _image_to_png_bytes(img)
        elif image is not None:
            image_bytes, width, height = _image_to_png_bytes(image)
        else:
            raise ValueError('必须提供 path 或 image 之一')
        if keep_aspect:
            rect = fit_image_rect(rect, width, height)
        overlay = Overlay(page, 'image', rect, image_bytes=image_bytes,
                          image_width=width, image_height=height,
                          label=label or (os.path.basename(path) if path else '截图'),
                          opacity=opacity, rotation=rotation)
        return self.add(overlay)

    def add_text(self, page, rect, text, font_size=36, color=(0.5, 0.5, 0.5),
                 opacity=1.0, rotation=0, label=''):
        """文字覆盖层：水印 / 页码都走这条路径。"""
        overlay = Overlay(page, 'text', rect, text=str(text),
                          font_size=font_size, color=color,
                          opacity=opacity, rotation=rotation,
                          label=label or str(text)[:20])
        return self.add(overlay)

    def add_watermark(self, page, rect, text, **kwargs):
        """水印：默认半透明、略旋转、灰色。"""
        opts = dict(opacity=0.22, rotation=30, font_size=48,
                    color=(0.5, 0.5, 0.5), label='水印')
        opts.update(kwargs)
        return self.add_text(page, rect, text, **opts)

    def add_page_numbers(self, doc, position='bottom-center', start=1,
                         font_size=12, color=(0.3, 0.3, 0.3), **kwargs):
        """批量页码。position 支持 bottom-center / bottom-left / bottom-right /
        top-center。返回新增的覆盖层列表。
        """
        positions = ('bottom-center', 'bottom-left', 'bottom-right', 'top-center')
        if position not in positions:
            raise ValueError('未知的页码位置: {}'.format(position))
        added = []
        for page_index in range(doc.page_count):
            page = doc.load_page(page_index)
            width, height = page.rect.width, page.rect.height
            number = str(start + page_index)
            text_width = len(number) * font_size * 0.6
            if position.endswith('left'):
                x0 = width * 0.08
            elif position.endswith('right'):
                x0 = width * 0.92 - text_width
            else:
                x0 = (width - text_width) / 2
            if position.startswith('top'):
                y0 = height * 0.05
            else:
                y0 = height * 0.93
            rect = pymupdf.Rect(x0, y0, x0 + text_width, y0 + font_size * 1.4)
            added.append(self.add_text(page_index, rect, number,
                                       font_size=font_size, color=color,
                                       label='页码 ' + number, **kwargs))
        return added

    def remove(self, overlay_id):
        before = len(self.overlays)
        self.overlays = [item for item in self.overlays if item.id != overlay_id]
        return len(self.overlays) != before

    def update(self, overlay_id, **changes):
        overlay = self.get(overlay_id)
        if overlay is None:
            return None
        if 'rect' in changes:
            overlay.rect = _list_to_rect(changes.pop('rect'))
        for key, value in changes.items():
            if not hasattr(overlay, key):
                raise ValueError('未知字段: {}'.format(key))
            setattr(overlay, key, value)
        return overlay

    def clear(self):
        self.overlays = []

    def to_json(self):
        return json.dumps({'version': 1,
                           'overlays': [item.to_dict() for item in self.overlays]},
                          ensure_ascii=False)

    @classmethod
    def from_json(cls, payload):
        data = json.loads(payload)
        return cls([Overlay.from_dict(item) for item in data.get('overlays', [])])


def load_overlays(doc):
    """从工程版 PDF 的内嵌附件读回覆盖层。没有附件时返回空集合。"""
    store = OverlayStore()
    if doc is None:
        return store
    try:
        names = doc.embfile_names()
    except Exception as exc:
        record('overlay', '读取内嵌附件列表失败', exc)
        return store
    if OVERLAY_ATTACHMENT not in names:
        return store
    try:
        payload = doc.embfile_get(OVERLAY_ATTACHMENT)
        if isinstance(payload, bytes):
            payload = payload.decode('utf-8')
        return OverlayStore.from_json(payload)
    except Exception as exc:
        record('overlay', '覆盖层描述损坏，按空处理', exc)
        return store


def save_overlays(doc, store):
    """把覆盖层描述写进 PDF 内嵌附件（工程版单文件方案）。"""
    try:
        if OVERLAY_ATTACHMENT in doc.embfile_names():
            doc.embfile_del(OVERLAY_ATTACHMENT)
        doc.embfile_add(OVERLAY_ATTACHMENT, store.to_json().encode('utf-8'),
                        filename=OVERLAY_ATTACHMENT,
                        desc=OVERLAY_ATTACHMENT_DESC)
    except Exception as exc:
        record('overlay', '保存覆盖层描述失败', exc)
        raise


def apply_overlays(doc, store):
    """把覆盖层画进文档副本（压平流程第一步）。

    调用方负责先用副本操作，避免污染还在编辑的工程版。
    """
    for overlay in store:
        overlay.draw(doc)
    return doc


def render_page_with_overlays(doc, page_num, matrix=None, dpi=None,
                              alpha=False, overlays=None):
    """渲染页面像素，并把覆盖层一起画上去（预览所见即所得）。

    工程版 PDF 里覆盖层只是附件描述，页面本身不含这些内容；
    直接 get_pixmap 会看不到贴图。这里在像素层面补画：

    - 图片覆盖层：按矩形缩放后贴上去，支持旋转和透明度
    - 文字覆盖层：用 PIL + Noto CJK 画中文，支持旋转和透明度

    返回 pymupdf.Pixmap，和 get_pixmap 的返回类型一致，
    这样预览面板不用为大图改缓存逻辑。
    """
    from PIL import Image, ImageDraw, ImageFont

    page = doc.load_page(page_num)
    pix = page.get_pixmap(matrix=matrix, dpi=dpi, alpha=alpha)
    store = overlays if overlays is not None else OverlayStore()
    items = store.for_page(page_num)
    if not items:
        return pix

    scale = pix.width / page.rect.width if page.rect.width else 1.0
    img = Image.frombytes('RGBA' if pix.alpha else 'RGB',
                          (pix.width, pix.height), pix.samples)
    for overlay in items:
        rect = overlay.rect
        left = int(rect.x0 * scale)
        top = int(rect.y0 * scale)
        width = max(1, int(rect.width * scale))
        height = max(1, int(rect.height * scale))
        if overlay.kind == 'image':
            if not overlay.image_bytes:
                continue
            try:
                layer = Image.open(io.BytesIO(overlay.image_bytes))
                if layer.mode not in ('RGBA', 'RGB', 'L'):
                    layer = layer.convert('RGBA')
                layer = layer.convert('RGBA')
                layer = layer.resize((width, height), Image.LANCZOS)
                if overlay.rotation:
                    layer = layer.rotate(overlay.rotation, expand=False)
                if overlay.opacity < 1.0:
                    alpha_channel = layer.getchannel('A').point(
                        lambda a: int(a * overlay.opacity))
                    layer.putalpha(alpha_channel)
                img.paste(layer, (left, top), layer)
            except Exception as exc:
                # 个别图片（CMYK JPEG / 损坏的 PNG）预览解码失败：
                # 不能让整个页面预览崩掉，压平时 PyMuPDF 仍会按原图绘制。
                record('overlay', '覆盖层图片预览失败，已跳过该层', exc)
                continue
        else:
            if not overlay.text:
                continue
            layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
            draw = ImageDraw.Draw(layer)
            font_path = _find_cjk_font()
            try:
                font = ImageFont.truetype(font_path,
                                          max(1, int(overlay.font_size * scale))) \
                    if font_path else ImageFont.load_default()
            except OSError:
                font = ImageFont.load_default()
            color = tuple(int(c * 255) for c in overlay.color[:3])
            color = color + (int(255 * overlay.opacity),)
            draw.text((left, top), overlay.text, font=font, fill=color)
            if overlay.rotation:
                # 围绕文字框中心旋转，和写入 PDF 时的观感一致
                box = draw.textbbox((left, top), overlay.text, font=font)
                patch = layer.crop(box)
                patch = patch.rotate(overlay.rotation, expand=True)
                layer.paste((0, 0, 0, 0), box)
                cx = (box[0] + box[2]) // 2
                cy = (box[1] + box[3]) // 2
                pos = (cx - patch.width // 2, cy - patch.height // 2)
                layer.paste(patch, pos, patch)
            img = Image.alpha_composite(img.convert('RGBA'), layer)

    out_mode = 'RGBA' if alpha else 'RGB'
    if img.mode != out_mode:
        img = img.convert(out_mode)
    buffer = io.BytesIO()
    img.save(buffer, format='PNG')
    return pymupdf.Pixmap(buffer.getvalue())


def flatten_document(doc, dpi=DPI_DEFAULT, store=None):
    """栅格化整份文档，返回**新的**不可编辑 PDF。

    每一步都用 200dpi 渲染成位图再写入新页；原有文字、矢量、附件
    一律不带过去，得到的是一堆「画出来的纸」，任何编辑器都改不了文字。

    原文档不动，调用方自行决定是否替换。
    """
    dpi = clamp_dpi(dpi)
    if doc is None or doc.page_count == 0:
        raise ValueError('没有可压平的页面')
    working = pymupdf.open(stream=doc.tobytes(garbage=4, deflate=True),
                           filetype='pdf')
    out = pymupdf.open()
    try:
        if store is not None:
            apply_overlays(working, store)
        for page in working:
            pix = page.get_pixmap(dpi=dpi, alpha=False)
            new_page = out.new_page(width=page.rect.width,
                                    height=page.rect.height)
            new_page.insert_image(new_page.rect, pixmap=pix)
        return out
    except Exception:
        out.close()
        raise
    finally:
        working.close()

# AGENTS.md — 给 AI 编码助手的项目说明

这份文件写给 AI 编码助手（Claude Code / Codex / Cursor 等）：读完它，你就能
用几行 Python 直接调用本项目的全部能力，不必打开图形界面，也不必安装任何
额外依赖（不需要 MCP server、不需要 JSON CLI）。

人用的文档见 `README_CN.md` / `README.md`。

---

## 1. 这个项目是什么

一个 Linux 上的 PDF 内嵌编辑工具：把 Word / Excel / PPT / 图片 / 文本 作为
页面插进 PDF，按名单拆分、批量重命名、静默打印。

**关键事实：`core/` 是一套不依赖 tkinter 的纯 Python API，GUI 只是它的一层壳。**
所有真正的功能都能脱离界面、用脚本调用。你（AI）要做的就是直接 import `core`。

## 2. 最重要的环境约定（踩坑预警）

本机有**两个** python3，别用错：

| 解释器 | 版本 | 有 pymupdf / pywpsrpc？ | 用途 |
|---|---|---|---|
| `/usr/bin/python3` | 3.8 | ✅ 有 | **本项目唯一可用解释器** |
| `python3`（PATH 里） | 3.13 | ❌ 没有 | 别用来跑本项目 |

所有命令一律用 `/usr/bin/python3`，并在仓库根目录执行（这样 `import core` 才找得到）：

```bash
cd /home/oem/下载/pdf-editor-assistant
/usr/bin/python3 -c "from core.converter import DocumentConverter; print('ok')"
```

依赖已经在 `/usr/bin/python3` 的 user site 里装好了（pymupdf、pywpsrpc、
python-docx、openpyxl、xlrd、xlwt 等）。**不要**去 pip install，也不要切换解释器。

## 3. 能力地图（import 路径 → 能做什么）

| 想做的事 | 模块 | 入口 |
|---|---|---|
| 任意格式转 PDF（WPS/LibreOffice 自动选后端） | `core.converter` | `DocumentConverter().convert_to_pdf(src, out_dir)` |
| 打开 PDF、插入页面、删/移/转页面、保存 | `core.pdf_document` | `PDFDocument()` → `.open()` / `.insert_files()` / `.save()` |
| 把 PDF 拆成多份 | `core.splitter` | `plan_split()` + `split_pdf()` |
| 读表格名单 / 生成文件名 | `core.naming` | `names_from_table()` / `Namer` / `extract_name()` |
| 批量重命名 | `core.renaming` | `build_rename_plan()` + `apply_rename_plan()` |
| 打印（单份/批量，走 CUPS） | `core.print_core` | `print_single()` / `print_batch()` / `backend.list_printers()` |
| 查后端状态、探测办公套件 | `core.backends` | `backend_status()` / `detect_office_suite()` |
| 文件类型判断 | `core.formats` | `kind_of()` / `needs_conversion()` / `INSERTABLE_EXTS` |
| 页码范围解析 | `core.print_core.ranges` | `parse('1-5,8,10-', total)` |

注意 `core.print_core` 和 `core.converter` 都不依赖 GUI；打印的 PDF 渲染有
`pdftocairo`/`gs` 时才支持黑白，缺失时功能会提示而不是崩溃。

## 4. 常见任务配方（可直接跑）

下面每段都是完整可执行的片段。用 `/usr/bin/python3 - <<'PY' ... PY` 运行。

### 4.1 把 Word/Excel/PPT/文本转成 PDF

```python
from core.converter import DocumentConverter
c = DocumentConverter()                 # auto：优先 WPS，其次 LibreOffice
print(c.backend_status())               # 先看后端就绪情况
pdf = c.convert_to_pdf('/path/报告.docx', output_dir='/tmp/out')
print(pdf)                              # 返回生成的 PDF 路径
```

`convert_to_pdf` 会在首选后端失败时自动 fallback 到另一个可用后端。支持的
后缀见 `core.formats.INSERTABLE_EXTS`；`.pdf` 会原样返回。

### 4.2 把多个文件按顺序插进 PDF（含插到末尾）

`position` 是 **0 起的下标，表示"插到第 position 页之前"**；
插到末尾就传当前页数。批量插入会按文件顺序自动累加偏移。

```python
import pymupdf
from core.pdf_document import PDFDocument

doc = PDFDocument()
doc.open('/path/底稿.pdf')
end = doc.page_count                    # 插到末尾
results = doc.insert_files(
    ['/path/附件1.docx', '/path/表格.xlsx', '/path/图.png'], end)
for r in results:
    print(r['path'], r['ok'], r['pages'], r['error'])
doc.save('/path/合并.pdf')              # 不传参数则覆盖原文件
doc.dispose()                           # 清历史快照和转换临时文件
```

单个文件失败不会回滚其它文件——检查每个 `result['ok']`。批量插入会把所有
需要转换的文件放进**一次** WPS 会话里转好（N 个 Word 从 N 次冷启动压成 1 次），
PDF 和图片不转换直接插。`PDFDocument.converter` 也暴露了批量接口
`convert_to_pdfs(paths, output_dir)`，返回 `[(路径或 None, 错误), ...]`。

### 4.3 按名单把一份 PDF 拆成多份

```python
from core.splitter import plan_split, split_pdf, count_pages
from core.naming import Namer, names_from_table

src = '/path/待拆分.pdf'
names = names_from_table('/path/名单.xlsx', column=0, has_header=False)
namer = Namer(names=names)              # 用名单里的名字
plan = plan_split(count_pages(src), src, '/tmp/split_out',
                  mode='page', namer=namer)   # page / chunk / ranges
report = split_pdf(src, plan)
print(report.count, '份', '失败:', report.failures)
```

`plan_split` 不写文件（可先预览 `plan.names`）；`split_pdf` 才真正写。
默认不覆盖已存在的同名文件（自动加 `(2)`）。

### 4.4 打印

```python
from core.print_core import backend, print_single, PrintOptions
print(backend.list_printers())
doc = ...                               # 一个 PDFDocument，或 PDF 路径字符串
job_id = print_single(doc, options=PrintOptions(duplex='long', color='mono'))
```

`submit_job` 的 source 可以是 `PDFDocument`（打印当前未保存状态）或文件路径。
能力不满足（如打印机不支持双面）会抛 `PrintError`，不会静默降级。

### 4.5 覆盖层与压平（贴图 / 水印 / 页码）

```python
from core.pdf_document import PDFDocument

doc = PDFDocument()
doc.open('工程版.pdf')
# 贴图：路径或 PIL Image（截图）二选一，位置是 PDF 点坐标 (x0,y0,x1,y1)
# 默认按原图宽高比居中装入这个矩形，不会拉变形；keep_aspect=False 可强行铺满
doc.add_image_overlay(0, (100, 100, 300, 220), path='章.png')

# 读取剪贴板图片：优先 Qt（可读 UKUI/WPS 的 application/x-qt-image，
# PyQt5 不可用时自动跳过），再 Tk CLIPBOARD，最后 PIL；无需 xclip
from core.overlay import clipboard_image
image = clipboard_image(root)          # root 是 tkinter 根窗口；没有图片返回 None
if image:
    doc.add_image_overlay(0, (100, 100, 300, 220), image=image, label='截图')
# 水印 / 页码
doc.add_watermark(0, (60, 400, 400, 460), '内部资料')
doc.add_page_numbers(start=1)
doc.save()                             # 工程版：覆盖层可继续编辑
doc.flatten('交付版.pdf', dpi=200)      # 交付版：栅格化，文字层消失，不可编辑
```

覆盖层描述以内嵌附件存在 PDF 里，重新打开可继续编辑，随撤销/重做回滚。
**压平不可逆**：交付版文字不可选/不可搜，但被盖住的敏感信息也真正抹除。
DPI 范围 72–600（默认 200），越高越清晰但体积越大。
注意：这里的「签章」只是视觉戳记，**不具备法律效力**。

### 4.6 查环境/后端，判断某文件能不能插

```python
from core.backends import backend_status, detect_office_suite
from core.formats import kind_of, needs_conversion
print(detect_office_suite())            # 'wps' / 'libreoffice' / None
for b in backend_status():
    print(b['name'], b['available'], b['reason'])
print(kind_of('a.xlsx'), needs_conversion('a.xlsx'))
```

## 5. 约定与陷阱（务必遵守）

- **静默**：转换/打印不要去启动可见的 GUI 窗口。WPS/LibreOffice 后端已自行用
  Xvfb 虚拟屏处理，脚本调用天然静默。
- **不覆盖**：拆分、重命名的计划默认避开已存在的文件名。别绕过计划直接 `os.replace`。
- **错误可读**：失败会抛带中文说明的异常（`SplitError` / `NamingError` /
  `PrintError`）或返回带 `error` 字段的结果。别用裸 `except: pass` 吞掉。
- **临时文件**：`PDFDocument` 用完后调 `.dispose()`；转换临时 PDF 在
  `doc._temp_dir`。别手动删正在使用的文档。
- **运行日志**：关键路径的异常会写到 `~/.config/pdf-editor-assistant/app.log`。
  排查问题时先读它。
- **GUI 不参与**：不要用 tkinter 相关模块（`gui/`）来做无界面任务；`core/` 足够。

## 6. 测试（改完 core 后跑一遍）

```bash
cd /home/oem/下载/pdf-editor-assistant
/usr/bin/python3 -m unittest discover -s tests -v     # 单元测试
Xvfb :110 -screen 0 1280x1024x24 &                    # UI 自测需要虚拟屏
DISPLAY=:110 /usr/bin/python3 tools/uitest.py          # 288 项界面自测，失败返回非零
```

CI 配置在 `.github/workflows/test.yml`，提交前确保两者都通过。

## 7. 设计原则（改动时别违背）

1. **轻量、极速、开箱即用**：不引入新依赖、不常驻后台进程、不加协议层。
   这也是本项目拒绝 MCP server / JSON CLI、而选择本文件的原因。
2. **预览与执行同源**：`plan_*` 生成计划、`*_pdf`/`apply_*` 执行计划，
   界面显示的与最终落盘的一致。新增功能沿用这个模式。
3. **能力校验不静默降级**：做不到的明确报错，不悄悄换成别的参数。
4. **单一事实来源**：文件类型看 `core/formats.py`，命名看 `core/naming.py`，
   别在别处复制一份规则。

# PDF 内嵌编辑助手

**开源的带可视化界面的 PDF 页面管理器** —— 在任意位置插入 Word / Excel / 图片，
自动转成 PDF 页面；再把 PDF 打印出来，参数可以逐个文件单独设。

![工作台](docs/ui/01-工作台.png)

> 💡 为什么要做这个：pdfarranger 能拖拽排序，pdf2pdf / qpdf 能合并 PDF，
> 但没有一个开源工具把「拖拽排序 + 在指定位置插入外部文件 + 逐文件设参数打印」
> 放在同一个界面里做。

---

## 功能特性

### 页面管理

- 📄 **可视化页面轨** —— 缩略图列表，拖拽排序（带落点指示线），右键菜单按当前页给出操作
- 📝 **插入任意文件** —— Word (.docx)、Excel (.xlsx)、PPT (.pptx)、图片 (.png/.jpg)、文本 (.txt)、
  PDF → 自动转换成 PDF 页面 → 插到任意位置
  - 一次可选多个文件批量插入
  - 插入位置可选：当前页之后 / 文末 / 指定页之前
- 🔄 **页面操作** —— 旋转、删除、移到开头、移到结尾
- ↩️ **撤销 / 重做** —— 5 步历史，快捷键 Ctrl+Z / Ctrl+Shift+Z
- 👁️ **瀑布流预览**（默认）—— 所有页面竖着排，像读一份连续文档；
  可按住拖动翻页、点页面选页
- 🔍 **缩放滑块** —— 适应宽度 / 适应页面，或用滑块手动调（两侧有 +/-，点滑轨直接跳到那一格）
- 🔢 **页码跳转** —— 页码框直接输入回车跳转，两侧还有上一页 / 下一页
- 🗂️ **自绘文件面板** —— 常用位置置顶、多选、类型徽标、最近文件；选文件夹用同一套界面；
  插着的 U 盘 / 移动硬盘会直接出现在「常用位置」里（插拔自动刷新）
- 💾 **保存** —— 保存 / 另存为

### 标注栏：覆盖层与压平

窗口顶部第二行是标注栏（可在「设置」里隐藏 / 恢复，状态会记住），
和只管「把外部文件变成页面」的「插入」菜单分开：

- 🖼️ **贴图 / 截图** —— 从文件导入图片，或 `Ctrl+V` 直接粘贴剪贴板截图；
  按原图比例贴入，不会拉变形，贴上去后在预览里拖动到位
- 💧 **水印 / 页码** —— 给当前页加半透明水印，或一次给所有页加页码
- ☰ **标注列表** —— 查看当前页所有标注，点选定位、按 Delete 删除，或一次清空
- 🔒 **压平交付** —— 把贴图、水印、页码永久画进页面并栅格化，文字层消失、不可编辑，
  被盖住的敏感信息也真正抹除；原工程版不动，压平结果另存为新文件
  - 覆盖层描述存在 PDF 里，重新打开还能继续改，随撤销 / 重做一起回滚
  - 注意：贴图式戳记只是视觉效果，不具备电子签章的法律效力

### 打印

- 🖨️ **打印当前文档** —— 颜色、单双面（长边 / 短边）、页面方向（自动 / 纵向 / 横向）、
  份数、纸张、缩放、N-up、页码范围（`1-5,8,10-`）
  - 打印的是**当前编辑状态**：改了顺序、删了页、插了文件，打印出来的都是改后的
  - 纸张和缩放默认是「按所选纸张自动排」：页面比纸张大就缩小、小就原样居中。
    不会再把 PDF 自己的页面尺寸（比如 210×140mm 的车票）硬塞给打印机，
    从而避免「纸张不符」的报错
  - 打印机不支持的组合会**明确拦下并说明原因**，不会悄悄打成黑白
- 🗂️ **批量打印** —— 一批文件排队打印，每个文件可以单独设参数
  - 队列可排序（文件名 / 修改时间 / 大小 / 类型），也能用每行的 ↑ ↓ 手动调顺序
  - 开始 / 暂停 / 取消 / 重试失败，失败的任务隔离在队列里不影响后面的
  - 独立入口 `pdf-print`：不启动页面管理那一套，启动更快

### 拆分

- ✂️ **拆分文件**（文件 → 拆分文件…）—— 一个 PDF 拆成多个
  - 三种拆法：**每页一份**（默认）/ **每 N 页一份** / **按范围**（`1-3, 4-8, 9-`）
  - 拆的是**当前编辑状态**：改了顺序、删了页，拆出来的就是改后的
  - **命名规则**（拆之前有实时预览，看到的名字就是拆出来的名字）：
    - 原文件名 + 序号（默认）：`报告_01.pdf`、`报告_02.pdf` …
    - 自定义模板：`{name}` `{n}` `{total}` `{page}` `{range}` `{date}` 等，
      序号可设起始 / 步长 / 补零位数，还能加统一的前缀、后缀
    - **表格名单**：从 CSV / TXT / Excel / Word 里取一列当文件名（自动认 GBK，
      xls/xlsx、doc/docx 都行，格式按文件内容判断而不是看后缀；Excel 可选
      工作表，Word 可选第几个表格。名单不够时其余按模板命名）
  - 支持查找替换（可正则）、大小写转换；非法字符、超长名字、同目录重名（自动加 `(2)`）都处理好了
- ⚡ **大文件不卡**：打开几百 MB 的 PDF 不会先复制整份文件、也不会把所有页
  一次性渲染出来；200 页以上用虚拟列表，只保留视口附近的缩略图控件，
  滚到哪儿画到哪儿，点开就能用
- 🖱️ **缩略图多选提取**（`Ctrl+点击` 加选、`Shift+点击` 连选、`Esc` 收起）
  - 右键 →「提取所选 N 页为新文件…」：选中的页按顺序合成一个新 PDF，
    原文档不动；默认文件名写成 `报告 第3-5页.pdf`
  - 右键 →「拆分文件…」：带着选中的页打开拆分面板，页码范围已经填好
  - 插入、提取、拆分在右键菜单里是**同一层级**，不用去二级菜单里找

---

## 快速开始

### 一键安装（推荐）

```bash
git clone https://github.com/L-df365/pdf-editor-assistant.git
cd pdf-editor-assistant
sudo ./install.sh
```

安装完成后：
- ✅ 开始菜单出现「PDF 内嵌编辑助手」
- ✅ 右键 PDF 文件 → 打开方式 → PDF 内嵌编辑助手
- ✅ 命令行运行 `pdf-editor 文件.pdf`
- ✅ 命令行运行 `pdf-print`（独立批量打印）

> WPS Office / LibreOffice 不随应用安装。首次在应用中选择未安装的后端时，
> 会弹出安装提示；安装完成后可立即重启应用生效。
> 打印功能需要系统的 `python3-cups`（安装脚本会一并装上）。

### 离线一键包（无网络装 Python 依赖）

Release 里提供打包好的 `pdf-editor-assistant-offline-*.tar.gz`，内含程序、
全部 Python 依赖的 wheel、以及 WPS 转换支持，安装时**不访问 PyPI**：

```bash
tar -xzf pdf-editor-assistant-offline-*.tar.gz
cd pdf-editor-assistant-offline-*
./install-offline.sh        # 需要 sudo；系统依赖仍走本机软件源
```

> 离线包只保证 Python 依赖离线；系统依赖（`python3-tk`/`xvfb`/`cups` 等）
> 仍需本机 apt/dnf/pacman 软件源可用。若完全无网络，请先备好这些系统包。
> 自己构建离线包：在联网机器上运行 `PYTHON=/usr/bin/python3 ./package.sh`，
> 产物在 `dist/`。

### Debian / 麒麟 deb 包（双击安装）

Release 里也提供 `pdf-editor-assistant_*_all.deb`，适合麒麟 / 统信 / Ubuntu
等 Debian 系桌面，用软件中心或 `dpkg -i` 安装：

```bash
sudo dpkg -i pdf-editor-assistant_*_all.deb
sudo apt-get install -f          # 如提示缺系统依赖
pdf-editor                       # 或开始菜单搜索「PDF 内嵌编辑助手」
```

deb 的设计要点：

- **本体架构无关**（`Architecture: all`）：内含程序代码、启动器、文档，以及
  三个开始菜单入口——「PDF 内嵌编辑助手」（主程序，双击 PDF 默认进它）、
  「批量打印」和「批量重命名」（后两个是无页面管理的轻量工具，启动更快）。
- **安装即设为 PDF 默认打开方式**：开箱即用，双击 PDF 直接进入本应用。
  安装前会把你原来的默认关联备份到
  `~/.config/pdf-editor-assistant/mime-backup.txt`，**卸载时自动恢复**，
  不会把关联改得回不去；升级不影响该关联。
- **Python 依赖按架构自动装**：安装脚本探测本机架构，从包内 `vendor/` 挑
  匹配的预编译 wheel 解包到应用私有目录（`vendor/lib`，不污染系统 Python）；
  架构不匹配时尝试联网下载。
- **WPS 桥接插件按需装**：`pywpsrpc` 的预编译 wheel 随包放在 `wheels/`，
  但**不随本体安装**——只有在应用里选了 WPS 后端，才会探测架构并装上
  匹配的插件。没装 WPS 或选 LibreOffice 的用户不会被多余组件打扰。
- **卸载干净**：`sudo apt-get remove pdf-editor-assistant` 会同时恢复安装前的
  PDF 默认打开方式；其余用户配置保留在 `~/.config/pdf-editor-assistant`。

自己构建（不需要 debhelper，只要有 `dpkg-deb`）：

```bash
./build-deb.sh                   # 产物：dist/pdf-editor-assistant_<版本>_all.deb
SKIP_DOWNLOAD=1 ./build-deb.sh   # 复用已下载的 wheel，离线重建
```

> 包内 `vendor/` 的 wheel 是构建机架构（x86_64 或 aarch64）。要给另一种
> 架构出包，请在该架构机器上重新运行 `build-deb.sh`；本体仍是 all 架构，
> 差别只在随包 wheel 与 postinst 的架构探测结果。

### 独立批量打印

```bash
pdf-print                 # 直接开批量打印窗口
```

不加载页面管理那一套，因此也不需要 PyMuPDF，只用 tkinter + CUPS。

### 卸载

```bash
sudo ./uninstall.sh
```

### 手动运行（不安装）

```bash
pip3 install -r requirements.txt
python3 main.py                # 编辑器
python3 main.py --print        # 批量打印
```

---

## 界面

| 截图 | 说明 |
|---|---|
| [工作台](docs/ui/01-工作台.png) | 主界面：顶栏 + 页面轨 + 瀑布流预览 + 浮动动作条 |
| [右键菜单](docs/ui/02-右键菜单.png) | 页面右键菜单（按当前页给出上下文操作） |
| [页面轨](docs/ui/03-页面轨.png) | 页面轨与滚动条 |
| [文件面板](docs/ui/04-文件面板.png) | 文件选择面板（多选 + 已选计数） |
| [空状态](docs/ui/05-空状态.png) | 未打开文档时的空状态 |
| [拆分](docs/ui/06-拆分.png) | 拆分面板：拆法、命名规则、实时预览 |
| [多选提取](docs/ui/07-多选提取.png) | 缩略图多选（Ctrl / Shift）后提取所选页 |

设计系统（配色、间距、组件规范）见 [`docs/design-system.md`](docs/design-system.md)，
打印功能的完整方案见 [`docs/print-plan.md`](docs/print-plan.md)。

---

## 快捷键

| 快捷键 | 作用 |
|---|---|
| `Ctrl+O` / `Ctrl+Shift+O` | 打开 PDF / 打开最近文件 |
| `Ctrl+S` / `Ctrl+Shift+S` | 保存 / 另存为 |
| `Ctrl+I` | 在当前页后插入文件 |
| `Ctrl+P` | 打印当前文档 |
| `Ctrl+Z` / `Ctrl+Shift+Z` | 撤销 / 重做 |
| `Ctrl+R` / `Ctrl+Shift+R` | 顺时针 / 逆时针旋转 |
| `Ctrl+Shift+↑` / `Ctrl+Shift+↓` | 移到开头 / 结尾 |
| `Ctrl+0` / `Ctrl+1` / `Ctrl+2` | 适应宽度 / 适应页面 / 实际大小 |
| `Ctrl+Shift+I` | 页面信息 |
| `Ctrl+,` | 转换后端设置 |
| `Delete` | 删除当前页 |
| `Ctrl+点击` / `Shift+点击` | 缩略图加选 / 连选（`Esc` 取消多选，`Ctrl+A` 全选） |
| `Ctrl+Q` | 退出 |

---

## 与其他工具对比

| 功能 | **PDF 内嵌编辑助手** | pdfarranger | pdf2pdf | qpdf | 福昕 |
|------|:-------------------:|:-----------:|:-------:|:----:|:----:|
| 可视化界面 | ✅ | ✅ | ❌ | ❌ | ✅ |
| 插入 Word/Excel | ✅ 自动转换 | ❌ | ❌ | ❌ | ✅ |
| 插入图片 | ✅ | ✅ | ❌ | ❌ | ✅ |
| 拖拽排序 | ✅ | ✅ | ❌ | ❌ | ✅ |
| 旋转页面 | ✅ | ✅ | ❌ | ✅ | ✅ |
| 删除页面 | ✅ | ✅ | ❌ | ✅ | ✅ |
| 逐文件打印参数 | ✅ | ❌ | ❌ | ❌ | ✅ |
| 批量打印队列 | ✅ | ❌ | ❌ | ❌ | ✅ |
| 拆分 + 表格名单命名 | ✅ | ❌ | ❌ | ✅ 仅命令行 | ✅ |
| 缩略图多选提取 | ✅ | ✅ | ❌ | ❌ | ✅ |
| 适应窗口预览 | ✅ | ❌ | ❌ | ❌ | ✅ |
| 开源免费 | ✅ | ✅ | ✅ | ✅ | ❌ |
| 安装体积 | ~61MB | ~5MB | ~1MB | ~2MB | ~200MB |

> 体积构成：应用本体 1.5MB，PyMuPDF 48MB，Pillow 7MB，openpyxl 4MB。
> WPS / LibreOffice 不算在内（按需安装）。

---

## 转换后端

文件转换后端可替换，统一接口：

```python
output_path = backend.convert_to_pdf(input_path)
```

| 名称 | 说明 |
|------|------|
| `wps` | 调用本机 WPS Office（pywpsrpc），静默转换：`Visible = False`、`WithWindow = False`，并在独立的 Xvfb 虚拟屏幕中运行，启动画面和窗口不会出现在桌面上 |
| `libreoffice` | LibreOffice headless 转换 |

应用本身只包含界面和 PDF 处理逻辑，不包含 WPS/LibreOffice。启动时会
自动检测本机环境，**有什么用什么**：

- 已安装 **WPS**：自动把 WPS 的转换支持准备好 —— PyQt5 运行时、Xvfb，
  以及随应用一起发布的 pywpsrpc **预编译包**（arm64 上游没有 wheel，
  这里不用用户编译）。
- 已安装 **LibreOffice**：直接使用，无需额外组件。
- 两者都未安装：弹出选择框，提供「安装 WPS Office」和「安装 LibreOffice」
  两个按钮，点击后打开系统软件商店并复制搜索词，安装完成后重启应用即可。
- 在「设置 → 转换后端」中手动选择未安装的后端时，也会自动配上对应组件。

> 用户只需要决定装 WPS 还是 LibreOffice，"工具"是应用自己的事。

选择方式（优先级从高到低）：

1. 图形界面「设置 → 转换后端」
2. 命令行 `python3 main.py --backend wps file.pdf`
3. 环境变量 `PDF_EDIT_BACKEND=wps|libreoffice|auto`
4. 默认 `auto`：优先 WPS(pywpsrpc)，不可用时回退 LibreOffice

WPS 后端依赖本机 WPS Office 和 `pywpsrpc`。aarch64 平台没有官方 wheel，
应用直接用随包发布的预编译包离线安装（`pip --no-index --no-deps`）；
机器上 pip 太旧或者根本没装 pip 时，会绕过 pip 把 wheel 直接解到用户
site-packages —— 不联网、不编译，也不需要 Qt5 开发包。只有预编译包和
本机 Python / 架构对不上时才会退回源码编译，失败时给出提示和项目链接。
转换会自动使用独立的 Xvfb 虚拟屏幕，因此 WPS 的启动动画不会在桌面上闪现。

---

## 打印是怎么做的

打印走 CUPS / IPP，打印参数都是**作业级**的 IPP 属性：

| 界面上的选项 | CUPS 属性 |
|---|---|
| 颜色（彩色 / 黑白） | `print-color-mode` |
| 单双面（单面 / 双面长边 / 双面短边） | `sides` |
| 份数 | `copies` |
| 纸张 | `media` |
| 缩放 | `print-scaling`（默认 `auto`，让内容排到所选纸张上） |
| 页面方向（自动 / 纵向 / 横向） | `orientation-requested` |
| N-up | `number-up` + `number-up-layout` |
| 页码范围 | `page-ranges` |

因此「每个文件单独设参数」= 拆成多个作业，参数相同的连续文件可以合并成一个作业。
提交前会用 IPP 能力属性（`sides-supported`、`print-color-mode-supported`、
`media-supported`、`number-up-supported`、`orientation-requested-supported`）
检查这台打印机支不支持，
不支持就拦下并说明原因。

黑白打印不依赖 CUPS 的 Ghostscript 渲染器：工作证、车票、发票这类 PDF
经常把楷体/宋体当成 CID 引用却没内嵌字体，gs 顶替字体时会把数字和字母
整段吞掉（二维码也会花）。所以应用先在本地转灰度 —— `pdftocairo` 把系统
字体真正嵌入，Ghostscript 只做颜色转换 —— 再交给 Poppler 出 PostScript。
安装脚本会一并装上 `pdftocairo`（poppler-utils）和 `gs`；若缺失，打印面板会提示。

`core/print_core/` 是打印的唯一实现，不依赖 tkinter 也不依赖 PyMuPDF；
主程序打印当前文档（`print_single`）和批量打印（`print_batch`）走的是
同一套参数映射、转换与错误处理。

---

## 项目结构

```
pdf-editor-assistant/
├── main.py              # 程序入口（--print 直接开批量打印）
├── install.sh           # 一键安装脚本（联网装 Python 依赖）
├── install-offline.sh   # 离线安装（Python 依赖全部来自包内 vendor/）
├── package.sh           # 构建离线 tar.gz 包（在联网机器上运行）
├── AGENTS.md            # 给 AI 编码助手的调用说明
├── uninstall.sh         # 卸载脚本
├── requirements.txt     # Python 依赖（PyMuPDF / Pillow / openpyxl / xlrd / python-docx）
├── requirements-wps.txt # 可选：WPS 后端依赖
├── wheels/             # 随应用发布的预编译包（arm64 的 pywpsrpc）
├── core/                # 与界面无关
│   ├── converter.py     # 转换后端门面（可切换）
│   ├── settings.py      # 记住所选后端与最近文件
│   ├── formats.py       # 支持的文件类型（唯一来源）
│   ├── backends/        # 后端实现
│   │   ├── base.py      # 统一接口
│   │   ├── installer.py # 按需安装 WPS / LibreOffice
│   │   ├── wps.py       # WPS 静默后端
│   │   ├── wps_worker.py# WPS 独立转换进程
│   │   └── libreoffice.py
│   ├── pdf_document.py  # PDF 操作、撤销栈（PyMuPDF）
│   ├── splitter.py      # 拆分：每页 / 每 N 页 / 按范围
│   ├── naming.py        # 命名规则：模板、表格名单、查找替换
│   └── print_core/      # 打印底座（不依赖 tkinter / PyMuPDF）
│       ├── jobs.py      #   PrintJob / PrintOptions
│       ├── ranges.py    #   页码范围解析
│       ├── convert.py   #   转成可打印的 PDF
│       ├── backend.py   #   CUPS：能力探测、提交、查询、取消
│       └── queue.py     #   批量队列
├── gui/                 # 界面层（Tkinter + 自绘组件）
│   ├── main_window.py   # 主窗口、顶栏、菜单
│   ├── theme.py         # 设计令牌与 ttk 样式
│   ├── widgets.py       # 圆角按钮、分段控件、色块标签、圆角卡片
│   ├── draw.py          # 抗锯齿圆角渲染
│   ├── menu.py          # 浮层菜单
│   ├── feedback.py      # 轻提示 / 确认 / 错误 / 信息面板
│   ├── thumbnail_panel.py # 页面轨：缩略图、拖拽排序、右键菜单
│   ├── preview_panel.py # 预览：台面、缩放、浮动动作条
│   ├── file_sheet.py    # 文件选择面板（选文件 / 选文件夹）
│   ├── insert_sheet.py  # 插入位置面板
│   ├── print_sheet.py   # 打印当前文档
│   ├── print_options.py # 打印参数表单（两处共用）
│   ├── batch_print_window.py # 批量打印窗口
│   ├── split_sheet.py   # 拆分面板（拆法 + 命名规则 + 预览）
│   ├── backend_dialog.py# 转换后端设置
│   ├── empty_state.py   # 空状态
│   └── version.py       # 版本号
├── docs/
│   ├── design-system.md # 设计系统
│   ├── print-plan.md    # 打印功能方案
│   └── ui/              # 界面截图
└── tools/uitest.py      # 界面自测：合成真实鼠标事件（288 项）
```

---

## 技术栈

| 组件 | 技术 |
|------|------|
| 界面 | tkinter（Python 自带）+ PIL 抗锯齿自绘圆角/阴影 |
| PDF 渲染 | PyMuPDF |
| 文件转换 | 本机 WPS Office (pywpsrpc) / LibreOffice headless（按需安装） |
| 打印 | CUPS / IPP（`python3-cups`） |
| 图片处理 | Pillow |
| 剪贴板截图 | PyQt5（可选，WPS 后端已带；也可单独安装） |

界面本身用 Tk，不依赖第三方 GUI 框架；核心运行时依赖只有 PyMuPDF 与 Pillow。
剪贴板截图优先走 PyQt5（能读 UKUI/WPS 截图工具的 `application/x-qt-image`），
没有时自动回退 Tk 与 PIL。

---

## 路线图

- [x] 批量插入多个文件（文件面板多选）
- [x] 撤销 / 重做
- [x] 瀑布流预览 + 缩放滑块 + 页码跳转
- [x] 打印当前文档（颜色、单双面、份数、纸张、缩放、N-up、页码范围）
- [x] 批量打印（多文件队列、逐文件覆盖、暂停/取消/重试、失败隔离）
- [ ] 打印任务自动合并与拆分、打印模板、任务历史
- [ ] 页面裁剪
- [x] 贴图 / 水印 / 页码标注 + 压平交付（截图、文件导入、拖动定位）
- [ ] 电子签章（需数字证书与 PDF 数字签名，非贴图能替代）
- [x] PDF 拆分（每页 / 每 N 页 / 按范围，支持表格名单命名）
- [x] 缩略图多选提取所选页为新文件（Ctrl / Shift 多选）
- [x] PDF 合并（由批量插入多个 PDF 覆盖，无需独立入口）
- [x] 离线一键包（tar.gz，含全部依赖，安装不联网）
- [ ] 跨平台打包 (PyInstaller / AppImage)
- [ ] 暗色模式

---

## 开发

```bash
python3 -m pip install -r requirements.txt -r tools/requirements-test.txt
python3 -m unittest discover -s tests -v   # 单元测试
xvfb-run -a python3 tools/uitest.py       # 界面自测（288 项，不需要显示器）
```

自测用合成鼠标事件走真实链路（点击 / 拖拽 / 悬停 / 右键），不碰真打印机
（CUPS 连接是假的）；失败时返回非零退出码，可直接接 CI。

### 给 AI 编码助手

仓库根目录的 `AGENTS.md` 是给 AI 看的项目说明：用纯 Python 直接调用 `core/`
的全部能力（转换、插入、拆分、命名、重命名、打印），无需 GUI、无需额外安装。
如果你正在让 AI 助手改这个项目或用它批处理文件，先读那份文件。

---

## 贡献

欢迎贡献代码！请提交 Pull Request。

1. Fork 本仓库
2. 创建功能分支 (`git checkout -b feature/amazing-feature`)
3. 提交更改 (`git commit -m 'Add amazing feature'`)
4. 推送到分支 (`git push origin feature/amazing-feature`)
5. 创建 Pull Request

---

## 许可证

MIT License — 详见 [LICENSE](LICENSE)

---

## 致谢

- [PyMuPDF](https://pymupdf.readthedocs.io/) — PDF 渲染和操作
- [WPS Office / pywpsrpc](https://github.com/timxx/pywpsrpc) — 本机静默文档转换
- [LibreOffice](https://www.libreoffice.org/) — 备用文档转换引擎

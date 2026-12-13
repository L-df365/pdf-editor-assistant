import os
import queue
import sys
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog
import threading

from core.backends import installer
from core.pdf_document import PDFDocument
from core.settings import (load_backend, load_flag, load_recent, save_backend,
                           save_flag)
from core.log import ensure_log, record
from gui.backend_dialog import BackendDialog
from core import formats, naming
from core.settings import push_recent
from gui.feedback import (ConfirmPanel, ErrorPanel, InfoPanel, InputPanel,
                          toast)
from gui.empty_state import EmptyState
from gui.file_sheet import FileSheet
from gui.insert_sheet import InsertSheet
from gui.widgets import FlatButton
from gui.menu import MenuPopover, accel_label, build
from gui.theme import (ACCENT, INK_2, INK_3, MARKER, OK, SURFACE, font,
                        init_theme)
from gui.thumbnail_panel import ThumbnailPanel
from gui.preview_panel import PreviewPanel
from gui.version import VERSION


HOME_DIR = '/home/user' if os.path.isdir('/home/user') else os.path.expanduser('~')


class MainWindow:
    """主窗口。"""

    def __init__(self):
        self.root = tk.Tk()
        init_theme(self.root)
        self.root.title('PDF 内嵌编辑助手')
        self.root.geometry('1100x700')
        self.root.minsize(800, 500)

        self.doc = PDFDocument()
        self.current_page = 0
        self._converting = False
        self._menus = []
        self._menu_cache = {}
        self._installing = False
        self._install_log = []
        self._tasks = queue.Queue()
        self._pending_paths = []
        self._batch_windows = []
        # 页面轨默认就是"一列的宽度"：一列页样放得下，右边不留空白
        self._rail_width = 210
        self.RAIL_MIN_WIDTH = 170  # 再窄就没法用了（下限，防止被挤没）

        if not os.environ.get('PDF_EDIT_BACKEND'):
            saved = load_backend()
            if saved:
                try:
                    self.doc.converter.set_backend(saved)
                    self.doc.converter.backend
                except RuntimeError:
                    self.doc.converter.set_backend('auto')

        self._last_backend = self._default_last_backend()
        self._backend_var = tk.StringVar(
            value=self.doc.converter.requested_name)
        self.root.protocol('WM_DELETE_WINDOW', self._on_close)

        self._build_topbar()
        self._build_main_area()
        self._build_statusbar()
        self._bind_shortcuts()

        self.root.after(250, self._check_backends_on_startup)
        self.root.after(120, self._poll_tasks)

    def _build_topbar(self):
        """顶栏：左侧文字菜单（文件 / 插入 / 设置 / 帮助），右侧 保存 + ⋯。

        文件名由窗口标题栏承担，顶栏不重复。
        """
        bar = ttk.Frame(self.root, style='Surface.TFrame')
        bar.pack(fill='x')
        self._top_separator = ttk.Separator(self.root, orient='horizontal')
        self._top_separator.pack(fill='x')

        self._menu_items = {}
        for label, builder in (('文件', self._menu_file),
                               ('插入', self._menu_insert),
                               ('设置', self._menu_settings),
                               ('帮助', self._menu_help)):
            # 菜单在"松手"时打开：按下就开会和菜单自己的"点外面关闭"
            # 打架，表现为点一下没反应。
            button = FlatButton(bar, label, variant='menu', bg=SURFACE)
            button.set_command(
                lambda b=button, fn=builder: self._open_top_menu(fn, b))
            button.pack(side='left', padx=(2, 2), pady=6)
            self._menu_items[label] = button

        FlatButton(bar, '⋯', command=self._show_more_menu, variant='ghost',
                   bg=SURFACE, width=32).pack(side='right', padx=(2, 12),
                                             pady=6)
        self._dirty_dot = tk.Canvas(bar, width=10, height=10,
                                    highlightthickness=0, bg=SURFACE)
        self._dirty_dot.pack(side='right', padx=(0, 2))
        self._save_button = FlatButton(
            bar, '保存', command=self.save_pdf, variant='primary', bg=SURFACE)
        self._save_button.pack(side='right', padx=(0, 4), pady=6)

        self._build_markup_bar()

    # ------------------------------------------------------------------
    # 标注栏：WPS 式的第二行功能区，只放"在页面上加一层"的动作。
    # 和「插入」（把外部文件变成页面）分开，逻辑上一眼能分清。
    # ------------------------------------------------------------------

    def _build_markup_bar(self):
        bar = ttk.Frame(self.root, style='Surface.TFrame')
        self._markup_bar = bar
        self._markup_visible = load_flag('markup_bar', default=True)

        def action(text, command, icon='', variant='secondary'):
            btn = FlatButton(bar, text, command=command, icon=icon,
                             variant=variant, bg=SURFACE)
            btn.pack(side='left', padx=(2, 0), pady=4)
            return btn

        action('贴图', self.add_image_overlay_from_file, icon='▣')
        action('截图', self.add_image_overlay_from_clipboard, icon='✂')
        action('水印', self.add_watermark, icon='◨')
        action('页码', self.add_page_numbers, icon='#')
        action('标注列表', self._show_overlay_list, icon='☰')
        # 压平是交付动作，放最右，和"加一层"的按钮拉开距离
        action('压平交付', self.flatten_pdf, icon='▤', variant='primary')
        FlatButton(bar, '×', command=self.toggle_markup_bar,
                   variant='ghost', bg=SURFACE, width=26).pack(
                       side='right', padx=(0, 8), pady=4)

        if self._markup_visible:
            bar.pack(fill='x', before=self._top_separator)

    def toggle_markup_bar(self):
        """显示 / 隐藏标注栏，并记住选择。"""
        self._markup_visible = not self._markup_visible
        bar = self._markup_bar
        if self._markup_visible:
            bar.pack(fill='x', before=self._top_separator)
        else:
            bar.pack_forget()
        save_flag('markup_bar', self._markup_visible)

    def _open_top_menu(self, builder, button):
        """点顶栏的文字项：弹出菜单浮层（浮层实例复用，不再每次重建）。"""
        menu = self._menu_cache.get(builder)
        if menu is None:
            menu = MenuPopover(self.root, builder())
            self._menu_cache[builder] = menu
        else:
            menu.set_items(builder())
        if menu not in self._menus:
            self._menus.append(menu)
        menu.show(button.winfo_rootx(),
                  button.winfo_rooty() + button.winfo_height() + 2)

    def _menu_file(self):
        return build([
            ('打开 PDF…', self.open_pdf, accel_label('Ctrl+O')),
            # 第 5 个位置是 danger、第 6 个才是 enabled：
            # 没有最近文件时这一条要置灰，而不是变红
            ('打开最近文件…', self._open_recent, accel_label('Ctrl+Shift+O'),
             '', False, bool(load_recent())),
            None,
            ('保存', self.save_pdf, accel_label('Ctrl+S')),
            ('另存为…', self.save_as, accel_label('Ctrl+Shift+S')),
            ('打印…', self.print_document, accel_label('Ctrl+P')),
            ('批量打印…', self.open_batch_print),
            ('拆分文件…', self.split_document),
            ('压平为交付版…', self.flatten_pdf),
            None,
            ('瀑布流视图', lambda: self.preview.set_view('flow'),
             accel_label('Ctrl+Shift+V')),
            ('单页视图', lambda: self.preview.set_view('single')),
            None,
            ('页面信息…', self._show_page_info, accel_label('Ctrl+Shift+I')),
            None,
            ('退出', self._on_close, accel_label('Ctrl+Q')),
        ])

    def _menu_insert(self):
        return build([
            ('在当前页后插入文件…', self.insert_file_dialog,
             accel_label('Ctrl+I')),
            ('插入到文末', lambda: self.insert_file_at(self.doc.page_count)),
            None,
            ('导出当前页为图片…', lambda: self._export_current_page(self.current_page)),
        ])

    def _menu_settings(self):
        return build([
            ('转换后端…', self._open_backend_dialog, accel_label('Ctrl+,')),
            None,
            ('显示 / 隐藏标注栏', self.toggle_markup_bar,
             '', '', False, True),
        ])

    def _menu_help(self):
        return build([
            ('快捷键', self._show_shortcuts, accel_label('Ctrl+/')),
            ('查看运行日志', self._open_log),
            ('关于本应用', self._show_about),
        ])

    def _paint_dirty(self):
        self._dirty_dot.delete('all')
        if self.doc.is_modified:
            self._dirty_dot.create_oval(1, 1, 9, 9, fill=MARKER, outline='')

    def _open_backend_dialog(self):
        dialog = BackendDialog(
            self.root,
            self.doc.converter.backend_status(),
            self.doc.converter.requested_name,
            on_select=self._apply_backend,
            on_install=self._prompt_install_backend)
        dialog.wait_window()

    def _show_more_menu(self):
        items = build([
            ('适应宽度', lambda: self.preview.set_zoom('fit-width'), 'Ctrl+0'),
            ('适应页面', lambda: self.preview.set_zoom('fit-page'), 'Ctrl+1'),
            ('实际大小 100%', lambda: self.preview.set_zoom(1.0), 'Ctrl+2'),
            None,
            ('页面信息…', self._show_page_info, 'Ctrl+Shift+I'),
            ('重新载入文件', self._reload_document),
            None,
            ('转换后端…', self._open_backend_dialog, 'Ctrl+,'),
            None,
            ('快捷键', self._show_shortcuts, 'Ctrl+/'),
            ('关于本应用', self._show_about),
        ])
        self._more_menu = MenuPopover(self.root, items)
        self._more_menu.show(
            self.root.winfo_pointerx(),
            self.root.winfo_pointery() + 18)

    def _open_recent(self):
        items = self._recent_files()
        if not items:
            return
        self._more_menu = MenuPopover(
            self.root, build([(os.path.basename(p),
                               lambda path=p: self.open_file(path))
                              for p in items]))
        self._more_menu.show(self.root.winfo_pointerx(),
                              self.root.winfo_pointery() + 18)

    def _recent_files(self):
        """最近打开过的文件（还在的、还是 PDF 的）。"""
        return [path for path in load_recent()
                if os.path.isfile(path) and path.lower().endswith('.pdf')]

    def _show_shortcuts(self):
        InfoPanel.show(
            self.root, '快捷键',
            [('打开 PDF', 'Ctrl+O'),
             ('保存 / 另存为', 'Ctrl+S / Ctrl+Shift+S'),
             ('插入文件', 'Ctrl+I'),
             ('粘贴截图为贴图', 'Ctrl+V'),
             ('撤销 / 重做', 'Ctrl+Z / Ctrl+Shift+Z'),
             ('顺时针 / 逆时针旋转', 'Ctrl+R / Ctrl+Shift+R'),
             ('删除当前页', 'Delete'),
             ('移到开头 / 结尾', 'Ctrl+Shift+↑ / Ctrl+Shift+↓'),
             ('适应 / 100% / 200%', 'Ctrl+0 / Ctrl+1 / Ctrl+2'),
             ('页面信息', 'Ctrl+Shift+I'),
             ('转换后端', 'Ctrl+,'),
             ('退出', 'Ctrl+Q')])

    def _move_current_page(self, target):
        if not self.doc.doc:
            toast(self.root, '还没有打开文档', 'warn')
            return
        count = self.doc.page_count
        index = 0 if target == 0 else count - 1
        if self.current_page == index:
            return
        self._on_reorder(self.current_page, index)

    def _build_main_area(self):
        paned = ttk.PanedWindow(self.root, orient='horizontal')
        paned.pack(fill='both', expand=True)
        self._paned_pack = dict(fill='both', expand=True)

        # 请求宽度 = 目标宽度：分栏第一次分配时左栏就能拿到该有的宽度
        left_frame = ttk.Frame(paned, width=self._rail_width)
        # 宽度固定下来：ttk 的分栏会按"子控件的请求宽度"重新分配，
        # 轨道内容一窄，整栏就被压回去（打开文件时界面横向跳一下的元凶）。
        left_frame.pack_propagate(False)
        self._left_frame = left_frame
        self.thumb_panel = ThumbnailPanel(
            left_frame,
            on_select=self._on_rail_select,
            on_reorder=self._on_reorder,
            on_delete=self._on_delete_page,
            on_rotate=self._on_rotate_page,
            on_insert_after=self._on_insert_after,
            on_extract=self._extract_pages,
            on_split=self._split_pages,
        )
        self.thumb_panel.pack(fill='both', expand=True)
        self.thumb_panel.load_document(None)
        paned.add(left_frame, weight=0)
        self._paned = paned
        # 左栏宽度变化时守着下限（分栏重排不会把侧栏挤没）
        left_frame.bind('<Configure>', self._watch_rail)
        paned.bind('<Configure>', self._watch_rail)
        # 宽度只在启动时定一次，之后用户自己拖
        self.root.after(60, lambda: self._apply_rail_width())
        self.root.after(800, lambda: self._settle_rail())

        right_frame = ttk.Frame(paned)
        # 空状态住在预览这一格里：这样「打开文件」只是把内容换掉，
        # 不会像整屏浮层那样让预览区宽度突然翻一倍。
        self.empty_state = EmptyState(
            right_frame, on_open=self.open_pdf,
            on_insert=self.insert_file_dialog)
        self.preview = PreviewPanel(
            right_frame,
            on_rotate=lambda angle: self.rotate_page(angle),
            on_delete=self.delete_current_page,
            on_insert=self.insert_file_dialog,
            on_export=lambda: self._export_current_page(self.current_page),
            on_undo=self.undo,
            on_redo=self.redo,
            on_print=self.print_current_page,
            on_split=lambda: self._split_pages(),
            on_page_change=self._on_page_select,
            on_overlay_move=self._move_overlay,
            on_overlay_select=self._select_overlay,
            on_overlay_delete=self._delete_overlay)
        self.preview.pack(fill='both', expand=True)
        paned.add(right_frame, weight=1)
        self._show_empty(True)

    def _show_empty(self, empty):
        """没有文档时预览区显示空状态，有文档时显示页面。

        页面轨和预览区始终在同一个位置：切换只换内容，不动分栏宽度，
        否则打开文件的一瞬整块界面会横向跳一下。
        """
        if empty:
            self.preview.pack_forget()
            self.empty_state.pack(fill='both', expand=True)
            self._save_button.configure_state(False)
            self._refresh_undo_buttons()
        else:
            self.empty_state.pack_forget()
            self.preview.pack(fill='both', expand=True)
            self._save_button.configure_state(True)

    def _set_rail_width(self, paned, width=None):
        """设定页面轨宽度。"""
        width = self._rail_width if width is None else width
        try:
            if abs(paned.sashpos(0) - width) > 1:
                paned.sashpos(0, width)
        except tk.TclError:
            pass

    def _watch_rail(self, event=None):
        """守住页面轨：它不能被分栏挤没。

        ttk 的分栏按子控件的请求宽度重新分配，右边内容一宽、或者分栏位置
        和实际宽度对不上，左栏就可能被压到 0 —— 表现是"侧边的预览框不见了"。

        注意：**不能**用"分栏位置变了 = 用户拖过"来判断要不要接管：
        分栏自己重排也会变，一误判就再也不管宽度了（这正是出问题的原因）。
        现在只有启动时定一次宽度，之后用户拖成什么样都随他。
        """
        try:
            actual = self._left_frame.winfo_width()
            current = self._paned.sashpos(0)
        except tk.TclError:
            return
        if actual >= self.RAIL_MIN_WIDTH:
            return                      # 侧栏好好的，不管它
        if current < self.RAIL_MIN_WIDTH:
            try:
                self._paned.sashpos(0, self.RAIL_MIN_WIDTH)
                # 光改分栏位置不会立刻重排，得让分栏再算一次
                self._paned.update_idletasks()
            except tk.TclError:
                pass

    def _apply_rail_width(self, attempts=0):
        """把页面轨宽度定到 280。

        必须等分栏真的有宽度再定：窗口还没被窗口管理器摆好的时候，
        sashpos 会被夹到 0，页面轨就再也拉不回来了（侧栏不见了）。
        定不上就稍后再试。
        """
        paned = self._paned
        try:
            width = paned.winfo_width()
        except tk.TclError:
            return
        if width <= 1:
            if attempts < 12:
                self.root.after(150,
                                lambda: self._apply_rail_width(attempts + 1))
            return
        self._set_rail_width(paned)

    def _settle_rail(self):
        """初始布局稳定之后，把页面轨宽度定下来（之后不再动它）。"""
        self._apply_rail_width()

    def _build_statusbar(self):
        bar = ttk.Frame(self.root, style='Surface.TFrame')
        bar.pack(fill='x', side='bottom')
        ttk.Separator(self.root, orient='horizontal').pack(
            fill='x', side='bottom')

        self.statusbar = ttk.Label(
            bar, text='就绪', style='Surface.TLabel', anchor='w',
            padding=(12, 4))
        self.statusbar.pack(side='left', fill='x', expand=True)

        self._facts_backend = ttk.Label(
            bar, text='', style='Surface.TLabel', font=font('meta'),
            anchor='e', padding=(4, 4))
        self._facts_backend.pack(side='right')
        self._facts_backend.bind('<Button-1>',
                                 lambda e: self._open_backend_dialog())
        self._facts_backend.bind(
            '<Enter>', lambda e: self._facts_backend.configure(
                foreground=ACCENT))
        self._facts_backend.bind(
            '<Leave>', lambda e: self._facts_backend.configure(
                foreground=INK_2))

        self._facts_pages = ttk.Label(
            bar, text='', style='Surface.TLabel', font=font('meta'),
            anchor='e', padding=(12, 4))
        self._facts_pages.pack(side='right')
        self._refresh_facts()

    def _backend_choices_for_ui(self):
        status = {item['name']: item
                  for item in self.doc.converter.backend_status()}
        result = []
        for name, label in self.doc.converter.backend_choices():
            if name != 'auto':
                info = status.get(name, {})
                if not info.get('available'):
                    # 套件没装 vs 装了但桥接工具没就绪，要说清楚
                    label += '（未安装）' if not info.get('installed') \
                        else '（需要配置转换支持）'
            result.append((name, label))
        return result

    def _backend_info(self, name):
        for item in self.doc.converter.backend_status():
            if item['name'] == name:
                return item
        return None

    def _default_last_backend(self):
        requested = self.doc.converter.requested_name
        status = self.doc.converter.backend_status()
        if requested == 'auto':
            return 'auto'
        for item in status:
            if item['name'] == requested and item['available']:
                return requested
        for item in status:
            if item['available']:
                return item['name']
        return 'auto'

    def _backend_label(self):
        try:
            return self.doc.converter.label
        except RuntimeError:
            return '未安装'

    def _on_backend_changed(self):
        if self._installing:
            return
        name = self._backend_var.get()
        if name != 'auto':
            info = self._backend_info(name)
            if info and not info['available']:
                self._prompt_install_backend(name, info)
                return
        self._apply_backend(name)

    def _apply_backend(self, name):
        try:
            self.doc.converter.set_backend(name)
            label = self.doc.converter.label
        except RuntimeError as exc:
            self._update_status('没有可用的文件转换后端')
            toast(self.root, '这个转换后端现在用不了：{}'.format(
                str(exc).split('\n')[0]), 'warn')
            self._revert_backend()
            return
        self._last_backend = name
        try:
            save_backend(name)
        except OSError as exc:
            record('settings', '保存转换后端设置失败', exc)
        self._refresh_facts()
        self._update_status('转换后端已切换：{}'.format(label))

    def _revert_backend(self):
        name = self._last_backend
        self._backend_var.set(name)
        try:
            self.doc.converter.set_backend(name)
        except Exception:
            pass

    def _check_backends_on_startup(self):
        """启动时看本机有什么办公套件，缺什么桥接工具就自动补上。

        策略：**有什么用什么**。装了 WPS 就用 WPS（哪怕桥接工具还没装好，
        应用自己补），装了 LibreOffice 就用 LibreOffice；
        两个都没装，才让用户选装哪个。
        """
        if self._installing:
            return
        from core.backends import detect_office_suite
        suite = detect_office_suite()
        status = {item['name']: item
                  for item in self.doc.converter.backend_status()}

        if suite == 'wps':
            if not status.get('wps', {}).get('available'):
                self._update_status('正在自动配置 WPS 转换支持...')
                self._start_backend_install(
                    'wps', status.get('wps', {}).get('label', 'WPS'),
                    auto=True)
            return
        if suite == 'libreoffice':
            if not status.get('libreoffice', {}).get('available'):
                self._update_status('LibreOffice 已安装但暂不可用')
            return
        self._show_backend_choice()

    def _show_backend_choice(self):
        """两个办公套件都没装时，让用户选装哪个。

        只在**真的一个都没装**时弹：套件装着、只是桥接工具没配好的时候，
        弹这个会让人误以为自己没装 WPS。
        """
        from core.backends import detect_office_suite
        if detect_office_suite():
            return
        dialog = tk.Toplevel(self.root)
        dialog.title('需要文件转换工具')
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.resizable(False, False)

        frame = ttk.Frame(dialog, padding=16)
        frame.pack(fill='both', expand=True)
        ttk.Label(
            frame,
            justify='left',
            text=('未检测到 WPS Office 或 LibreOffice。\n\n'
                  '插入 Word / Excel 文件需要至少安装其中一个。\n'
                  'PDF 的打开、预览、旋转和保存不受影响。'),
        ).pack(anchor='w')

        buttons = ttk.Frame(frame)
        buttons.pack(fill='x', pady=(14, 0))

        def choose(name):
            keyword = installer.APP_STORE_QUERIES.get(name, name)
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(keyword)
            except tk.TclError:
                pass
            text = installer.open_app_store(name)
            dialog.destroy()
            self._update_status(text)

        ttk.Button(
            buttons, text='安装 WPS Office',
            command=lambda: choose('wps')).pack(side='left')
        ttk.Button(
            buttons, text='安装 LibreOffice',
            command=lambda: choose('libreoffice')).pack(
                side='left', padx=8)
        ttk.Button(
            buttons, text='稍后',
            command=dialog.destroy).pack(side='right')

        dialog.update_idletasks()
        x = self.root.winfo_rootx() + 80
        y = self.root.winfo_rooty() + 80
        dialog.geometry('+{}+{}'.format(x, y))

    def _prompt_install_backend(self, name, info):
        self._revert_backend()
        reason = info.get('reason') or '本机未安装该后端'
        if not ConfirmPanel.ask(
                self.root, '安装 {}'.format(info['label']),
                '{}\n\n要现在下载并安装吗？装好后需要重启一次应用。'.format(
                    reason),
                confirm_text='安装', danger=False):
            return
        self._start_backend_install(name, info['label'])

    def _start_backend_install(self, name, label, auto=False):
        self._installing = True
        self._install_log = []
        self._set_backend_controls_enabled(False)

        dialog = tk.Toplevel(self.root)
        dialog.title('安装 {}'.format(label))
        dialog.geometry('640x420')
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.protocol('WM_DELETE_WINDOW', lambda: None)

        ttk.Label(
            dialog,
            text='正在{} {}，请稍候...'.format(
                '自动配置' if auto else '安装', label),
        ).pack(anchor='w', padx=10, pady=(10, 4))
        progress = ttk.Progressbar(dialog, mode='indeterminate')
        progress.pack(fill='x', padx=10)
        progress.start(12)

        log_box = tk.Text(dialog, height=18, wrap='word', state='disabled')
        scroll = ttk.Scrollbar(dialog, command=log_box.yview)
        log_box.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right', fill='y', pady=(8, 10))
        log_box.pack(fill='both', expand=True, padx=(10, 0), pady=(8, 10))

        events = queue.Queue()

        def append_log(text):
            self._install_log.append(text)
            events.put(('log', text))

        def task():
            try:
                message = installer.install_backend(name, log=append_log)
            except installer.ManualInstallRequired as exc:
                events.put(('done', (
                    name, label, str(exc), exc.url, None, auto)))
            except Exception as exc:
                events.put(('done', (
                    name, label, '', '', exc, auto)))
            else:
                events.put(('done', (
                    name, label, message, '', None, auto)))

        def poll():
            while True:
                try:
                    kind, payload = events.get_nowait()
                except queue.Empty:
                    break
                if kind == 'log':
                    log_box.configure(state='normal')
                    log_box.insert('end', payload + '\n')
                    log_box.see('end')
                    log_box.configure(state='disabled')
                elif kind == 'done':
                    self._install_done(dialog, progress, *payload)
                    return
            if self._installing:
                self.root.after(100, poll)

        threading.Thread(target=task, daemon=True).start()
        self.root.after(100, poll)

    def _install_done(self, dialog, progress, name, label,
                      message, url, error, auto=False):
        self._installing = False
        progress.stop()
        dialog.grab_release()
        dialog.destroy()
        self._set_backend_controls_enabled(True)

        if error is not None:
            detail = '\n'.join(self._install_log[-30:])
            if len(detail) > 2000:
                detail = '...' + detail[-2000:]
            from core.backends import detect_office_suite
            suite = detect_office_suite()
            if suite:
                # 办公套件是装着的，只是转换支持没准备好 ——
                # 这时候弹"没检测到 WPS/LibreOffice"是误导，用户会以为要去装套件
                ErrorPanel.show(
                    self.root, '转换支持没准备好',
                    '{} 已经装好了，但让它转换文件的组件没能装上。'
                    '可以点「重试」再试一次，或者改装 LibreOffice。\n'
                    '（PDF 的打开、预览、旋转和保存不受影响。）'.format(
                        'WPS Office' if suite == 'wps' else 'LibreOffice'),
                    detail='{}\n\n{}'.format(error, detail))
                self._update_status('转换支持没准备好，插入文件暂时不可用')
                return
            ErrorPanel.show(
                self.root, '安装失败',
                '后端没能装上。可以在「设置 → 转换后端」里重试，'
                '或者改用另一个后端。',
                detail='{}\n\n{}'.format(error, detail))
            self._update_status('后端安装失败')
            if auto:
                self._show_backend_choice()
            return

        try:
            save_backend(name)
        except OSError as exc:
            record('settings', '保存转换后端设置失败', exc)

        if url:
            try:
                webbrowser.open(url)
            except Exception:
                pass
            InfoPanel.show(
                self.root, '需要手动安装',
                [('说明', message)], footnote='装好之后重启应用即可生效。')
            if ConfirmPanel.ask(
                    self.root, '重启应用',
                    '已经装好了吗？现在重启就能用上这个后端。',
                    confirm_text='重启', danger=False):
                self._restart_app(name)
            else:
                self._update_status('安装完成后重启应用生效')
            return

        if ConfirmPanel.ask(
                self.root, '安装完成',
                '{}\n\n现在重启应用就能用上这个后端。'.format(message),
                confirm_text='重启', danger=False):
            self._restart_app(name)
        else:
            self._update_status('安装完成，重启应用后生效')

    def _set_backend_controls_enabled(self, enabled):
        if hasattr(self, '_backend_button'):
            self._backend_button.configure(
                state='normal' if enabled else 'disabled')

    def _restart_app(self, backend=None):
        if self.doc.is_modified:
            if not ConfirmPanel.ask(
                    self.root, '还有没保存的修改',
                    '重启会丢掉这些修改。',
                    confirm_text='仍然重启', danger=True):
                return
        backend = backend or self.doc.converter.requested_name
        entry = os.path.abspath(
            os.path.join(os.path.dirname(__file__), '..', 'main.py'))
        args = [sys.executable, entry, '--backend', backend]
        if self.doc.filepath:
            args.append(self.doc.filepath)
        try:
            os.execv(sys.executable, args)
        except OSError as exc:
            ErrorPanel.show(self.root, '重启失败',
                            '应用没能自动重启，手动关掉再打开就行。',
                            detail=str(exc))

    def _on_close(self):
        if self._installing:
            toast(self.root, '后端安装还没完成，稍等一下', 'warn')
            return
        if self._converting:
            toast(self.root, '文件还在转换中，稍等一下', 'warn')
            return
        try:
            self.doc.dispose()      # 清掉历史快照、转换出来的临时 PDF
        except Exception as exc:
            record('app', '退出时清理临时文件失败', exc)
        self.root.destroy()

    def _bind_shortcuts(self):
        bind = self.root.bind
        bind('<Control-o>', lambda e: self.open_pdf())
        bind('<Control-O>', lambda e: self.open_pdf())
        bind('<Control-s>', lambda e: self.save_pdf())
        bind('<Control-S>', lambda e: self.save_pdf())
        bind('<Control-Shift-S>', lambda e: self.save_as())
        bind('<Control-i>', lambda e: self.insert_file_dialog())
        bind('<Control-I>', lambda e: self.insert_file_dialog())
        bind('<Control-r>', lambda e: self.rotate_page(90))
        bind('<Control-R>', lambda e: self.rotate_page(90))
        bind('<Control-Shift-R>', lambda e: self.rotate_page(-90))
        bind('<Control-Shift-Up>', lambda e: self._move_current_page(0))
        bind('<Control-Shift-Down>', lambda e: self._move_current_page(-1))
        bind('<Control-0>', lambda e: self.preview.set_zoom('fit-width'))
        bind('<Control-1>', lambda e: self.preview.set_zoom('fit-page'))
        bind('<Control-2>', lambda e: self.preview.set_zoom(1.0))
        bind('<Control-Shift-I>', lambda e: self._show_page_info())
        bind('<Control-comma>', lambda e: self._open_backend_dialog())
        bind('<Control-p>', lambda e: self.print_document())
        bind('<Control-P>', lambda e: self.print_document())
        bind('<Control-question>', lambda e: self._show_shortcuts())
        bind('<Control-z>', lambda e: self.undo())
        bind('<Control-Z>', lambda e: self.undo())
        bind('<Control-Shift-Z>', lambda e: self.redo())
        bind('<Control-y>', lambda e: self.redo())
        bind('<Control-Y>', lambda e: self.redo())
        bind('<Control-q>', lambda e: self._on_close())
        bind('<Control-Q>', lambda e: self._on_close())
        bind('<Control-v>', self._paste_clipboard_image)
        bind('<Control-V>', self._paste_clipboard_image)
        bind('<Delete>', self._on_delete_key)

    def _paste_clipboard_image(self, event=None):
        """Ctrl+V：焦点在输入框时留给文本粘贴，否则当作贴图。"""
        widget = self.root.focus_get()
        if isinstance(widget, (tk.Entry, tk.Text, ttk.Entry)):
            return
        self.add_image_overlay_from_clipboard()

    def _poll_tasks(self):
        """工作线程只投递结果，由主线程统一消费（避免跨线程操作 Tk）。"""
        try:
            while True:
                kind, payload = self._tasks.get_nowait()
                if kind == 'insert':
                    self._insert_done_many(*payload)
        except queue.Empty:
            pass
        self.root.after(120, self._poll_tasks)

    def _on_delete_key(self, event=None):
        widget = self.root.focus_get()
        if isinstance(widget, (tk.Entry, tk.Text, ttk.Entry)):
            return
        # 有选中的覆盖层就先删它；没选中才删整页
        if getattr(self.preview, '_selected_overlay', None):
            self.preview.delete_selected_overlay()
            return
        self.delete_current_page()

    def undo(self):
        if not self.doc.undo():
            toast(self.root, '没有可撤销的修改', 'warn')
            return
        self._after_history_change('已撤销')

    def redo(self):
        if not self.doc.redo():
            toast(self.root, '没有可重做的修改', 'warn')
            return
        self._after_history_change('已重做')

    def _after_history_change(self, label):
        self.thumb_panel.refresh()
        if self.doc.page_count:
            self.current_page = min(self.current_page,
                                    self.doc.page_count - 1)
        self._show_page(self.current_page)
        self._update_title()
        self._refresh_facts()
        self._refresh_undo_buttons()
        self._update_status('{}（还能撤销 {} 步）'.format(
            label, self.doc.history.undo_steps))

    def _refresh_undo_buttons(self):
        can_undo = self.doc.history.can_undo
        can_redo = self.doc.history.can_redo
        self.preview.set_history(can_undo, can_redo)

    def _update_status(self, text):
        self.statusbar.configure(text=text)

    def _refresh_facts(self):
        pages = self.doc.page_count
        self._facts_pages.configure(
            text='共 {} 页'.format(pages) if pages else '')
        label = self._backend_label().split(' (')[0]
        available = False
        try:
            active = self.doc.converter.name
        except RuntimeError:
            active = None
        for item in self.doc.converter.backend_status():
            if item['name'] == active:
                available = item['available']
                break
        self._facts_backend.configure(
            text='{} {}'.format(label, '●' if available else '○'),
            foreground=OK if available else INK_3)

    def _export_current_page(self, page_num):
        if not self.doc.doc:
            toast(self.root, '还没有打开文档', 'warn')
            return
        path = filedialog.asksaveasfilename(
            title='导出第 {} 页'.format(page_num + 1),
            initialdir=HOME_DIR,
            defaultextension='.png',
            filetypes=[('PNG 图片', '*.png')])
        if not path:
            return
        try:
            self.doc.export_page_image(page_num, path)
        except Exception as e:
            record('export', '导出页面图片失败', e)
            ErrorPanel.show(self.root, '导出失败',
                            '这一页没能存成图片。', detail=str(e))
            return
        toast(self.root, '已导出第 {} 页'.format(page_num + 1), 'ok')

    def print_document(self, page_range=''):
        """打印当前文档（单双面、颜色、纸张等在打印面板里选）。"""
        if not self.doc.doc:
            toast(self.root, '还没有打开文档', 'warn')
            return
        from gui.print_sheet import PrintSheet
        PrintSheet.show(self.root, self.doc, page_range=page_range,
                        title='打印 {}'.format(
                            os.path.basename(self.doc.filepath or '文档')),
                        on_printed=self._on_printed)

    def split_document(self):
        """把一个 PDF 拆成多个文件（拆法、命名都在面板里定）。"""
        self._split_pages()

    def _split_pages(self, pages=None):
        """拆分。pages 是缩略图里选中的页（0 起算），带进面板预填范围。"""
        if not self.doc.doc:
            toast(self.root, '还没有打开文档', 'warn')
            return
        from gui.split_sheet import SplitSheet
        sheet = SplitSheet(self.root, self.doc, pages=pages)
        report = sheet.wait(self.root)
        if report:
            self._update_status('已拆成 {} 个文件'.format(report.count))

    def _extract_pages(self, pages):
        """把缩略图里选中的页提取成一个新文件（原文档不动）。"""
        if not self.doc.doc:
            toast(self.root, '还没有打开文档', 'warn')
            return
        pages = [int(page) for page in pages]
        if not pages:
            toast(self.root, '先选几页', 'warn')
            return
        directory = os.path.dirname(self.doc.filepath) \
            if self.doc.filepath else HOME_DIR
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title='提取 {} 页为新文件'.format(len(pages)),
            initialdir=directory,
            initialfile=naming.extract_name(self.doc.filepath,
                                            [page + 1 for page in pages]),
            defaultextension='.pdf',
            filetypes=[('PDF 文件', '*.pdf')])
        if not path:
            return
        try:
            count = self.doc.extract_pages(pages, path)
        except Exception as e:
            ErrorPanel.show(self.root, '提取失败',
                            '这些页面没能写成新文件。',
                            detail=str(e))
            self._update_status('提取失败')
            return
        name = os.path.basename(path)
        toast(self.root, '已提取 {} 页 → {}'.format(count, name), 'ok')
        self._update_status('已提取 {} 页 → {}'.format(count, name))

    def open_batch_print(self):
        """批量打印窗口（和独立工具是同一套界面）。"""
        from gui.batch_print_window import BatchPrintWindow
        window = BatchPrintWindow(self.root)
        self._batch_windows.append(window)
        return window

    def print_current_page(self):
        """只打印当前这一页。"""
        self.print_document(page_range=str(self.current_page + 1))

    def _on_printed(self, job_id):
        toast(self.root, '已提交打印作业 #{}'.format(job_id), 'ok')
        self._update_status('已提交打印作业 #{}'.format(job_id))

    def _show_page_info(self):
        if not self.doc.doc:
            toast(self.root, '还没有打开文档', 'warn')
            return
        try:
            width, height = self.doc.get_page_size(0)
        except Exception:
            width = height = 0
        size = 0
        if self.doc.filepath and os.path.isfile(self.doc.filepath):
            size = os.path.getsize(self.doc.filepath)
        InfoPanel.show(
            self.root, '页面信息',
            [('文件', os.path.basename(self.doc.filepath or '未命名')),
             ('页数', '共 {} 页'.format(self.doc.page_count)),
             ('页面尺寸', '{:.0f} × {:.0f} pt'.format(width, height)),
             ('文件大小', formats.human_size(size)),
             ('转换后端', self._backend_label())])

    def _reload_document(self):
        if not self.doc.filepath:
            return
        if self.doc.is_modified and not ConfirmPanel.ask(
                self.root, '重新载入文件',
                '当前修改还没保存，重新载入会丢掉这些修改。',
                confirm_text='重新载入'):
            return
        path = self.doc.filepath
        self.open_file(path)

    def _update_title(self):
        name = (os.path.basename(self.doc.filepath)
                if self.doc.filepath else '未命名')
        self.root.title('{} — PDF 内嵌编辑助手'.format(name))
        self._paint_dirty()

    # ---------- 文件操作 ----------

    def open_file(self, path):
        if not path or not os.path.isfile(path):
            return
        try:
            self.doc.close()
            self.doc.open(path)
            push_recent(path)
            self.current_page = 0
            self._show_empty(False)
            self._refresh_undo_buttons()
            self.thumb_panel.load_document(self.doc)
            self._show_page(0)
            self._update_status('已打开 {}'.format(
                os.path.basename(path)))
            self._refresh_facts()
            self._update_title()
        except Exception as e:
            ErrorPanel.show(
                self.root, '打不开这个文件',
                '文件可能已被移动，或者不是有效的 PDF。',
                detail=str(e))

    def open_pdf(self):
        sheet = FileSheet(self.root, mode='open', confirm_text='打开',
                          on_browse=self._browse_open)
        paths = sheet.wait(self.root)
        if paths:
            self.open_file(paths[0])

    def _browse_open(self, directory):
        return filedialog.askopenfilename(
            parent=self.root,
            title='打开 PDF 文件',
            initialdir=directory or HOME_DIR,
            filetypes=[('PDF 文件', '*.pdf'), ('所有文件', '*.*')])

    def save_pdf(self):
        if not self.doc.doc:
            return
        if not self.doc.filepath:
            self.save_as()
            return
        try:
            self.doc.save()
            self._update_status('已保存')
            self._update_title()
        except Exception as e:
            record('save', '保存当前 PDF 失败', e)
            ErrorPanel.show(
                self.root, '保存失败',
                '文件可能是只读的，或者所在目录没有写入权限。',
                detail=str(e))

    def save_as(self):
        if not self.doc.doc:
            return
        path = filedialog.asksaveasfilename(
            title='另存为',
            initialdir=HOME_DIR,
            defaultextension='.pdf',
            filetypes=[('PDF 文件', '*.pdf')])
        if not path:
            return
        try:
            self.doc.save(path)
            self._update_status('已保存 {}'.format(os.path.basename(path)))
            self._update_title()
        except Exception as e:
            record('save', '保存当前 PDF 失败', e)
            ErrorPanel.show(
                self.root, '保存失败',
                '文件可能是只读的，或者所在目录没有写入权限。',
                detail=str(e))

    # ---------- 页面操作 ----------

    def _show_page(self, page_num, keep_selection=False):
        if not self.doc.doc:
            return
        page_num = max(0, min(page_num, self.doc.page_count - 1))
        self.current_page = page_num
        self.preview.set_last(self.doc, page_num)
        self.preview.show_page(self.doc, page_num)
        # 从页面轨点过来的带多选：别把刚 Ctrl 选好的一堆页打散
        self.thumb_panel.select_page(page_num, keep_selection=keep_selection)
        # 页面轨跟着走：当前页的缩略图滚到可视区中间
        self.thumb_panel.scroll_to_page(page_num)

    def _on_page_select(self, page_num):
        self._show_page(page_num)

    def _on_rail_select(self, page_num):
        """页面轨选中：多选状态由轨道自己管，这里只跟着换预览。"""
        self._show_page(page_num, keep_selection=True)

    def _on_reorder(self, from_pos, to_pos):
        try:
            self.doc.move_page(from_pos, to_pos)
            self._refresh_undo_buttons()
            self.thumb_panel.refresh()
            self.current_page = to_pos
            self.thumb_panel.select_page(to_pos)
            self._show_page(to_pos)
            self._update_title()
        except Exception as e:
            ErrorPanel.show(self.root, '移动失败',
                            '这一页没能移动到新的位置。', detail=str(e))

    def _on_delete_page(self, page_num):
        if self.doc.page_count <= 1:
            toast(self.root, '至少要保留一页', 'warn')
            return
        total = self.doc.page_count
        if not ConfirmPanel.ask(
                self.root,
                '删除第 {} 页'.format(page_num + 1),
                '这一页会从文档里移除，{} 页会变成 {} 页。'.format(
                    total, total - 1),
                confirm_text='删除'):
            return
        try:
            self.doc.delete_page(page_num)
            self._refresh_undo_buttons()
            self.thumb_panel.refresh()
            new_pos = min(page_num, self.doc.page_count - 1)
            self._show_page(new_pos)
            self._update_title()
        except Exception as e:
            ErrorPanel.show(self.root, '删除失败',
                            '这一页没能从文档里移除。', detail=str(e))

    def _on_rotate_page(self, page_num, angle=90):
        try:
            self.doc.rotate_page(page_num, angle)
            self._refresh_undo_buttons()
            self.thumb_panel.refresh_page(page_num)
            self._show_page(page_num)
            self._update_title()
        except Exception as e:
            ErrorPanel.show(self.root, '旋转失败',
                            '这一页没能旋转。', detail=str(e))

    def rotate_page(self, angle):
        self._on_rotate_page(self.current_page, angle)

    def delete_current_page(self):
        self._on_delete_page(self.current_page)

    # ---------- 覆盖层（贴图 / 水印 / 页码）与压平 ----------

    def _default_overlay_rect(self, width_ratio=0.5, height_ratio=0.25):
        """覆盖层的初始矩形：页面中央的一块，之后用户自己拖到目标位置。"""
        page_w, page_h = self.doc.get_page_size(self.current_page)
        w, h = page_w * width_ratio, page_h * height_ratio
        x = (page_w - w) / 2
        y = (page_h - h) / 2
        return (x, y, x + w, y + h)

    def _after_overlay_change(self, message):
        """覆盖层改动后：刷新预览、缩略图和撤销按钮。"""
        self._show_page(self.current_page)
        self.thumb_panel.refresh_page(self.current_page)
        self._refresh_undo_buttons()
        self._update_title()
        if message:
            toast(self.root, message, 'ok')

    def _show_overlay_list(self):
        """列出当前页的标注：每一项都能单独定位或删除，不必先按 Delete。"""
        if not self.doc.doc:
            toast(self.root, '请先打开 PDF', 'warn')
            return
        items = self.doc.overlays.for_page(self.current_page)
        if not items:
            toast(self.root, '当前页还没有标注', 'info')
            return
        rows = []
        for index, overlay in enumerate(items, 1):
            name = {'image': '贴图', 'text': '文字'}.get(overlay.kind, overlay.kind)
            label = '{}：{}'.format(name, overlay.label or overlay.text or '未命名')
            rows.append(('{} {}'.format(index, label),
                         lambda oid=overlay.id: self._locate_overlay(oid)))
            # 单项删除放在标注列表里，用户不用先猜"点一下再按 Delete"
            rows.append(('删除第 {} 项：{}'.format(index, label),
                         lambda oid=overlay.id: self._delete_overlay(oid),
                         '', '', True))
        rows.append(None)
        rows.append(('删除本页全部标注', self._clear_page_overlays,
                     '', '', True))
        menu = MenuPopover(self.root, build(rows))
        self._more_menu = menu   # 保活，避免浮层被 GC
        menu.show(self.root.winfo_pointerx(), self.root.winfo_pointery() + 8)

    def _locate_overlay(self, overlay_id):
        """选中一个标注：预览高亮它，随后可拖动或按 Delete 删除。"""
        self.preview.select_overlay(overlay_id)

    def _clear_page_overlays(self):
        ok = ConfirmPanel.ask(
            self.root, '删除本页标注',
            '会删掉当前页的所有贴图、水印和页码标注，正文不受影响。',
            confirm_text='删除', danger=True)
        if not ok:
            return
        for overlay in list(self.doc.overlays.for_page(self.current_page)):
            self.doc.remove_overlay(overlay.id)
        self.preview.clear_overlay_selection()
        self._after_overlay_change('已清空本页标注')

    def _select_overlay(self, overlay_id):
        """选中覆盖层的通知（高亮由预览面板自己处理）。"""
        pass

    def _move_overlay(self, overlay_id, rect):
        try:
            self.doc.update_overlay(overlay_id, rect=rect)
            self._after_overlay_change('已移动覆盖层')
        except Exception as exc:
            record('overlay', '移动覆盖层失败', exc)
            ErrorPanel.show(self.root, '移动失败',
                            '覆盖层没能移到新位置。', detail=str(exc))

    def _delete_overlay(self, overlay_id):
        try:
            if self.doc.remove_overlay(overlay_id):
                self._after_overlay_change('已删除覆盖层')
        except Exception as exc:
            record('overlay', '删除覆盖层失败', exc)
            ErrorPanel.show(self.root, '删除失败',
                            '覆盖层没能删除。', detail=str(exc))

    def add_image_overlay_from_file(self):
        """从文件导入图片贴图。"""
        if not self.doc.doc:
            toast(self.root, '请先打开 PDF', 'warn')
            return
        path = filedialog.askopenfilename(
            parent=self.root, title='选择要贴入的图片',
            filetypes=[('图片文件', '*.png *.jpg *.jpeg *.bmp *.gif'),
                       ('所有文件', '*.*')])
        if not path:
            return
        try:
            self.doc.add_image_overlay(
                self.current_page, self._default_overlay_rect(0.4, 0.3),
                path=path)
        except Exception as exc:
            record('overlay', '导入图片贴图失败', exc)
            ErrorPanel.show(self.root, '贴图失败',
                            '图片没能贴进 PDF。', detail=str(exc))
            return
        # 贴图已经写进文档：之后的预览刷新失败不能误报"贴图失败"
        self._after_overlay_change('图片已贴上，拖动边框可调整位置')

    def add_image_overlay_from_clipboard(self):
        """把剪贴板里的截图贴进 PDF。"""
        if not self.doc.doc:
            toast(self.root, '请先打开 PDF', 'warn')
            return
        from core.overlay import clipboard_image
        image = clipboard_image(self.root)
        if image is None or not hasattr(image, 'size'):
            toast(self.root, '剪贴板里没有图片', 'warn')
            return
        try:
            self.doc.add_image_overlay(
                self.current_page, self._default_overlay_rect(0.4, 0.3),
                image=image, label='截图')
        except Exception as exc:
            record('overlay', '截图贴图失败', exc)
            ErrorPanel.show(self.root, '贴图失败',
                            '截图没能贴进 PDF。', detail=str(exc))
            return
        # 与文件导入同理：贴图成功后刷新失败不再误报
        self._after_overlay_change('截图已贴上，拖动边框可调整位置')

    def add_watermark(self):
        """给当前页加水印。"""
        if not self.doc.doc:
            toast(self.root, '请先打开 PDF', 'warn')
            return
        text = InputPanel.ask(self.root, '添加水印',
                              '输入水印文字（贴上去后可拖动调整位置）',
                              default='内部资料')
        if not text:
            return
        try:
            self.doc.add_watermark(
                self.current_page, self._default_overlay_rect(0.7, 0.15), text)
            self._after_overlay_change('水印已添加')
        except Exception as exc:
            record('overlay', '添加水印失败', exc)
            ErrorPanel.show(self.root, '添加失败',
                            '水印没能加上。', detail=str(exc))

    def add_page_numbers(self):
        """给整份文档加页码。"""
        if not self.doc.doc:
            toast(self.root, '请先打开 PDF', 'warn')
            return
        try:
            added = self.doc.add_page_numbers(start=1)
            self._after_overlay_change('已给 {} 页加上页码'.format(len(added)))
        except Exception as exc:
            record('overlay', '添加页码失败', exc)
            ErrorPanel.show(self.root, '添加失败',
                            '页码没能加上。', detail=str(exc))

    def flatten_pdf(self):
        """压平交付：不可逆，必须二次确认。"""
        if not self.doc.doc:
            toast(self.root, '请先打开 PDF', 'warn')
            return
        ok = ConfirmPanel.ask(
            self.root, '压平为交付版',
            '压平会把所有贴图、水印、页码永久画进页面，文字将无法编辑、搜索或复制。\n'
            '原工程版不会改动，压平结果会另存为一个新文件。',
            confirm_text='选择保存位置', danger=True)
        if not ok:
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title='保存压平后的交付版',
            defaultextension='.pdf',
            filetypes=[('PDF 文件', '*.pdf')],
            initialfile='交付版.pdf')
        if not path:
            return
        try:
            self.doc.flatten(path, dpi=200)
            toast(self.root, '压平完成，已保存交付版', 'ok')
        except Exception as exc:
            record('overlay', '压平失败', exc)
            ErrorPanel.show(self.root, '压平失败',
                            '交付版没能生成。', detail=str(exc))

    # ---------- 插入文件 ----------

    def _on_insert_after(self, page_num):
        paths = self._pick_insert_files()
        if not paths:
            return
        self._do_insert_many(paths, page_num + 1)

    def insert_file_dialog(self):
        paths = self._pick_insert_files()
        if not paths:
            return
        self._pending_paths = paths
        pos = self._ask_insert_position()
        if pos is not None:
            self._do_insert_many(paths, pos)

    def _ask_insert_position(self):
        """插入位置：当前页之后 / 文末 / 指定页。"""
        sheet = InsertSheet(self.root, paths=self._pending_paths,
                            current_page=self.current_page,
                            page_count=self.doc.page_count)
        sheet._place(self.root)
        self.root.wait_window(sheet)
        return sheet.result

    def insert_file_at(self, position):
        paths = self._pick_insert_files()
        if not paths:
            return
        self._do_insert_many(paths, position)

    def _pick_insert_files(self):
        """快速入口面板选文件；插入模式默认停在当前 PDF 所在文件夹。"""
        sheet = FileSheet(self.root, mode='insert',
                          current_path=self.doc.filepath,
                          confirm_text='插入',
                          on_browse=self._browse_insert)
        paths = sheet.wait(self.root)
        return list(paths or [])

    def _browse_insert(self, directory):
        return filedialog.askopenfilename(
            parent=self.root,
            title='选择要插入的文件',
            initialdir=directory or HOME_DIR,
            filetypes=formats.filetypes())

    def _do_insert_many(self, paths, position):
        if self._converting or not paths:
            return
        self._converting = True
        names = '、'.join(os.path.basename(p) for p in paths[:2])
        if len(paths) > 2:
            names += ' 等 {} 个文件'.format(len(paths))
        self._update_status('正在转换 {}…'.format(names))
        self.root.config(cursor='watch')

        def task():
            try:
                results = self.doc.insert_files(paths, position)
            except Exception as e:
                results = []
                error = e
            else:
                error = None
            self._tasks.put(('insert', (position, results, error)))

        threading.Thread(target=task, daemon=True).start()

    def _insert_done_many(self, position, results, error):
        self._converting = False
        self.root.config(cursor='')
        if error is not None:
            record('insert', '插入文件失败', error)
            ErrorPanel.show(
                self.root, '插入失败',
                '这个文件没能转成页面。如果它正被 WPS 或 Word 打开着，'
                '关掉之后重试一次。',
                detail=str(error))
            self._update_status('插入失败')
            return

        failed = [r for r in results if not r['ok']]
        added = sum(r['pages'] for r in results)
        self.thumb_panel.refresh()
        new_page = min(position, max(self.doc.page_count - 1, 0))
        self._show_page(new_page)
        self._update_title()
        self._refresh_facts()

        if failed:
            names = '、'.join(os.path.basename(r['path']) for r in failed)
            for r in failed:
                record('insert', '插入失败：{}'.format(
                    os.path.basename(r['path'])), r['error'])
            ErrorPanel.show(
                self.root, '有 {} 个文件没插进去'.format(len(failed)),
                '其余文件已经插好了。{} 没能转成页面 —— 如果它正被 WPS 或 '
                'Word 打开着，关掉之后重试一次。'.format(names),
                detail='\n'.join(r['error'] for r in failed))
            self._update_status('已插入 {} 页，{} 个文件失败'.format(
                added, len(failed)))
            self._refresh_undo_buttons()
            return

        self._update_status('已插入 {} 页，共 {} 页'.format(
            added, self.doc.page_count))
        toast(self.root, '已插入 {} 页，共 {} 页'.format(
            added, self.doc.page_count), 'ok')
        self._refresh_undo_buttons()

    def _do_insert(self, filepath, position):
        self._do_insert_many([filepath], position)

    def _open_log(self):
        path = ensure_log()
        try:
            import subprocess
            subprocess.Popen(
                ['xdg-open', path],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as exc:
            record('app', '打开日志文件失败', exc)
            ErrorPanel.show(self.root, '打不开日志',
                            '日志文件在：{}'.format(path),
                            detail=str(exc))

    def _show_about(self):
        InfoPanel.show(
            self.root, 'PDF 内嵌编辑助手',
            [('版本', VERSION),
             ('作用', '把 Word、Excel、图片转成页面，插进 PDF 的任意位置'),
             ('转换后端', '{}（按需安装，不随应用打包）'.format(
                 self._backend_label())),
             ('技术', 'Python + PyMuPDF + WPS / LibreOffice')],
            footnote='页面可以拖拽排序、旋转、删除；改动随时可以撤销保存。')

    def run(self):
        self.root.mainloop()

"""快速入口文件面板。

替代系统文件对话框（Tk 内置的 tk_getOpenFile 是 1994 年的英文灰框），
但保留「浏览全部文件…」作为网络位置、特殊权限等场景的兜底出口。

两个要点：
- 「当前文档所在文件夹」置顶，插入流程默认打开这个目录 —— 要合成的东西
  通常就在同一个文件夹里。
- 插入模式支持多选，插入顺序按路径字典序（同一目录里就是文件名序）。
"""

import os
import time
import tkinter as tk
from tkinter import ttk

from core import formats, volumes
from core.settings import load_recent
from gui.feedback import Sheet
from gui.widgets import Chip, FlatButton
from gui.theme import ACCENT, ACCENT_TINT, INK_2, INK_3, PAPER, font

HOME = os.path.expanduser('~')
RECENT = '__recent__'

#: 右侧详情栏的宽度上限（像素）。文件名再长也不能把文件列表挤没。
INFO_WIDTH = 190
#: 面板固定宽度。宽度跟着内容跳来跳去（选不同文件宽度就变）很不专业。
PANEL_WIDTH = 860

#: 选文件夹时的格式筛选。第一项不筛选，后面沿用全应用的类型分组。
FOLDER_FILTERS = ((('全部可打印', formats.INSERTABLE_EXTS),)
                  + tuple(formats.FILE_GROUPS))


def folder_filters():
    """给调用方一份格式筛选清单（顺序即下拉框里的顺序）。"""
    return FOLDER_FILTERS


def _shorten(text, limit=64):
    """太长的文本截断（详情栏高度是固定的）。"""
    if len(text) <= limit:
        return text
    return text[:limit - 1] + '…'


def _human_time(timestamp):
    return time.strftime('%m-%d %H:%M', time.localtime(timestamp))


class FileSheet(Sheet):
    """文件选择面板。

    mode='open'   单选，PDF 文档
    mode='insert' 多选，可插入的文件类型
    mode='folder' 选目录；multi_folder=True 时可一次选多个目录
    """

    _sort_key = 'name'      # 当前排序依据：name / type / mtime / size

    def __init__(self, parent, mode='open', current_path=None,
                 confirm_text='打开', on_browse=None, on_confirm=None,
                 title=None, exts=None, filters=None, filter_index=0,
                 multi_folder=False):
        self.mode = mode
        # 只列指定类型（比如名单表格），不传就按 mode 的默认类型
        self.exts = tuple(exts) if exts else None
        # 选文件夹时才有用：传了 filters 就显示格式下拉框
        self.filters = tuple(filters) if filters else None
        self.filter_index = (filter_index if self.filters
                             and 0 <= filter_index < len(self.filters) else 0)
        self.multi = mode == 'insert'
        self.folder_mode = mode == 'folder'     # 选文件夹（批量打印用）
        self.multi_folder = self.folder_mode and multi_folder
        self.current_path = current_path
        self.on_browse = on_browse
        self.on_confirm = on_confirm
        self.cwd = os.path.dirname(os.path.abspath(current_path)) \
            if current_path else HOME
        if self.folder_mode and current_path and os.path.isdir(current_path):
            self.cwd = os.path.abspath(current_path)
        self.directory = self.cwd
        self.selected = set()
        self.rows = []
        self._index = {}      # 路径 → 行数据（点选时查）
        self._anchor = None   # Shift 连选的锚点
        self._up_row = None   # 「上级目录」那一行

        if title:
            pass
        elif self.folder_mode:
            title = '选择文件夹'
        else:
            title = '插入文件' if self.multi else '打开 PDF'
        super().__init__(parent, title, panel_width=PANEL_WIDTH)

        self._build_body()
        self._build_footer(confirm_text)
        self._load_directory(self.cwd)
        # 盯着 U 盘：插上/拔掉时把"常用位置"刷新
        self._volume_sig = volumes.volume_signature()
        self._watch_volumes()

    # ------------------------------------------------------------------
    # U 盘热插拔
    # ------------------------------------------------------------------

    def _watch_volumes(self):
        """每隔两秒看一眼：U 盘插上了就把"常用位置"里加上。"""
        self._volume_timer = self.after(2000, self._check_volumes)

    def _check_volumes(self):
        try:
            signature = volumes.volume_signature()
        except OSError:
            signature = ()
        if signature != self._volume_sig:
            self._volume_sig = signature
            self._refresh_locations()
            # 正看着某个盘的目录、结果盘被拔了：退回上一级
            if self.directory and not os.path.isdir(self.directory):
                self._load_directory(self.cwd)
        self._watch_volumes()

    def destroy(self):
        """关掉时把定时器停掉。"""
        timer = getattr(self, '_volume_timer', None)
        if timer is not None:
            try:
                self.after_cancel(timer)
            except (tk.TclError, ValueError):
                pass
            self._volume_timer = None
        super().destroy()

    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------

    def _build_body(self):
        body = self.body_frame
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        # 左：常用位置
        left = ttk.Frame(body, style='Paper.TFrame')
        left.grid(row=0, column=0, sticky='nsw', padx=(0, 12))
        ttk.Label(left, text='常用位置', style='Paper.TLabel',
                  font=font('meta'), foreground=INK_3).pack(anchor='w',
                                                            pady=(0, 6))
        self.loc_tree = ttk.Treeview(left, show='tree', height=8,
                                     style='Paper.Treeview')
        self.loc_tree.pack(fill='both', expand=True)
        self.loc_tree.bind('<<TreeviewSelect>>', self._on_location)

        # 中：文件列表
        middle = ttk.Frame(body, style='Paper.TFrame')
        middle.grid(row=0, column=1, sticky='nsew')
        columns = ('sel', 'name', 'type', 'mtime', 'size')
        self.tree = ttk.Treeview(middle, columns=columns, show='headings',
                                  selectmode='extended')
        self.tree.heading('sel', text='')
        self.tree.heading('name', text='名称', anchor='w',
                          command=lambda: self._sort_by('name'))
        self.tree.heading('type', text='类型', anchor='w',
                          command=lambda: self._sort_by('type'))
        self.tree.heading('mtime', text='修改时间', anchor='w',
                          command=lambda: self._sort_by('mtime'))
        self.tree.heading('size', text='大小', anchor='e',
                          command=lambda: self._sort_by('size'))
        # 列宽要能塞进固定的面板宽度：固定的列加起来不能超过面板，
        # 剩下的都给"名称"（它 stretch，多余的空间它吸收）。
        self.tree.column('sel', width=24, stretch=False, anchor='center')
        self.tree.column('name', width=150, stretch=True, anchor='w')
        self.tree.column('type', width=50, stretch=False, anchor='w')
        self.tree.column('mtime', width=76, stretch=False, anchor='w')
        self.tree.column('size', width=58, stretch=False, anchor='e')
        self.tree.tag_configure('picked', foreground=ACCENT)
        self.tree.tag_configure('dim', foreground=INK_3)
        vsb = ttk.Scrollbar(middle, orient='vertical',
                             command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.grid(row=0, column=0, sticky='nsew')
        vsb.grid(row=0, column=1, sticky='ns')
        middle.rowconfigure(0, weight=1)
        middle.columnconfigure(0, weight=1)
        self.tree.bind('<Button-1>', self._on_click)
        self.tree.bind('<<TreeviewSelect>>', self._on_selection)
        self.tree.bind('<Double-1>', self._on_double)
        # Treeview 默认不吃滚轮，列表长了只能拖滚动条
        self.tree.bind('<MouseWheel>',
                       lambda e: self.tree.yview_scroll(
                           -1 if e.delta > 0 else 1, 'units'))
        self.tree.bind('<Button-4>',
                       lambda e: self.tree.yview_scroll(-1, 'units'))
        self.tree.bind('<Button-5>',
                       lambda e: self.tree.yview_scroll(1, 'units'))
        self.loc_tree.bind('<MouseWheel>',
                           lambda e: self.loc_tree.yview_scroll(
                               -1 if e.delta > 0 else 1, 'units'))

        # 右：选中文件的详情（不做缩略图预览：插进来的多半是表格，
        # 预览框既没信息量又把列表挤窄）
        right = ttk.Frame(body, style='Paper.TFrame')
        right.grid(row=0, column=2, sticky='nse', padx=(14, 0))
        ttk.Label(right, text='详情', style='Paper.TLabel', font=font('meta'),
                  foreground=INK_3).pack(anchor='w', pady=(0, 6))
        # 这一列的宽度要固定：
        # - wraplength：文件名很长时不会把左边的文件列表挤没
        # - 固定宽度的容器：不跟着内容变（否则面板宽度会跳）
        hint = ('选一个文件夹\n这里会显示它的位置' if self.folder_mode
                else '在列表里选一个文件\n这里会显示它的信息')
        holder = tk.Frame(right, bg=PAPER, width=INFO_WIDTH, height=150)
        holder.pack_propagate(False)
        holder.pack(anchor='w')
        self.info_label = tk.Label(holder, text=hint,
                                   bg=PAPER, fg=INK_2, font=font('meta'),
                                   justify='left', anchor='w',
                                   wraplength=INFO_WIDTH)
        self.info_label.pack(anchor='w')

    def _build_footer(self, confirm_text):
        """底部两行：第一行路径，第二行选择与操作。

        挤在一行会互相压缩（路径框被截断、按钮被切掉一半）。
        """
        foot = self.button_frame

        if self.folder_mode and self.filters:
            type_row = ttk.Frame(foot, style='Paper.TFrame')
            type_row.pack(fill='x', pady=(0, 8))
            ttk.Label(type_row, text='文件类型', style='Paper.TLabel',
                      font=font('meta'), foreground=INK_3).pack(side='left')
            self.filter_box = ttk.Combobox(type_row, state='readonly',
                                           width=16, font=font('body'))
            self.filter_box['values'] = [label for label, _ in self.filters]
            self.filter_box.current(self.filter_index)
            self.filter_box.pack(side='left', padx=(8, 0))
            self.filter_box.bind('<<ComboboxSelected>>', self._on_filter)
            ttk.Label(type_row, text='只扫描所选类型（含子文件夹）',
                      style='Paper.TLabel', font=font('meta'),
                      foreground=INK_3).pack(side='left', padx=(10, 0))

        top = ttk.Frame(foot, style='Paper.TFrame')
        top.pack(fill='x', pady=(0, 8))
        if not self.folder_mode:
            # 选文件夹时不需要"浏览全部文件"（自己就是那个对话框）
            FlatButton(top, '浏览全部文件…', command=self._browse,
                       variant='secondary', bg=PAPER).pack(side='left')

        entry = ttk.Entry(top, font=font('body'))
        entry.pack(side='left', padx=(10, 0), fill='x', expand=True)
        entry.insert(0, self.cwd)
        self.path_entry = entry
        entry.bind('<Return>', lambda e: self._confirm_entry())
        entry.bind('<FocusOut>', lambda e: self._sync_entry())

        bottom = ttk.Frame(foot, style='Paper.TFrame')
        bottom.pack(fill='x')

        if self.multi or self.multi_folder:
            FlatButton(bottom, '全选', command=self._select_all,
                       variant='secondary', bg=PAPER).pack(side='left')
        self.selection_label = Chip(bottom, text='', bg=ACCENT_TINT, fg=ACCENT)
        # 先不显示，有选中项时再挂上去（_update_selection_label）

        self.confirm_button = FlatButton(
            bottom, confirm_text, command=self._confirm, variant='primary',
            bg=PAPER)
        if self.folder_mode:
            self.confirm_button.configure_state(True)
        else:
            self.confirm_button.configure_state(False)
        self.confirm_button.pack(side='right')
        FlatButton(bottom, '取消', command=self._cancel, variant='ghost',
                   bg=PAPER).pack(side='right', padx=(0, 8))

    # ------------------------------------------------------------------
    # 格式筛选（仅选文件夹时可选）
    # ------------------------------------------------------------------

    @property
    def filter_exts(self):
        """当前选中的扩展名集合；没开筛选时返回 None。"""
        if not self.filters:
            return None
        return self.filters[self.filter_index][1]

    def _on_filter(self, event=None):
        index = self.filter_box.current()
        if 0 <= index < len(self.filters):
            self.filter_index = index

    # ------------------------------------------------------------------
    # 常用位置
    # ------------------------------------------------------------------

    def _locations(self):
        """常用位置：当前目录固定在最上面，外加桌面/下载/主目录和插着的 U 盘。"""
        places = []
        if self.folder_mode:
            places.append(('当前文件夹', self.cwd))
        elif self.current_path:
            folder = os.path.dirname(os.path.abspath(self.current_path))
            places.append(('当前文档所在文件夹', folder))
        if not self.folder_mode:
            # 选文件夹时不列"最近使用"（那是文件列表，不是目录）
            places.append(('最近使用', RECENT))
        for label, path in (('桌面', os.path.join(HOME, 'Desktop')),
                            ('下载', os.path.join(HOME, 'Downloads')),
                            ('主目录', HOME)):
            if os.path.isdir(path):
                places.append((label, path))
        # 插着的 U 盘 / 移动硬盘
        for name, path in volumes.list_volumes():
            places.append(('磁盘 {}'.format(name), path))
        return places

    def _refresh_locations(self):
        self.loc_tree.delete(*self.loc_tree.get_children())
        for label, path in self._locations():
            self.loc_tree.insert('', 'end', text=label, values=(path,))

    def _on_location(self, event=None):
        selection = self.loc_tree.selection()
        if not selection:
            return
        path = self.loc_tree.item(selection[0], 'values')[0]
        if path == RECENT:
            self._load_recent()
        else:
            self._load_directory(path)

    # ------------------------------------------------------------------
    # 文件列表
    # ------------------------------------------------------------------

    def _load_recent(self):
        """最近使用：把最近打开过的文件列在中间。"""
        self.directory = RECENT
        self.tree.delete(*self.tree.get_children())
        self.rows = []
        for full in load_recent():
            if not os.path.isfile(full):
                continue
            # 插入模式下要过滤：不能插的文件列出来也没用
            if not self._allowed(full):
                continue
            try:
                stat = os.stat(full)
            except OSError:
                continue
            self.rows.append({
                'path': full, 'name': os.path.basename(full),
                'type': formats.badge_of(full),
                'mtime': _human_time(stat.st_mtime),
                'size': formats.human_size(stat.st_size),
                'dir': False, 'mtime_raw': stat.st_mtime,
                'size_raw': stat.st_size})
        self._sort_by('mtime')
        self._update_selection_label()

    def _allowed(self, path):
        ext = formats.ext_of(path)
        if self.exts is not None:
            return ext in self.exts
        if self.multi:
            return ext in formats.INSERTABLE_EXTS
        return ext in formats.PDF_EXTS

    def _load_directory(self, path):
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isdir(path):
            return
        self.directory = path
        self.path_entry.delete(0, 'end')
        self.path_entry.insert(0, path)
        self._refresh_locations()
        self.tree.delete(*self.tree.get_children())
        self.rows = []
        try:
            names = sorted(os.listdir(path), key=formats.natural_key)
        except OSError:
            names = []
        for name in names:
            full = os.path.join(path, name)
            if os.path.isdir(full):
                try:
                    mtime = os.path.getmtime(full)
                except OSError:
                    continue   # 悬空链接之类的，直接跳过
                self.rows.append({
                    'path': full, 'name': name + '/', 'type': '文件夹',
                    'mtime': _human_time(mtime),
                    'size': '', 'dir': True, 'mtime_raw': 0,
                    'size_raw': 0})
                continue
            if self.folder_mode:
                continue    # 选文件夹时只列目录
            if not self._allowed(full):
                continue
            try:
                stat = os.stat(full)
            except OSError:
                continue
            self.rows.append({
                'path': full, 'name': name,
                'type': formats.badge_of(full),
                'mtime': _human_time(stat.st_mtime),
                'size': formats.human_size(stat.st_size),
                'dir': False, 'mtime_raw': stat.st_mtime,
                'size_raw': stat.st_size})
        if self.folder_mode:
            self._add_up_row(path)
        self._sort_by('name')
        self._update_selection_label()

    def _add_up_row(self, path):
        """选文件夹时列表顶上放一行「上级目录」。"""
        parent = os.path.dirname(path.rstrip(os.sep))
        if not parent or parent == path:
            self._up_row = None
            return
        self._up_row = parent
        self.rows.insert(0, {
            'path': parent, 'name': '..（上级目录）', 'type': '文件夹',
            'mtime': '', 'size': '', 'dir': True, 'mtime_raw': 0,
            'size_raw': 0})

    def _sort_by(self, key):
        self._sort_key = key
        if key == 'name':
            self.rows.sort(key=lambda r: (not r['dir'],
                                          formats.natural_key(r['name'])))
        elif key == 'mtime':
            self.rows.sort(key=lambda r: (not r['dir'], -r['mtime_raw']))
        elif key == 'size':
            self.rows.sort(key=lambda r: (not r['dir'], -r['size_raw']))
        elif key == 'type':
            self.rows.sort(key=lambda r: (not r['dir'], r['type'],
                                          formats.natural_key(r['name'])))
        if self.folder_mode and self._up_row:
            # 「上级目录」永远排第一
            self.rows.sort(key=lambda r: r['path'] != self._up_row)
        self._index = {row['path']: row for row in self.rows}
        # 重建表格会清掉选择，先记下来，插完再选回去
        keep = set(self.tree.selection())
        self.tree.delete(*self.tree.get_children())
        for row in self.rows:
            mark = '✓' if row['path'] in self.selected else ''
            tags = ['picked'] if row['path'] in self.selected else []
            if row['path'] == self.current_path:
                tags.append('dim')
            self.tree.insert(
                '', 'end', iid=row['path'],
                values=(mark, row['name'], row['type'], row['mtime'],
                        row['size']),
                tags=tuple(tags))
        for path in keep:
            if self.tree.exists(path):
                self.tree.selection_add(path)

    def _on_click(self, event):
        """点一下行。

        多选模式下自己管选择：
        - 普通点击：累加/取消这一行（点一个加一个，连点好几个都能选上）
        - Ctrl+点击：同上
        - Shift+点击：从上一次点击的位置连选一段

        不能交给 Treeview 的默认行为：它每次点击都把选择整个替换掉，
        之前"点一个加一个"的效果就没了。返回 'break' 拦掉默认处理。
        """
        item = self.tree.identify_row(event.y)
        if not item:
            return
        row = self._row(item)
        if row is None:
            return
        if self.folder_mode:
            # 点「上级目录」直接往上走；跨目录保留已选，方便挑多个文件夹
            if self._up_row and item == self._up_row:
                self._load_directory(self._up_row)
                return
            if self.multi_folder:
                # 和普通多选一样：点一个加一个，Shift 连选，再点一次取消
                self.tree.focus_set()
                shift = bool(event.state & 0x0001)
                if shift and self._anchor:
                    self._select_range(self._anchor, item)
                else:
                    selection = set(self.tree.selection())
                    if item in selection:
                        selection.discard(item)
                    else:
                        selection.add(item)
                    self._apply_selection(selection)
                    self._anchor = item
                self._refresh_marks()
                self._update_selection_label()
                self._update_info(item)
                return 'break'
            self.selected = {item}
            self.tree.selection_set(item)
            self._refresh_marks()
            self._update_selection_label()
            self._update_info(item)
            return
        if row['dir']:
            self.tree.selection_set(item)
            return
        if not self.multi:
            self.selected = {item}
            self.tree.selection_set(item)
            self._refresh_marks()
            self._update_selection_label()
            self._update_info(item)
            return

        self.tree.focus_set()
        shift = bool(event.state & 0x0001)
        if shift and self._anchor:
            self._select_range(self._anchor, item)
        else:
            selection = set(self.tree.selection())
            if item in selection:
                selection.discard(item)
            else:
                selection.add(item)
            self._apply_selection(selection)
            self._anchor = item
        self._refresh_marks()
        self._update_selection_label()
        self._update_info(item)
        return 'break'

    def _apply_selection(self, selection):
        """把选择写进 Treeview（'已选'集合跟着走）。"""
        self.tree.selection_set(list(selection))
        self.selected = set(selection)

    def _selectable_paths(self):
        """当前列表里可以选中的路径（文件模式是文件，文件夹模式是目录）。"""
        if self.folder_mode:
            return [row['path'] for row in self.rows
                    if row['path'] != self._up_row]
        return [row['path'] for row in self.rows if not row['dir']]

    def _select_range(self, start, end):
        """Shift 连选：从 start 到 end 这一段都选中。"""
        paths = self._selectable_paths()
        try:
            first = paths.index(start)
            last = paths.index(end)
        except ValueError:
            return
        if first > last:
            first, last = last, first
        selection = set(self.tree.selection())
        selection.update(paths[first:last + 1])
        self._apply_selection(selection)

    def _on_selection(self, event=None):
        """选择变化：同步选择集合、"已选"标记和右侧详情。"""
        selection = list(self.tree.selection())
        if self.multi or self.multi_folder:
            self.selected = set(selection)
        elif selection:
            self.selected = {selection[0]}
        self._refresh_marks()
        self._update_selection_label()
        if selection:
            self._update_info(selection[-1])

    def _refresh_marks(self):
        """只改"已选"标记和行样式，不重建整张表。"""
        for row in self.rows:
            path = row['path']
            if not self.tree.exists(path):
                continue
            values = list(self.tree.item(path, 'values'))
            values[0] = '✓' if path in self.selected else ''
            tags = []
            if path in self.selected:
                tags.append('picked')
            if path == self.current_path:
                tags.append('dim')
            self.tree.item(path, values=values, tags=tuple(tags))

    def _on_double(self, event):
        item = self.tree.identify_row(event.y)
        if not item:
            return
        row = self._row(item)
        if self.folder_mode:
            # 双击目录 = 进入它
            if row and row['dir']:
                self._load_directory(row['path'])
            return
        if row and row['dir']:
            self._load_directory(row['path'])
            return
        self._confirm()

    def _row(self, path):
        return self._index.get(path)

    def _select_all(self):
        """全选：把当前列表里能选的都选上。"""
        paths = self._selectable_paths()
        self.selected = set(paths)
        for path in paths:
            if self.tree.exists(path):
                self.tree.selection_add(path)
        self._refresh_marks()
        self._update_selection_label()

    def _update_selection_label(self):
        count = len(self.selected)
        if count and (self.multi or self.multi_folder):
            unit = '文件夹' if self.multi_folder else '文件'
            self.selection_label.set_text(
                '✓ 已选 {} 个{}'.format(count, unit))
            if not self.selection_label.winfo_ismapped():
                self.selection_label.pack(side='right', padx=(0, 12))
        else:
            self.selection_label.set_text('')
            if self.selection_label.winfo_ismapped():
                self.selection_label.pack_forget()
        if self.folder_mode:
            # 选文件夹：当前所在目录就是答案，随时能确定
            self.confirm_button.configure_state(True)
        else:
            self.confirm_button.configure_state(bool(count))

    def _update_info(self, path):
        """右栏显示选中文件的信息（不渲染缩略图）。

        长文件名按 INFO_WIDTH 折行显示，不会把左边的列表挤没；
        太长的再截断，免得详情栏被撑得很高。
        """
        row = self._row(path)
        if row is None:
            return
        if self.folder_mode:
            self.info_label.configure(text='{}\n{}'.format(
                _shorten(os.path.basename(path.rstrip(os.sep)) or path),
                _shorten(path)))
            return
        self.info_label.configure(
            text='{}\n{}\n{}\n{}'.format(_shorten(row['name']), row['type'],
                                        row['mtime'], row['size']))

    # ------------------------------------------------------------------
    # 确认
    # ------------------------------------------------------------------

    def _sync_entry(self):
        """路径框失去焦点：填的是目录就把列表也切过去。"""
        value = self.path_entry.get().strip()
        if not value:
            return
        path = os.path.abspath(os.path.expanduser(value))
        if os.path.isdir(path) and path != self.directory:
            self._load_directory(path)

    def _confirm_entry(self):
        value = self.path_entry.get().strip()
        if not value:
            return
        path = os.path.abspath(os.path.expanduser(value))
        if os.path.isdir(path):
            self._load_directory(path)
            return
        if os.path.isfile(path):
            self.selected = {path}
            self._confirm()

    def _browse(self):
        """调系统文件对话框。

        对话框是另一个模态窗口：浮层带着 grab 的时候，对话框开在浮层底下、
        拿不到输入，整个界面被 Tk 的 grab 提示压暗 —— 看起来就是"卡住"。
        所以先把浮层收起来、放开 grab，用完再恢复。
        """
        if not self.on_browse:
            return
        # 当前目录是"最近使用"这个占位符时，用当前文档所在目录
        directory = self.directory
        if not os.path.isdir(directory):
            directory = self.cwd
        self.withdraw()
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            path = self.on_browse(directory)
        finally:
            self.deiconify()
            try:
                self.grab_set()
                self.focus_set()
            except tk.TclError:
                pass
        if not path:
            return
        self.selected = {path}
        self._refresh_marks()
        if self.tree.exists(path):
            self.tree.selection_set(path)
        self._update_selection_label()
        self._update_info(path)

    def _confirm(self):
        if self.folder_mode:
            if self.multi_folder:
                # 多选目录：一个没选就用当前目录；结果统一给列表
                paths = sorted(self.selected, key=formats.natural_key) \
                    if self.selected else [self.directory]
                paths = [path for path in paths if os.path.isdir(path)]
                if not paths:
                    return
                self.result = paths
                if self.on_confirm:
                    self.on_confirm(paths)
                self.destroy()
                return
            # 单选文件夹：选中哪个就是哪个，没选就是当前所在目录
            path = (sorted(self.selected, key=formats.natural_key)[0]
                    if self.selected else self.directory)
            if not os.path.isdir(path):
                return
            self.result = path
            if self.on_confirm:
                self.on_confirm(path)
            self.destroy()
            return
        paths = sorted(self.selected, key=formats.natural_key)
        if not paths:
            return
        self.result = paths
        if self.on_confirm:
            self.on_confirm(paths)
        self.destroy()

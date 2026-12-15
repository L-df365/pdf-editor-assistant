"""独立的「批量重命名」窗口。"""

import os
import tkinter as tk
from tkinter import ttk

from core import formats, naming, renaming
from gui.file_sheet import FileSheet
from gui.feedback import toast
from gui.theme import (DANGER, INK, INK_2, INK_3, SURFACE,
                        fit_paned_children, font, init_theme, px,
                        set_window_geometry)
from gui.widgets import FlatButton, Segmented


COLUMNS = (
    ('name', '原文件名', 230),
    ('new', '新文件名', 240),
    ('type', '类型', 52),
    ('up', '↑', 26),
    ('down', '↓', 26),
    ('remove', '×', 30),
)
TOKENS = ('{name}', '{n}', '{N}', '{total}', '{date}', '{time}', '{ext}')

#: 重命名不限可打印类型：第一项保持原来的“扫所有文件”
RENAME_FOLDER_FILTERS = ((('全部文件', None),) + tuple(formats.FILE_GROUPS))


class RenameWindow(object):
    MAX_FOLDER_FILES = 500
    MAX_FOLDER_DEPTH = 4

    def __init__(self):
        self.root = tk.Tk()
        init_theme(self.root)
        self.frame = self.root
        self.root.title('批量重命名')
        set_window_geometry(self.root, 1120, 720, 960, 560)

        self.items = []
        self._folder_filter_index = 0
        self.entries = []
        self.plan_error = ''
        self.template_value = naming.DEFAULT_TEMPLATE
        self.prefix_value = ''
        self.suffix_value = ''
        self.start_value = 1
        self.step_value = 1
        self.digits_value = 0
        self.search_text = ''
        self.replace_text = ''
        self.regex_var = tk.BooleanVar(value=False)
        self.case_mode = 'keep'
        self.table_data = None
        self.table_path = ''
        self.table_sheet = ''
        self.table_index = 0
        self.table_header_var = tk.BooleanVar(value=False)
        self.table_use_var = tk.BooleanVar(value=False)

        self._build()
        self.root.after(60, self._place_sash)

    # ------------------------------------------------------------------
    def _build(self):
        top = ttk.Frame(self.frame, style='Surface.TFrame')
        top.pack(fill='x')
        ttk.Separator(self.frame, orient='horizontal').pack(fill='x')
        FlatButton(top, '添加文件…', command=self._add_files,
                   variant='secondary', bg=SURFACE).pack(
                       side='right', padx=(6, 12), pady=8)
        FlatButton(top, '添加文件夹…', command=self._add_folder,
                   variant='secondary', bg=SURFACE).pack(
                       side='right', padx=(0, 6), pady=8)
        tk.Label(top, text='', bg=SURFACE).pack(side='left', expand=True)
        tk.Label(top, text='列表顺序即新名字的序号顺序',
                 bg=SURFACE, fg=INK_3, font=font('meta')).pack(side='left',
                                                               padx=12)

        paned = ttk.PanedWindow(self.frame, orient='horizontal')
        self._paned = paned
        paned.pack(fill='both', expand=True)
        left = ttk.Frame(paned, style='Surface.TFrame')
        paned.add(left, weight=4)
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)

        head = ttk.Frame(left, style='Surface.TFrame')
        head.grid(row=0, column=0, sticky='ew', padx=12, pady=(10, 6))
        tk.Label(head, text='待改名', bg=SURFACE, fg=INK,
                 font=font('h2', 'bold')).pack(side='left')
        self.count_label = tk.Label(head, text='', bg=SURFACE,
                                    fg=INK_3, font=font('meta'))
        self.count_label.pack(side='left', padx=8)

        self.tree = ttk.Treeview(left, columns=[c[0] for c in COLUMNS],
                                 show='headings', selectmode='extended')
        for column, label, width in COLUMNS:
            center = column in ('up', 'down', 'remove')
            self.tree.heading(column, text=label,
                             anchor='center' if center else 'w')
            self.tree.column(column, width=px(width),
                             stretch=(column == 'name'),
                             anchor='center' if center else 'w')
        vsb = ttk.Scrollbar(left, orient='vertical',
                            command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.grid(row=1, column=0, sticky='nsew', padx=(12, 0))
        vsb.grid(row=1, column=1, sticky='ns')
        self.tree.bind('<Button-1>', self._tree_click)
        self.tree.bind('<Delete>', self._on_delete)
        self.tree.tag_configure('warning', foreground=DANGER)

        row = ttk.Frame(left, style='Surface.TFrame')
        row.grid(row=2, column=0, columnspan=2, sticky='ew',
                 padx=12, pady=(0, 8))
        FlatButton(row, '删除选中', command=self._remove_selected,
                   variant='ghost').pack(side='left')
        self.order_label = tk.Label(
            row, text='↑ ↓ 可以手动调整顺序', bg=SURFACE,
            fg=INK_3, font=font('meta'))
        self.order_label.pack(side='left', padx=12)

        right = ttk.Frame(self.frame, style='Surface.TFrame')
        self._right = ttk.PanedWindow(self.frame, orient='vertical')
        paned.add(right, weight=3)
        self._build_rename_panel(right)

    def _place_sash(self):
        """左右分栏按内容宽度分配：命名规则面板不能被挤到裁字。"""
        fit_paned_children(self._paned, self.root)

    def _build_rename_panel(self, parent):
        tk.Label(parent, text='命名规则', bg=SURFACE, fg=INK,
                 font=font('h2', 'bold')).pack(anchor='w', pady=(12, 4))
        tk.Label(parent, text='支持 {name} {n} {N} 等占位符；留空的部分按模板补全。',
                 bg=SURFACE, fg=INK_3, font=font('meta'),
                 justify='left').pack(anchor='w')

        tk.Label(parent, text='模板', bg=SURFACE, fg=INK_2,
                 font=font('meta')).pack(anchor='w', pady=(14, 4))
        self.template_entry = ttk.Entry(parent, font=font('body'))
        self.template_entry.pack(fill='x')
        self.template_entry.insert(0, self.template_value)
        self.template_entry.bind('<KeyRelease>', self._refresh)

        token_row = ttk.Frame(parent, style='Surface.TFrame')
        token_row.pack(fill='x', pady=(6, 4))
        tk.Label(token_row, text='插入', bg=SURFACE, fg=INK_3,
                 font=font('meta')).pack(side='left')
        for token in TOKENS:
            FlatButton(token_row, token,
                       command=lambda t=token: self._insert_token(t),
                       variant='ghost').pack(side='left', padx=2)

        tk.Label(parent, text='序号（起始 / 阶梯 / 补零位数）',
                 bg=SURFACE, fg=INK_2, font=font('meta')).pack(
                     anchor='w', pady=(14, 4))
        numbers = ttk.Frame(parent, style='Surface.TFrame')
        numbers.pack(fill='x')
        for label, key, default in (('起始', 'start', '1'),
                                    ('步长', 'step', '1'),
                                    ('补零', 'digits', '0')):
            tk.Label(numbers, text=label, width=5, bg=SURFACE, fg=INK_2,
                     font=font('meta')).pack(side='left')
            entry = ttk.Entry(numbers, width=5)
            entry.pack(side='left', padx=2)
            entry.insert(0, default)
            entry.bind('<KeyRelease>', self._refresh)
            setattr(self, key + '_entry', entry)

        tk.Label(parent, text='前缀 / 后缀',
                 bg=SURFACE, fg=INK_2, font=font('meta')).pack(
                     anchor='w', pady=(14, 4))
        ps = ttk.Frame(parent, style='Surface.TFrame')
        ps.pack(fill='x')
        tk.Label(ps, text='前', bg=SURFACE,
                 fg=INK_3, font=font('meta')).pack(side='left', padx=(0, 4))
        self.prefix_entry = ttk.Entry(ps, width=20)
        self.prefix_entry.pack(side='left', padx=2)
        self.prefix_entry.bind('<KeyRelease>', self._refresh)
        tk.Label(ps, text='后', bg=SURFACE,
                 fg=INK_3, font=font('meta')).pack(side='left', padx=(10, 4))
        self.suffix_entry = ttk.Entry(ps, width=20)
        self.suffix_entry.pack(side='left', padx=2)
        self.suffix_entry.bind('<KeyRelease>', self._refresh)

        self._add_table_panel(parent)
        self._add_replace_panel(parent)

    def _add_table_panel(self, parent):
        tk.Label(parent, text='表格名单（可选）', bg=SURFACE, fg=INK_2,
                 font=font('meta')).pack(anchor='w', pady=(14, 4))
        row = ttk.Frame(parent, style='Surface.TFrame')
        row.pack(fill='x')
        self.table_entry = ttk.Entry(row, state='readonly')
        self.table_entry.pack(side='left', fill='x', expand=True)
        FlatButton(row, '选择…', command=self._pick_table,
                   variant='secondary').pack(side='left', padx=(6, 0))
        opts = ttk.Frame(parent, style='Surface.TFrame')
        opts.pack(fill='x', pady=(4, 4))
        tk.Label(opts, text='工作表', bg=SURFACE,
                 fg=INK_3, font=font('meta')).pack(side='left')
        self.sheet_box = ttk.Combobox(opts, state='disabled', width=14)
        self.sheet_box.pack(side='left', padx=2)
        self.sheet_box.bind('<<ComboboxSelected>>', self._on_table_sheet)
        tk.Label(opts, text='列', bg=SURFACE,
                 fg=INK_3, font=font('meta')).pack(side='left', padx=(8, 4))
        self.column_box = ttk.Combobox(opts, state='disabled', width=12)
        self.column_box.pack(side='left', padx=2)
        self.column_box.bind('<<ComboboxSelected>>', self._on_table_column)
        self.table_header_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(opts, text='首行是表头', variable=self.table_header_var,
                        command=self._recalc, style='Surface.TCheckbutton'
                        ).pack(side='left', padx=8)
        tk.Checkbutton(opts, text='按表格名单改名', variable=self.table_use_var,
                       command=self._recalc, bg=SURFACE).pack(side='left')
        self.table_hint = tk.Label(parent, text='可选：Excel / CSV / Word 中取一列。',
                                   bg=SURFACE, fg=INK_3, font=font('meta'),
                                   anchor='w', wraplength=px(360))
        self.table_hint.pack(anchor='w', pady=(2, 0))

    def _pick_table(self):
        sheet = FileSheet(self.root, mode='open', exts=naming.TABLE_EXTS,
                          title='选择名单文件', confirm_text='选择')
        paths = sheet.wait(self.root)
        if paths:
            self._load_table(paths[0])

    def _load_table(self, path):
        try:
            data = naming.read_table(path)
        except naming.NamingError as exc:
            self.table_data = None
            toast(self.root, str(exc), 'error')
            self.table_hint.configure(text='名单读取失败')
            self._recalc()
            return
        self.table_data = data
        self.table_path = path
        self.table_sheet = data.sheet
        self.table_index = 0
        self.table_entry.configure(state='normal')
        self.table_entry.delete(0, 'end')
        self.table_entry.insert(0, path)
        self.table_entry.configure(state='readonly')
        if data.sheets:
            self.sheet_box.configure(state='readonly', values=data.sheets)
        else:
            self.sheet_box.configure(state='disabled', values=())
        self.column_box.configure(
            state='readonly',
            values=[data.column_label(i) for i in range(data.column_count)])
        self.column_box.current(0)
        self.table_hint.configure(text='已载入 {} 列'.format(
            data.column_count))
        self.table_use_var.set(True)
        self._recalc()

    def _on_table_sheet(self):
        value = self.sheet_box.get()
        if not self.table_data or not value:
            return
        try:
            self.table_data = naming.read_table(self.table_path, sheet=value)
            self.table_sheet = value
            self.table_index = 0
            self.column_box.current(0)
            self._recalc()
        except naming.NamingError as exc:
            toast(self.root, str(exc), 'error')

    def _on_table_column(self):
        index = self.column_box.current()
        if index < 0:
            return
        self.table_index = index
        self._recalc()

    def _add_replace_panel(self, parent):
        tk.Label(parent, text='查找替换', bg=SURFACE, fg=INK_2,
                 font=font('meta')).pack(anchor='w', pady=(14, 4))
        row = ttk.Frame(parent, style='Surface.TFrame')
        row.pack(fill='x')
        self.search_entry = ttk.Entry(row, width=18)
        self.search_entry.pack(side='left')
        self.search_entry.bind('<KeyRelease>', self._refresh)
        tk.Label(row, text='→', bg=SURFACE, fg=INK_3,
                 font=font('meta')).pack(side='left', padx=6)
        self.replace_entry = ttk.Entry(row, width=18)
        self.replace_entry.pack(side='left')
        self.replace_entry.bind('<KeyRelease>', self._refresh)
        check = ttk.Checkbutton(row, text='正则', variable=self.regex_var,
                                command=self._refresh,
                                style='Surface.TCheckbutton')
        check.pack(side='left', padx=8)
        self._case_row = ttk.Frame(parent, style='Surface.TFrame')
        self._case_row.pack(fill='x', pady=(4, 0))
        # 这里不能用 width=2：Tk 的 width 是字符数，中文「大小写」会被
        # 截成半个词；让标签按文字自然宽度显示。
        tk.Label(self._case_row, text='大小写', bg=SURFACE,
                 fg=INK_3, font=font('meta')).pack(side='left')
        self.case_choice = Segmented(
            self._case_row,
            [('keep', '保持'), ('upper', '大写'), ('lower', '小写'),
             ('title', '首字母')],
            value='keep', command=self._refresh, bg=SURFACE)
        self.case_choice.pack(side='left', padx=4)

        self.hint = tk.Label(parent, text='', bg=SURFACE, fg=INK_3,
                             font=font('meta'), anchor='w', justify='left',
                             wraplength=px(360))
        self.hint.pack(anchor='w', pady=(12, 0))

    # ------------------------------------------------------------------
    def _add_files(self):
        sheet = FileSheet(self.root, mode='insert', title='选择要改名的文件',
                          confirm_text='加入列表')
        paths = sheet.wait(self.root)
        if paths:
            self._add_paths(paths)

    def _add_folder(self):
        sheet = FileSheet(self.root, mode='folder',
                          title='选择文件夹', confirm_text='使用文件夹',
                          filters=RENAME_FOLDER_FILTERS,
                          filter_index=self._folder_filter_index,
                          multi_folder=True)
        result = sheet.wait(self.root)
        if not result:
            return
        folders = result if isinstance(result, (list, tuple)) else [result]
        folders = [path for path in folders if os.path.isdir(path)]
        if not folders:
            return
        self._folder_filter_index = sheet.filter_index
        found = []
        for folder in folders:
            self._scan(folder, found, 0, exts=sheet.filter_exts)
        if found:
            self._add_paths(found)
        else:
            toast(self.root, '这些文件夹里没有符合所选类型的文件', 'warn')

    def _scan(self, directory, out, depth, exts=None):
        """递归收文件；exts=None 保持原来的“什么都收”。"""
        if depth > self.MAX_FOLDER_DEPTH or len(out) >= self.MAX_FOLDER_FILES:
            return
        try:
            names = sorted(os.listdir(directory), key=formats.natural_key)
        except OSError:
            return
        for name in names:
            if len(out) >= self.MAX_FOLDER_FILES:
                return
            path = os.path.join(directory, name)
            if os.path.isdir(path):
                self._scan(path, out, depth + 1, exts=exts)
            elif os.path.isfile(path):
                if exts is None or formats.ext_of(path) in exts:
                    out.append(path)

    def _add_paths(self, paths):
        known = {os.path.normcase(p) for p in self.items}
        added = 0
        for path in paths:
            path = os.path.abspath(path)
            if not os.path.isfile(path):
                continue
            key = os.path.normcase(path)
            if key in known:
                continue
            self.items.append(path)
            known.add(key)
            added += 1
        if added:
            self._refresh()

    def _insert_token(self, token):
        current = self.template_entry.get()
        end = self.template_entry.index('end')
        self.template_entry.insert(end, token)
        self._refresh()

    def _recalc(self):
        try:
            start = self._num('start_entry', 1)
            step = max(self._num('step_entry', 1), 1)
            digits = max(self._num('digits_entry', 0), 0)
            names = None
            if self.table_use_var.get() and self.table_data is not None:
                try:
                    names = self.table_data.column_values(
                        self.table_index, bool(self.table_header_var.get()))
                except (IndexError, TypeError):
                    names = None
            entries = renaming.build_rename_plan(
                self.items,
                template=self.template_entry.get().strip() or naming.\
                    DEFAULT_TEMPLATE,
                start=start,
                step=step,
                digits=digits,
                names=names,
                prefix=self.prefix_entry.get(),
                suffix=self.suffix_entry.get(),
                find=self.search_entry.get(),
                replace=self.replace_entry.get(),
                regex=bool(self.regex_var.get()),
                case=self.case_choice.get())
            self.entries = entries
            self.plan_error = ''
        except Exception as exc:
            self.entries = []
            self.plan_error = str(exc)
        self._render()

    def _refresh(self):
        self._recalc()

    def _num(self, entry, default):
        entry = getattr(self, entry)
        try:
            value = entry.get().strip()
            return int(value) if value else default
        except (TypeError, ValueError):
            return default

    def _render(self):
        for iid in self.tree.get_children():
            self.tree.delete(iid)
        for i, entry in enumerate(self.entries):
            values = (os.path.basename(entry.source),
                      entry.new_name if entry.changed else '（保持原名）',
                      self._type(entry.source),
                      '↑' if i > 0 else '',
                      '↓' if i < len(self.entries) - 1 else '',
                      '×')
            self.tree.insert('', 'end', iid='r' + str(i),
                             values=values,
                             tags=('warning',) if entry.note else ())
        self.count_label.configure(
            text='{} 个文件，{} 个将会改名'.format(
                len(self.items),
                sum(1 for e in self.entries if e.changed)))
        if self.plan_error:
            self.hint.configure(text=self.plan_error, fg=DANGER)
        else:
            self.hint.configure(
                text='右键或 Delete 键可删除选中；‘×’为单项删除。', fg=INK_3)

    def _type(self, path):
        ext = os.path.splitext(path)[1].lower()
        return ({'.pdf': 'PDF', '.doc': 'Word', '.docx': 'Word',
                 '.xls': 'Excel', '.xlsx': 'Excel', '.csv': '表格',
                 '.txt': '文本', '.png': '图片', '.jpg': '图片',
                 '.jpeg': '图片'}.get(ext, '文件'))

    # ------------------------------------------------------------------
    def _tree_click(self, event):
        column = self.tree.identify_column(event.x)
        if not column:
            return
        index = int(column.replace('#', '')) - 1
        row = self.tree.identify_row(event.y)
        if not row:
            return
        try:
            i = int(str(row).replace('r', ''))
        except ValueError:
            return
        if i < 0 or i >= len(self.items):
            return
        if index == 5:
            self._remove_paths([self.items[i]])
        elif index == 3 and i > 0:
            self.items.insert(i - 1, self.items.pop(i))
            self._recalc()
        elif index == 4 and i < len(self.items) - 1:
            self.items.insert(i + 1, self.items.pop(i))
            self._recalc()

    def _on_delete(self, event=None):
        selected = self.tree.selection()
        paths = []
        for iid in selected:
            try:
                i = int(str(iid).replace('r', ''))
            except ValueError:
                continue
            if 0 <= i < len(self.items):
                paths.append(self.items[i])
        if paths:
            self._remove_paths(paths)

    def _remove_paths(self, paths):
        wanted = {os.path.normcase(p) for p in paths}
        kept = [p for p in self.items if os.path.normcase(p) not in wanted]
        if len(kept) == len(self.items):
            return
        self.items = kept
        self._recalc()

    def _remove_selected(self):
        self._on_delete()

    # ------------------------------------------------------------------
    def run(self):
        self.root.mainloop()

    def _commit(self):
        if not self.entries:
            toast(self.root, '先添加需要改名的文件', 'warn')
            return
        if self.plan_error:
            toast(self.root, self.plan_error, 'error')
            return
        changed = [entry for entry in self.entries if entry.changed]
        if not changed:
            toast(self.root, '这些文件已经是目标名字了', 'info')
            return
        done, failures = renaming.apply_rename_plan(self.entries)
        if done:
            done_paths = {entry.source for entry in done}
            self.items = [path for path in self.items if path not in done_paths]
            self._recalc()
        self.hint.configure(
            text='改好 {} 个，失败 {} 个'.format(len(done), len(failures)))
        if failures:
            toast(self.root, '有 {} 个文件没改成功'.format(len(failures)), 'warn')
        else:
            toast(self.root, '已改好 {} 个文件'.format(len(done)), 'ok')

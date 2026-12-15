#!/usr/bin/env python3
"""Tk 版界面自测：用 event_generate 造真实事件，逐项断言并截图。

    xvfb-run -a python3 tools/uitest.py

Tk 的好处是能真的模拟点击/拖拽，验证的是真实链路，
不像 GTK 那边只能验到逻辑层。
"""

import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 标注栏显隐等界面开关会写进 ~/.config；自测必须用独立配置目录，
# 否则上次测试把标注栏隐藏后，下一次「默认显示」断言就会失败。
os.environ['XDG_CONFIG_HOME'] = tempfile.mkdtemp(prefix='pdf-editor-ui-config-')

import tkinter as tk  # noqa: E402

from gui.main_window import MainWindow  # noqa: E402

SHOTS = os.environ.get(
    'PDF_EDIT_UI_SHOTS',
    os.path.join(tempfile.gettempdir(), 'pdf-editor-ui-tk'))
FIXTURES = os.environ.get(
    'PDF_EDIT_UI_FIXTURES',
    os.path.join(tempfile.gettempdir(), 'pdf-editor-fixtures'))
PDF = os.path.join(FIXTURES, 'many.pdf')
SMALL_PDF = os.path.join(FIXTURES, 'six.pdf')
PNG = os.path.join(FIXTURES, 'photo.png')
DOCX = os.path.join(FIXTURES, 'test.docx')
os.makedirs(SHOTS, exist_ok=True)

RESULTS = []


def ensure_fixtures():
    """测试用的文件自己造：/tmp 会被清理，不能指望它一直都在。"""
    os.makedirs(FIXTURES, exist_ok=True)
    if not os.path.isfile(PDF):
        import pymupdf
        doc = pymupdf.open()
        for i in range(24):
            page = doc.new_page(width=595, height=842)
            page.insert_text((72, 120), 'Page {}'.format(i + 1), fontsize=36)
        doc.save(PDF)
        doc.close()
    if not os.path.isfile(SMALL_PDF):
        import pymupdf
        doc = pymupdf.open()
        for i in range(6):
            page = doc.new_page(width=595, height=842)
            page.insert_text((72, 120), 'Page {}'.format(i + 1), fontsize=36)
        doc.save(SMALL_PDF)
        doc.close()
    if not os.path.isfile(PNG):
        from PIL import Image
        Image.new('RGB', (400, 300), (120, 180, 200)).save(PNG)
    if not os.path.isfile(DOCX):
        with open(DOCX, 'wb') as f:
            f.write(b'PK\x03\x04 placeholder for tests')
    return PDF


def check(name, ok, detail=''):
    RESULTS.append((name, bool(ok), detail))
    print('{} {}{}'.format('PASS' if ok else 'FAIL', name,
                           ('  <- ' + detail) if detail and not ok else ''),
          flush=True)


def shot(name):
    if not shutil.which('import'):
        return
    subprocess.run(['import', '-window', 'root',
                    os.path.join(SHOTS, name + '.png')])


def pump(app, seconds=0.35):
    """跑一会儿事件循环，等界面把状态更新完。"""
    end = time.time() + seconds
    while time.time() < end:
        app.root.update()
        time.sleep(0.01)


def click(app, widget, x=None, y=None, button=1):
    if x is None:
        x = widget.winfo_width() // 2
    if y is None:
        y = widget.winfo_height() // 2
    widget.event_generate('<ButtonPress-%d>' % button, x=x, y=y)
    widget.event_generate('<ButtonRelease-%d>' % button, x=x, y=y)
    pump(app)


def drag(app, widget, x1, y1, x2, y2, steps=8):
    widget.event_generate('<ButtonPress-1>', x=x1, y=y1)
    app.root.update()
    for i in range(1, steps + 1):
        widget.event_generate(
            '<B1-Motion>', x=x1 + (x2 - x1) * i // steps,
            y=y1 + (y2 - y1) * i // steps)
        app.root.update()
        time.sleep(0.02)
    widget.event_generate('<ButtonRelease-1>', x=x2, y=y2)
    pump(app)


def drag_to(app, widget, target, offset=0, steps=8):
    """把 widget 上的指针拖到 target 的位置（屏幕上真实的坐标）。

    事件是发给 widget 的，坐标相对它自己的左上角；
    落点计算用的是屏幕坐标，所以要按两者屏幕位置的差换算。
    """
    tx = target.winfo_rootx() + target.winfo_width() // 2
    ty = target.winfo_rooty() + offset
    x1 = widget.winfo_width() // 2
    y1 = widget.winfo_height() // 2
    x2 = tx - widget.winfo_rootx()
    y2 = ty - widget.winfo_rooty()
    drag(app, widget, x1, y1, x2, y2, steps)


def run(app):
    ensure_fixtures()
    steps = []

    def step(fn):
        steps.append(fn)
        return fn

    @step
    def s1_open():
        check('打开了文档', app.doc.page_count == 24,
              'pages={}'.format(app.doc.page_count))
        check('页面轨有缩略图', len(app.thumb_panel.cards) == 24,
              str(len(app.thumb_panel.cards)))

    @step
    def s2_click_thumbnail():
        # 点第 5 页的缩略图
        label = app.thumb_panel.cards[4]['image']
        click(app, label)
        check('点缩略图切到第 5 页', app.current_page == 4,
              'current_page={}'.format(app.current_page))
        check('预览跟着切页', app.preview.counter.cget('text').startswith('05'),
              app.preview.counter.cget('text'))
        shot('01-点击缩略图')

    @step
    def s3_drag_reorder():
        def first_page_text():
            return app.doc.doc.load_page(0).get_text().strip()

        app._origin_text = first_page_text()
        before = first_page_text()
        source = app.thumb_panel.cards[0]['image']
        target = app.thumb_panel.cards[3]['image']
        # 拖到第 4 页的上半部分（落点线画在第 4 页上沿之前）
        drag_to(app, source, target, offset=6)
        after = first_page_text()
        check('拖拽改变了页面顺序', before != after,
              '第一页还是 {}'.format(after[:20]))
        shot('02-拖拽后')

    @step
    def s4_undo_redo():
        def first_page_text():
            return app.doc.doc.load_page(0).get_text().strip()

        origin = app._origin_text
        check('撤销可用', app.doc.history.can_undo, 'can_undo=False')
        app.undo()
        pump(app)
        check('撤销恢复到拖动前的顺序', first_page_text() == origin,
              '第一页是 {}'.format(first_page_text()[:20]))
        check('重做可用', app.doc.history.can_redo, 'can_redo=False')
        app.redo()
        pump(app)
        check('重做回到拖动后的顺序', first_page_text() != origin,
              '第一页是 {}'.format(first_page_text()[:20]))
        app.undo()
        pump(app)

    @step
    def s5_context_menu():
        label = app.thumb_panel.cards[2]['image']
        label.event_generate('<ButtonPress-3>', x=10, y=10)
        label.event_generate('<ButtonRelease-3>', x=10, y=10)
        pump(app)
        menu = getattr(app.thumb_panel, '_context_menu', None)
        win = getattr(menu, '_win', None)
        check('右键弹出菜单', win is not None and win.winfo_ismapped(),
              str(menu))
        if win is not None:
            shot('03-右键菜单')
            # 悬停：文字必须还在（不能被高亮底色盖住）
            canvas = menu._canvas
            canvas.event_generate('<Motion>', x=40, y=12)
            pump(app, 0.2)
            shot('04-菜单悬停')
            check('悬停时文字仍在',
                  len(canvas.find_withtag('text')) > 0, '文字被盖住了')
            # 点外面关闭
            app.root.event_generate('<ButtonPress-1>', x=900, y=600)
            app.root.event_generate('<ButtonRelease-1>', x=900, y=600)
            pump(app)
            closed = menu._win is None
            if not closed:
                try:
                    closed = not win.winfo_ismapped()
                except tk.TclError:
                    closed = True
            check('点外面菜单消失', closed, '菜单还在')

    @step
    def s5b_info_panel():
        """信息面板：正文用 grid、脚注再 pack 会直接崩（面板打不开）。"""
        from gui.feedback import InfoPanel
        panel = InfoPanel(app.root, '关于',
                          [('作用', '把 Word、Excel 转成页面插进 PDF')],
                          footnote='改动随时可以撤销。')
        panel._place(app.root)
        pump(app, 0.3)
        check('关于面板能打开', panel.winfo_ismapped(), '面板没显示')
        panel.destroy()
        pump(app, 0.2)

    @step
    def s5c_undo_buttons():
        """撤销/重做按钮的可用状态要跟着历史走（Canvas 不认 state）。"""
        app._refresh_undo_buttons()
        pump(app, 0.2)
        check('撤销按钮状态跟历史一致',
              app.preview.undo_button._state ==
              ('normal' if app.doc.history.can_undo else 'disabled'),
              app.preview.undo_button._state)
        check('重做按钮状态跟历史一致',
              app.preview.redo_button._state ==
              ('normal' if app.doc.history.can_redo else 'disabled'),
              app.preview.redo_button._state)

    @step
    def s5d_drop_target():
        """拖拽落点：拖到第 4 页上沿，应该落在第 3 位（不是第 1 位）。"""
        rail = app.thumb_panel
        moved = []
        original = rail.on_reorder
        rail.on_reorder = lambda a, b: moved.append((a, b))
        try:
            source = rail.cards[1]['image']
            target = rail.cards[3]['image']
            drag_to(app, source, target, offset=4)
        finally:
            rail.on_reorder = original
        check('拖拽落点算对了', moved and moved[0][1] == 2,
              'moved={}'.format(moved))

    @step
    def s6_scrollbar():
        rail = app.thumb_panel
        sb = getattr(rail, 'scrollbar', None)
        ok = sb is not None and sb.winfo_ismapped()
        check('页面轨有可见的滚动条', ok, str(sb))
        shot('05-滚动条')

    @step
    def s7_file_sheet():
        from gui.file_sheet import FileSheet
        sheet = FileSheet(app.root, mode='insert',
                          current_path=app.doc.filepath,
                          confirm_text='插入')
        sheet._place(app.root)
        pump(app, 0.3)
        shot('06-文件面板')
        for path in (DOCX, PNG):
            if os.path.exists(path):
                sheet.selected.add(path)
        sheet._update_selection_label()
        pump(app, 0.2)
        check('已选计数有显示',
              '已选' in sheet.selection_label.get_text(),
              sheet.selection_label.get_text())
        check('主按钮有文案', sheet.confirm_button._text == '插入',
              sheet.confirm_button._text)
        check('主按钮已可用', sheet.confirm_button._state == 'normal',
              sheet.confirm_button._state)
        shot('07-已选文件')
        sheet.destroy()
        pump(app, 0.2)

    @step
    def s8_sheet_footer():
        """文件面板的底部按钮行必须完整落在窗口里（小屏会被切掉半截）。"""
        from gui.file_sheet import FileSheet
        sheet = FileSheet(app.root, mode='insert',
                          current_path=app.doc.filepath,
                          confirm_text='插入')
        sheet._place(app.root)
        pump(app, 0.3)
        foot = sheet.button_frame
        bottom = foot.winfo_rooty() + foot.winfo_height()
        win_bottom = sheet.winfo_rooty() + sheet.winfo_height()
        check('文件面板底部按钮没被切掉', bottom <= win_bottom,
              '按钮底={} 窗口底={}'.format(bottom, win_bottom))
        shot('08-文件面板底部')
        sheet.destroy()
        pump(app, 0.2)

    @step
    def s9_insert_position_sheet():
        """插入位置面板：以前这里少导入一个颜色常量会直接崩。"""
        from gui.insert_sheet import InsertSheet
        sheet = InsertSheet(app.root, paths=[PDF],
                            current_page=app.current_page,
                            page_count=app.doc.page_count)
        sheet._place(app.root)
        pump(app, 0.3)
        check('插入位置面板能打开', sheet.winfo_ismapped(), '打不开')
        foot = sheet.button_frame
        bottom = foot.winfo_rooty() + foot.winfo_height()
        win_bottom = sheet.winfo_rooty() + sheet.winfo_height()
        check('插入位置面板按钮完整', bottom <= win_bottom,
              '按钮底={} 窗口底={}'.format(bottom, win_bottom))
        shot('09-插入位置')
        sheet.destroy()
        pump(app, 0.2)

    @step
    def s10_browse_button():
        """「浏览全部文件…」：开系统对话框前要放开 grab、收起浮层，
        否则对话框开不出来，整个界面像卡死。"""
        from gui.file_sheet import FileSheet

        def fake_browse(directory):
            return PDF

        sheet = FileSheet(app.root, mode='insert',
                          current_path=app.doc.filepath,
                          confirm_text='插入', on_browse=fake_browse)
        sheet._place(app.root)
        pump(app, 0.3)
        button = None
        for row in sheet.button_frame.winfo_children():
            for child in row.winfo_children():
                if getattr(child, '_text', '') == '浏览全部文件…':
                    button = child
        check('找得到浏览全部文件按钮', button is not None, '没找到')
        if button is not None:
            click(app, button)
            pump(app, 0.3)
            check('浏览后浮层还在', sheet.winfo_ismapped(), '浮层不见了')
            check('浏览后选中了文件',
                  PDF in sheet.selected,
                  str(sheet.selected))
            grab = app.root.tk.call('grab', 'current')
            check('浏览后 grab 回到浮层', 'filesheet' in str(grab), str(grab))
        sheet.destroy()
        pump(app, 0.2)

    @step
    def s7b_file_sheet_multiselect():
        """文件面板的多选：点一个加一个，Ctrl 能加，再点一次能取消。"""
        from gui.file_sheet import FileSheet
        sheet = FileSheet(app.root, mode='insert',
                          current_path=app.doc.filepath,
                          confirm_text='加入队列')
        sheet._place(app.root)
        pump(app, 0.3)

        def rows():
            return [i for i in sheet.tree.get_children()
                    if not sheet._row(i)['dir']]

        def click_row(path, state=0):
            box = sheet.tree.bbox(path)
            sheet.tree.event_generate('<Button-1>', x=40, y=box[1] + 5,
                                       state=state)
            pump(app, 0.1)

        items = rows()
        check('列表里有可选文件', len(items) >= 2,
              '只有 {} 个'.format(len(items)))
        if len(items) >= 2:
            click_row(items[0])
            check('点一下选中一个', len(sheet.selected) == 1,
                  str(len(sheet.selected)))
            click_row(items[1])
            check('再点一个变成两个', len(sheet.selected) == 2,
                  str(len(sheet.selected)))
            check('树里的高亮也是两个',
                  len(sheet.tree.selection()) == 2,
                  str(len(sheet.tree.selection())))
            if len(items) >= 3:
                click_row(items[2], state=0x0004)     # Ctrl
                check('Ctrl+点能加选', len(sheet.selected) == 3,
                      str(len(sheet.selected)))
            click_row(items[0])
            check('再点一次能取消', len(sheet.selected) == 2,
                  str(len(sheet.selected)))
            check('已选计数跟着变',
                  '2' in sheet.selection_label.get_text(),
                  sheet.selection_label.get_text())
        sheet.destroy()
        pump(app, 0.2)

    @step
    def s7c_long_name():
        """文件名特别长时，详情栏不能把文件列表挤没。"""
        from gui.file_sheet import INFO_WIDTH, FileSheet
        long_name = ('这是一个非常非常长的文件名用来测试详情栏会不会把文件列表'
                     '挤掉-' + '长' * 40 + '.pdf')
        path = os.path.join(FIXTURES, long_name)
        if not os.path.isfile(path):
            with open(path, 'wb') as f:
                f.write(b'%PDF-1.4\n')
        sheet = FileSheet(app.root, mode='insert', current_path=path,
                          confirm_text='加入队列')
        sheet._place(app.root)
        pump(app, 0.3)
        rows = [i for i in sheet.tree.get_children()
                if not sheet._row(i)['dir']]
        check('长文件名的面板没被撑爆', sheet.winfo_width() < 1000,
              '面板宽 {}'.format(sheet.winfo_width()))
        check('详情栏宽度有上限',
              sheet.info_label.winfo_reqwidth() <= INFO_WIDTH + 20,
              '详情宽 {}'.format(sheet.info_label.winfo_reqwidth()))
        check('文件列表还剩得下', sheet.tree.winfo_width() > 200,
              '列表宽 {}'.format(sheet.tree.winfo_width()))
        if rows:
            box = sheet.tree.bbox(rows[0])
            sheet.tree.event_generate('<Button-1>', x=40, y=box[1] + 5)
            pump(app, 0.2)
            check('选了长名字之后列表还在',
                  sheet.tree.winfo_width() > 200,
                  '列表宽 {}'.format(sheet.tree.winfo_width()))
        sheet.destroy()
        pump(app, 0.2)

    @step
    def s7d_folder_picker():
        """选文件夹用的也是自己画的面板：只列目录、有上级目录、能进能退。"""
        from gui.file_sheet import FileSheet
        sheet = FileSheet(app.root, mode='folder', current_path=FIXTURES,
                          confirm_text='选择此文件夹')
        sheet._place(app.root)
        pump(app, 0.3)
        check('文件夹面板能打开', sheet.winfo_ismapped(), '没打开')
        check('未传筛选时不显示格式下拉框',
              not hasattr(sheet, 'filter_box'), '多出来了')
        names = [sheet._row(i)['name'] for i in sheet.tree.get_children()]
        check('列表里只有目录',
              all(name.endswith('/') or name.startswith('..')
                  for name in names), str(names[:4]))
        check('有上级目录', any(name.startswith('..') for name in names),
              str(names[:3]))
        check('没有浏览全部文件按钮', not any(
            getattr(child, '_text', '') == '浏览全部文件…'
            for row in sheet.button_frame.winfo_children()
            for child in row.winfo_children()), '还在')
        check('确定按钮可用', sheet.confirm_button._state == 'normal',
              sheet.confirm_button._state)

        # 双击进目录
        dirs = [i for i in sheet.tree.get_children()
                if sheet._row(i)['dir'] and i != sheet._up_row]
        if dirs:
            box = sheet.tree.bbox(dirs[0])
            for _ in range(2):
                sheet.tree.event_generate('<ButtonPress-1>', x=40,
                                          y=box[1] + 5)
                sheet.tree.event_generate('<ButtonRelease-1>', x=40,
                                          y=box[1] + 5)
            pump(app, 0.3)
            check('双击能进目录', sheet.directory != FIXTURES,
                  sheet.directory)
            # 点上级目录回去
            if sheet._up_row:
                box = sheet.tree.bbox(sheet._up_row)
                sheet.tree.event_generate('<Button-1>', x=40, y=box[1] + 5)
                pump(app, 0.3)
                check('能回到上级目录', sheet.directory == FIXTURES,
                      sheet.directory)
        sheet.destroy()
        pump(app, 0.2)

    @step
    def s7d2_folder_filter():
        """选文件夹时能选格式：批量打印只收符合类型的文件。"""
        from core import formats
        from gui.batch_print_window import BatchPrintWindow
        from gui.file_sheet import FileSheet, folder_filters

        sheet = FileSheet(app.root, mode='folder', current_path=FIXTURES,
                          confirm_text='选择此文件夹',
                          filters=folder_filters())
        sheet._place(app.root)
        pump(app, 0.2)
        check('文件夹面板有格式下拉框',
              hasattr(sheet, 'filter_box')
              and sheet.filter_box.winfo_ismapped(), '没显示')
        check('格式筛选默认全部可打印',
              sheet.filter_exts == formats.INSERTABLE_EXTS,
              str(sheet.filter_exts))
        sheet.filter_box.current(1)
        sheet.filter_box.event_generate('<<ComboboxSelected>>')
        pump(app, 0.1)
        check('选 PDF 后只留 PDF 类型',
              sheet.filter_index == 1
              and sheet.filter_exts == formats.PDF_EXTS,
              '{} {}'.format(sheet.filter_index, sheet.filter_exts))
        sheet.destroy()

        temp = tempfile.mkdtemp(prefix='pdf-editor-filter-')
        try:
            sub = os.path.join(temp, 'sub')
            os.mkdir(sub)
            paths = [os.path.join(temp, 'a.pdf'),
                     os.path.join(temp, 'a.docx'),
                     os.path.join(temp, 'a.png'),
                     os.path.join(sub, 'b.pdf')]
            for path in paths:
                with open(path, 'wb') as handle:
                    handle.write(b'placeholder')
            window = BatchPrintWindow(app.root)
            pump(app, 0.2)
            found = []
            window._scan(temp, found, 0, exts=formats.PDF_EXTS)
            check('按 PDF 扫描只收 PDF（含子文件夹）',
                  sorted(os.path.basename(p) for p in found)
                  == ['a.pdf', 'b.pdf'], str(found))
            found_all = []
            window._scan(temp, found_all, 0)
            check('不筛选仍收全部可打印', len(found_all) == 4,
                  str(found_all))
            window.win.destroy()
        finally:
            shutil.rmtree(temp, ignore_errors=True)
        pump(app, 0.2)

    @step
    def s7d3_multi_folder():
        """文件夹也能多选：一次选几个目录，格式筛选对所有目录生效。"""
        from core import formats
        from gui.batch_print_window import BatchPrintWindow
        from gui.file_sheet import FileSheet, folder_filters

        temp = tempfile.mkdtemp(prefix='pdf-editor-multi-folder-')
        try:
            folders = [os.path.join(temp, name)
                       for name in ('one', 'two', 'three')]
            for folder in folders:
                os.mkdir(folder)
                with open(os.path.join(folder,
                                       os.path.basename(folder) + '.pdf'),
                          'wb') as handle:
                    handle.write(b'placeholder')
                with open(os.path.join(folder, 'a.docx'), 'wb') as handle:
                    handle.write(b'placeholder')

            sheet = FileSheet(app.root, mode='folder', current_path=temp,
                              confirm_text='选择文件夹',
                              filters=folder_filters(), multi_folder=True)
            sheet._place(app.root)
            pump(app, 0.2)
            check('多选文件夹有全选按钮',
                  any(getattr(child, '_text', '') == '全选'
                      for row in sheet.button_frame.winfo_children()
                      for child in row.winfo_children()), '没找到')

            rows = [i for i in sheet.tree.get_children()
                    if sheet._row(i)['dir'] and i != sheet._up_row]
            for iid in rows[:2]:
                box = sheet.tree.bbox(iid)
                sheet.tree.event_generate('<Button-1>', x=40, y=box[1] + 5)
                pump(app, 0.05)
            check('能点选两个文件夹', len(sheet.selected) == 2,
                  str(sheet.selected))
            check('已选计数按文件夹显示',
                  '已选 2 个文件夹' in sheet.selection_label.get_text(),
                  sheet.selection_label.get_text())

            sheet._confirm()
            pump(app, 0.1)
            check('多选文件夹返回路径列表',
                  isinstance(sheet.result, list) and len(sheet.result) == 2,
                  str(sheet.result))

            window = BatchPrintWindow(app.root)
            pump(app, 0.2)
            found = []
            for folder in sheet.result:
                window._scan(folder, found, 0, exts=formats.PDF_EXTS)
            expected = sorted(os.path.basename(folder) + '.pdf'
                              for folder in sheet.result)
            check('两个目录都按 PDF 扫描',
                  sorted(os.path.basename(p) for p in found) == expected,
                  '{} vs {}'.format(found, expected))
            window.win.destroy()
        finally:
            shutil.rmtree(temp, ignore_errors=True)
        pump(app, 0.2)

    @step
    def s7d4_natural_sort():
        """文件名里的数字按数值排：7.1 → 7.2 → 7.10，不是字典序。"""
        from gui.batch_print_window import BatchPrintWindow
        from gui.file_sheet import FileSheet

        temp = tempfile.mkdtemp(prefix='pdf-editor-sort-')
        try:
            for name in ('7.10', '7.2', '7.1'):
                os.mkdir(os.path.join(temp, name))
            sheet = FileSheet(app.root, mode='folder', current_path=temp)
            sheet._place(app.root)
            pump(app, 0.2)
            names = [sheet._row(i)['name']
                     for i in sheet.tree.get_children()
                     if i != sheet._up_row]
            check('文件夹列表按数字大小排',
                  names == ['7.1/', '7.2/', '7.10/'], str(names))
            sheet.destroy()

            paths = [os.path.join(temp, name) for name in
                     ('7.10.pdf', '7.2.pdf', '7.1.pdf')]
            for path in paths:
                with open(path, 'wb') as handle:
                    handle.write(b'placeholder')
            window = BatchPrintWindow(app.root)
            pump(app, 0.2)
            window.add_paths(paths)
            window.sort_box.current(1)
            window._on_sort()
            pump(app, 0.1)
            ordered = [job.name for job in window.queue.jobs]
            check('打印队列按文件名自然排序',
                  ordered == ['7.1.pdf', '7.2.pdf', '7.10.pdf'],
                  str(ordered))
            window.win.destroy()
        finally:
            shutil.rmtree(temp, ignore_errors=True)
        pump(app, 0.2)

    @step
    def s7e_fixed_width():
        """文件面板的宽度要固定：选不同文件时宽度不能跳。"""
        from gui.file_sheet import PANEL_WIDTH, FileSheet
        sheet = FileSheet(app.root, mode='insert', current_path=FIXTURES,
                          confirm_text='加入队列')
        sheet._place(app.root)
        pump(app, 0.3)
        check('面板宽度是固定的', sheet.winfo_width() == PANEL_WIDTH,
              '{} != {}'.format(sheet.winfo_width(), PANEL_WIDTH))
        files = [i for i in sheet.tree.get_children()
                 if not sheet._row(i)['dir'] and sheet.tree.bbox(i)]
        widths = {sheet.winfo_width()}
        for path in files[:3]:
            box = sheet.tree.bbox(path)
            if not box:
                continue
            sheet.tree.event_generate('<Button-1>', x=40, y=box[1] + 5)
            pump(app, 0.15)
            widths.add(sheet.winfo_width())
        check('选不同文件宽度不变', len(widths) == 1, str(widths))
        sheet.destroy()
        pump(app, 0.2)

    @step
    def s11b_rail_never_squeezed():
        """页面轨不能被分栏挤没（用户反馈过"侧边预览框不见了"）。

        - 启动后左栏要有宽度
        - 分栏位置被压到很窄时，要拉回下限
        - 分栏自己重排（窗口尺寸变化）也不能把左栏弄没
        """
        rail = app._left_frame
        floor = app.RAIL_MIN_WIDTH
        check('启动后左栏有宽度', rail.winfo_width() >= floor,
              '左栏宽 {}'.format(rail.winfo_width()))
        app._paned.sashpos(0, 20)
        pump(app, 0.3)
        check('左栏被压窄后拉回下限', rail.winfo_width() >= floor,
              '左栏宽 {}'.format(rail.winfo_width()))
        app._paned.sashpos(0, 280)
        pump(app, 0.3)
        check('宽度还能调回 280', rail.winfo_width() >= floor,
              '左栏宽 {}'.format(rail.winfo_width()))

    @step
    def s11c_rail_columns():
        """页面轨的列：默认一列，列宽要摊满（右边不留空白）。"""
        rail = app.thumb_panel
        # 先回到默认宽度（前面的步骤动过轨道）
        app._paned.sashpos(0, app._rail_width)
        pump(app, 0.4)
        check('默认排一列', rail._cols == 1, '排了 {} 列'.format(rail._cols))
        canvas_w = rail.canvas.winfo_width()
        content_w = rail.inner.winfo_reqwidth()
        check('单列时内容撑满轨道', abs(content_w - canvas_w) <= 12,
              '内容 {} 画布 {}'.format(content_w, canvas_w))

        # 拉宽 → 两列，且两列摊满
        app._paned.sashpos(0, 365)
        pump(app, 0.4)
        check('拉宽后排两列', rail._cols == 2,
              '排了 {} 列'.format(rail._cols))
        content_w = rail.inner.winfo_reqwidth()
        canvas_w = rail.canvas.winfo_width()
        check('两列摊满轨道', abs(content_w - canvas_w) <= 12,
              '内容 {} 画布 {}'.format(content_w, canvas_w))
        app._paned.sashpos(0, 210)
        pump(app, 0.4)

    @step
    def s11_layout_stable():
        """打开文件不该让界面横向跳一下。

        - 空状态和文档状态必须占同一块地方（预览区宽度不变）
        - 用户自己拖过的分栏宽度，重新打开文件也不能被拽回去
        """
        app._show_empty(True)
        pump(app, 0.3)
        empty_w = app.empty_state.frame.winfo_width()
        app._show_empty(False)
        pump(app, 0.3)
        loaded_w = app.preview.frame.winfo_width()
        check('打开文件时预览区宽度不变', abs(empty_w - loaded_w) <= 2,
              '空={} 载入={}'.format(empty_w, loaded_w))

        app._paned.sashpos(0, 360)
        pump(app, 0.3)
        dragged = app._paned.sashpos(0)
        app.open_file(PDF)
        pump(app, 0.5)
        check('重新打开文件不改变分栏宽度',
              abs(app._paned.sashpos(0) - dragged) <= 2,
              '{} -> {}'.format(dragged, app._paned.sashpos(0)))

    @step
    def s11_print_panel():
        """打印面板：能力探测、参数映射、能力校验拦截。

        用假的 CUPS 连接：不碰真打印机，也不会出纸。
        """
        from core.print_core import backend as printers
        from gui.print_sheet import PrintSheet

        class FakeConnection:
            def __init__(self):
                self.jobs = []

            def getPrinters(self):
                return ['FakePrinter']

            def getDefault(self):
                return 'FakePrinter'

            def getPrinterAttributes(self, name):
                return {
                    'printer-state': 3,
                    'printer-is-accepting-jobs': True,
                    'printer-state-reasons': [],
                    'sides-supported': ['one-sided',
                                        'two-sided-long-edge'],
                    'print-color-mode-supported': ['monochrome', 'color'],
                    'media-supported': ['iso_a4_210x297mm',
                                        'iso_a3_297x420mm'],
                    'media-default': 'iso_a4_210x297mm',
                    'number-up-supported': [1, 2],
                    'page-ranges-supported': True,
                }

            def printFile(self, printer, filename, title, options):
                self.jobs.append({'printer': printer, 'file': filename,
                                  'title': title, 'options': options})
                return 42

            def getJobAttributes(self, job_id):
                return {'job-state': 7}

            def cancelJob(self, job_id):
                return True

        fake = FakeConnection()
        printers.set_connection(fake)
        try:
            sheet = PrintSheet(app.root, app.doc, title='打印')
            sheet._place(app.root)
            pump(app, 0.3)
            check('打印面板能打开', sheet.winfo_ismapped(), '面板没显示')
            check('找到打印机了', sheet._printer is not None, '没找到打印机')
            check('默认能打印', sheet.print_button._state == 'normal',
                  '按钮被禁用了：{}'.format(sheet.form.problems()))

            # 参数要正确映射成 CUPS 的作业属性
            form = sheet.form
            form.color_choice.set_value('mono')
            form.duplex_choice.set_value('long')
            form.copies.delete(0, 'end')
            form.copies.insert(0, '2')
            form.set_page_range('1-2')
            pump(app, 0.3)
            opts = form.options()
            cups = opts.to_cups('1-2')
            check('颜色映射成 print-color-mode',
                  cups.get('print-color-mode') == 'monochrome', str(cups))
            check('单双面映射成 sides',
                  cups.get('sides') == 'two-sided-long-edge', str(cups))
            check('份数映射成 copies', cups.get('copies') == '2', str(cups))
            check('页码范围传下去了',
                  cups.get('page-ranges') == '1-2', str(cups))

            # 打印机不支持的选项要拦下来，不能静默降级
            form.duplex_choice.set_value('short')
            pump(app, 0.3)
            check('不支持的双面被拦下', bool(form.problems()),
                  '问题列表是空的')
            check('拦下后打印按钮禁用',
                  sheet.print_button._state == 'disabled',
                  sheet.print_button._state)
            form.duplex_choice.set_value('long')
            pump(app, 0.3)

            sheet._print()
            pump(app, 0.3)
            check('提交了一个打印作业', len(fake.jobs) == 1,
                  'jobs={}'.format(fake.jobs))
            if fake.jobs:
                job = fake.jobs[0]
                check('作业带上了参数',
                      job['options'].get('sides') == 'two-sided-long-edge',
                      str(job['options']))
                check('打印的是临时副本',
                      job['file'] != app.doc.filepath, job['file'])
                check('临时文件已清理',
                      not os.path.exists(job['file']), job['file'])
            sheet.destroy()
        finally:
            printers.set_connection(None)
        pump(app, 0.2)

    @step
    def s12_print_ranges():
        """页码范围解析：组合、开区间、后缀。"""
        from core.print_core import ranges
        check('解析组合范围',
              ranges.parse('1-5,8', 20) == [(1, 5, None), (8, 8, None)],
              str(ranges.parse('1-5,8', 20)))
        check('开区间补齐到末页',
              ranges.parse('18-', 20) == [(18, 20, None)],
              str(ranges.parse('18-', 20)))
        check('超出的页码被夹住',
              ranges.parse('1-99', 20) == [(1, 20, None)],
              str(ranges.parse('1-99', 20)))
        check('后缀模式能解析',
              ranges.parse('1-12d,13s', 20) ==
              [(1, 12, 'd'), (13, 13, 's')],
              str(ranges.parse('1-12d,13s', 20)))
        check('混了模式要拆作业', ranges.has_mixed_modes(
            ranges.parse('1-12d,13s', 20)), '没识别出来')
        check('页数统计正确',
              ranges.count_pages(ranges.parse('1-5,8', 20)) == 6,
              str(ranges.count_pages(ranges.parse('1-5,8', 20))))
        try:
            ranges.parse('abc', 20)
            ok = False
        except ranges.RangeError:
            ok = True
        check('写错的范围会报错', ok, '没报错')

    @step
    def s13_batch_window():
        """批量打印窗口：主程序里能开、能加文件、默认参数会下发、能跑队列。

        用假的 CUPS 连接，不会碰真打印机。
        """
        from core.print_core import backend as printers
        from gui.batch_print_window import BatchPrintWindow

        class FakeConnection:
            def __init__(self):
                self.jobs = []

            def getPrinters(self):
                return ['FakePrinter']

            def getDefault(self):
                return 'FakePrinter'

            def getPrinterAttributes(self, name):
                return {
                    'printer-state': 3,
                    'printer-is-accepting-jobs': True,
                    'printer-state-reasons': [],
                    'sides-supported': ['one-sided', 'two-sided-long-edge'],
                    'print-color-mode-supported': ['monochrome', 'color'],
                    'media-supported': ['iso_a4_210x297mm'],
                    'media-default': 'iso_a4_210x297mm',
                    'number-up-supported': [1, 2],
                    'page-ranges-supported': True,
                }

            def printFile(self, printer, filename, title, options):
                self.jobs.append({'file': filename, 'options': options})
                return 100 + len(self.jobs)

            def getJobAttributes(self, job_id):
                return {'job-state': 7}

            def cancelJob(self, job_id):
                return True

        fake = FakeConnection()
        printers.set_connection(fake)
        try:
            window = BatchPrintWindow(app.root)
            pump(app, 0.3)
            check('批量打印窗口能打开', window.win.winfo_ismapped(), '没打开')
            check('批量窗口找到打印机', window._printer is not None, '没找到')

            window.add_paths([SMALL_PDF, PDF])
            pump(app, 0.2)
            check('队列加进了文件', len(window.queue.jobs) == 2,
                  str(len(window.queue.jobs)))
            check('队列表格有行',
                  len(window.tree.get_children()) == 2,
                  str(len(window.tree.get_children())))

            # 默认参数要下发到队列项
            window.form.color_choice.set_value('mono')
            window.form.duplex_choice.set_value('long')
            pump(app, 0.2)
            first = window.queue.jobs[0]
            check('默认参数下发到队列项',
                  first.options.color == 'mono' and
                  first.options.duplex == 'long',
                  '{} {}'.format(first.options.color, first.options.duplex))

            # 跑队列
            window._start()
            for _ in range(80):
                pump(app, 0.1)
                if len(fake.jobs) >= 2:
                    break
            check('队列提交了两个作业', len(fake.jobs) == 2,
                  str(len(fake.jobs)))
            if fake.jobs:
                check('作业带上了参数',
                      fake.jobs[0]['options'].get('sides') ==
                      'two-sided-long-edge',
                      str(fake.jobs[0]['options']))
                check('队列项状态变成已完成',
                      window.queue.jobs[0].state == 'done',
                      window.queue.jobs[0].state)
            check('打印磁盘上的 PDF 不会删掉原文件',
                  os.path.isfile(SMALL_PDF) and os.path.isfile(PDF),
                  'six={} many={}'.format(os.path.isfile(SMALL_PDF),
                                          os.path.isfile(PDF)))
            window.win.destroy()
        finally:
            printers.set_connection(None)
        pump(app, 0.2)

    @step
    def s13b_batch_sort():
        """队列排序：按文件名排 + 每行的上下箭头能手动调顺序。"""
        from gui.batch_print_window import BatchPrintWindow

        window = BatchPrintWindow(app.root)
        pump(app, 0.3)
        window.add_paths([PNG, DOCX, PDF])
        pump(app, 0.2)
        names = [job.name for job in window.queue.jobs]
        check('按添加顺序排', names == [os.path.basename(p) for p in
                                       (PNG, DOCX, PDF)], str(names))

        tree = window.tree

        def column_x(number):
            total = 0
            for i in range(number - 1):
                total += tree.column('#{}'.format(i + 1), 'width')
            return total + 10

        # 点第 2 行的 ↓：它应该和第 3 行换位
        rows = tree.get_children()
        box = tree.bbox(rows[1])
        tree.event_generate('<Button-1>',
                            x=column_x(len(tree['columns']) - 1),
                            y=box[1] + 5)
        pump(app, 0.2)
        moved = [job.name for job in window.queue.jobs]
        check('点↓能往下挪', moved[1] == names[2] and moved[2] == names[1],
              str(moved))

        # 点第 3 行的 ↑：换回去
        rows = tree.get_children()
        box = tree.bbox(rows[2])
        tree.event_generate('<Button-1>',
                            x=column_x(len(tree['columns']) - 2),
                            y=box[1] + 5)
        pump(app, 0.2)
        back = [job.name for job in window.queue.jobs]
        check('点↑能往上挪', back == names, str(back))

        # 按文件名排序
        window.sort_box.current(1)
        window._on_sort()
        pump(app, 0.2)
        sorted_names = [job.name for job in window.queue.jobs]
        check('能按文件名排序', sorted_names == sorted(names), str(sorted_names))
        window.win.destroy()
        pump(app, 0.2)

    @step
    def s13c_rename_folder_filter():
        """批量重命名也能多选文件夹并按类型筛选，默认仍扫所有文件。"""
        from core import formats
        import gui.rename_window as rw
        from gui.rename_window import RenameWindow, RENAME_FOLDER_FILTERS

        check('重命名默认项是全部文件',
              RENAME_FOLDER_FILTERS[0][0] == '全部文件'
              and RENAME_FOLDER_FILTERS[0][1] is None,
              str(RENAME_FOLDER_FILTERS[0]))

        temp = tempfile.mkdtemp(prefix='pdf-editor-rename-filter-')
        try:
            folders = [os.path.join(temp, name) for name in ('one', 'two')]
            for folder in folders:
                os.mkdir(folder)
                for name in (os.path.basename(folder) + '.pdf', 'note.txt'):
                    with open(os.path.join(folder, name), 'wb') as handle:
                        handle.write(b'placeholder')

            win = RenameWindow.__new__(RenameWindow)
            win.root = app.root
            win.items = []
            win._folder_filter_index = 0
            win._refresh = lambda: None

            found = []
            win._scan(folders[0], found, 0, exts=formats.PDF_EXTS)
            check('重命名按 PDF 扫描只收 PDF',
                  found == [os.path.join(folders[0], 'one.pdf')], str(found))

            original = rw.FileSheet

            class FakeSheet:
                def __init__(self, parent, **kwargs):
                    self.kwargs = kwargs
                    self.filter_index = 1
                    self.filter_exts = formats.PDF_EXTS

                def wait(self, parent):
                    return folders

            rw.FileSheet = FakeSheet
            try:
                win._add_folder()
                check('重命名多个目录都只收 PDF',
                      sorted(os.path.basename(p) for p in win.items)
                      == ['one.pdf', 'two.pdf'], str(win.items))
            finally:
                rw.FileSheet = original
        finally:
            shutil.rmtree(temp, ignore_errors=True)
        pump(app, 0.2)

    @step
    def s12b_backend_choice():
        """后端选择：有什么用什么，用户只被问装哪个办公套件。"""
        from core.backends import detect_office_suite, get_backend
        from core.backends import installer
        suite = detect_office_suite()
        check('能探测到本机的办公套件', suite in ('wps', 'libreoffice'),
              '探测结果 {}'.format(suite))
        if suite:
            backend = get_backend('auto')
            check('自动选择跟着办公套件走', backend.name == suite,
                  '选了 {}'.format(backend.name))
        # 预编译包要跟着应用走
        wheels = installer.bundled_wheels()
        check('随应用带了预编译包', bool(wheels), 'wheels/ 是空的')

    @step
    def s14_preview_flow():
        """新的预览区：默认瀑布流、缩放滑块、页码跳转。"""
        preview = app.preview
        check('默认是瀑布流视图', preview._view == preview.VIEW_FLOW,
              preview._view)
        check('默认是适应宽度', preview._mode == 'fit-width', preview._mode)
        check('瀑布流排好了每页', len(preview._flow_layout) == app.doc.page_count,
              str(len(preview._flow_layout)))
        check('渲染了视口附近的页', len(preview._flow_photos) >= 1,
              str(len(preview._flow_photos)))

        # 缩放滑块 → 手动缩放
        preview.zoom_slider.set_value(50)
        pump(app, 0.4)
        check('滑块切到手动缩放', preview._mode == 50, str(preview._mode))
        check('滑块后缩放跟着变', preview._zoom == 50, str(preview._zoom))
        preview.zoom_choice.set_value('fit-width')
        pump(app, 0.3)
        check('能切回适应宽度', preview._mode == 'fit-width', preview._mode)

        # 页码跳转
        preview.page_entry.focus_force()
        pump(app, 0.1)
        preview.page_entry.delete(0, 'end')
        preview.page_entry.insert(0, '10')
        preview.page_entry.event_generate('<KeyPress-Return>')
        pump(app, 0.4)
        check('页码框能跳转', app.current_page == 9,
              '当前页 {}'.format(app.current_page + 1))
        check('跳转后计数跟着变',
              preview.counter.cget('text').startswith('10'),
              preview.counter.cget('text'))

        # 上一页 / 下一页
        preview.next_button.event_generate('<Button-1>')
        preview.next_button.event_generate('<ButtonRelease-1>')
        pump(app, 0.3)
        check('能翻到下一页', app.current_page == 10,
              '当前页 {}'.format(app.current_page + 1))
        preview.prev_button.event_generate('<Button-1>')
        preview.prev_button.event_generate('<ButtonRelease-1>')
        pump(app, 0.3)
        check('能翻回上一页', app.current_page == 9,
              '当前页 {}'.format(app.current_page + 1))

        # 越界不跳
        preview.page_entry.focus_force()
        pump(app, 0.1)
        preview.page_entry.delete(0, 'end')
        preview.page_entry.insert(0, '999')
        preview.page_entry.event_generate('<KeyPress-Return>')
        pump(app, 0.3)
        check('页码越界不乱跳', app.current_page == 9,
              '当前页 {}'.format(app.current_page + 1))
        preview.set_view(preview.VIEW_FLOW)
        pump(app, 0.2)

    @step
    def s14b_flow_scroll():
        """瀑布流：滚动要自动加载页面，跳转要滚到那一页。"""
        preview = app.preview
        preview.set_view(preview.VIEW_FLOW)
        preview.zoom_slider.set_value(35)
        pump(app, 0.4)
        preview.canvas.yview_moveto(0)      # 先回到顶部
        pump(app, 0.3)
        before = set(preview._flow_photos)
        # 往下滚 → 视口附近的页要跟着加载
        for _ in range(6):
            preview._wheel_down()
            pump(app, 0.15)
        after = set(preview._flow_photos)
        check('滚动会加载新页面', bool(after - before),
              '滚动前后 {}'.format(sorted(before)))
        check('滚动的页在视口附近',
              preview.canvas.canvasy(0) > 0, '视图没动')

        # 跳到某一页 → 视图要滚过去
        preview.page_entry.focus_force()
        pump(app, 0.1)
        preview.page_entry.delete(0, 'end')
        preview.page_entry.insert(0, '18')
        preview.page_entry.event_generate('<KeyPress-Return>')
        pump(app, 0.5)
        check('跳转后视图滚到那一页', app.current_page == 17,
              '当前页 {}'.format(app.current_page + 1))
        visible = [item['page'] for item in preview._flow_layout
                   if item['y'] <= preview.canvas.canvasy(0) + 400
                   and item['y'] + item['h'] >= preview.canvas.canvasy(0)]
        check('跳转后那一页在视口里', 17 in visible, str(visible))

    @step
    def s14c_flow_drag():
        """瀑布流：可以按住拖动来翻页（像别的 PDF 软件那样）。"""
        preview = app.preview
        preview.set_view(preview.VIEW_FLOW)
        preview.zoom_slider.set_value(35)
        pump(app, 0.4)
        preview.canvas.yview_moveto(0)
        pump(app, 0.3)
        start_top = preview.canvas.canvasy(0)
        x = preview.canvas.winfo_width() // 2
        y = preview.canvas.winfo_height() // 2
        preview.canvas.event_generate('<ButtonPress-1>', x=x, y=y)
        pump(app, 0.1)
        for step in range(1, 6):
            preview.canvas.event_generate('<B1-Motion>', x=x, y=y - step * 30)
            pump(app, 0.08)
        preview.canvas.event_generate('<ButtonRelease-1>', x=x, y=y - 150)
        pump(app, 0.3)
        check('拖动可以翻页', preview.canvas.canvasy(0) > start_top + 50,
              '视图从 {} 变成 {}'.format(round(start_top),
                                    round(preview.canvas.canvasy(0))))
        check('拖动后加载了新的页', len(preview._flow_photos) >= 1,
              str(len(preview._flow_photos)))

    @step
    def s14d_flow_follow():
        """瀑布流滚动时：当前页跟着走，页面轨的缩略图也跟着走。"""
        preview = app.preview
        rail = app.thumb_panel
        preview.set_view(preview.VIEW_FLOW)
        preview.zoom_slider.set_value(30)
        pump(app, 0.4)
        preview.canvas.yview_moveto(0)
        pump(app, 0.3)
        before_page = app.current_page

        for _ in range(8):
            preview._wheel_down()
            pump(app, 0.1)
        check('滚动后当前页跟着走', app.current_page != before_page,
              '还是第 {} 页'.format(app.current_page + 1))

        # 页面轨要把当前页的缩略图滚到可视区
        card = rail.cards[app.current_page]['frame']
        top = rail.canvas.canvasy(0)
        view_h = rail.canvas.winfo_height()
        centre = top + view_h // 2
        check('当前页缩略图在轨道可视区里',
              card.winfo_y() + card.winfo_height() > top
              and card.winfo_y() < top + view_h,
              '缩略图 y={} 可视区 {}-{}'.format(card.winfo_y(), top,
                                              top + view_h))
        check('当前页缩略图接近轨道中间',
              abs((card.winfo_y() + card.winfo_height() // 2) - centre) < 400,
              '缩略图中线 {} 轨道中线 {}'.format(
                  card.winfo_y() + card.winfo_height() // 2, centre))

    @step
    def s14e_jump_survives_redraw():
        """页码框里正在打的字，不能被后台重绘冲掉。"""
        preview = app.preview
        preview.set_view(preview.VIEW_FLOW)
        pump(app, 0.3)
        preview.page_entry.focus_force()
        pump(app, 0.1)
        preview.page_entry.delete(0, 'end')
        preview.page_entry.insert(0, '15')
        pump(app, 0.2)
        # 触发一次重绘（滚动就会重绘）
        preview._wheel_down()
        pump(app, 0.3)
        check('重绘没有冲掉正在输入的页码',
              preview.page_entry.get().strip() == '15',
              '框里是 {}'.format(repr(preview.page_entry.get())))
        preview.page_entry.event_generate('<KeyPress-Return>')
        pump(app, 0.4)
        check('按回车跳到了那一页', app.current_page == 14,
              '当前页 {}'.format(app.current_page + 1))

    @step
    def s14f_zoom_controls():
        """缩放控件：滑块可点（跳到对应倍率）、有 +/-、轨道侧也有。"""
        preview = app.preview
        # 点滑轨 → 直接跳到那一格
        width = preview.zoom_slider.scale.winfo_width()
        preview.zoom_slider.scale.event_generate(
            '<ButtonPress-1>', x=int(width * 0.75), y=8)
        preview.zoom_slider.scale.event_generate(
            '<ButtonRelease-1>', x=int(width * 0.75), y=8)
        pump(app, 0.3)
        check('点滑轨能跳到对应倍率', preview._zoom > 250,
              str(preview._zoom))
        check('跳过去后切成手动缩放', preview._mode == preview._zoom,
              str(preview._mode))

        # +/- 按钮
        before = preview._zoom
        preview.zoom_slider._step_up()
        pump(app, 0.2)
        check('+ 按钮能放大', preview._zoom == before + 5,
              '{} -> {}'.format(before, preview._zoom))
        preview.zoom_slider._step_down()
        pump(app, 0.2)
        check('- 按钮能缩小', preview._zoom == before, str(preview._zoom))

        # 轨道侧：默认自适应，滑块改缩略图大小
        rail = app.thumb_panel
        check('轨道默认自适应', rail._auto, str(rail._auto))
        size_auto = rail._sizes.get(0, 0)
        rail._on_zoom(200)
        pump(app, 0.4)
        check('轨道滑块能放大缩略图',
              rail._sizes.get(0, 0) > size_auto * 1.5,
              '{} -> {}'.format(size_auto, rail._sizes.get(0, 0)))
        rail._set_auto()
        pump(app, 0.4)
        check('能回到自适应', rail._auto and rail._sizes.get(0, 0) == size_auto,
              '{} {}'.format(rail._auto, rail._sizes.get(0, 0)))

    @step
    def s14g_zoom_baseline():
        """缩放的基准：适应状态锁死 100%，+/- 是连续的小步。"""
        preview = app.preview
        rail = app.thumb_panel

        # 适应宽度 / 适应页面：都显示 100%（实际比例随窗口变，不显示出来）
        preview.zoom_choice.set_value('fit-width')
        pump(app, 0.3)
        check('适应宽度时滑块是 100%', preview.zoom_slider.get() == 100,
              str(preview.zoom_slider.get()))
        preview.zoom_choice.set_value('fit-page')
        pump(app, 0.3)
        check('适应页面时滑块也是 100%', preview.zoom_slider.get() == 100,
              str(preview.zoom_slider.get()))

        # 从适应状态点 +：只走一小步，不会突然跳出屏幕
        preview.zoom_choice.set_value('fit-width')
        pump(app, 0.3)
        preview.zoom_slider._step_up()
        pump(app, 0.3)
        check('从适应状态 + 是连续的一小步',
              preview.zoom_slider.get() == 105,
              str(preview.zoom_slider.get()))
        preview.zoom_slider._step_down()
        pump(app, 0.2)

        # 轨道：自适应 = 100%，滑块改的是缩略图大小
        check('轨道自适应是 100% 基准',
              rail._auto and rail.zoom_slider.get() == 100,
              '{} {}'.format(rail._auto, rail.zoom_slider.get()))
        size_auto = rail._sizes.get(0, 0)
        rail._on_zoom(200)
        pump(app, 0.4)
        check('轨道 200% 是自适应大小的两倍',
              abs(rail._sizes.get(0, 0) - size_auto * 2) <= 2,
              '{} -> {}'.format(size_auto, rail._sizes.get(0, 0)))
        rail._set_auto()
        pump(app, 0.4)

    @step
    def s7f_volumes():
        """U 盘要能在"常用位置"里看到。"""
        from core import volumes
        from gui.file_sheet import FileSheet

        disks = volumes.list_volumes()
        check('能探测到可移动磁盘', isinstance(disks, list), str(disks))
        for name, path in disks:
            check('磁盘路径是目录：{}'.format(name), os.path.isdir(path), path)
        # 挂载点的父目录不算磁盘
        for name, path in disks:
            check('磁盘项不是别人的容器：{}'.format(name),
                  not any(other != path and other.startswith(path + os.sep)
                          for _, other in disks), path)

        sheet = FileSheet(app.root, mode='insert', current_path=PDF,
                          confirm_text='加入队列')
        sheet._place(app.root)
        pump(app, 0.3)
        labels = [sheet.loc_tree.item(i, 'text')
                  for i in sheet.loc_tree.get_children()]
        for name, path in disks:
            check('常用位置里有这块盘：{}'.format(name),
                  any('磁盘' in text and name in text for text in labels),
                  str(labels))
        sheet.destroy()
        pump(app, 0.2)

    @step
    def s15_print_color():
        """黑白打印要真的黑：默认的 Poppler 不会转灰度，得指定渲染器。"""
        from core.print_core import backend, PrintOptions
        printer = backend.get_printer('KONICA-MINOLTA-C368Series')
        check('找得到打印机', printer is not None, '没有打印机')
        if printer is None:
            return
        mono = PrintOptions(color='mono').to_cups()
        check('黑白用 print-color-mode=monochrome',
              mono.get('print-color-mode') == 'monochrome', str(mono))
        extra = printer.extra_options(mono)
        check('黑白时指定了 PDF→PS 渲染器',
              extra.get('pdftops-renderer') in ('gs', 'mupdf', 'pdftocairo'),
              str(extra))
        color = PrintOptions(color='color').to_cups()
        check('彩色不强制灰度渲染器',
              'pdftops-renderer' not in printer.extra_options(color),
              str(printer.extra_options(color)))
        # 应用自己已经转好灰度时，不能再让 cups-filters 换 Ghostscript：
        # gs 顶替未内嵌的中文 CID 字体时会把数字整段吞掉
        prepared = printer.extra_options(mono, gray_prepared=True)
        check('内容已是灰度时不再让 gs 渲染',
              'pdftops-renderer' not in prepared, str(prepared))

    @step
    def s16_split():
        """拆分：拆分方式 + 命名规则 + 计划预览 + 真正写文件。"""
        import shutil
        import tempfile

        import pymupdf

        from core import naming
        from core.naming import Namer
        from core.splitter import (MODE_CHUNK, MODE_PAGE, MODE_RANGES,
                                   SplitError, plan_parts, plan_split,
                                   split_pdf)
        from gui.split_sheet import SplitSheet

        parts = plan_parts(5, MODE_PAGE)
        check('每页一份：5 页拆 5 份',
              [(p.page, p.end) for p in parts] == [(i, i) for i in range(1, 6)],
              str(parts))
        parts = plan_parts(5, MODE_CHUNK, chunk=2)
        check('每 2 页一份：5 页拆 3 份',
              [(p.page, p.end) for p in parts] == [(1, 2), (3, 4), (5, 5)],
              str(parts))
        parts = plan_parts(10, MODE_RANGES, ranges_text='1-3, 8-')
        check('按范围：1-3 与 8-10',
              [(p.page, p.end) for p in parts] == [(1, 3), (8, 10)],
              str(parts))
        try:
            plan_parts(5, MODE_CHUNK, chunk=0)
            bad = False
        except SplitError:
            bad = True
        check('每 N 页的 N 不能是 0', bad)

        names = Namer(digits=2).build_names('年度报告.pdf', [(1, 1)] * 3)
        check('默认命名：原文件名 + 补零序号',
              names == ['年度报告_01.pdf', '年度报告_02.pdf',
                        '年度报告_03.pdf'], str(names))
        names = Namer(template='通知书_{N}', prefix='前缀-', suffix='_盖章',
                      start=5, step=2).build_names('x.pdf', [(1, 1)] * 2)
        check('模板 + 前后缀 + 起始/步长',
              names == ['前缀-通知书_5_盖章.pdf', '前缀-通知书_7_盖章.pdf'],
              str(names))
        names = Namer(digits=2, find=r'(\d+)', replace=r'No.\1',
                      regex=True).build_names('报告.pdf', [(1, 1)])
        check('查找替换支持正则分组',
              names == ['报告_No.01.pdf'], str(names))
        names = Namer(template='{name}_{N}', case='upper').build_names(
            'report.pdf', [(1, 1)])
        check('大小写规则：统一大写', names == ['REPORT_1.pdf'], str(names))
        names = Namer(template='{page}-{end}_{range}').build_names(
            'x.pdf', [(1, 1), (2, 4)])
        check('模板里能用页码占位符',
              names == ['1-1_1.pdf', '2-4_2-4.pdf'], str(names))
        names = Namer(names=['张三', '张三', '李四']).build_names(
            'x.pdf', [(1, 1)] * 3)
        check('名单里有重名会自动区分',
              names == ['张三.pdf', '张三 (2).pdf', '李四.pdf'], str(names))
        check('非法字符被清掉',
              naming.clean_stem('a/b:c*?"<>|') == 'a_b_c______',
              naming.clean_stem('a/b:c*?"<>|'))
        check('保留设备名也安全',
              naming.clean_stem('con').startswith('_'), naming.clean_stem('con'))

        tmp = tempfile.mkdtemp(prefix='split_test_')
        try:
            csv_path = os.path.join(tmp, '名单.csv')
            with open(csv_path, 'w', encoding='utf-8-sig', newline='') as fh:
                fh.write('姓名,备注\n张三,a\n李四,b\n')
            data = naming.read_table(csv_path)
            check('CSV 名单按列读出来',
                  data.column_values(0, has_header=True) == ['张三', '李四'],
                  str(data.rows))

            txt_path = os.path.join(tmp, '名单.txt')
            with open(txt_path, 'w', encoding='utf-8') as fh:
                fh.write('周一\n吴二\n郑三\n')
            check('TXT 一行一个名字也能读',
                  naming.names_from_table(txt_path) == ['周一', '吴二', '郑三'],
                  str(naming.names_from_table(txt_path)))

            gbk_path = os.path.join(tmp, '名单_gbk.csv')
            with open(gbk_path, 'wb') as fh:
                fh.write('姓名\n王五\n赵六\n'.encode('gb18030'))
            check('GBK 名单也读得出来',
                  naming.names_from_table(gbk_path, has_header=True)
                  == ['王五', '赵六'])

            try:
                import openpyxl
            except ImportError:
                openpyxl = None
            if openpyxl is not None:
                xlsx_path = os.path.join(tmp, '名单.xlsx')
                workbook = openpyxl.Workbook()
                worksheet = workbook.active
                worksheet.title = '名单'
                worksheet.append(['姓名', '编号'])
                worksheet.append(['钱七', 1])
                worksheet.append(['孙八', 2])
                workbook.save(xlsx_path)
                data = naming.read_table(xlsx_path)
                check('XLSX 名单读得出来',
                      data.sheets == ['名单']
                      and data.column_values(0, has_header=True)
                      == ['钱七', '孙八'], str(data.rows))

            out = os.path.join(tmp, 'out')
            os.makedirs(out)
            open(os.path.join(out, '报告_1.pdf'), 'wb').close()
            plan = plan_split(3, '报告.pdf', out, MODE_PAGE)
            check('磁盘上同名文件会让开（加 (2)）',
                  plan.names[0] == '报告_1 (2).pdf'
                  and plan.names[1] == '报告_2.pdf', str(plan.names))

            source = os.path.join(tmp, '五页.pdf')
            document = pymupdf.open()
            for i in range(5):
                page = document.new_page(width=300, height=400)
                page.insert_text((40, 80), 'P{}'.format(i + 1), fontsize=20)
            document.save(source)
            document.close()

            dest = os.path.join(tmp, 'pages')
            plan = plan_split(5, '五页.pdf', dest, MODE_PAGE)
            report = split_pdf(source, plan)
            check('每页一份：真的拆出 5 个文件',
                  report.count == 5 and not report.failures,
                  str(report.failures))
            check('拆出来的名字就是预览的名字',
                  [os.path.basename(p) for p in report.paths]
                  == ['五页_{}.pdf'.format(i) for i in range(1, 6)],
                  str([os.path.basename(p) for p in report.paths]))
            sizes = []
            texts = []
            for path in report.paths:
                part = pymupdf.open(path)
                sizes.append(part.page_count)
                texts.append(part.load_page(0).get_text().strip())
                part.close()
            check('每份 1 页', sizes == [1] * 5, str(sizes))
            check('第 2 份装的是第 2 页', texts[1] == 'P2', str(texts))

            dest = os.path.join(tmp, 'chunks')
            plan = plan_split(5, '五页.pdf', dest, MODE_CHUNK, chunk=2)
            report = split_pdf(source, plan)
            sizes = []
            for path in report.paths:
                part = pymupdf.open(path)
                sizes.append(part.page_count)
                part.close()
            check('每 2 页一份：2 / 2 / 1', sizes == [2, 2, 1], str(sizes))

            # 面板：默认值、预览、表格联动、真拆
            gui_out = os.path.join(tmp, 'gui')
            sheet = SplitSheet(app.root, app.doc)
            sheet._place(app.root)
            app.root.update()
            check('拆分面板默认「每页一份」',
                  sheet.mode_choice.get() == MODE_PAGE,
                  sheet.mode_choice.get())
            check('拆分面板默认命模板是原文件名 + 序号',
                  sheet.template_entry.get() == '{name}_{n}',
                  sheet.template_entry.get())
            sheet.dir_entry.delete(0, 'end')
            sheet.dir_entry.insert(0, gui_out)
            sheet._refresh()
            app.root.update()
            total = app.doc.page_count
            check('预览把每一份都列出来',
                  len(sheet.preview.get_children()) == total,
                  '{} vs {}'.format(len(sheet.preview.get_children()), total))

            sheet._load_table(csv_path)
            sheet.header_var.set(True)
            sheet._sync_columns()
            sheet._refresh()
            check('选了表格自动切到「表格名单」',
                  sheet.naming_choice.get() == 'table',
                  sheet.naming_choice.get())
            check('名单里的名字进了预览',
                  sheet._plan.names[0] == '张三.pdf'
                  and sheet._plan.names[1] == '李四.pdf',
                  str(sheet._plan.names[:2]))

            sheet.mode_choice.set_value(MODE_RANGES)
            sheet._sync_mode()
            sheet.ranges_entry.delete(0, 'end')
            sheet.ranges_entry.insert(0, '1-2,3-4')
            sheet.naming_choice.set_value('default', notify=False)
            sheet._refresh()
            check('范围模式预览是 2 份',
                  sheet._plan is not None and sheet._plan.total == 2,
                  str(sheet._plan.total if sheet._plan else None))
            sheet._split()
            deadline = time.time() + 20
            while sheet._busy and time.time() < deadline:
                app.root.update()
                time.sleep(0.02)
            check('面板里真的拆出 2 个文件',
                  sheet.result is not None and sheet.result.count == 2,
                  str(sheet.result and sheet.result.count))
            check('拆分完成后能打开输出文件夹',
                  sheet.open_button is not None)
            sheet.destroy()
            app.root.update()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @step
    def s17_split_entry():
        """拆分入口：菜单里有这一条，选表格时文件面板只列表格类型。"""
        labels = [item.label for item in app._menu_file() if item is not None]
        check('文件菜单里有「拆分文件…」', '拆分文件…' in labels, str(labels))

        from core import naming
        from gui.file_sheet import FileSheet
        sheet = FileSheet(app.root, mode='open', exts=naming.TABLE_EXTS,
                          title='选择名单表格')
        sheet._place(app.root)
        app.root.update()
        check('选表格时 CSV 能选',
              sheet._allowed(os.path.join(FIXTURES, '名单.csv')))
        check('选表格时 PDF 不列出来',
              not sheet._allowed(PDF))
        check('名单文件也能选 xls', sheet._allowed('/tmp/名单.xls'))
        check('名单文件也能选 docx', sheet._allowed('/tmp/名单.docx'))
        sheet.destroy()
        app.root.update()

    @step
    def s18_split_from_menu():
        """从「文件 → 拆分文件…」真的走一遍（含模态等待）。"""
        import shutil
        import tempfile

        from core.splitter import MODE_CHUNK
        from gui.split_sheet import SplitSheet

        base = tempfile.mkdtemp(prefix='split_menu_')
        out = os.path.join(base, 'out')
        state = {}

        def drive():
            sheets = [w for w in app.root.winfo_children()
                      if isinstance(w, SplitSheet) and w.winfo_exists()]
            if not sheets:
                app.root.after(100, drive)
                return
            sheet = sheets[0]
            sheet.dir_entry.delete(0, 'end')
            sheet.dir_entry.insert(0, out)
            sheet.mode_choice.set_value(MODE_CHUNK)
            sheet._sync_mode()
            sheet.chunk_spin.delete(0, 'end')
            sheet.chunk_spin.insert(0, '10')
            sheet._refresh()
            state['names'] = list(sheet._plan.names)

            def finish():
                if sheet._busy:
                    app.root.after(100, finish)
                    return
                state['result'] = sheet.result
                sheet.destroy()

            sheet._split()
            app.root.after(100, finish)

        try:
            app.root.after(150, drive)
            app.split_document()
            report = state.get('result')
            check('从菜单打开拆分面板并真的拆完',
                  report is not None and report.count == len(state['names']),
                  str(report and report.count))
            check('拆出来的文件都在输出目录',
                  report is not None and all(
                      os.path.isfile(p) for p in report.paths),
                  str(report and report.paths[:2]))
        finally:
            shutil.rmtree(base, ignore_errors=True)

    @step
    def s19_rail_multi_extract():
        """页面轨多选（Ctrl / Shift）+ 提取所选页为新文件。"""
        import tempfile

        import pymupdf

        from gui import main_window as mw

        app.open_file(SMALL_PDF)
        pump(app, 0.5)
        rail = app.thumb_panel
        check('打开 6 页小文档', app.doc.page_count == 6,
              str(app.doc.page_count))
        check('默认只选当前页', rail.selected_pages() == [0],
              str(rail.selected_pages()))

        click(app, rail.cards[1]['image'])
        check('单击只选一页', rail.selected_pages() == [1],
              str(rail.selected_pages()))

        def click_with(index, state):
            widget = rail.cards[index]['image']
            for sequence in ('<ButtonPress-1>', '<ButtonRelease-1>'):
                widget.event_generate(sequence, x=10, y=10, state=state)
            pump(app)

        click_with(3, 0x0004)
        click_with(5, 0x0004)
        check('Ctrl+点击能加选', rail.selected_pages() == [1, 3, 5],
              str(rail.selected_pages()))
        check('当前页跟着最后点的走',
              app.current_page == 5 and rail.selected == 5,
              'current={} selected={}'.format(app.current_page, rail.selected))
        check('多选里当前页和其余页标得不一样',
              rail.cards[5].get('state') == 'primary'
              and rail.cards[3].get('state') == 'selected',
              '{} {}'.format(rail.cards[5].get('state'),
                             rail.cards[3].get('state')))
        shot('09-多选页面')

        # 再 Ctrl 点一次：取消这一页
        click_with(3, 0x0004)
        check('Ctrl+点击能减选', rail.selected_pages() == [1, 5],
              str(rail.selected_pages()))

        click(app, rail.cards[1]['image'])
        click_with(4, 0x0001)
        check('Shift+点击连选一段', rail.selected_pages() == [1, 2, 3, 4],
              str(rail.selected_pages()))

        rail.canvas.focus_set()
        rail.canvas.event_generate('<KeyPress>', keysym='Escape')
        pump(app)
        check('Esc 收起多选，只留当前页', rail.selected_pages() == [4],
              str(rail.selected_pages()))

        # 右键菜单：提取、拆分和插入在同一组（不是一个塞在二级页面里）
        widget = rail.cards[2]['image']
        widget.event_generate('<ButtonPress-3>', x=10, y=10)
        widget.event_generate('<ButtonRelease-3>', x=10, y=10)
        pump(app)
        menu = rail._context_menu
        groups = [[]]
        for item in menu.items:
            if item.kind == 'separator':
                groups.append([])
            else:
                groups[-1].append(item.label)
        top = groups[0]
        check('右键菜单第一组里有「拆分文件…」', '拆分文件…' in top, str(top))
        check('右键菜单第一组里有「提取…」',
              any(label.startswith('提取') for label in top), str(top))
        check('插入和拆分在同一层级',
              any('插入' in label for label in top)
              and '拆分文件…' in top, str(top))
        app.root.event_generate('<ButtonPress-1>', x=900, y=600)
        app.root.event_generate('<ButtonRelease-1>', x=900, y=600)
        pump(app, 0.2)

        # 提取第 2、4 页
        click(app, rail.cards[1]['image'])
        click_with(3, 0x0004)
        pages = rail.selected_pages()
        check('选好了第 2、4 页', pages == [1, 3], str(pages))

        base = tempfile.mkdtemp(prefix='extract_')
        target = os.path.join(base, '提取.pdf')
        state = {}

        def fake_dialog(**kwargs):
            state['dialog'] = kwargs
            return target

        original = mw.filedialog.asksaveasfilename
        mw.filedialog.asksaveasfilename = fake_dialog
        try:
            app._extract_pages(pages)
        finally:
            mw.filedialog.asksaveasfilename = original
        pump(app, 0.3)

        check('提取写出了新文件', os.path.isfile(target), target)
        check('默认文件名写着页码',
              state.get('dialog', {}).get('initialfile') == 'six 第2, 4页.pdf',
              str(state.get('dialog', {}).get('initialfile')))
        out = pymupdf.open(target)
        texts = [out.load_page(i).get_text().strip() for i in range(out.page_count)]
        out.close()
        check('新文件正好是选中的两页', texts == ['Page 2', 'Page 4'], str(texts))
        check('提取后原文档页数不变', app.doc.page_count == 6,
              str(app.doc.page_count))
        check('提取不该把文档标成已修改', not app.doc.is_modified,
              str(app.doc.is_modified))
        shot('10-提取结果')
        import shutil
        shutil.rmtree(base, ignore_errors=True)

    @step
    def s20_split_prefill():
        """多选之后点拆分：面板带着这些页打开，范围已填好。"""
        from core.splitter import MODE_RANGES
        from gui.split_sheet import SplitSheet

        rail = app.thumb_panel
        click(app, rail.cards[1]['image'])
        for sequence in ('<ButtonPress-1>', '<ButtonRelease-1>'):
            rail.cards[3]['image'].event_generate(sequence, x=10, y=10,
                                                  state=0x0004)
        pump(app)
        pages = rail.selected_pages()
        check('选好要拆的页', pages == [1, 3], str(pages))

        sheet = SplitSheet(app.root, app.doc, pages=pages)
        sheet._place(app.root)
        pump(app, 0.4)
        check('拆分面板带着选中的页打开',
              sheet.mode_choice.get() == MODE_RANGES,
              str(sheet.mode_choice.get()))
        check('页码范围已经填好', sheet.ranges_entry.get() == '2, 4',
              str(sheet.ranges_entry.get()))
        check('预览就是选中的这两页',
              [entry[1] for entry in (sheet._plan.entries()
                                      if sheet._plan else [])]
              == ['第 2 页', '第 4 页'],
              str(sheet._plan and sheet._plan.entries()))
        check('源文件那一行说明已带入所选页',
              '已带入' in sheet.source_label.cget('text'),
              sheet.source_label.cget('text'))
        shot('11-带入选页的拆分')
        sheet.destroy()
        pump(app, 0.2)

        # 真的从页面轨的「拆分文件…」走一遍（模态里取消）
        state = {}

        def drive():
            sheets = [w for w in app.root.winfo_children()
                      if isinstance(w, SplitSheet) and w.winfo_exists()]
            if not sheets:
                app.root.after(100, drive)
                return
            sheet = sheets[0]
            pump(app, 0.3)
            state['mode'] = sheet.mode_choice.get()
            state['ranges'] = sheet.ranges_entry.get()
            sheet.destroy()

        app.root.after(150, drive)
        rail._do_split(rail.selected_pages())
        check('右键「拆分文件…」带着多选打开面板',
              state.get('mode') == MODE_RANGES
              and state.get('ranges') == '2, 4', str(state))

        # 预览区右键：拆分和插入在同一个一级菜单里
        canvas = app.preview.canvas
        canvas.event_generate('<ButtonPress-3>', x=200, y=200)
        canvas.event_generate('<ButtonRelease-3>', x=200, y=200)
        pump(app)
        labels = [item.label for item in app.preview._context_menu.items
                  if item.kind != 'separator']
        check('预览右键菜单里有「拆分文件…」', '拆分文件…' in labels,
              str(labels))
        check('预览右键菜单里插入和拆分挨着',
              any('插入' in label for label in labels)
              and labels.index('拆分文件…')
              == max(i for i, label in enumerate(labels)
                     if '插入' in label) + 1,
              str(labels))
        app.root.event_generate('<ButtonPress-1>', x=900, y=600)
        app.root.event_generate('<ButtonRelease-1>', x=900, y=600)
        pump(app, 0.2)

        app.open_file(PDF)
        pump(app, 0.4)

    @step
    def s21_flow_refresh_after_rotate():
        """旋转 / 排序后瀑布流里的页图要跟着换。

        回归：以前瀑布流只按「尺寸」判断缓存是否过期，旋转 / 排序后
        页面尺寸和页码可能都没变，画面上就一直留着旧页。
        """
        preview = app.preview
        preview.set_view(preview.VIEW_FLOW)
        app._show_page(0)
        pump(app, 0.4)

        def layout(page):
            return next((item for item in preview._flow_layout
                         if item['page'] == page), None)

        item = layout(0)
        check('瀑布流里第 1 页是竖版', item and item['h'] > item['w'],
              str(item))
        before = preview._flow_photos.get(0)
        check('第 1 页已经画出来了', before is not None)
        check('画出来的是竖版页图',
              before is not None and before.height() > before.width(),
              '{}x{}'.format(before and before.width(),
                             before and before.height()))

        app._on_rotate_page(0, 90)
        pump(app, 0.4)
        item = layout(0)
        photo = preview._flow_photos.get(0)
        check('旋转后瀑布流里的页变横版', item and item['w'] > item['h'],
              str(item))
        check('旋转后页图重画了', photo is not None and photo is not before,
              'photo={}'.format(photo))
        if photo is not None and before is not None:
            # 适应页面模式下高度不变、宽度变；适应宽度模式反过来。
            # 比比例最稳：不管哪种缩放，横竖版的比例一定不同。
            check('旋转后页图的比例也跟着变',
                  photo.width() / photo.height()
                  != before.width() / before.height(),
                  '{}x{} -> {}x{}'.format(
                      before.width(), before.height(),
                      photo.width(), photo.height()))
            check('画布上用的是新页图',
                  str(preview.canvas.itemcget(preview._flow_items[0][1],
                                              'image')) == str(photo))

        app._on_reorder(0, 2)
        pump(app, 0.4)
        check('排序后第 1 页换成了别的页',
              app.doc.doc.load_page(0).get_text().strip() == 'Page 2',
              app.doc.doc.load_page(0).get_text().strip()[:20])
        reordered = preview._flow_photos.get(0)
        check('排序后页图也重画了',
              reordered is not None and reordered is not photo)

        app.open_file(PDF)
        pump(app, 0.4)

    @step
    def s22_wps_wheel_offline():
        """WPS 预编译包：没网、pip 太老或没 pip 的机器也得能装上。

        回归：老 pip 不认 manylinux2014 标签，会转去源码编译再失败；
        有的机器干脆没装 pip。
        """
        import platform
        from core.backends import installer

        wheels = [wheel for wheel in installer.bundled_wheels()
                  if 'pywpsrpc' in os.path.basename(wheel)]
        check('随应用带着 pywpsrpc 预编译包', bool(wheels),
              installer.WHEELS_DIR)
        if not wheels:
            return

        check('预编译包和本机 Python / 架构匹配',
              installer._wheel_matches_platform(wheels[0]),
              '{} / {}'.format(platform.python_version(),
                               platform.machine()))

        calls = []
        originals = (installer._run, installer._imports_in_subprocess)
        installer._run = lambda args, log=None, timeout=None: (
            calls.append(list(args)) or 0)
        installer._imports_in_subprocess = lambda: True
        try:
            ok = installer._install_bundled_wheel(lambda text: None)
        finally:
            (installer._run,
             installer._imports_in_subprocess) = originals
        pip_args = next((args for args in calls if '-m' in args), [])
        check('预编译包优先本地安装（不联网）',
              ok and '--no-index' in pip_args and '--no-deps' in pip_args,
              str(pip_args))

        target = tempfile.mkdtemp(prefix='wps_wheel_')
        originals = (installer._run, installer._user_site_dir,
                     installer._imports_in_subprocess)
        installer._run = lambda args, log=None, timeout=None: 1
        installer._user_site_dir = lambda: target
        installer._imports_in_subprocess = lambda: True
        try:
            ok = installer._install_bundled_wheel(lambda text: None)
        finally:
            (installer._run, installer._user_site_dir,
             installer._imports_in_subprocess) = originals
        check('pip 用不了时也能直接解包装上', ok)
        check('解包出来的确实是 pywpsrpc',
              os.path.isfile(
                  os.path.join(target, 'pywpsrpc', '__init__.py')),
              target)
        shutil.rmtree(target, ignore_errors=True)

    @step
    def s23_print_paper_and_orientation():
        """纸张不符的根因：不给 print-scaling，pdftopdf 会把 PDF 自己的
        页面尺寸（比如 210×140mm 的车票）原样写进 PostScript。
        打印机拿它和纸盒里的 A4 一对，就报「纸张不符」。
        """
        import subprocess

        import pymupdf

        from core.print_core import PrintOptions, backend
        from gui.print_options import PrintOptionsForm

        defaults = PrintOptions().to_cups()
        check('默认把内容排到所选纸张上（print-scaling=auto）',
              defaults.get('print-scaling') == 'auto', str(defaults))
        check('默认不强行改方向', 'orientation-requested' not in defaults,
              str(defaults))
        check('纵向映射成 orientation-requested=3',
              PrintOptions(orientation='portrait').to_cups().get(
                  'orientation-requested') == '3')
        check('横向映射成 orientation-requested=4',
              PrintOptions(orientation='landscape').to_cups().get(
                  'orientation-requested') == '4')

        printer = backend.get_printer('KONICA-MINOLTA-C368Series')
        if printer is not None:
            check('打印机声明支持纵向 / 横向',
                  printer.supports_orientation('portrait')
                  and printer.supports_orientation('landscape'))

        form = PrintOptionsForm(app.root)
        if printer is not None:
            form.set_printer(printer)
        form.orientation_choice.set_value('landscape')
        check('表单里能选页面方向',
              form.options().orientation == 'landscape',
              form.options().orientation)
        form.destroy()

        # 真实链路验证：用 CUPS 的 pdftopdf 按同一组参数转一遍。
        # 没有 cups-filters 或拿不到 PPD 的机器上跳过（不装打印也能用应用）。
        filter_path = '/usr/lib/cups/filter/pdftopdf'
        ppd = printer._ppd_path() if printer is not None else None
        if not (os.path.exists(filter_path) and ppd):
            return
        workdir = tempfile.mkdtemp(prefix='print_scaling_')
        try:
            ticket = os.path.join(workdir, 'ticket.pdf')
            doc = pymupdf.open()
            page = doc.new_page(width=595.3, height=396.6)   # 210 × 140 mm
            page.insert_text((40, 80), 'ticket', fontsize=24)
            doc.save(ticket)
            doc.close()

            def page_size(options):
                out = os.path.join(workdir, 'out.pdf')
                args = [filter_path, '1', 'oem', 't', '1',
                        ' '.join('{}={}'.format(name, value)
                                 for name, value in options.to_cups().items()),
                        ticket]
                with open(out, 'wb') as stream:
                    subprocess.run(args, env=dict(os.environ, PPD=ppd),
                                   stdout=stream, stderr=subprocess.DEVNULL,
                                   check=True)
                result = pymupdf.open(out)
                rect = result.load_page(0).rect
                result.close()
                return rect.width, rect.height

            width, height = page_size(
                PrintOptions(media='iso_a4_210x297mm'))
            check('车票页面会排到 A4 上（不再纸张不符）',
                  abs(width - 595) < 6 and abs(height - 842) < 6,
                  '{:.0f}x{:.0f}pt'.format(width, height))
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    @step
    def s24_mono_keeps_numbers():
        """黑白打印不能丢字。

        回归：CUPS 的 gs 渲染器遇到没内嵌的中文 CID 字体（发票/车票常见）
        会用 DroidSansFallback 顶替，GBK 里数字和字母的 CID 对不上字形，
        号码整段消失。现在由应用先把 PDF 转成灰度（pdftocairo 内嵌字体 +
        gs 只转颜色），再交给 Poppler 出 PS。
        """
        import pymupdf

        from core.print_core import (PrintOptions, backend, convert,
                                     print_single)
        from core.print_core.backend import PrinterInfo

        check('灰度转换工具齐全（pdftocairo + gs）',
              backend.grayscale_ready(), '缺工具')

        ticket = '/home/oem/桌面/连申线/报销/10.16-226.pdf'
        if os.path.isfile(ticket) and backend.grayscale_ready():
            gray = convert.grayscale_pdf(ticket)
            check('车票能转成灰度 PDF', bool(gray), str(gray))
            if gray:
                doc = pymupdf.open(gray)
                page = doc.load_page(0)
                pix = page.get_pixmap(dpi=110)
                samples = pix.samples
                colored = sum(1 for i in range(0, len(samples), 3)
                              if samples[i] != samples[i + 1]
                              or samples[i + 1] != samples[i + 2])
                check('灰度 PDF 里没有彩色像素', colored == 0, str(colored))
                # 发票号码那一行：数字丢了的话只剩左边几个汉字，
                # 这一块（x 50→200pt）的墨点会少得可怜
                pix = page.get_pixmap(dpi=150,
                                      clip=pymupdf.Rect(50, 44, 200, 62))
                dark = sum(1 for i in range(0, len(pix.samples), 3)
                           if pix.samples[i] < 128)
                check('黑白转换后发票号码还在', dark > 300, str(dark))
                doc.close()
                convert.cleanup(gray)

        # 走一遍真实提交：作业里不应再有 gs 渲染器，送出去的 PDF 是灰的
        printer = PrinterInfo('FAKE', {'printer-state': 3,
                                       'printer-is-accepting-jobs': True,
                                       'print-color-mode-supported':
                                           ['color', 'monochrome']})
        captured = {}

        class FakeConnection:
            def printFile(self, name, path, title, options):
                captured['options'] = dict(options)
                captured['path'] = path
                with open(path, 'rb') as stream:
                    captured['data'] = stream.read()
                return 7

            def getJobAttributes(self, job_id):
                return {'job-state': 7}

            def cancelJob(self, job_id):
                return True

        originals = (backend.get_printer,)
        backend.get_printer = lambda name: printer
        backend.set_connection(FakeConnection())
        try:
            print_single(app.doc, PrintOptions(color='mono'),
                         printer='FAKE')
        finally:
            backend.get_printer = originals[0]
            backend.set_connection(None)

        options = captured.get('options', {})
        check('提交时仍然是黑白作业',
              options.get('print-color-mode') == 'monochrome',
              str(options))
        check('提交时不再指定 gs 渲染器',
              'pdftops-renderer' not in options, str(options))
        check('送去打印的不是用户的原始文件',
              captured.get('path') != app.doc.filepath,
              str(captured.get('path')))
        if captured.get('data'):
            sent = pymupdf.open(stream=captured['data'], filetype='pdf')
            pix = sent.load_page(0).get_pixmap(dpi=60)
            samples = pix.samples
            colored = sum(1 for i in range(0, len(samples), 3)
                          if samples[i] != samples[i + 1]
                          or samples[i + 1] != samples[i + 2])
            check('送出去的 PDF 已经是灰度', colored == 0, str(colored))
            sent.close()

    @step
    def s25_table_formats():
        """名单表格：按文件内容认格式，支持 xls / Word。

        回归：WPS 另存为「Excel 97-2003」时后缀可能还是 .xlsx，
        以前只认后缀，openpyxl 直接报 File contains no valid workbook part。
        """
        import tempfile
        import zipfile

        import docx
        import openpyxl
        import xlwt

        from core import backends, naming

        tmp = tempfile.mkdtemp(prefix='tables_')
        try:
            xlsx = os.path.join(tmp, '名单.xlsx')
            book = openpyxl.Workbook()
            sheet = book.active
            sheet.title = '名单'
            for row in (['姓名', '编号'], ['张三', '001'], ['李四', '002']):
                sheet.append(row)
            book.save(xlsx)
            data = naming.read_table(xlsx)
            check('xlsx 能当名单', data.rows[1] == ['张三', '001'],
                  str(data.rows[:2]))

            xls = os.path.join(tmp, '旧表.xls')
            legacy = xlwt.Workbook()
            first = legacy.add_sheet('第一批')
            for index, value in enumerate(['王五', '赵六']):
                first.write(index, 0, value)
            second = legacy.add_sheet('第二批')
            second.write(0, 0, '孙七')
            legacy.save(xls)
            data = naming.read_table(xls, sheet='第二批')
            check('xls 能读，也能切换工作表',
                  data.rows == [['孙七']] and data.sheet == '第二批',
                  str(data.rows))

            disguised = os.path.join(tmp, '伪装.xlsx')
            shutil.copyfile(xls, disguised)
            data = naming.read_table(disguised)
            check('后缀写着 xlsx、内容其实是 xls 也能读',
                  data.rows == [['王五'], ['赵六']], str(data.rows))

            word = docx.Document()
            table = word.add_table(rows=2, cols=2)
            table.cell(0, 0).text = '姓名'
            table.cell(0, 1).text = '部门'
            table.cell(1, 0).text = '周八'
            table.cell(1, 1).text = '工程部'
            word.add_paragraph('表格之外的说明')
            docx_path = os.path.join(tmp, '名单.docx')
            word.save(docx_path)
            data = naming.read_table(docx_path)
            check('Word 里的表格能当名单',
                  data.rows == [['姓名', '部门'], ['周八', '工程部']],
                  str(data.rows))
            check('Word 的表格不叫「工作表」', data.kind == 'word',
                  data.kind)

            plain = docx.Document()
            for name in ('甲', '乙'):
                plain.add_paragraph(name)
            plain_path = os.path.join(tmp, '段落.docx')
            plain.save(plain_path)
            data = naming.read_table(plain_path)
            check('Word 没有表格时一行一个名字',
                  data.rows == [['甲'], ['乙']], str(data.rows))

            doc_path = os.path.join(tmp, '旧名单.doc')
            with open(doc_path, 'wb') as handle:
                handle.write(b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'
                             + b'\x00' * 512)

            class FakeBackend:
                def convert_to_docx(self, path, output_dir):
                    target = os.path.join(output_dir, 'converted.docx')
                    shutil.copyfile(docx_path, target)
                    return target

            original = backends.get_backend
            backends.get_backend = lambda *a, **k: FakeBackend()
            try:
                data = naming.read_table(doc_path)
            finally:
                backends.get_backend = original
            check('旧版 .doc 先转成 docx 再读',
                  data.rows == [['姓名', '部门'], ['周八', '工程部']],
                  str(data.rows))

            bogus = os.path.join(tmp, '不是表格.xlsx')
            with zipfile.ZipFile(bogus, 'w') as archive:
                archive.writestr('hello.txt', 'x')
            message = ''
            try:
                naming.read_table(bogus)
            except naming.NamingError as exc:
                message = str(exc)
            check('改名的压缩包会说明「不是 Excel 也不是 Word」',
                  '不是 Excel 也不是 Word' in message, message)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    @step
    def s26_large_document():
        """超大 PDF：打开时不复制整份文件，缩略图分批建、按需渲染。"""
        import pymupdf

        from core.pdf_document import PDFDocument
        from gui.thumbnail_panel import ThumbnailPanel

        # 1) 打开只读文档不再整份写快照（237MB 文件打开时复制一遍会卡死）
        probe = PDFDocument()
        probe.open(SMALL_PDF)
        check('打开文档不写撤销快照',
              probe.history._states == [], str(probe.history._states))
        probe.rotate_page(0, 90)
        check('第一次修改前才拍快照',
              len(probe.history._states) == 2 and probe.history.can_undo,
              str(len(probe.history._states)))
        probe.undo()
        check('改成延迟快照后撤销仍然有效', probe.history.can_redo)
        probe.dispose()

        # 2) 300 页文档：走虚拟列表，只物化视口附近的卡片
        large = os.path.join(FIXTURES, 'large.pdf')
        if not os.path.isfile(large):
            source = pymupdf.open()
            for index in range(300):
                page = source.new_page(width=595, height=842)
                page.insert_text((72, 72), 'Page {}'.format(index + 1),
                                 fontsize=12)
            source.save(large)
            source.close()

        big = PDFDocument()
        big.open(large)
        panel = ThumbnailPanel(app.root)
        panel.frame.place(x=0, y=0, width=320, height=760)
        app.root.update()
        try:
            # 先把轨道滚到底：新文档不能从这个位置开始，否则先画末尾几页
            panel.canvas.yview_moveto(1.0)
            panel.load_document(big)
            check('打开大文档时滚动位置回到顶部',
                  panel.canvas.yview()[0] == 0,
                  str(panel.canvas.yview()[0]))
            check('大文档走虚拟列表，不建全部卡片',
                  panel._virtual and len(panel.cards) == big.page_count,
                  '{} / {}'.format(len(panel.cards), big.page_count))
            check('只物化视口附近的卡片',
                  0 < len(panel._materialized) < 80,
                  str(len(panel._materialized)))
            check('打开时不会把所有缩略图都画掉',
                  len(panel._rendered) < big.page_count,
                  '{} / {}'.format(len(panel._rendered), big.page_count))
            check('第一页已经物化',
                  panel._materialized.get(0) is not None)

            panel._pump_thumbs()
            if panel._thumb_job is not None:
                panel._cancel_jobs()
            check('视口里的页优先画出来',
                  panel._rendered.get(0) == panel._sizes.get(0),
                  '{} / {}'.format(panel._rendered.get(0),
                                   panel._sizes.get(0)))

            # 拖滚动条跳到 250 页：控件只换一屏，不会越积越多
            before = set(panel._materialized)
            panel.canvas.yview_moveto(0.8)
            panel._sync_window()
            app.root.update()
            check('滚动后旧的卡片被回收',
                  len(before - set(panel._materialized)) > 0,
                  '{} -> {}'.format(len(before),
                                    len(panel._materialized)))
            check('滚动后控件数量仍然有限',
                  len(panel._materialized) < 80,
                  str(len(panel._materialized)))
            check('滚到的位置附近已经物化',
                  min(panel._materialized) > 150,
                  str(min(panel._materialized)))

            panel._pump_thumbs()
            if panel._thumb_job is not None:
                panel._cancel_jobs()
            check('只画滚动后视口附近的缩略图',
                  len(panel._rendered) < 120,
                  str(len(panel._rendered)))
        finally:
            panel._cancel_jobs()
            panel.frame.destroy()
            app.root.update()
            big.dispose()

    @step
    def s27_overlays():
        """覆盖层：贴图/水印/页码 → 预览可见 → 拖拽 → 删除 → 压平。"""
        import pymupdf
        from PIL import Image
        from core.pdf_document import PDFDocument

        image_path = os.path.join(FIXTURES, 'overlay.png')
        Image.new('RGB', (120, 80), (30, 150, 220)).save(image_path)

        probe = PDFDocument()
        probe.open(SMALL_PDF)
        before = len(probe.overlays)
        image = probe.add_image_overlay(0, (100, 100, 220, 180),
                                        path=image_path)
        check('贴图加入覆盖层', len(probe.overlays) == before + 1)
        check('贴图保留图片数据', image.image_size == (120, 80),
              str(image.image_size))

        # 预览渲染：贴图像素应出现在贴图区域
        pix = probe.get_page_at_zoom(0, 1.0)
        rendered = Image.frombytes('RGB', [pix.width, pix.height], pix.samples)
        check('预览渲染含贴图内容',
              rendered.getpixel((160, 140)) == (30, 150, 220),
              str(rendered.getpixel((160, 140))))

        # 水印与页码
        probe.add_watermark(0, (60, 400, 400, 460), '内部资料')
        numbers = probe.add_page_numbers(start=1)
        check('水印与页码加入覆盖层',
              len(probe.overlays) == before + 2 + len(numbers),
              str(len(probe.overlays)))

        # 拖拽（位置更新 + 撤销）
        original = list(image.rect)
        probe.update_overlay(image.id, rect=(200, 300, 320, 380))
        check('覆盖层位置可更新',
              round(probe.overlays.get(image.id).rect.x0) == 200)
        probe.undo()
        check('覆盖层移动可撤销',
              round(probe.overlays.get(image.id).rect.x0) == round(original[0]))

        # 删除
        probe.remove_overlay(image.id)
        check('覆盖层可删除', probe.overlays.get(image.id) is None)

        # 压平：文字层消失，页面尺寸保留
        flat_path = os.path.join(FIXTURES, 'overlay-flat.pdf')
        probe.flatten(flat_path, dpi=72)
        flat = pymupdf.open(flat_path)
        check('压平后文字层消失', not flat[0].get_text().strip(),
              repr(flat[0].get_text()[:40]))
        check('压平保留页面尺寸',
              abs(flat[0].rect.width - 595) < 1,
              str(flat[0].rect.width))
        flat.close()
        probe.dispose()

        # 主窗口的预览面板能画出覆盖层边框
        app.doc.add_image_overlay(0, (300, 300, 420, 380), path=image_path)
        app._show_page(app.current_page)
        app.root.update()
        check('预览画出覆盖层边框',
              len(app.preview.canvas.find_withtag('overlay')) > 0)

        # 回归：瀑布流每轮重画会清空选中框，已渲染页曾被跳过不重画，
        # 导致框一闪就没、_overlay_handles 变空、之后再也选不中。
        oid = list(app.doc.overlays)[-1].id
        app.preview.select_overlay(oid)
        app.root.update()
        check('重画前覆盖层可选中', oid in app.preview._overlay_handles)
        app.preview._render_flow()      # 模拟滚动/切页触发的重画
        app.root.update()
        check('重画后选中框仍在',
              oid in app.preview._overlay_handles,
              str(list(app.preview._overlay_handles)))
        check('重画后仍可命中覆盖层',
              app.preview._selected_overlay == oid)

        app._delete_overlay(list(app.doc.overlays)[-1].id)
        app.root.update()

    @step
    def s28_markup_bar():
        """标注栏：显示/隐藏、插入菜单简化、菜单随窗口移动。"""
        check('标注栏默认显示', app._markup_bar.winfo_ismapped())
        labels = []
        for child in app._markup_bar.winfo_children():
            labels.append(getattr(child, '_text', ''))
        for text in ('贴图', '截图', '水印', '页码', '标注列表', '压平交付'):
            check('标注栏有「{}」'.format(text), text in labels, str(labels))
        # 插入菜单不再放贴图/水印/页码
        insert_labels = [item.label for item in app._menu_insert()]
        check('插入菜单只保留插入文件',
              not any(k in label for label in insert_labels
                      for k in ('贴图', '水印', '页码')),
              str(insert_labels))
        # 隐藏 / 恢复
        app.toggle_markup_bar(); pump(app, 0.1)
        check('标注栏可隐藏', not app._markup_bar.winfo_ismapped())
        app.toggle_markup_bar(); pump(app, 0.1)
        check('标注栏可恢复', app._markup_bar.winfo_ismapped())
        # 菜单浮层随窗口移动
        button = app._menu_items['插入']
        app._open_top_menu(app._menu_insert, button)
        pump(app, 0.1)
        menu = app._menu_cache[app._menu_insert]
        before = (menu._win.winfo_rootx(), menu._win.winfo_rooty())
        origin = (app.root.winfo_rootx(), app.root.winfo_rooty())
        geometry = app.root.geometry()
        size = '{}x{}'.format(app.root.winfo_width(), app.root.winfo_height())
        app.root.geometry('{}+120+90'.format(size))
        pump(app, 0.2)
        moved = (menu._win.winfo_rootx() - before[0],
                 menu._win.winfo_rooty() - before[1])
        expected = (app.root.winfo_rootx() - origin[0],
                    app.root.winfo_rooty() - origin[1])
        check('菜单浮层跟随窗口移动', moved == expected,
              '{} vs {}'.format(moved, expected))
        menu.hide()
        app.root.geometry(geometry)
        pump(app, 0.1)
        # 标注列表：每条标注都要能单独删除，不只是"全部清空"
        app.doc.add_watermark(app.current_page, (60, 400, 400, 460), '单删测试')
        app.root.update()
        before_count = len(app.doc.overlays.for_page(app.current_page))
        app._show_overlay_list()
        pump(app, 0.05)
        delete_labels = [item.label for item in app._more_menu.items
                         if item.label.startswith('删除第')]
        check('标注列表有单项删除入口', bool(delete_labels), str(delete_labels))
        if delete_labels:
            item = next(i for i in app._more_menu.items
                        if i.label.startswith('删除第'))
            item.command()              # 直接删这一条
            app.root.update()
            check('单项删除只删一条',
                  len(app.doc.overlays.for_page(app.current_page))
                  == before_count - 1,
                  '{} -> {}'.format(before_count,
                                    len(app.doc.overlays.for_page(
                                        app.current_page))))
        app._more_menu.hide()

        # Ctrl+V 已绑定（不实际触发，避免依赖系统剪贴板内容）
        check('Ctrl+V 已绑定', bool(
            app.root.bind('<Control-v>') or app.root.bind('<Control-V>')))

    def stepper():
        if not steps:
            print('\n===== 结果 =====')
            failed = [r for r in RESULTS if not r[1]]
            print('通过 {}/{}'.format(len(RESULTS) - len(failed), len(RESULTS)))
            for name, _, detail in failed:
                print('  FAIL', name, detail)
            app.root.quit()
            return False
        fn = steps.pop(0)
        try:
            fn()
        except Exception as exc:
            import traceback
            traceback.print_exc()
            check('步骤异常: {}'.format(getattr(fn, '__name__', fn)), False,
                  str(exc))
        app.root.after(120, stepper)
        return False

    app.root.after(600, stepper)


def main():
    ensure_fixtures()          # 先备料：/tmp 里的文件可能被清理掉
    app = MainWindow()
    app.root.geometry('1280x800')
    app.root.update()
    app.open_file(PDF)
    app.root.update()
    app.root.after(300, lambda: (run(app), False)[-1])
    app.root.mainloop()
    failed = [r for r in RESULTS if not r[1]]
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())

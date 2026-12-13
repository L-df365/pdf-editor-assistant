"""DPI 缩放：高缩放下控件尺寸必须跟着字体变大。

回归背景：按钮高度曾写死封顶 18px，在 150% 缩放（Tk scaling=1.333）
下中文字体 ascent+descent 已达 22px，文字被压进更小的区域，出现
「字体堆叠压缩」。重命名与批量打印窗口按钮密集，是重灾区。
"""

import unittest

from gui import theme


class DpiScaleTests(unittest.TestCase):
    def setUp(self):
        self.original = theme._SCALING

    def tearDown(self):
        theme._SCALING = self.original

    def test_no_scaling_keeps_design_pixels(self):
        theme._SCALING = 1.0
        self.assertEqual(theme.px(26), 26)
        self.assertEqual(theme.px(18), 18)

    def test_scaling_expands_pixels(self):
        theme._SCALING = 4.0 / 3.0
        self.assertEqual(theme.px(18), 24)   # 18 * 1.333 = 24
        self.assertEqual(theme.px(26), 35)   # 26 * 1.333 = 35

    def test_button_cap_grows_with_dpi(self):
        """高缩放下按钮文字区封顶必须高于未缩放的 18px。"""
        theme._SCALING = 4.0 / 3.0
        cap = theme.px(18)
        self.assertGreater(cap, 18)
        # 22px 的中文字（ascent+descent）在封顶后仍能放下
        text_h = 16 + 6
        self.assertGreaterEqual(max(min(text_h, cap), theme.px(16)), text_h)

    def test_px_never_returns_zero(self):
        theme._SCALING = 0.01
        self.assertGreaterEqual(theme.px(1), 1)

    def test_window_geometry_scales(self):
        """窗口外框也要缩放，否则内容再大也会被挤进小窗裁字。"""
        class FakeWindow(object):
            def __init__(self):
                self.minimum = None
                self.geometry_value = None

            def minsize(self, width, height):
                self.minimum = (width, height)

            def geometry(self, value):
                self.geometry_value = value

        theme._SCALING = 4.0 / 3.0
        win = FakeWindow()
        theme.set_window_geometry(win, 1120, 720, 960, 560)
        self.assertEqual(win.geometry_value, '1493x960')
        self.assertEqual(win.minimum, (1280, 747))

    def test_paned_child_minsizes_follow_content(self):
        """分栏最小宽度按内容分配，右侧中文选项不再露出半截。"""
        class FakeChild(object):
            def __init__(self, width):
                self.width = width

            def winfo_reqwidth(self):
                return self.width

        class FakeParent(object):
            def __init__(self, children):
                self.children = children

            def nametowidget(self, name):
                return self.children[name]

        class FakePaned(object):
            def __init__(self, width, children):
                self.width = width
                self.children = children
                self.minsizes = {}
                self.sash = None

            def panes(self):
                return list(self.children)

            def winfo_width(self):
                return self.width

            def paneconfigure(self, name, minsize=None):
                self.minsizes[name] = minsize

            def sashpos(self, index, pos=None):
                self.sash = pos

        children = {'left': FakeChild(836), 'right': FakeChild(530)}
        paned = FakePaned(1493, children)
        theme.fit_paned_children(paned, FakeParent(children),
                                 first_child='left')
        self.assertEqual(paned.minsizes, {'left': 836, 'right': 530})
        self.assertEqual(paned.sash, 836)


if __name__ == '__main__':
    unittest.main()

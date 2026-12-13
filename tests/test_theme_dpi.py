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


if __name__ == '__main__':
    unittest.main()

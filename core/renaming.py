"""批量改名的纯逻辑（界面不依赖这层）。

和 ``split_sheet`` 一样，真正的「改成什么名字」都在这里：序号 / 模板 / 名单
都交给 :class:`core.naming.Namer`。这一层不依赖 tkinter 和 PyMuPDF，
可以单独测试「会不会覆盖文件」「同名文件怎么处理」。
"""

import os

from core import naming


class RenameEntry(object):
    """一条改名结果。"""

    __slots__ = ('source', 'target', 'stem', 'changed', 'note')

    def __init__(self, source, target, stem, changed, note=''):
        self.source = source
        self.target = target
        self.stem = stem
        self.changed = changed
        self.note = note

    @property
    def new_name(self):
        return os.path.basename(self.target) if self.target else ''


def _norm(path):
    return os.path.normcase(os.path.normpath(path))


def build_rename_plan(paths, template='', names=None, start=1, step=1,
                      digits=0, prefix='', suffix='', find='',
                      replace='', regex=False, case='keep'):
    """把一批文件映射到目标路径，保证不覆盖任何现存文件。

    返回的条目与输入顺序一致。``changed`` 为假表示目标名没有变化，
    此时调用方可以跳过；``note`` 里携带需要提示给用户的信息。

    - 目标名已被占用（且不是自身）时追加 `` (2)``、`` (3)``。
    - 纯粹想改成与自己同名（占位符没填）的也能识别为“未改动”。
    - ``names`` 提供表格名单（按顺序）；不足的部分继续走模板。
    """
    items = []
    seen = set()
    for raw in paths:
        path = os.path.abspath(os.path.expanduser(str(raw)))
        key = _norm(path)
        if not path or not os.path.isfile(path) or key in seen:
            continue
        seen.add(key)
        items.append(path)

    namer = naming.Namer(
        template=template or naming.DEFAULT_TEMPLATE,
        start=start, step=step, digits=digits,
        prefix=prefix, suffix=suffix, find=find, replace=replace,
        regex=regex, case=case, names=names)

    reserved = {_norm(source) for source in items}
    result = []
    for index, source in enumerate(items):
        base = os.path.basename(source)
        stem, ext = os.path.splitext(base)
        ext = ext  # 保留原扩展名，可能为空
        clean_ext = ext[1:] if ext.startswith('.') else ext
        produced = namer.stem_for(base, index, len(items),
                                  first_page=1, last_page=1, ext=clean_ext)
        target = os.path.join(os.path.dirname(source), produced + ext)

        if _norm(target) == _norm(source):
            result.append(RenameEntry(source, source, produced, False, 'unmodified'))
            reserved.add(_norm(target))
            continue

        serial = 1
        while _norm(target) in reserved or os.path.exists(target):
            serial += 1
            target = os.path.join(os.path.dirname(source),
                                  '{} ({}){}'.format(produced, serial, ext))
        reserved.add(_norm(target))
        note = 'conflict-renamed' if serial > 1 else ''
        result.append(RenameEntry(source, target, produced, True, note))
    return result


def apply_rename_plan(entries):
    """真正执行：按顺序改名，返回 ``(done, failures)``。

    ``failures`` 是 ``(source, error_text)`` 列表；同文件系统内的改名
    失败通常是目标被占用或被占用中的文件（等待处理），不会破坏原文件。
    """
    done = []
    failures = []
    for item in entries:
        if not item.changed:
            continue
        try:
            os.rename(item.source, item.target)
            done.append(item)
        except OSError as exc:
            failures.append((item.source, str(exc)))
    return done, failures

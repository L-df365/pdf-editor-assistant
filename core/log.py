"""本地运行日志。

只写 ``~/.config/pdf-editor-assistant/app.log``；日志本身写失败时静默降级，
绝不影响主功能。界面上的错误提示仍然照常显示，这里额外留一份可排查的记录。
"""

import datetime
import os

_CONFIG_HOME = (os.environ.get('XDG_CONFIG_HOME')
                or os.path.expanduser('~/.config'))
LOG_DIR = os.path.join(_CONFIG_HOME, 'pdf-editor-assistant')
LOG_PATH = os.path.join(LOG_DIR, 'app.log')
MAX_BYTES = 512 * 1024


def record(scope, message, exc=None):
    """追加一条日志，返回写入的文本。"""
    when = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    detail = ''
    if exc is not None:
        detail = ' | {}: {}'.format(type(exc).__name__, exc)
    line = '[{}] {} {}{}\n'.format(when, scope, message, detail)
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > MAX_BYTES:
            os.replace(LOG_PATH, LOG_PATH + '.1')
        with open(LOG_PATH, 'a', encoding='utf-8') as f:
            f.write(line)
    except OSError:
        pass
    return line.rstrip('\n')


def ensure_log():
    """确保日志文件存在，返回路径（给「查看运行日志」用）。"""
    if not os.path.exists(LOG_PATH):
        record('app', '日志已就绪')
    return LOG_PATH

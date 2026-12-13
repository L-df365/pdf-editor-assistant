import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager

from .base import ConversionBackend

WPS_LIB_DIRS = (
    os.environ.get('WPS_OFFICE_DIR', ''),
    '/opt/kingsoft/wps-office/office6',
    '/usr/lib/office6',
    '/opt/apps/cn.wps.wps-office/files/kingsoft/wps-office/office6',
)

CONVERT_TIMEOUT = 180

#: WPS 用户配置里控制"整合模式/多组件模式"的键。
#: pywpsrpc 上游明确说明整合模式的 RPC 有 BUG，
#: 非嵌入式调用必须切到多组件模式（prome_independ）。
COMPONENT_MODE_KEY = 'wpsoffice\\Application%20Settings\\AppComponentMode'
FUSION_MODE = 'prome_fushion'
INDEPENDENT_MODE = 'prome_independ'


def _wps_config_path(home=None):
    return os.path.join(home or os.path.expanduser('~'),
                        '.config', 'Kingsoft', 'Office.conf')


def _read_component_mode(config_path=None):
    """读取本机 WPS 的组件模式；返回 None 表示没配置。"""
    config_path = config_path or _wps_config_path()
    section = ''
    try:
        with open(config_path, encoding='utf-8', errors='surrogateescape') as f:
            for line in f:
                stripped = line.strip()
                if stripped.startswith('[') and stripped.endswith(']'):
                    section = stripped
                if (section == '[6.0]'
                        and line.startswith(COMPONENT_MODE_KEY + '=')):
                    return line.split('=', 1)[1].strip()
    except OSError:
        pass
    return None


def _write_component_mode(config_path, mode):
    """在指定配置里强制写入组件模式（不动原始配置）。"""
    try:
        with open(config_path, encoding='utf-8', errors='surrogateescape') as f:
            lines = f.readlines()
    except OSError:
        lines = []

    out = []
    replaced = False
    for line in lines:
        if line.startswith(COMPONENT_MODE_KEY + '='):
            out.append('{}={}\n'.format(COMPONENT_MODE_KEY, mode))
            replaced = True
        else:
            out.append(line)
    if not replaced:
        if not any(line.strip() == '[6.0]' for line in out):
            out.insert(0, '[6.0]\n')
        index = next(i for i, line in enumerate(out)
                     if line.strip() == '[6.0]')
        out.insert(index + 1, '{}={}\n'.format(COMPONENT_MODE_KEY, mode))

    os.makedirs(os.path.dirname(config_path), exist_ok=True)
    with open(config_path, 'w', encoding='utf-8', errors='surrogateescape') as f:
        f.writelines(out)


@contextmanager
def _independent_mode_home(env):
    """让 WPS 自动化进程以为自己运行在多组件模式。

    只在子进程的 HOME 上动手：复制用户现有的 WPS 配置到临时目录，
    把组件模式改成 prome_independ。用户桌面上正在用的 WPS 以及
    ~/.config/Kingsoft/Office.conf 都不会被修改。

    注意 pywpsrpc 装在真实 HOME 的 user site 里，换了 HOME 之后
    必须把该目录放回 PYTHONPATH，否则子进程导入不到 pywpsrpc。
    """
    if _read_component_mode() != FUSION_MODE:
        yield
        return

    temp_home = tempfile.mkdtemp(prefix='pdf_edit_wps_')
    try:
        source = os.path.join(os.path.expanduser('~'),
                              '.config', 'Kingsoft')
        target = os.path.join(temp_home, '.config', 'Kingsoft')
        if os.path.isdir(source):
            shutil.copytree(source, target, dirs_exist_ok=True,
                            copy_function=shutil.copy)
        else:
            os.makedirs(target, exist_ok=True)
        _write_component_mode(_wps_config_path(temp_home), INDEPENDENT_MODE)

        env['HOME'] = temp_home
        env['XDG_CONFIG_HOME'] = os.path.join(temp_home, '.config')
        spec = importlib.util.find_spec('pywpsrpc')
        if spec and spec.origin:
            user_site = os.path.dirname(os.path.dirname(spec.origin))
            env['PYTHONPATH'] = (user_site + os.pathsep + env['PYTHONPATH']
                                 if env.get('PYTHONPATH') else user_site)
        yield
    finally:
        shutil.rmtree(temp_home, ignore_errors=True)


@contextmanager
def _virtual_display(env):
    """开一个独立的 Xvfb 屏幕，WPS 窗口永远画不到用户桌面上。

    不用 xvfb-run：它要求 Xauthority 可写，在某些 HOME/临时目录权限
    组合下会直接失败；直接管理 Xvfb 更可控，也不需要认证文件。
    """
    xvfb = shutil.which('Xvfb')
    if not xvfb:
        raise RuntimeError('缺少 Xvfb（用于完全静默转换）')

    display = None
    for number in range(90, 200):
        if (not os.path.exists('/tmp/.X11-unix/X{}'.format(number))
                and not os.path.exists('/tmp/.X{}-lock'.format(number))):
            display = ':{}'.format(number)
            break
    if display is None:
        raise RuntimeError('找不到空闲的 Xvfb 显示号')

    server = subprocess.Popen(
        [xvfb, display, '-screen', '0', '1280x1024x24',
         '-nolisten', 'tcp'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        socket_path = '/tmp/.X11-unix/X{}'.format(display[1:])
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if os.path.exists(socket_path):
                break
            if server.poll() is not None:
                raise RuntimeError('Xvfb 启动失败（退出码 {}）'.format(
                    server.returncode))
            time.sleep(0.05)
        else:
            raise RuntimeError('Xvfb 启动超时')

        env['DISPLAY'] = display
        env.pop('WAYLAND_DISPLAY', None)
        env['QT_QPA_PLATFORM'] = 'xcb'
        yield
    finally:
        try:
            os.killpg(server.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def find_wps_lib_dir():
    for path in WPS_LIB_DIRS:
        if not path:
            continue
        if os.path.exists(os.path.join(path, 'librpcwpsapi_sysqt5.so')):
            return path
    return None


def _kill_wps_process(pidfile):
    """结束 worker 记录的 WPS 自动化进程（可能已被 init 收养）。"""
    try:
        with open(pidfile) as f:
            pid = int(f.read().strip())
    except (OSError, ValueError):
        return

    try:
        with open('/proc/{}/cmdline'.format(pid), 'rb') as f:
            cmdline = f.read().decode('utf-8', 'replace')
    except OSError:
        return
    if '-rpcserverport' not in cmdline:
        return

    try:
        pgid = os.getpgid(pid)
    except OSError:
        return

    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pgid, sig)
        except OSError:
            return
        for _ in range(20):
            if not os.path.exists('/proc/{}'.format(pid)):
                return
            time.sleep(0.1)


class PyWpsRpcBackend(ConversionBackend):
    """调用本机 WPS Office（pywpsrpc）静默转换为 PDF。

    转换在独立进程中完成，WPS 窗口始终隐藏（Visible = False），
    不会阻塞 Tk 主线程，也不会把窗口弹到用户面前。
    """

    name = 'wps'
    label = 'WPS 静默转换 (pywpsrpc)'

    SUPPORTED = {
        '.docx', '.doc', '.odt', '.rtf', '.txt',
        '.xlsx', '.xls', '.ods',
        '.pptx', '.ppt', '.odp',
    }

    def suite_installed(self):
        from .installer import is_wps_installed
        return is_wps_installed()

    def is_available(self):
        return (importlib.util.find_spec('pywpsrpc') is not None
                and find_wps_lib_dir() is not None
                and shutil.which('Xvfb') is not None)

    def unavailable_reason(self):
        if not self.suite_installed():
            return '未安装 WPS Office'
        if importlib.util.find_spec('pywpsrpc') is None:
            return '转换支持还没准备好（应用会自动补上）'
        if find_wps_lib_dir() is None:
            return '未找到 WPS Office 的 RPC 库（librpcwpsapi_sysqt5.so）'
        if shutil.which('Xvfb') is None:
            return '缺少 Xvfb（用于完全静默转换）'
        return '未知原因'

    def convert_to_pdf(self, input_path, output_dir=None):
        return self._convert(input_path, output_dir, 'pdf')

    def convert_to_docx(self, input_path, output_dir=None):
        """旧版 .doc → .docx（命名名单要读 Word 里的表格）。"""
        ext = os.path.splitext(input_path)[1].lower()
        if ext == '.docx':
            return input_path
        if ext not in ('.doc', '.rtf', '.odt'):
            raise RuntimeError('不能转成 docx：{}'.format(ext or '未知格式'))
        return self._convert(input_path, output_dir, 'docx')

    def _convert(self, input_path, output_dir, target):
        ext = os.path.splitext(input_path)[1].lower()
        if ext == '.pdf':
            return input_path

        if not self.is_available():
            raise RuntimeError(self.unavailable_reason())

        output_path = self.build_output_path(input_path, output_dir,
                                             ext='.' + target)
        worker = os.path.join(os.path.dirname(__file__), 'wps_worker.py')
        pidfile = output_path + '.wps.pid'
        try:
            os.remove(pidfile)
        except OSError:
            pass

        env = os.environ.copy()
        wps_dir = find_wps_lib_dir()
        if wps_dir:
            old_ld = env.get('LD_LIBRARY_PATH', '')
            env['LD_LIBRARY_PATH'] = (
                wps_dir + (os.pathsep + old_ld if old_ld else ''))

        cmd = [sys.executable, worker,
               os.path.abspath(input_path), output_path, pidfile, target]

        stdout = stderr = ''
        try:
            # 整合模式下 pywpsrpc 的 RPC 有上游 BUG：
            # 转换进程用隔离 HOME 临时切回多组件模式；
            # 同时始终使用独立 Xvfb，确保 WPS 窗口不出现在用户桌面。
            with _independent_mode_home(env), _virtual_display(env):
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    env=env,
                    start_new_session=True,
                )
                try:
                    stdout, stderr = proc.communicate(
                        timeout=CONVERT_TIMEOUT)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        pass
                    try:
                        proc.communicate(timeout=5)
                    except Exception:
                        pass
                    raise RuntimeError(
                        'WPS 转换超时（{} 秒）: {}'.format(
                            CONVERT_TIMEOUT, os.path.basename(input_path)))
        finally:
            _kill_wps_process(pidfile)
            try:
                os.remove(pidfile)
            except OSError:
                pass

        if proc.returncode != 0 or not os.path.exists(output_path):
            detail = (stderr or stdout or '').strip()
            if len(detail) > 2000:
                detail = '...' + detail[-2000:]
            raise RuntimeError(
                'WPS 转换失败: {}\n{}'.format(
                    os.path.basename(input_path), detail))

        return output_path

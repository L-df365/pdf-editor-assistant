import importlib.util
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time

from .base import ConversionBackend

WPS_LIB_DIRS = (
    os.environ.get('WPS_OFFICE_DIR', ''),
    '/opt/kingsoft/wps-office/office6',
    '/usr/lib/office6',
    '/opt/apps/cn.wps.wps-office/files/kingsoft/wps-office/office6',
)

CONVERT_TIMEOUT = 180


def _start_virtual_display(env):
    """开一个只给本次转换用的 Xvfb 屏幕，WPS 窗口不会出现在桌面。

    不用 xvfb-run：它在部分机器上会因为 Xauthority 权限直接失败。
    """
    xvfb = shutil.which('Xvfb')
    if not xvfb:
        return None

    for _ in range(50):
        number = random.randint(100, 999)
        if (not os.path.exists('/tmp/.X11-unix/X{}'.format(number))
                and not os.path.exists('/tmp/.X{}-lock'.format(number))):
            break
    else:
        raise RuntimeError('找不到空闲的 Xvfb 显示号')

    display = ':{}'.format(number)
    log = tempfile.NamedTemporaryFile(prefix='pdf_edit_xvfb_',
                                      suffix='.log', delete=False)
    log.close()
    log_file = open(log.name, 'wb')
    try:
        server = subprocess.Popen(
            [xvfb, display, '-screen', '0', '1280x1024x24',
             '-nolisten', 'tcp'],
            stdout=log_file, stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    finally:
        log_file.close()
    try:
        socket_path = '/tmp/.X11-unix/X{}'.format(number)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if os.path.exists(socket_path):
                env['DISPLAY'] = display
                env.pop('WAYLAND_DISPLAY', None)
                env.pop('XAUTHORITY', None)
                return server, log.name
            if server.poll() is not None:
                raise RuntimeError('Xvfb 启动失败')
            time.sleep(0.05)
        raise RuntimeError('Xvfb 启动超时')
    except Exception:
        _stop_virtual_display((server, log.name))
        raise


def _stop_virtual_display(info):
    if not info:
        return
    server, log_path = info
    try:
        os.killpg(server.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        server.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.remove(log_path)
    except OSError:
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

    def convert_to_pdfs(self, input_paths, output_dir=None):
        """批量转换：一次 Xvfb + 一个 worker 进程，复用 RPC 会话。

        返回与输入等长的列表，元素是 ``(输出路径或 None, 错误信息)``。
        PDF 直接透传（不启动 WPS），无需转换的类型走同一个 worker。
        """
        inputs = list(input_paths)
        results = [(None, '') for _ in inputs]
        jobs = []
        for index, input_path in enumerate(inputs):
            absolute = os.path.abspath(input_path)
            ext = os.path.splitext(absolute)[1].lower()
            if ext == '.pdf':
                results[index] = (absolute, '')
                continue
            output_path = self.build_output_path(absolute, output_dir,
                                                 ext='.pdf')
            jobs.append({'src': absolute, 'dst': output_path,
                         'index': index})

        if not jobs:
            return results

        if not self.is_available():
            raise RuntimeError(self.unavailable_reason())

        worker = os.path.join(os.path.dirname(__file__), 'wps_worker.py')
        jobs_file = os.path.join(tempfile.mkdtemp(prefix='pdf_edit_batch_'),
                                 'jobs.json')
        result_file = os.path.join(os.path.dirname(jobs_file), 'result.json')
        pidfile = os.path.join(os.path.dirname(jobs_file), 'wps.pid')
        payload = {'jobs': [{'src': job['src'], 'dst': job['dst']}
                            for job in jobs]}
        with open(jobs_file, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False)

        env = os.environ.copy()
        wps_dir = find_wps_lib_dir()
        if wps_dir:
            old_ld = env.get('LD_LIBRARY_PATH', '')
            env['LD_LIBRARY_PATH'] = (
                wps_dir + (os.pathsep + old_ld if old_ld else ''))

        cmd = [sys.executable, worker, '--batch', jobs_file, result_file,
               pidfile]
        display = None
        try:
            display = _start_virtual_display(env)
            proc = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, env=env, start_new_session=True)
            try:
                stdout, stderr = proc.communicate(timeout=CONVERT_TIMEOUT)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except OSError:
                    pass
                try:
                    proc.communicate(timeout=5)
                except Exception:
                    pass
                raise RuntimeError('WPS 批量转换超时（{} 秒）'.format(
                    CONVERT_TIMEOUT))

            report = {}
            if os.path.exists(result_file):
                try:
                    with open(result_file, encoding='utf-8') as f:
                        report = json.load(f)
                except (OSError, ValueError):
                    report = {}
            details = list(report.get('results', []))
            if len(details) < len(jobs):
                details += [{'ok': False, 'error': ''}] * (len(jobs) - len(details))
            for job, detail in zip(jobs, details):
                if detail.get('ok') and os.path.exists(job['dst']):
                    results[job['index']] = (job['dst'], '')
                else:
                    error = detail.get('error') or (stderr or stdout or '').strip()
                    results[job['index']] = (None, error[-2000:])
            return results
        finally:
            _kill_wps_process(pidfile)
            _stop_virtual_display(display)
            shutil.rmtree(os.path.dirname(jobs_file), ignore_errors=True)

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

        # WPS 是 GUI 程序。放进本次转换专用的 Xvfb 虚拟屏幕，
        # 启动动画和窗口只画在虚拟屏幕上，用户桌面不会闪现。
        display = _start_virtual_display(env)
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
                start_new_session=True,
            )
            try:
                stdout, stderr = proc.communicate(timeout=CONVERT_TIMEOUT)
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
            _stop_virtual_display(display)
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

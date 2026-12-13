"""WPS 静默转 PDF 的内部 worker。

该脚本由 PyWpsRpcBackend 以独立进程方式调用，保证 WPS/Qt 的生命周期
与 Tk 主程序隔离，并且全程不显示 WPS 窗口：

    python3 wps_worker.py <input> <output> [pidfile] [pdf|docx]

退出码：0 成功，1 转换失败，2 参数错误。
"""

import fcntl
import os
import shlex
import shutil
import sys
import tempfile
import traceback

WRITER_EXTS = {'.docx', '.doc', '.odt', '.rtf', '.txt'}
CALC_EXTS = {'.xlsx', '.xls', '.ods'}
IMPRESS_EXTS = {'.pptx', '.ppt', '.odp'}

# WPS 整合模式（prome_fushion）下 pywpsrpc 的非嵌入式 RPC 拿不到
# Application 对象（HRESULT=0x80000008）。规避办法是让“自动化进程”
# 单独看到一份多组件模式的配置；桌面上的 WPS 与用户真实配置不动。
_MODE_KEY = r'wpsoffice\Application%20Settings\AppComponentMode'
_FUSION = 'prome_fushion'
_INDEPENDENT = 'prome_independ'

_qapp = None


def _real_config_path():
    return os.path.join(os.path.expanduser('~'), '.config',
                        'Kingsoft', 'Office.conf')


def _read_component_mode():
    try:
        with open(_real_config_path(), encoding='utf-8',
                  errors='surrogateescape') as f:
            lines = f.readlines()
    except OSError:
        return None
    section = None
    for line in lines:
        stripped = line.strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            section = stripped[1:-1]
        elif section == '6.0' and line.startswith(_MODE_KEY + '='):
            return line.split('=', 1)[1].strip()
    return None


def _set_component_mode(path, mode):
    """只改 [6.0] 里的 AppComponentMode，不碰 AppComponentModeInstall。"""
    try:
        with open(path, encoding='utf-8', errors='surrogateescape') as f:
            lines = f.readlines()
    except OSError:
        lines = []

    section_line = None
    section = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith('[') and stripped.endswith(']'):
            section = stripped[1:-1]
            if section == '6.0':
                section_line = i
            continue
        if section == '6.0' and line.startswith(_MODE_KEY + '='):
            if line.split('=', 1)[1].strip() == mode:
                return
            lines[i] = _MODE_KEY + '=' + mode + '\n'
            break
    else:
        if section_line is None:
            lines.append('\n[6.0]\n')
            section_line = len(lines) - 1
        lines.insert(section_line + 1, _MODE_KEY + '=' + mode + '\n')

    with open(path, 'w', encoding='utf-8', errors='surrogateescape') as f:
        f.writelines(lines)


def _prepare_compat_env():
    """一次性准备转换专用配置与三个启动包装脚本，返回 bin 目录。

    只有 WPS 自动化子进程会看到这份 HOME；Python worker 自己的环境
    完全不变，也不需要每次转换复制配置。
    """
    base = os.path.join(os.path.expanduser('~'), '.cache',
                        'pdf-editor-assistant', 'wps-convert')
    home = os.path.join(base, 'home')
    bindir = os.path.join(base, 'bin')
    conf = os.path.join(home, '.config', 'Kingsoft', 'Office.conf')
    os.makedirs(base, exist_ok=True)

    with open(os.path.join(base, '.lock'), 'a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not os.path.exists(conf):
            staging = tempfile.mkdtemp(prefix='profile-', dir=base)
            source = os.path.join(os.path.expanduser('~'),
                                  '.config', 'Kingsoft')
            target = os.path.join(staging, '.config', 'Kingsoft')
            if os.path.isdir(source):
                shutil.copytree(source, target, dirs_exist_ok=True)
            else:
                os.makedirs(target, exist_ok=True)
            _set_component_mode(os.path.join(target, 'Office.conf'),
                                _INDEPENDENT)
            if os.path.exists(home):
                shutil.rmtree(home)
            os.rename(staging, home)
        else:
            # WPS 可能把专用配置写回整合模式，每次转换前廉价校正一次。
            _set_component_mode(conf, _INDEPENDENT)

        os.makedirs(bindir, exist_ok=True)
        for name in ('wps', 'et', 'wpp'):
            wrapper = os.path.join(bindir, name)
            exe = shutil.which(name) or os.path.join('/usr/bin', name)
            content = ('#!/bin/bash\n'
                       'export HOME={}\n'
                       'exec {} "$@"\n').format(shlex.quote(home),
                                                shlex.quote(exe))
            try:
                with open(wrapper, encoding='utf-8') as f:
                    if f.read() == content:
                        continue
            except OSError:
                pass
            with open(wrapper, 'w', encoding='utf-8') as f:
                f.write(content)
            os.chmod(wrapper, 0o755)

    return bindir


def _apply_compat_path(rpc, component):
    """整合模式下把自动化进程指向专用配置；其他模式保持原样。"""
    if _read_component_mode() != _FUSION:
        return
    try:
        wrapper = os.path.join(_prepare_compat_env(), component)
        if os.path.exists(wrapper):
            rpc.setProcessPath(wrapper)
    except Exception as exc:
        sys.stderr.write('WPS 兼容模式设置失败: {}\n'.format(exc))


def _silence_writer(app, wpsapi):
    for attr, value in (
            ('Visible', False),
            ('DisplayAlerts', int(wpsapi.WdAlertLevel.wdAlertsNone)),
    ):
        try:
            setattr(app, attr, value)
        except Exception:
            pass


def _silence_calc(app):
    for attr, value in (('Visible', False), ('DisplayAlerts', False)):
        try:
            setattr(app, attr, value)
        except Exception:
            pass


def _silence_impress(app, wppapi):
    for attr, value in (
            ('Visible', int(wppapi.MsoTriState.msoFalse)),
            ('DisplayAlerts', int(wppapi.PpAlertLevel.ppAlertsNone)),
    ):
        try:
            setattr(app, attr, value)
        except Exception:
            pass


def _check(hr, action):
    if hr != 0:
        raise RuntimeError('{} 失败，HRESULT={}'.format(action, hex(hr & 0xFFFFFFFF)))


def _save_process_pid(rpc, pidfile):
    if not pidfile:
        return
    try:
        hr, pid = rpc.getProcessPid()
        if hr == 0 and pid:
            with open(pidfile, 'w') as f:
                f.write(str(pid))
    except Exception:
        pass


def _convert_writer(src, dst, pidfile, target='pdf'):
    from pywpsrpc.rpcwpsapi import createWpsRpcInstance, wpsapi

    hr, rpc = createWpsRpcInstance()
    _check(hr, 'createWpsRpcInstance')
    _apply_compat_path(rpc, 'wps')
    hr, app = rpc.getWpsApplication()
    _check(hr, 'getWpsApplication')
    _save_process_pid(rpc, pidfile)

    doc = None
    try:
        _silence_writer(app, wpsapi)
        hr, doc = app.Documents.Open(
            src,
            ConfirmConversions=False,
            ReadOnly=True,
            AddToRecentFiles=False,
            Visible=False,
        )
        _check(hr, 'Documents.Open')
        if target == 'docx':
            file_format = int(wpsapi.WdSaveFormat.wdFormatXMLDocument)
        else:
            file_format = int(wpsapi.WdExportFormat.wdExportFormatPDF)
        hr = doc.SaveAs(dst, FileFormat=file_format)
        _check(hr, 'Document.SaveAs({})'.format(target.upper()))
    finally:
        if doc is not None:
            try:
                doc.Close(
                    SaveChanges=int(wpsapi.WdSaveOptions.wdDoNotSaveChanges))
            except Exception:
                pass
        try:
            app.Quit()
        except Exception:
            pass


def _convert_calc(src, dst, pidfile):
    from pywpsrpc.rpcetapi import createEtRpcInstance, etapi

    hr, rpc = createEtRpcInstance()
    _check(hr, 'createEtRpcInstance')
    _apply_compat_path(rpc, 'et')
    hr, app = rpc.getEtApplication()
    _check(hr, 'getEtApplication')
    _save_process_pid(rpc, pidfile)

    book = None
    try:
        _silence_calc(app)
        hr, book = app.Workbooks.Open(
            src,
            ReadOnly=True,
            AddToMru=False,
        )
        _check(hr, 'Workbooks.Open')
        hr = book.ExportAsFixedFormat(
            etapi.XlFixedFormatType.xlTypePDF, dst)
        _check(hr, 'Workbook.ExportAsFixedFormat(PDF)')
    finally:
        if book is not None:
            try:
                book.Close()
            except Exception:
                pass
        try:
            app.Quit()
        except Exception:
            pass


def _convert_impress(src, dst, pidfile):
    from pywpsrpc.rpcwppapi import createWppRpcInstance, wppapi

    hr, rpc = createWppRpcInstance()
    _check(hr, 'createWppRpcInstance')
    _apply_compat_path(rpc, 'wpp')
    hr, app = rpc.getWppApplication()
    _check(hr, 'getWppApplication')
    _save_process_pid(rpc, pidfile)

    pres = None
    try:
        _silence_impress(app, wppapi)
        hr, pres = app.Presentations.Open(
            src,
            ReadOnly=int(wppapi.MsoTriState.msoTrue),
            WithWindow=int(wppapi.MsoTriState.msoFalse),
        )
        _check(hr, 'Presentations.Open')
        hr = pres.ExportAsFixedFormat(
            dst, wppapi.PpFixedFormatType.ppFixedFormatTypePDF)
        _check(hr, 'Presentation.ExportAsFixedFormat(PDF)')
    finally:
        if pres is not None:
            try:
                pres.Close()
            except Exception:
                pass
        try:
            app.Quit()
        except Exception:
            pass


def main(argv=None):
    global _qapp

    argv = list(sys.argv if argv is None else argv)
    if len(argv) not in (3, 4, 5):
        sys.stderr.write(
            'usage: wps_worker.py <input> <output> [pidfile] [pdf|docx]\n')
        return 2

    src = os.path.abspath(argv[1])
    dst = os.path.abspath(argv[2])
    target = 'pdf'
    pidfile = None
    if len(argv) >= 4:
        if argv[3] in ('pdf', 'docx'):
            target = argv[3]
        else:
            pidfile = os.path.abspath(argv[3])
    if len(argv) == 5:
        target = argv[4]
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.exists(dst):
        os.remove(dst)

    ext = os.path.splitext(src)[1].lower()
    try:
        if ext not in WRITER_EXTS | CALC_EXTS | IMPRESS_EXTS:
            raise RuntimeError('WPS 后端不支持的文件类型: {}'.format(ext))

        from pywpsrpc.common import QtApp
        _qapp = QtApp([argv[0]])

        if target != 'pdf' and ext not in WRITER_EXTS:
            raise RuntimeError(
                '只有 Word 文档能另存为 {}: {}'.format(target, ext))
        if ext in WRITER_EXTS:
            _convert_writer(src, dst, pidfile, target)
        elif ext in CALC_EXTS:
            _convert_calc(src, dst, pidfile)
        else:
            _convert_impress(src, dst, pidfile)

        if not os.path.exists(dst) or os.path.getsize(dst) == 0:
            raise RuntimeError('WPS 未生成文件: {}'.format(dst))
    except Exception as exc:
        traceback.print_exc()
        sys.stderr.write('WPS 转换失败: {}\n'.format(exc))
        return 1

    return 0


if __name__ == '__main__':
    sys.exit(main())

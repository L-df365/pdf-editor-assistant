#!/bin/bash
# 构建 Debian/麒麟 .deb 安装包。
#
# 不需要 debhelper —— 直接用 dpkg-deb，任何装了 dpkg-deb 的麒麟/Ubuntu
# 机器都能构建。产物是一个 Architecture: all 的本体包：
#
#   - 程序代码 / 启动器 / 3 个 desktop（主入口 + 批量打印 + 批量重命名）
#     安装时会绑定为 PDF 默认打开方式，卸载时自动恢复原关联
#   - vendor/*.whl    核心运行依赖（PyMuPDF/Pillow/...，随构建机架构）
#   - wheels/*.whl    可选 WPS 桥接插件（pywpsrpc，运行时按架构挑选安装）
#
# 用法：
#   ./build-deb.sh                  # 用 /usr/bin/python3 抓当前架构依赖
#   PYTHON=/usr/bin/python3 ./build-deb.sh
#   PIP_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple ./build-deb.sh
#   SKIP_DOWNLOAD=1 ./build-deb.sh  # 复用上次下载的 vendor wheel（离线重建）
#
# 产物：dist/pdf-editor-assistant_<版本>_all.deb

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON="${PYTHON:-/usr/bin/python3}"
PIP_INDEX="${PIP_INDEX:-https://pypi.tuna.tsinghua.edu.cn/simple}"
VERSION="$(grep -m1 '^## v' CHANGELOG.md | sed -E 's/^## v([0-9.]+).*/\1/' || echo 0.0.0)"
PKG="pdf-editor-assistant"
STAGE="$SCRIPT_DIR/deb-build/stage"
DEBIAN_DIR="$STAGE/DEBIAN"
OUT="$SCRIPT_DIR/dist"
APP_DIR="$STAGE/usr/share/pdf-editor-assistant"
BIN_DIR="$STAGE/usr/bin"
APPS_DIR="$STAGE/usr/share/applications"
DOC_DIR="$STAGE/usr/share/doc/$PKG"

command -v dpkg-deb >/dev/null 2>&1 || { echo "需要 dpkg-deb"; exit 1; }
command -v "$PYTHON" >/dev/null 2>&1 || { echo "找不到解释器：$PYTHON"; exit 1; }

echo "=========================================="
echo "  构建 .deb：$PKG $VERSION (all)"
echo "=========================================="

# --- 准备干净暂存目录 -------------------------------------------------------
"$PYTHON" - "$STAGE" <<'PY'
import os, shutil, sys
stage = sys.argv[1]
if os.path.isdir(stage):
    shutil.rmtree(stage)
for d in ('DEBIAN', 'usr/share/pdf-editor-assistant/vendor',
          'usr/share/pdf-editor-assistant/wheels', 'usr/bin',
          'usr/share/applications', 'usr/share/doc/pdf-editor-assistant'):
    os.makedirs(os.path.join(stage, d), exist_ok=True)
PY

# --- 1. 控制文件与 maintainer scripts ---------------------------------------
cp debian/control "$DEBIAN_DIR/control"
cp debian/postinst "$DEBIAN_DIR/postinst"
cp debian/prerm "$DEBIAN_DIR/prerm"
cp debian/postrm "$DEBIAN_DIR/postrm"
chmod 755 "$DEBIAN_DIR/postinst" "$DEBIAN_DIR/prerm" "$DEBIAN_DIR/postrm"

# 用 CHANGELOG 里的版本覆盖 control（避免两处版本漂移）
sed -i "s/^Version: .*/Version: $VERSION/" "$DEBIAN_DIR/control"

# --- 2. 程序代码 ------------------------------------------------------------
cp main.py requirements.txt requirements-wps.txt README.md README_CN.md \
   CHANGELOG.md AGENTS.md LICENSE "$APP_DIR/"
cp -r core gui "$APP_DIR/"
# 随包的 pywpsrpc 预编译 wheel（可选插件，运行时按架构挑选）
cp wheels/*.whl "$APP_DIR/wheels/" 2>/dev/null || true

# 清掉 __pycache__，别把开发机缓存打进包
"$PYTHON" - "$APP_DIR" <<'PY'
import os, shutil, sys
root = sys.argv[1]
for base, dirs, files in os.walk(root):
    for d in list(dirs):
        if d == '__pycache__':
            shutil.rmtree(os.path.join(base, d), ignore_errors=True)
            dirs.remove(d)
PY

# --- 3. 下载核心依赖 wheel（架构相关，随构建机架构）------------------------
if [ "${SKIP_DOWNLOAD:-0}" != "1" ]; then
    echo "[1/4] 下载运行依赖 wheel（架构：$(uname -m)）..."
    "$PYTHON" -m pip download --only-binary=:all: --dest "$APP_DIR/vendor" \
        -r requirements.txt -i "$PIP_INDEX" 2>&1 \
        | grep -v -E 'InsecureRequestWarning|warnings.warn' || true
else
    echo "[1/4] 跳过下载，复用现有 vendor/（如已清理会失败）"
fi
wheel_count=$(ls -1 "$APP_DIR"/vendor/*.whl 2>/dev/null | wc -l)
if [ "$wheel_count" -eq 0 ]; then
    echo "错误：vendor/ 里没有 wheel，无法继续。去掉 SKIP_DOWNLOAD 重试。"
    exit 1
fi
echo "  已备齐 $wheel_count 个依赖 wheel"

# --- 4. 启动器 / desktop / 文档 ---------------------------------------------
echo "[2/4] 安装启动器与桌面项..."
install -m 755 debian/pdf-editor "$BIN_DIR/pdf-editor"
install -m 644 debian/pdf-editor-assistant.desktop \
    "$APPS_DIR/pdf-editor-assistant.desktop"
# 两个独立工具入口：批量打印 / 批量重命名（与旧安装保持一致）
install -m 644 debian/pdf-print.desktop "$APPS_DIR/pdf-print.desktop"
install -m 644 debian/pdf-rename.desktop "$APPS_DIR/pdf-rename.desktop"
install -m 644 debian/copyright "$DOC_DIR/copyright"
# Debian 约定 changelog 为 .gz；用 Python 压缩，避开部分环境对 gzip 的限制
install -m 644 debian/changelog "$DOC_DIR/changelog"
"$PYTHON" - "$DOC_DIR/changelog" <<'PY'
import gzip, os, sys
path = sys.argv[1]
with open(path, 'rb') as f:
    data = f.read()
with gzip.open(path + '.gz', 'wb') as f:
    f.write(data)
os.remove(path)
PY

# --- 5. 打包 ----------------------------------------------------------------
echo "[3/4] 组装目录树..."
mkdir -p "$OUT"
DEB="$OUT/${PKG}_${VERSION}_all.deb"
dpkg-deb --build --root-owner-group "$STAGE" "$DEB"

echo "[4/4] 校验..."
dpkg-deb -I "$DEB" | sed -n '1,20p'
echo "---"
dpkg-deb -c "$DEB" | grep -E 'DEBIAN/(postinst|control)|wheels/|vendor/|\.desktop|usr/bin/pdf-editor' | head -20

# 清理暂存
"$PYTHON" -c "import shutil,sys;shutil.rmtree(sys.argv[1],ignore_errors=True)" "$STAGE"

echo ""
echo "完成：$DEB"
echo "体积：$(du -h "$DEB" | cut -f1)"
echo "校验安装：sudo dpkg -i $DEB"

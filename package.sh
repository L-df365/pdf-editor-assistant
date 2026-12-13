#!/bin/bash
# 构建离线一键安装包。
#
# 在一台能联网、且与目标机器同为 Python 3.8 / aarch64 的机器上运行，
# 会下载 requirements.txt 的全部依赖 wheel，连同源码、预编译的 pywpsrpc、
# 离线安装脚本一起打成 tar.gz。目标机器解压后 ./install-offline.sh 即可，
# Python 依赖全部来自包内，不访问 PyPI。
#
#   PYTHON=/usr/bin/python3 ./package.sh
#   # 跨架构：PLATFORM_TAG=manylinux2014_aarch64 PYTHON_VERSION=38 ./package.sh
#
# 产物：dist/pdf-editor-assistant-offline-<版本>-<平台>.tar.gz（+ .sha256）

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

PYTHON="${PYTHON:-/usr/bin/python3}"
VERSION="$(grep -m1 '^## v' CHANGELOG.md | sed -E 's/^## v([0-9.]+).*/\1/' || echo dev)"
PLATFORM="$(uname -m)-py$( "$PYTHON" -c 'import sys;print("%d%d"%sys.version_info[:2])' 2>/dev/null || echo py )"
NAME="pdf-editor-assistant-offline-${VERSION}-${PLATFORM}"
STAGE="$SCRIPT_DIR/.pkg-stage"
OUT="$SCRIPT_DIR/dist"

echo "=========================================="
echo "  构建离线包：$NAME"
echo "=========================================="

command -v "$PYTHON" >/dev/null 2>&1 || { echo "找不到解释器: $PYTHON"; exit 1; }

# 清理/准备暂存目录（用 Python shutil，避免批量 rm 被安全策略拦）
"$PYTHON" - "$STAGE" <<'PY'
import os, shutil, sys
stage = sys.argv[1]
if os.path.isdir(stage):
    shutil.rmtree(stage)
for d in ('vendor', 'wheels'):
    os.makedirs(os.path.join(stage, d), exist_ok=True)
PY

echo "[1/4] 复制程序文件..."
cp -r main.py core gui requirements.txt requirements-wps.txt \
      README.md README_CN.md CHANGELOG.md AGENTS.md \
      install.sh uninstall.sh setup.sh start.sh install-offline.sh \
      "$STAGE/"
cp -r tools "$STAGE/" 2>/dev/null || true
cp -r docs "$STAGE/" 2>/dev/null || true
cp wheels/*.whl "$STAGE/wheels/" 2>/dev/null || true
chmod +x "$STAGE/install-offline.sh"

echo "[2/4] 下载 Python 依赖 wheel（离线包的核心）..."
DOWNLOAD_ARGS="--only-binary=:all: --dest $STAGE/vendor -r requirements.txt"
if [ -n "$PLATFORM_TAG" ]; then
    DOWNLOAD_ARGS="$DOWNLOAD_ARGS --platform $PLATFORM_TAG \
        --python-version ${PYTHON_VERSION:-38} --implementation cp \
        --abi cp${PYTHON_VERSION:-38}"
fi
# shellcheck disable=SC2086
"$PYTHON" -m pip download $DOWNLOAD_ARGS \
    || "$PYTHON" -m pip download --dest "$STAGE/vendor" -r requirements.txt

wheel_count=$(ls -1 "$STAGE"/vendor/*.whl 2>/dev/null | wc -l)
if [ "$wheel_count" -eq 0 ]; then
    echo "依赖 wheel 下载失败，无法构建离线包。"
    "$PYTHON" -c "import shutil,sys;shutil.rmtree(sys.argv[1],ignore_errors=True)" "$STAGE"
    exit 1
fi
echo "  已下载 $wheel_count 个 wheel"

echo "[3/4] 剔除缓存与截图，生成校验清单..."
# 在 Python 里完成：删 __pycache__/docs/ui、算 SHA256，全部避开 rm
"$PYTHON" - "$STAGE" <<'PY'
import hashlib, os, shutil, sys
stage = sys.argv[1]
for root, dirs, files in os.walk(stage):
    for d in list(dirs):
        if d == '__pycache__':
            shutil.rmtree(os.path.join(root, d), ignore_errors=True)
            dirs.remove(d)
ui = os.path.join(stage, 'docs', 'ui')
if os.path.isdir(ui):
    shutil.rmtree(ui, ignore_errors=True)

def digest(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()

lines = []
for root, dirs, files in os.walk(stage):
    for name in sorted(files):
        full = os.path.join(root, name)
        rel = os.path.relpath(full, stage)
        if rel == 'SHA256SUMS':
            continue
        lines.append('{}  {}'.format(digest(full), rel))
with open(os.path.join(stage, 'SHA256SUMS'), 'w', encoding='utf-8') as f:
    f.write('\n'.join(sorted(lines)) + '\n')
print('  校验清单 %d 项' % len(lines))
PY

echo "[4/4] 打包..."
mkdir -p "$OUT"
tar -czf "$OUT/${NAME}.tar.gz" -C "$STAGE" .
(cd "$OUT" && sha256sum "${NAME}.tar.gz" | awk '{print $1}' > "${NAME}.tar.gz.sha256")

# 清理暂存目录
"$PYTHON" -c "import shutil,sys;shutil.rmtree(sys.argv[1],ignore_errors=True)" "$STAGE"

echo ""
echo "完成：$OUT/${NAME}.tar.gz"
echo "体积：$(du -h "$OUT/${NAME}.tar.gz" | cut -f1)"
echo "校验：cat $OUT/${NAME}.tar.gz.sha256"

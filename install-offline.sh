#!/bin/bash
# 离线安装：从当前目录（离线包解压后的目录）安装，不访问 PyPI。
#
#   tar -xzf pdf-editor-assistant-offline-*.tar.gz
#   cd pdf-editor-assistant-offline-*
#   ./install-offline.sh
#
# 系统依赖（python3/tk/xvfb/cups/poppler/ghostscript）通过本机包管理器安装，
# 这一步需要系统软件源；Python 依赖与 pywpsrpc 全部来自包内，不联网。

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
INSTALL_DIR="/opt/pdf-editor-assistant"

if [ "$(id -u)" -eq 0 ]; then
    TARGET_USER="${SUDO_USER:-$USER}"
    TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
    SUDO=""
else
    TARGET_USER="$USER"; TARGET_HOME="$HOME"; SUDO="sudo"
fi

run_as_user() {
    if [ "$(id -u)" -eq 0 ]; then
        sudo -u "$TARGET_USER" env HOME="$TARGET_HOME" "$@"
    else
        "$@"
    fi
}

echo "=========================================="
echo "  PDF 内嵌编辑助手 - 离线安装"
echo "=========================================="

if [ -f SHA256SUMS ]; then
    echo -e "${YELLOW}[校验] 检查文件完整性...${NC}"
    if sha256sum -c SHA256SUMS >/dev/null 2>&1; then
        echo -e "${GREEN}  完整性校验通过${NC}"
    else
        echo -e "${RED}  文件校验失败，安装包可能损坏，请重新下载。${NC}"
        exit 1
    fi
fi

# Python：优先 /usr/bin/python3（与包内 wheel 的 ABI 一致）
PYTHON="${PYTHON:-/usr/bin/python3}"
command -v "$PYTHON" >/dev/null 2>&1 || PYTHON="python3"

echo -e "${YELLOW}[1/4] 安装系统依赖（需要系统软件源）...${NC}"
if command -v apt-get &>/dev/null; then
    $SUDO apt-get update -qq
    $SUDO apt-get install -y -qq python3 python3-tk python3-pip \
        xdg-utils desktop-file-utils xvfb python3-cups poppler-utils ghostscript
elif command -v dnf &>/dev/null; then
    $SUDO dnf install -y python3 python3-tkinter python3-pip xdg-utils \
        desktop-file-utils xorg-x11-server-Xvfb python3-cups poppler-utils ghostscript
elif command -v pacman &>/dev/null; then
    $SUDO pacman -S --noconfirm python tk python-pip xdg-utils \
        desktop-file-utils xorg-server-xvfb libcups poppler ghostscript
else
    echo -e "${YELLOW}  未识别包管理器，跳过（请确保已装 python3-tk/xvfb/cups）${NC}"
fi

echo -e "${YELLOW}[2/4] 从包内安装 Python 依赖（不联网）...${NC}"
if [ -d vendor ] && ls vendor/*.whl >/dev/null 2>&1; then
    PIP_ARGS="--no-index --find-links=vendor -r requirements.txt"
    if ! run_as_user "$PYTHON" -m pip install --user $PIP_ARGS 2>/dev/null; then
        run_as_user "$PYTHON" -m pip install --user --break-system-packages \
            $PIP_ARGS 2>/dev/null \
        || run_as_user "$PYTHON" -m pip install --target "$INSTALL_DIR/_vendor" \
            --no-index --find-links=vendor -r requirements.txt
    fi
    echo -e "${GREEN}  Python 依赖已从包内装好${NC}"
else
    echo -e "${RED}  包内缺少 vendor/ 依赖，无法离线安装。${NC}"
    exit 1
fi

echo -e "${YELLOW}[3/4] 安装 WPS 转换支持（包内预编译 wheel）...${NC}"
if ls wheels/*.whl >/dev/null 2>&1; then
    (cd "$SCRIPT_DIR" && run_as_user "$PYTHON" - <<'PYEOF'
import glob, os, sys
sys.path.insert(0, os.getcwd())
from core.backends import installer
wheels = glob.glob(os.path.join('wheels', '*.whl'))
if not wheels:
    print('  无预编译包')
else:
    print(installer.prepare_bridge('wps', log=print))
PYEOF
    ) || echo -e "${YELLOW}  WPS 桥接准备跳过（不影响主程序）${NC}"
fi

echo -e "${YELLOW}[4/4] 安装程序与快捷方式...${NC}"
$SUDO mkdir -p "$INSTALL_DIR"
$SUDO cp -r main.py core gui requirements.txt README.md README_CN.md \
    AGENTS.md "$INSTALL_DIR/"
[ -d vendor ] && $SUDO cp -r vendor "$INSTALL_DIR/" || true
[ -d wheels ] && $SUDO cp -r wheels "$INSTALL_DIR/" || true
$SUDO chmod -R a+rX "$INSTALL_DIR"

$SUDO tee /usr/local/bin/pdf-editor >/dev/null << EOF
#!/bin/bash
cd "$INSTALL_DIR" || exit 1
exec ${PYTHON} main.py "\$@"
EOF
$SUDO chmod +x /usr/local/bin/pdf-editor

DESKTOP_FILE="$(mktemp)"
cat > "$DESKTOP_FILE" << EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=PDF 内嵌编辑助手
Name[zh_CN]=PDF 内嵌编辑助手
Comment=打开PDF，在任意位置插入Word/图片并实时预览
Exec=/usr/local/bin/pdf-editor %U
TryExec=/usr/local/bin/pdf-editor
Icon=application-pdf
Terminal=false
Categories=Office;
MimeType=application/pdf;
StartupNotify=true
EOF
$SUDO install -m 644 "$DESKTOP_FILE" /usr/share/applications/pdf-editor.desktop
mkdir -p "$TARGET_HOME/.local/share/applications"
install -m 644 "$DESKTOP_FILE" "$TARGET_HOME/.local/share/applications/pdf-editor.desktop"
rm -f "$DESKTOP_FILE"
$SUDO update-desktop-database /usr/share/applications/ 2>/dev/null || true
run_as_user update-desktop-database "$TARGET_HOME/.local/share/applications/" 2>/dev/null || true
run_as_user xdg-mime default pdf-editor.desktop application/pdf 2>/dev/null || true

echo ""
echo "=========================================="
echo -e "${GREEN}  离线安装完成${NC}"
echo "=========================================="
echo "  启动：开始菜单搜索「PDF 内嵌编辑助手」或 pdf-editor 文件.pdf"

#!/usr/bin/env bash
# CachyOS / Arch Linux installer for All In One Xiaomi Tool (AIO Xiaomi Tool)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_SRC="$SCRIPT_DIR/AIOXiaomiTool"
INSTALL_DIR="$HOME/.local/share/xiaomi-recovery-to-fastboot-app"
BIN_LINK="$HOME/.local/bin/xiaomi-recovery-to-fastboot"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
APP_DIR="$HOME/.local/share/applications"

echo "=================================================================="
echo "  All In One Xiaomi Tool (AIO Xiaomi Tool) — CachyOS / Linux Installer"
echo "=================================================================="

if [ ! -f "$BIN_SRC" ]; then
    echo "[ERROR] Standalone binary '$BIN_SRC' not found next to this script."
    exit 1
fi

chmod +x "$BIN_SRC"
mkdir -p "$INSTALL_DIR" "$HOME/.local/bin" "$ICON_DIR" "$APP_DIR"

echo "[1/3] Installing standalone binary into $INSTALL_DIR..."
cp -f "$BIN_SRC" "$INSTALL_DIR/AIOXiaomiTool"
chmod +x "$INSTALL_DIR/AIOXiaomiTool"
ln -sf "$INSTALL_DIR/AIOXiaomiTool" "$BIN_LINK"

echo "[2/3] Installing desktop icon and application menu entry..."
if [ -f "$SCRIPT_DIR/xiaomi-recovery-to-fastboot.svg" ]; then
    cp -f "$SCRIPT_DIR/xiaomi-recovery-to-fastboot.svg" "$ICON_DIR/xiaomi-recovery-to-fastboot.svg"
fi
cat > "$APP_DIR/xiaomi-recovery-to-fastboot.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=All In One Xiaomi Tool
GenericName=AIO Xiaomi Tool
Comment=Convert Xiaomi Recovery ROMs to Fastboot, Direct Flash, ADB Debloat, Scrcpy & Vendor Boot No-AVB
Exec=$INSTALL_DIR/AIOXiaomiTool
Icon=$ICON_DIR/xiaomi-recovery-to-fastboot.svg
Terminal=false
Categories=Utility;Development;System;
Keywords=xiaomi;miui;hyperos;fastboot;adb;rom;scrcpy;debloat;
StartupWMClass=xiaomi-recovery-to-fastboot
EOF
chmod 644 "$APP_DIR/xiaomi-recovery-to-fastboot.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" 2>/dev/null || true
command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 --noincremental 2>/dev/null || true

echo "[3/3] Checking CachyOS / Arch USB permissions (android-udev)..."
if command -v pacman >/dev/null 2>&1; then
    missing_pkgs=()
    pacman -Qi android-udev >/dev/null 2>&1 || missing_pkgs+=(android-udev)
    pacman -Qi xcb-util-cursor >/dev/null 2>&1 || missing_pkgs+=(xcb-util-cursor)
    if [ "${#missing_pkgs[@]}" -gt 0 ]; then
        echo ""
        echo "[INFO] Recommended CachyOS/Arch packages for USB ADB/Fastboot & Qt6: ${missing_pkgs[*]}"
        read -r -p "Install them now with sudo pacman -S --needed? [Y/n]: " ans
        if [[ ! "${ans,,}" =~ ^n ]]; then
            sudo pacman -S --needed "${missing_pkgs[@]}"
            sudo udevadm control --reload-rules && sudo udevadm trigger || true
        fi
    else
        echo "[OK] android-udev and xcb-util-cursor are already installed."
    fi
fi

echo ""
echo "[OK] Installed! Launch from your CachyOS application menu or run:"
echo "     $INSTALL_DIR/AIOXiaomiTool"
echo "     (Make sure ~/.local/bin is in PATH to run 'xiaomi-recovery-to-fastboot')"

#!/bin/bash
# 安裝 MDView（Linux 版）到目前使用者，不需 sudo：~/.local/share/mdview、~/.local/bin/mdview、選單捷徑與圖示、.md 預設程式
# 用法：install.sh [--deps] [--no-default]
#   --deps        先用 apt／dnf／pacman 安裝相依套件（GTK3、WebKitGTK、pandoc，會用 sudo）
#   --no-default  不把 .md 預設開啟程式改成 MDView（自動更新時用）
set -euo pipefail
cd "$(dirname "$0")"
DEPS=0; SETDEF=1
for a in "$@"; do case $a in --deps) DEPS=1;; --no-default) SETDEF=0;; *) echo "未知參數 $a"; exit 1;; esac; done
# 從原始碼目錄（linux/）執行時 Resources 在上一層；從發行套件執行時在同一層
RES=Resources; [ -d "$RES" ] || RES=../Resources
[ -f "$RES/viewer.html" ] || { echo "找不到 Resources/viewer.html"; exit 1; }

if [ $DEPS = 1 ]; then
  if command -v apt-get >/dev/null; then
    WK=gir1.2-webkit2-4.1; apt-cache show $WK >/dev/null 2>&1 || WK=gir1.2-webkit2-4.0
    sudo apt-get install -y python3-gi gir1.2-gtk-3.0 $WK pandoc
  elif command -v dnf >/dev/null; then sudo dnf install -y python3-gobject gtk3 webkit2gtk4.1 pandoc
  elif command -v pacman >/dev/null; then sudo pacman -S --needed --noconfirm python-gobject gtk3 webkit2gtk-4.1 pandoc
  else echo "!! 不認得的套件管理程式，請自行安裝 python3-gi、GTK3、WebKitGTK（webkit2 4.1 或 4.0）"; fi
fi
python3 - <<'PY' || { echo "!! 缺少相依套件，請執行：$0 --deps（或 sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1）"; exit 1; }
import gi
gi.require_version("Gtk", "3.0")
try: gi.require_version("WebKit2", "4.1")
except ValueError: gi.require_version("WebKit2", "4.0")
from gi.repository import Gtk, WebKit2
PY

DATA=${XDG_DATA_HOME:-$HOME/.local/share}
DEST=$DATA/mdview
rm -rf "$DEST.new"; mkdir -p "$DEST.new"
cp mdview.py "$DEST.new/"; cp -R "$RES" "$DEST.new/Resources"; rm -f "$DEST.new/Resources/AppIcon.icns"
rm -rf "$DEST"; mv "$DEST.new" "$DEST"
mkdir -p "$HOME/.local/bin"
cat > "$HOME/.local/bin/mdview" <<SH
#!/bin/sh
exec python3 "$DEST/mdview.py" "\$@"
SH
chmod +x "$HOME/.local/bin/mdview" "$DEST/mdview.py"
for n in 64 128 256 512; do
  install -Dm644 icons/mdview-$n.png "$DATA/icons/hicolor/${n}x$n/apps/com.butyshop.mdview.png"
done
install -Dm644 /dev/stdin "$DATA/applications/com.butyshop.mdview.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=MDView
GenericName=Markdown 閱讀器
Comment=輕量的 Markdown 閱讀器，可切換所見即所得編輯
Exec=$HOME/.local/bin/mdview %F
Icon=com.butyshop.mdview
Terminal=false
Categories=Office;Viewer;TextTools;Utility;
MimeType=text/markdown;text/x-markdown;
StartupNotify=true
StartupWMClass=mdview
DBusActivatable=false
DESK
update-desktop-database "$DATA/applications" >/dev/null 2>&1 || true
gtk-update-icon-cache -q -t "$DATA/icons/hicolor" >/dev/null 2>&1 || true
if [ $SETDEF = 1 ] && command -v xdg-mime >/dev/null; then
  xdg-mime default com.butyshop.mdview.desktop text/markdown text/x-markdown && echo "已把 .md 預設開啟程式設為 MDView"
fi
echo "installed $DEST（MDView $(python3 "$DEST/mdview.py" --version | cut -d' ' -f2)）on $(hostname)"
case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) echo "提示：~/.local/bin 不在 PATH，可從應用程式選單開啟 MDView，或執行 $HOME/.local/bin/mdview";; esac

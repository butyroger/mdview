#!/bin/bash
# 打包 Linux 版：build/mdview-<版本>-linux.tar.gz（內含 mdview.py、Resources、圖示、install.sh）
set -euo pipefail
cd "$(dirname "$0")"
VER=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' mdview.py)
OUT=../build; STAGE=$(mktemp -d); D=$STAGE/mdview-$VER-linux
mkdir -p "$D" "$OUT"
cp mdview.py install.sh README.md "$D/"; cp -R icons "$D/"; cp -R ../Resources "$D/Resources"; rm -f "$D/Resources/AppIcon.icns"
cp ../LICENSE "$D/"
COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata -C "$STAGE" --exclude .DS_Store -czf "$OUT/mdview-$VER-linux.tar.gz" "mdview-$VER-linux"
rm -rf "$STAGE"
echo "built $OUT/mdview-$VER-linux.tar.gz"

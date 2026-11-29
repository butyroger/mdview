#!/bin/bash
# 打包後經 SSH 部署到 Linux 桌機：./deploy.sh [host ...]；不帶參數時讀 deploy-hosts.txt（一行一個 SSH host，不進版控）
set -uo pipefail
cd "$(dirname "$0")"
./build.sh >/dev/null || exit 1
VER=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' mdview.py); TGZ=../build/mdview-$VER-linux.tar.gz
HOSTS=${*:-$(grep -v "^#" deploy-hosts.txt 2>/dev/null)}
[ -n "$HOSTS" ] || { echo "用法：./deploy.sh host1 host2 …，或建立 linux/deploy-hosts.txt"; exit 1; }
for h in $HOSTS; do
  echo "== $h"
  scp -q "$TGZ" "$h:/tmp/mdview-linux.tar.gz" &&
  ssh "$h" "set -e; d=\$(mktemp -d); tar -xzf /tmp/mdview-linux.tar.gz -C \$d; bash \$d/*/install.sh; rm -rf \$d /tmp/mdview-linux.tar.gz" || echo "!! $h 失敗"
done

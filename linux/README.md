# MDView（Linux 版）

與 macOS 版同一套介面（共用 `../Resources` 的 viewer.html／editor.js／KaTeX），外殼改用 Python＋GTK 3＋WebKitGTK。

## 安裝

```bash
tar -xzf mdview-x.x-linux.tar.gz && cd mdview-x.x-linux
./install.sh --deps   # 第一次：用 apt／dnf／pacman 裝 GTK、WebKitGTK、pandoc（會要 sudo）
./install.sh          # 之後更新只要這行
```

裝到目前使用者（不需 sudo）：`~/.local/share/mdview/`、指令 `~/.local/bin/mdview`、應用程式選單捷徑，並把 `.md` 預設開啟程式設為 MDView（`--no-default` 可略過）。

需求：Python 3.8+、python3-gi、GTK 3、WebKitGTK（`gir1.2-webkit2-4.1`，舊系統 4.0 也可）。Debian 12/13、Ubuntu 22.04+、Linux Mint 21+ 都有。DOCX 匯出用 pandoc（沒有時改用 LibreOffice）。

## 功能（與 macOS 版相同）

- 外部連結交給系統預設瀏覽器；相對路徑 `.md` 連結在 MDView 開新視窗；其他本機檔用預設程式開
- 檔案存檔後自動重新整理並保留捲動位置
- 目錄側欄、Ctrl+F 頁內搜尋（支援中文輸入法選字）、主題（跟隨系統／淺色／深色）、匯出 PDF／HTML／Word、列印
- Ctrl+E 所見即所得編輯、Ctrl+S 存回原檔（沒改到的區塊原文保留）、LaTeX 公式
- 自動檢查更新：每天最多查一次 GitHub 最新 Release，可一鍵下載安裝

## 快捷鍵

macOS 的 ⌘ 換成 Ctrl；目錄側欄改 F9、說明 F1 或 Ctrl+/、重新載入 F5 或 Ctrl+R、在檔案管理員中顯示 Ctrl+Shift+R、用文字編輯器開啟 Ctrl+Alt+E。

## 與 macOS 版的差異

- 沒有 Quick Look 外掛（GNOME Sushi／Nemo 預覽是另一套機制）
- DOCX 由 pandoc 從 Markdown 轉（公式會變成 Word 方程式），macOS 版是 textutil 從 HTML 轉
- 若虛擬機或舊顯卡畫面全黑，用 `MDVIEW_NO_GPU=1 mdview 檔案.md` 關掉硬體加速

## 開發

```bash
python3 linux/mdview.py README.md   # 直接從原始碼跑（讀 ../Resources）
linux/build.sh                       # 打包 build/mdview-<版本>-linux.tar.gz
linux/deploy.sh host1 host2          # 打包後經 SSH 裝到其他 Linux 桌機（或讀 linux/deploy-hosts.txt）
```

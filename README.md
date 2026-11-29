# MDView

輕量的 Markdown 閱讀器：macOS 版（Swift＋WKWebView，附 Quick Look 預覽外掛）與 Linux 版（Python＋GTK 3＋WebKitGTK，見 [linux/](linux/README.md)），兩版共用 `Resources/` 的介面與編輯器。

- 外部連結交給系統預設瀏覽器開啟；相對路徑的 `.md` 連結在 MDView 內開新視窗
- 檔案存檔後自動重新整理並保留捲動位置
- 工具列：開啟、目錄側欄、PDF、匯出（PDF／HTML／DOCX）、主題（跟隨系統／淺色／深色）、快捷鍵說明
- ⌘F 頁內搜尋（支援注音選字）
- ⌘E 所見即所得編輯：格式工具列、行首 Markdown 快捷（# - 1. > [ ]）、⌘S 存回原檔；沒改到的區塊原文保留，只重寫有改的段落
- LaTeX 數學公式（KaTeX 本機渲染，離線可用）：`$…$`、`\(…\)` 行內，`$$…$$`、`\[…\]`、```` ```math ```` 區塊；編輯模式點公式可改原始碼並即時預覽，工具列「∑ 公式」插入，直接打 `$…$` 自動轉換
- Finder 空白鍵預覽：樣式、主題與 App 一致，連結可點
- 自動檢查更新：啟動時每天最多檢查一次 GitHub 最新版，有新版會詢問是否下載（MDView 選單「檢查更新…」可手動檢查，「自動檢查更新」可關閉）

## 下載安裝

到 [Releases](https://github.com/butyroger/mdview/releases) 下載 DMG，把 MDView 拖進「應用程式」。程式未經 Apple 公證，第一次開啟要到「系統設定 → 隱私權與安全性」按「強制打開」，或執行 `xattr -dr com.apple.quarantine /Applications/MDView.app`。開啟一次後會自動設定 Quick Look 預覽與連結中繼。

## Linux

到 Releases 下載 `mdview-x.x-linux.tar.gz`，解開後執行 `./install.sh --deps`（第一次會用 sudo 裝 GTK／WebKitGTK／pandoc），之後更新只要 `./install.sh` 或在程式內「檢查更新…」一鍵安裝。詳見 [linux/README.md](linux/README.md)。

## 從原始碼建置

```bash
./build.sh               # 編譯通用版（arm64＋x86_64，macOS 12+）並安裝到本機 ~/Applications
./build.sh --no-install  # 只編譯到 build/MDView.app
./deploy.sh [host ...]   # 編譯後經 SSH 部署到其他 Mac（不帶參數時讀 deploy-hosts.txt）
./release.sh 1.1         # 打包 DMG＋Linux tar.gz 並發布到 GitHub Releases
```

`install.sh` 會：安裝 App、註冊並啟用 Quick Look 外掛、停用並移除舊的 MD Viewer／QLMarkdown、建立連結中繼 LaunchAgent、把 `.md` 預設開啟程式設為 MDView。

## 為什麼要連結中繼

Quick Look 外掛在沙盒裡既不能直接開啟其他程式（缺 Apple 私有 entitlement），也不能連網。預覽裡點連結時，外掛透過 XPC mach 服務 `com.butyshop.mdview.linkhelper` 請 LaunchAgent 啟動的 `MDView --link-helper` 代為開啟（只接受 http／https／mailto／file）。

## 第三方元件

- [markdown-it](https://github.com/markdown-it/markdown-it) 13.0.2（MIT）
- [markdown-it-task-lists](https://github.com/revin/markdown-it-task-lists) 2.1.1（ISC）
- [turndown](https://github.com/mixmark-io/turndown) 7.2.0＋turndown-plugin-gfm 1.0.2（MIT）
- [KaTeX](https://katex.org) 0.19.1（MIT，含 woff2 字型）

## 授權

MIT，見 [LICENSE](LICENSE)。

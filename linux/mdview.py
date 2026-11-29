#!/usr/bin/env python3
# MDView（Linux 版）：輕量 Markdown 閱讀器（可切換所見即所得編輯）。GTK 3 + WebKitGTK，與 macOS 版共用 Resources/（viewer.html、editor.js…）。
# 外部連結交給系統預設瀏覽器，.md 連結在本程式內開啟，檔案變更自動重新整理。
import gettext
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
try:
    gi.require_version("WebKit2", "4.1")
except ValueError:
    gi.require_version("WebKit2", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2  # noqa: E402

VERSION = "1.4"
APP_ID = "com.butyshop.mdview"
REPO = "butyroger/mdview"
HERE = os.path.dirname(os.path.realpath(__file__))
RES = next(p for p in (os.path.join(HERE, "Resources"), os.path.join(HERE, "..", "Resources")) if os.path.isdir(p))
VIEWER = os.path.realpath(os.path.join(RES, "viewer.html"))
VIEWER_URI = GLib.filename_to_uri(VIEWER, None)
MD_EXT = (".md", ".markdown", ".mdown")
CONF_DIR = os.path.join(GLib.get_user_config_dir(), "mdview")
CONF = os.path.join(CONF_DIR, "settings.json")
THEMES = ["auto", "light", "dark"]
THEME_LABEL = {"auto": "跟隨系統", "light": "淺色", "dark": "深色"}
THEME_ICON = {"auto": "weather-few-clouds-symbolic", "light": "weather-clear-symbolic", "dark": "weather-clear-night-symbolic"}

# 頁面載入前：告訴 editor.js 這是 Linux（快捷鍵用 Ctrl）；載入後：說明面板與提示文字改成 Linux 用語，並提供主題切換
JS_START = "window.MDVIEW_LINUX = true;"
JS_END = r"""
(function () {
  const keyMap = { '⌘': 'Ctrl', '⇧': 'Shift', '⌥': 'Alt', '⌃': 'Ctrl', '↩': 'Enter' };
  const order = ['Ctrl', 'Alt', 'Shift'];
  document.querySelectorAll('#help .row > span:last-child').forEach(sp => {
    const label = sp.previousElementSibling ? sp.previousElementSibling.textContent : '';
    if (label.indexOf('目錄') >= 0) { sp.innerHTML = '<kbd>F9</kbd>'; return; }
    // 每組按鍵（以「／」或「或」分隔）各自換成 Ctrl / Alt / Shift 的 Linux 順序
    const parts = sp.innerHTML.split(/( ／ | 或 )/);
    sp.innerHTML = parts.map(p => {
      if (/^( ／ | 或 )$/.test(p) || p.indexOf('<kbd>') < 0) return p;
      const keys = Array.from(p.matchAll(/<kbd>(.*?)<\/kbd>/g)).map(m => keyMap[m[1]] || m[1]);
      keys.sort((a, b) => (order.indexOf(a) < 0 ? 9 : order.indexOf(a)) - (order.indexOf(b) < 0 ? 9 : order.indexOf(b)));
      return keys.map(k => '<kbd>' + k + '</kbd>').join('');
    }).join('');
  });
  const swap = { '在 Finder 中顯示': '在檔案管理員中顯示', '用文字編輯開啟': '用文字編輯器開啟', '交給 Chrome 開啟': '交給預設瀏覽器開啟' };
  document.querySelectorAll('#help .row > span:first-child, #help .row > span:last-child').forEach(sp => { if (swap[sp.textContent]) sp.textContent = swap[sp.textContent]; });
  const tip = s => s.replace(/⇧⌘/g, 'Ctrl+Shift+').replace(/⌘/g, 'Ctrl+').replace(/⇧↩/g, 'Shift+Enter').replace(/↩/g, 'Enter');
  document.querySelectorAll('[title]').forEach(el => { el.title = tip(el.title); });
  document.querySelectorAll('#mathbox .hint').forEach(el => { el.textContent = tip(el.textContent); });
  // 主題：把 viewer.html 裡 @media (prefers-color-scheme:dark) 的規則強制打開／關閉（匯出 HTML 用的是原始碼，不受影響）
  window.mdviewSetDark = function (dark) {
    for (const sh of document.styleSheets) {
      let rules; try { rules = sh.cssRules; } catch (e) { continue; }
      for (const r of rules) {
        if (r.media && (r.__mdviewDark || /prefers-color-scheme:\s*dark/.test(r.media.mediaText))) {
          r.__mdviewDark = true; r.media.mediaText = dark ? 'all' : 'not all';
        }
      }
    }
    document.documentElement.style.colorScheme = dark ? 'dark' : 'light';
  };
})();
"""


# ---------- 設定 ----------
class Settings:
    def __init__(self):
        self.d = {}
        try:
            with open(CONF, encoding="utf-8") as f:
                self.d = json.load(f)
        except (OSError, ValueError):
            pass

    def get(self, k, default=None):
        return self.d.get(k, default)

    def set(self, k, v):
        self.d[k] = v
        os.makedirs(CONF_DIR, exist_ok=True)
        tmp = CONF + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, CONF)


S = Settings()


def mtime(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def launch_uri(uri):
    """交給桌面預設程式開啟（瀏覽器、PDF 閱讀器…）"""
    try:
        Gio.AppInfo.launch_default_for_uri(uri, None)
    except GLib.Error:
        subprocess.Popen(["xdg-open", uri], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def reveal(path):
    """在檔案管理員中顯示並選取檔案（Nautilus／Nemo／Dolphin／Caja 都支援 FileManager1；不支援時開資料夾）"""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        bus.call_sync("org.freedesktop.FileManager1", "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1",
                      "ShowItems", GLib.Variant("(ass)", ([GLib.filename_to_uri(path, None)], "")),
                      None, Gio.DBusCallFlags.NONE, 3000, None)
    except GLib.Error:
        launch_uri(GLib.filename_to_uri(os.path.dirname(path), None))


def alert(parent, title, text="", buttons=(("好", Gtk.ResponseType.OK),), kind=Gtk.MessageType.INFO):
    """模態對話框，回傳按下的 response id"""
    d = Gtk.MessageDialog(transient_for=parent, modal=True, message_type=kind, text=title)
    if text:
        d.format_secondary_text(text)
    for label, rid in buttons:
        d.add_button(label, rid)
    d.set_default_response(buttons[0][1])
    r = d.run()
    d.destroy()
    return r


def ask_save_path(parent, md_path, ext, title):
    dlg = Gtk.FileChooserNative.new(title, parent, Gtk.FileChooserAction.SAVE, "儲存", "取消")
    dlg.set_do_overwrite_confirmation(True)
    dlg.set_current_folder(os.path.dirname(md_path))
    dlg.set_current_name(os.path.splitext(os.path.basename(md_path))[0] + "." + ext)
    f = Gtk.FileFilter()
    f.set_name(ext.upper())
    f.add_pattern("*." + ext)
    dlg.add_filter(f)
    ok = dlg.run() == Gtk.ResponseType.ACCEPT
    path = dlg.get_filename() if ok else None
    dlg.destroy()
    if path and not path.lower().endswith("." + ext):
        path += "." + ext
    return path


def js_string(r):
    """WebKit JS 執行結果 → Python 字串（相容 WebKit2 4.0／4.1 的新舊 API）"""
    v = r.get_js_value() if hasattr(r, "get_js_value") else r
    if v is None or v.is_null() or v.is_undefined():
        return None
    return v.to_string()


# ---------- 視窗 ----------
class ViewerWindow(Gtk.ApplicationWindow):
    def __init__(self, app, path):
        super().__init__(application=app)
        self.app = app
        self.path = path
        self.ready = False
        self.editing = False
        self.dirty = False
        self.sidebar = bool(S.get("sidebar", False))
        self.last_mtime = None
        self.zoom = 1.0
        self.set_default_size(*S.get("windowSize", [980, 820]))
        self.set_icon_name(APP_ID)

        ucm = WebKit2.UserContentManager()
        ucm.add_script(WebKit2.UserScript(JS_START, WebKit2.UserContentInjectedFrames.TOP_FRAME,
                                          WebKit2.UserScriptInjectionTime.START, None, None))
        ucm.add_script(WebKit2.UserScript(JS_END, WebKit2.UserContentInjectedFrames.TOP_FRAME,
                                          WebKit2.UserScriptInjectionTime.END, None, None))
        ucm.connect("script-message-received::mdview", self.on_message)
        ucm.register_script_message_handler("mdview")
        self.web = WebKit2.WebView.new_with_user_content_manager(ucm)
        st = self.web.get_settings()
        st.set_allow_file_access_from_file_urls(True)
        st.set_allow_universal_access_from_file_urls(True)
        st.set_enable_developer_extras(bool(os.environ.get("MDVIEW_DEBUG")))
        st.set_enable_back_forward_navigation_gestures(False)
        self.web.connect("load-changed", self.on_load)
        self.web.connect("decide-policy", self.on_policy)
        self.web.connect("create", self.on_create)
        self.web.connect("context-menu", self.on_context_menu)
        self.add(self.web)

        self.build_header()
        self.add_actions()
        self.update_title()
        self.connect("delete-event", self.on_delete)
        self.connect("configure-event", self.on_configure)
        self.connect("destroy", self.on_destroy)
        self.web.load_uri(VIEWER_URI)
        self.timer = GLib.timeout_add(1000, self.reload_if_changed)
        self.show_all()

    # ----- 標題列 -----
    def build_header(self):
        hb = Gtk.HeaderBar(show_close_button=True)
        self.hb = hb

        def btn(label, icon, action, tip):
            b = Gtk.Button(label=label, action_name=action, tooltip_text=tip)
            b.set_image(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.BUTTON))
            b.set_always_show_image(True)
            return b

        hb.pack_start(btn("開啟", "document-open-symbolic", "app.open", "開啟檔案（Ctrl+O）"))
        hb.pack_start(btn("目錄", "view-list-symbolic", "win.sidebar", "顯示／隱藏目錄（F9）"))
        self.edit_btn = btn("編輯", "document-edit-symbolic", "win.edit", "切換編輯模式（Ctrl+E）")
        hb.pack_start(self.edit_btn)

        menu = Gtk.MenuButton(tooltip_text="選單")
        menu.set_image(Gtk.Image.new_from_icon_name("open-menu-symbolic", Gtk.IconSize.BUTTON))
        menu.set_menu_model(self.app.main_menu)
        hb.pack_end(menu)
        hb.pack_end(btn("說明", "help-about-symbolic", "win.help", "快捷鍵說明（Ctrl+/）"))
        self.theme_btn = btn("主題", THEME_ICON[self.app.theme], "app.theme", "")
        hb.pack_end(self.theme_btn)
        exp = Gtk.MenuButton(tooltip_text="匯出 PDF／HTML／Word")
        box = Gtk.Box(spacing=4)
        box.add(Gtk.Image.new_from_icon_name("document-send-symbolic", Gtk.IconSize.BUTTON))
        box.add(Gtk.Label(label="匯出"))
        exp.add(box)
        m = Gio.Menu()
        m.append("匯出 PDF…", "win.export-pdf")
        m.append("匯出 HTML…", "win.export-html")
        m.append("匯出 Word（DOCX）…", "win.export-docx")
        exp.set_menu_model(m)
        hb.pack_end(exp)
        hb.pack_end(btn("PDF", "x-office-document-symbolic", "win.export-pdf", "匯出 PDF（Ctrl+Shift+E）"))
        self.set_titlebar(hb)
        self.update_theme_button()

    def update_theme_button(self):
        t = self.app.theme
        self.theme_btn.set_image(Gtk.Image.new_from_icon_name(THEME_ICON[t], Gtk.IconSize.BUTTON))
        self.theme_btn.set_tooltip_text("切換主題（目前：%s，Ctrl+Shift+T）" % THEME_LABEL[t])

    def update_title(self):
        name = os.path.basename(self.path)
        self.hb.set_title(("● " if self.dirty else "") + name)
        self.hb.set_subtitle(os.path.dirname(self.path).replace(os.path.expanduser("~"), "~", 1))
        self.set_title(("● " if self.dirty else "") + name + " — MDView")

    def add_actions(self):
        acts = {
            "sidebar": self.toggle_sidebar, "edit": lambda: self.set_editing(not self.editing), "save": self.save,
            "help": lambda: self.js("toggleHelp()"), "find": lambda: self.js("showFind()"),
            "find-next": lambda: self.js("step(1)"), "find-prev": lambda: self.js("step(-1)"),
            "reload": lambda: self.render(True), "zoom-in": lambda: self.set_zoom(self.zoom + 0.1),
            "zoom-out": lambda: self.set_zoom(self.zoom - 0.1), "zoom-reset": lambda: self.set_zoom(1),
            "export-pdf": self.export_pdf, "export-html": self.export_html, "export-docx": self.export_docx,
            "print": self.print_doc, "reveal": lambda: reveal(self.path), "text-editor": self.open_in_text_editor,
            "close": self.close,
        }
        for name, fn in acts.items():
            a = Gio.SimpleAction.new(name, None)
            a.connect("activate", lambda _a, _p, fn=fn: fn())
            self.add_action(a)

    # ----- WebKit -----
    def js(self, script, done=None):
        cb = (lambda w, res, _d: done(self.js_finish(res))) if done else None
        if hasattr(self.web, "evaluate_javascript"):
            self.web.evaluate_javascript(script, -1, None, None, None, cb, None)
        else:
            self.web.run_javascript(script, None, cb, None)

    def js_finish(self, res):
        try:
            if hasattr(self.web, "evaluate_javascript_finish"):
                return js_string(self.web.evaluate_javascript_finish(res))
            return js_string(self.web.run_javascript_finish(res))
        except GLib.Error as e:
            print("JS 錯誤：", e.message, file=sys.stderr)
            return None

    def on_load(self, web, ev):
        if ev == WebKit2.LoadEvent.FINISHED and not self.ready:
            self.ready = True
            self.apply_dark()
            self.render(False)
            self.js("toggleSidebar(%s)" % json.dumps(self.sidebar))

    def apply_dark(self, force=None):
        dark = self.app.is_dark() if force is None else force
        self.js("window.mdviewSetDark && mdviewSetDark(%s)" % json.dumps(dark))

    def on_message(self, ucm, r):
        msg = js_string(r)
        if msg == "closeSidebar":
            self.sidebar = False
            S.set("sidebar", False)
            self.js("toggleSidebar(false)")
        elif msg == "dirty":
            self.set_dirty(True)
        elif msg == "clean":
            self.set_dirty(False)
        elif msg in ("undo", "redo"):
            self.web.execute_editing_command(msg.capitalize())

    def set_dirty(self, v):
        if self.dirty != v:
            self.dirty = v
            self.update_title()

    def render(self, keep_scroll):
        self.last_mtime = mtime(self.path)
        try:
            with open(self.path, "rb") as f:
                text = f.read().decode("utf-8", errors="replace")
        except OSError:
            text = "# 無法讀取檔案\n\n`%s`" % self.path
        base = GLib.filename_to_uri(os.path.dirname(self.path) + "/", None)
        self.js("(function(a){render(a[0], %s, a[1]);})(%s)" % (json.dumps(keep_scroll), json.dumps([text, base])))

    def reload_if_changed(self):
        if self.ready and not self.dirty:
            m = mtime(self.path)
            if m is not None and m != self.last_mtime:
                self.render(True)
        return True

    def on_policy(self, web, decision, dtype):
        if dtype == WebKit2.PolicyDecisionType.RESPONSE:
            return False
        nav = decision.get_navigation_action()
        uri = nav.get_request().get_uri()
        if dtype == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            if uri == VIEWER_URI or uri.startswith(VIEWER_URI + "#"):
                return False
            # 不是使用者點的（內嵌 iframe、腳本）照常載入；點連結、拖檔進來、右鍵「開啟連結」才攔下來分流
            if nav.get_navigation_type() != WebKit2.NavigationType.LINK_CLICKED and not nav.is_user_gesture():
                return False
        decision.ignore()
        if dtype == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
            self.route_link(uri)
        return True

    def on_create(self, web, action):
        self.route_link(action.get_request().get_uri())
        return None

    def on_context_menu(self, web, menu, event, hit):
        # 拿掉會把頁面導走的項目（上一頁、重新載入、在新視窗開連結等），其餘保留
        drop = {WebKit2.ContextMenuAction.GO_BACK, WebKit2.ContextMenuAction.GO_FORWARD, WebKit2.ContextMenuAction.STOP,
                WebKit2.ContextMenuAction.RELOAD, WebKit2.ContextMenuAction.OPEN_LINK_IN_NEW_WINDOW,
                WebKit2.ContextMenuAction.OPEN_IMAGE_IN_NEW_WINDOW, WebKit2.ContextMenuAction.DOWNLOAD_LINK_TO_DISK,
                WebKit2.ContextMenuAction.DOWNLOAD_IMAGE_TO_DISK}
        for it in list(menu.get_items()):
            if it.get_stock_action() in drop:
                menu.remove(it)
        return False

    def route_link(self, uri):
        if not uri or uri.startswith("about:"):
            return
        if uri.startswith("file:"):
            base, _, frag = uri.partition("#")
            try:
                path = GLib.filename_from_uri(base)[0]
            except GLib.Error:
                return
            here = os.path.realpath(self.path)
            # 同一份文件內的錨點（#標題）：base 指向資料夾，所以 "#x" 會變成 資料夾/#x
            if frag and (os.path.realpath(path) == here or os.path.realpath(path) == os.path.dirname(here)):
                self.js("location.hash = %s" % json.dumps("#" + GLib.uri_unescape_string(frag, None)))
            elif path.lower().endswith(MD_EXT):
                self.app.open_path(path)
            elif os.path.exists(path):
                launch_uri(GLib.filename_to_uri(path, None))
            else:
                alert(self, "找不到檔案", path, kind=Gtk.MessageType.WARNING)
        else:
            launch_uri(uri)

    # ----- 目錄、縮放、主題 -----
    def toggle_sidebar(self):
        self.sidebar = not self.sidebar
        S.set("sidebar", self.sidebar)
        self.js("toggleSidebar(%s)" % json.dumps(self.sidebar))

    def set_zoom(self, z):
        self.zoom = 1.0 if z == 1 else min(max(z, 0.5), 3)
        self.web.set_zoom_level(self.zoom)

    # ----- 編輯 -----
    def set_editing(self, on):
        # 按「完成」離開編輯模式時自動存檔
        if not on and self.dirty:
            self.save(lambda ok: ok and self.set_editing(False))
            return
        self.editing = on
        self.js("setEditing(%s)" % json.dumps(on))
        if on:
            self.web.grab_focus()
        self.edit_btn.set_label("完成" if on else "編輯")
        self.edit_btn.set_image(Gtk.Image.new_from_icon_name("object-select-symbolic" if on else "document-edit-symbolic", Gtk.IconSize.BUTTON))

    def save(self, done=None):
        """把編輯結果轉回 Markdown 寫回原檔；done(True) 表示已存（或本來就沒改）"""
        done = done or (lambda ok: None)
        if not self.dirty:
            return done(True)
        m = mtime(self.path)
        if m is not None and self.last_mtime is not None and m != self.last_mtime:
            r = alert(self, "「%s」已被其他程式修改" % os.path.basename(self.path), "儲存會覆蓋外部的修改。",
                      (("覆蓋", Gtk.ResponseType.YES), ("取消", Gtk.ResponseType.CANCEL)), Gtk.MessageType.WARNING)
            if r != Gtk.ResponseType.YES:
                return done(False)

        def got(text):
            if text is None:
                alert(self, "無法取得編輯內容", kind=Gtk.MessageType.ERROR)
                return done(False)
            try:
                real = os.path.realpath(self.path)
                fd, tmp = tempfile.mkstemp(dir=os.path.dirname(real), prefix=".mdview-")
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                    f.write(text)
                try:
                    os.chmod(tmp, os.stat(real).st_mode & 0o7777)
                except OSError:
                    pass
                os.replace(tmp, real)
                self.last_mtime = mtime(self.path)
                self.set_dirty(False)
                done(True)
            except OSError as e:
                self.js("setDirty(true)")
                alert(self, "儲存失敗", str(e), kind=Gtk.MessageType.ERROR)
                done(False)

        self.js("saveMarkdown()", got)

    def on_delete(self, *_):
        if not self.dirty:
            return False
        r = alert(self, "要儲存「%s」的修改嗎？" % os.path.basename(self.path), "如果不儲存，修改將會遺失。",
                  (("儲存", Gtk.ResponseType.YES), ("取消", Gtk.ResponseType.CANCEL), ("不儲存", Gtk.ResponseType.NO)),
                  Gtk.MessageType.QUESTION)
        if r == Gtk.ResponseType.YES:
            self.save(lambda ok: ok and self.destroy())
        elif r == Gtk.ResponseType.NO:
            self.dirty = False
            self.destroy()
        return True

    def on_configure(self, *_):
        if not (self.is_maximized() or (self.get_window() and self.get_window().get_state() & Gdk.WindowState.FULLSCREEN)):
            self._size = list(self.get_size())
        return False

    def on_destroy(self, *_):
        if getattr(self, "timer", None):
            GLib.source_remove(self.timer)
            self.timer = None
        if getattr(self, "_size", None):
            S.set("windowSize", self._size)

    # ----- 匯出 -----
    def print_to_pdf(self, out, done):
        settings = Gtk.PrintSettings()
        # GTK「列印至檔案」印表機的名稱會依語系翻譯，用 GTK 自己的翻譯取得
        settings.set_printer(gettext.dgettext("gtk30", "Print to File"))
        settings.set(Gtk.PRINT_SETTINGS_OUTPUT_FILE_FORMAT, "pdf")
        settings.set(Gtk.PRINT_SETTINGS_OUTPUT_URI, GLib.filename_to_uri(out, None))
        setup = Gtk.PageSetup()
        setup.set_paper_size(Gtk.PaperSize.new(Gtk.PAPER_NAME_A4))
        for side in ("top", "bottom", "left", "right"):
            getattr(setup, "set_%s_margin" % side)(12.7, Gtk.Unit.MM)
        op = WebKit2.PrintOperation.new(self.web)
        op.set_print_settings(settings)
        op.set_page_setup(setup)
        self.apply_dark(False)  # 深色模式也印成白底
        state = {"err": None}

        def failed(_op, err):
            state["err"] = err.message

        def finished(_op):
            self.apply_dark()
            done(state["err"])

        op.connect("failed", failed)
        op.connect("finished", finished)
        GLib.timeout_add(150, lambda: op.print_() and False)

    def export_pdf(self):
        out = ask_save_path(self, self.path, "pdf", "匯出 PDF")
        if not out:
            return

        def done(err):
            if err or not os.path.exists(out):
                alert(self, "PDF 匯出失敗", err or "沒有產生檔案", kind=Gtk.MessageType.ERROR)
            else:
                reveal(out)

        self.print_to_pdf(out, done)

    def export_html(self):
        out = ask_save_path(self, self.path, "html", "匯出 HTML")
        if not out:
            return

        def got(html):
            if html is None:
                return
            with open(out, "w", encoding="utf-8") as f:
                f.write(html)
            reveal(out)

        self.js("exportHTML()", got)

    def export_docx(self):
        pandoc, office = shutil.which("pandoc"), shutil.which("soffice") or shutil.which("libreoffice")
        if not pandoc and not office:
            alert(self, "需要 pandoc 才能匯出 Word", "請先安裝：sudo apt install pandoc", kind=Gtk.MessageType.WARNING)
            return
        out = ask_save_path(self, self.path, "docx", "匯出 Word")
        if not out:
            return
        # pandoc 直接吃 Markdown（公式會轉成 Word 方程式）；編輯中未存的內容先取最新版
        script = "getMarkdown(false)" if (pandoc and self.dirty) else ("null" if pandoc else "exportHTML()")

        def got(text):
            tmpdir = tempfile.mkdtemp(prefix="mdview-")
            try:
                if pandoc:
                    src = self.path
                    if text is not None:
                        src = os.path.join(tmpdir, "doc.md")
                        with open(src, "w", encoding="utf-8") as f:
                            f.write(text)
                    cmd = [pandoc, "-f", "markdown+tex_math_single_backslash-yaml_metadata_block",
                           "--resource-path", os.path.dirname(self.path), "-o", out, src]
                else:
                    # Word 不吃 CSS 變數與深色，改用淺色固定樣式
                    src = os.path.join(tmpdir, os.path.splitext(os.path.basename(out))[0] + ".html")
                    with open(src, "w", encoding="utf-8") as f:
                        f.write((text or "").replace("@media (prefers-color-scheme:dark)", "@media (max-width:0px)"))
                    cmd = [office, "--headless", "--convert-to", "docx:MS Word 2007 XML", "--outdir", tmpdir, src]
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
                if not pandoc and p.returncode == 0:
                    shutil.move(os.path.splitext(src)[0] + ".docx", out)
                if p.returncode == 0 and os.path.exists(out):
                    reveal(out)
                else:
                    alert(self, "DOCX 轉檔失敗", (p.stderr or p.stdout or "")[-800:], kind=Gtk.MessageType.ERROR)
            except (OSError, subprocess.SubprocessError) as e:
                alert(self, "DOCX 轉檔失敗", str(e), kind=Gtk.MessageType.ERROR)
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)

        self.js(script, got)

    def print_doc(self):
        op = WebKit2.PrintOperation.new(self.web)
        self.apply_dark(False)
        op.connect("finished", lambda _o: self.apply_dark())
        op.run_dialog(self)

    def open_in_text_editor(self):
        uri = GLib.filename_to_uri(self.path, None)
        info = Gio.AppInfo.get_default_for_type("text/plain", False)
        if info and APP_ID not in (info.get_id() or ""):
            try:
                info.launch_uris([uri], None)
                return
            except GLib.Error:
                pass
        for ed in ("gnome-text-editor", "gedit", "xed", "pluma", "mousepad", "kate", "kwrite", "featherpad"):
            if shutil.which(ed):
                subprocess.Popen([ed, self.path])
                return
        alert(self, "找不到文字編輯器", "請安裝 gnome-text-editor、gedit 或 xed。", kind=Gtk.MessageType.WARNING)


# ---------- App ----------
class App(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_OPEN)
        self.theme = S.get("theme", "auto") if S.get("theme") in THEMES else "auto"
        self.system_dark = False
        self.recent_menu = Gio.Menu()
        self.main_menu = None
        self.checking_update = False
        GLib.set_application_name("MDView")

    # ----- 生命週期 -----
    def do_startup(self):
        Gtk.Application.do_startup(self)
        Gtk.Window.set_default_icon_name(APP_ID)
        self.build_menu()
        self.watch_system_theme()
        self.apply_theme()
        if S.get("autoCheckUpdate") is None:
            S.set("autoCheckUpdate", True)
        GLib.timeout_add_seconds(5, lambda: self.check_update(False) and False)

    def do_activate(self):
        ws = self.get_windows()
        if ws:
            ws[0].present()
        else:
            self.open_dialog()  # 沒帶檔名啟動：直接問要開哪個檔（取消就結束）

    def do_open(self, files, n, hint):
        for f in files:
            p = f.get_path()
            if p:
                self.open_path(p)

    def open_path(self, path):
        path = os.path.abspath(path)
        for w in self.get_windows():
            if isinstance(w, ViewerWindow) and os.path.realpath(w.path) == os.path.realpath(path):
                w.present()
                return
        self.add_recent(path)
        w = ViewerWindow(self, path)
        w.present()

    def open_dialog(self, parent=None):
        dlg = Gtk.FileChooserNative.new("開啟 Markdown", parent or self.get_active_window(), Gtk.FileChooserAction.OPEN, "開啟", "取消")
        dlg.set_select_multiple(True)
        f = Gtk.FileFilter()
        f.set_name("Markdown")
        for e in MD_EXT:
            f.add_pattern("*" + e)
            f.add_pattern("*" + e.upper())
        f.add_mime_type("text/markdown")
        dlg.add_filter(f)
        t = Gtk.FileFilter()
        t.set_name("純文字")
        t.add_mime_type("text/plain")
        dlg.add_filter(t)
        self.hold()
        if dlg.run() == Gtk.ResponseType.ACCEPT:
            for p in dlg.get_filenames():
                self.open_path(p)
        dlg.destroy()
        self.release()
        return False

    # ----- 最近開啟 -----
    def add_recent(self, path):
        lst = [p for p in S.get("recent", []) if p != path]
        S.set("recent", ([path] + lst)[:15])
        try:
            Gtk.RecentManager.get_default().add_item(GLib.filename_to_uri(path, None))
        except GLib.Error:
            pass
        self.rebuild_recent()

    def rebuild_recent(self):
        self.recent_menu.remove_all()
        sec = Gio.Menu()
        for p in S.get("recent", []):
            it = Gio.MenuItem.new(os.path.basename(p).replace("_", "__"), None)
            it.set_action_and_target_value("app.open-recent", GLib.Variant("s", p))
            sec.append_item(it)
        self.recent_menu.append_section(None, sec)
        clr = Gio.Menu()
        clr.append("清除選單", "app.clear-recent")
        self.recent_menu.append_section(None, clr)

    # ----- 主題 -----
    def watch_system_theme(self):
        """跟隨系統：讀 XDG 桌面入口的 color-scheme（GNOME／KDE／Cinnamon 都支援），讀不到就看 GTK 主題名稱"""
        self.portal = None
        try:
            self.portal = Gio.DBusProxy.new_for_bus_sync(Gio.BusType.SESSION, Gio.DBusProxyFlags.NONE, None,
                                                         "org.freedesktop.portal.Desktop", "/org/freedesktop/portal/desktop",
                                                         "org.freedesktop.portal.Settings", None)
            self.portal.connect("g-signal", self.on_portal_signal)
        except GLib.Error:
            pass
        self.system_dark = self.read_system_dark()
        Gtk.Settings.get_default().connect("notify::gtk-theme-name", lambda *_: self.on_system_theme())

    def read_system_dark(self):
        if self.portal:
            for method in ("ReadOne", "Read"):
                try:
                    v = self.portal.call_sync(method, GLib.Variant("(ss)", ("org.freedesktop.appearance", "color-scheme")),
                                              Gio.DBusCallFlags.NONE, 1000, None).unpack()[0]
                    while isinstance(v, GLib.Variant):
                        v = v.unpack()
                    return v == 1
                except GLib.Error:
                    continue
        name = (Gtk.Settings.get_default().props.gtk_theme_name or "").lower()
        return name.endswith("dark") or "-dark" in name

    def on_portal_signal(self, proxy, sender, signal, params):
        if signal == "SettingChanged":
            ns, key, _v = params.unpack()
            if ns == "org.freedesktop.appearance" and key == "color-scheme":
                self.on_system_theme()

    def on_system_theme(self):
        dark = self.read_system_dark()
        if dark != self.system_dark:
            self.system_dark = dark
            if self.theme == "auto":
                self.apply_theme()

    def is_dark(self):
        return self.theme == "dark" or (self.theme == "auto" and self.system_dark)

    def apply_theme(self):
        Gtk.Settings.get_default().props.gtk_application_prefer_dark_theme = self.is_dark()
        for w in self.get_windows():
            if isinstance(w, ViewerWindow):
                w.update_theme_button()
                if w.ready:
                    w.apply_dark()

    def cycle_theme(self):
        self.theme = THEMES[(THEMES.index(self.theme) + 1) % len(THEMES)]
        S.set("theme", self.theme)
        self.apply_theme()

    # ----- 選單與快捷鍵 -----
    def build_menu(self):
        def act(name, fn, param=None):
            a = Gio.SimpleAction.new(name, param)
            a.connect("activate", fn)
            self.add_action(a)

        act("open", lambda *_: self.open_dialog())
        act("open-recent", lambda _a, p: self.open_recent(p.get_string()), GLib.VariantType.new("s"))
        act("clear-recent", lambda *_: (S.set("recent", []), self.rebuild_recent()))
        act("theme", lambda *_: self.cycle_theme())
        act("check-update", lambda *_: self.check_update(True))
        act("about", lambda *_: self.about())
        act("quit", lambda *_: self.quit_all())
        au = Gio.SimpleAction.new_stateful("auto-update", None, GLib.Variant("b", bool(S.get("autoCheckUpdate", True))))
        au.connect("activate", lambda a, _p: (a.set_state(GLib.Variant("b", not a.get_state().unpack())),
                                              S.set("autoCheckUpdate", a.get_state().unpack())))
        self.add_action(au)

        for action, keys in {
            "app.open": ["<Control>o"], "app.quit": ["<Control>q"], "app.theme": ["<Control><Shift>t"],
            "win.save": ["<Control>s"], "win.edit": ["<Control>e"], "win.find": ["<Control>f"],
            "win.find-next": ["<Control>g", "F3"], "win.find-prev": ["<Control><Shift>g", "<Shift>F3"],
            "win.reload": ["<Control>r", "F5"], "win.sidebar": ["F9"], "win.help": ["<Control>slash", "F1"],
            "win.zoom-in": ["<Control>plus", "<Control>equal", "<Control>KP_Add"],
            "win.zoom-out": ["<Control>minus", "<Control>KP_Subtract"], "win.zoom-reset": ["<Control>0", "<Control>KP_0"],
            "win.export-pdf": ["<Control><Shift>e"], "win.print": ["<Control>p"], "win.reveal": ["<Control><Shift>r"],
            "win.text-editor": ["<Control><Alt>e"], "win.close": ["<Control>w"],
        }.items():
            self.set_accels_for_action(action, keys)

        m = Gio.Menu()
        s1 = Gio.Menu()
        s1.append("開啟…", "app.open")
        s1.append_submenu("最近開啟", self.recent_menu)
        s1.append("儲存", "win.save")
        s1.append("重新載入", "win.reload")
        m.append_section(None, s1)
        s2 = Gio.Menu()
        s2.append("尋找…", "win.find")
        s2.append("編輯模式", "win.edit")
        s2.append("顯示／隱藏目錄", "win.sidebar")
        s2.append("切換主題", "app.theme")
        m.append_section(None, s2)
        z = Gio.Menu()
        z.append("縮小", "win.zoom-out")
        z.append("實際大小", "win.zoom-reset")
        z.append("放大", "win.zoom-in")
        m.append_section("縮放", z)
        s3 = Gio.Menu()
        s3.append("在檔案管理員中顯示", "win.reveal")
        s3.append("用文字編輯器開啟", "win.text-editor")
        s3.append("列印…", "win.print")
        m.append_section(None, s3)
        s4 = Gio.Menu()
        s4.append("快捷鍵說明", "win.help")
        s4.append("檢查更新…", "app.check-update")
        s4.append("自動檢查更新", "app.auto-update")
        s4.append("關於 MDView", "app.about")
        m.append_section(None, s4)
        s5 = Gio.Menu()
        s5.append("關閉視窗", "win.close")
        s5.append("結束 MDView", "app.quit")
        m.append_section(None, s5)
        self.main_menu = m
        self.rebuild_recent()

    def open_recent(self, p):
        if os.path.exists(p):
            self.open_path(p)
        else:
            alert(self.get_active_window(), "檔案已不存在", p, kind=Gtk.MessageType.WARNING)
            S.set("recent", [x for x in S.get("recent", []) if x != p])
            self.rebuild_recent()

    def quit_all(self):
        ws = [w for w in self.get_windows() if isinstance(w, ViewerWindow)]
        dirty = [w for w in ws if w.dirty]
        if dirty:
            title = "「%s」有尚未儲存的修改" % os.path.basename(dirty[0].path) if len(dirty) == 1 else "有 %d 個檔案尚未儲存" % len(dirty)
            r = alert(self.get_active_window(), title, "結束前要儲存嗎？",
                      (("全部儲存", Gtk.ResponseType.YES), ("取消", Gtk.ResponseType.CANCEL), ("不儲存", Gtk.ResponseType.NO)),
                      Gtk.MessageType.QUESTION)
            if r == Gtk.ResponseType.CANCEL or r == Gtk.ResponseType.DELETE_EVENT:
                return
            if r == Gtk.ResponseType.YES:
                left = {"n": len(dirty), "ok": True}

                def one(ok):
                    left["n"] -= 1
                    left["ok"] = left["ok"] and ok
                    if left["n"] == 0 and left["ok"]:
                        self.quit_all()

                for w in dirty:
                    w.save(one)
                return
            for w in dirty:
                w.dirty = False
        for w in ws:
            w.destroy()
        self.quit()

    def about(self):
        d = Gtk.AboutDialog(transient_for=self.get_active_window(), modal=True)
        d.set_program_name("MDView")
        d.set_version(VERSION)
        d.set_logo_icon_name(APP_ID)
        d.set_comments("輕量的 Markdown 閱讀器\n連結交給預設瀏覽器、可切換所見即所得編輯\n\n使用 markdown-it（MIT）、markdown-it-task-lists（ISC）、turndown（MIT）、KaTeX（MIT）")
        d.set_website("https://github.com/" + REPO)
        d.set_website_label("github.com/" + REPO)
        d.set_license_type(Gtk.License.MIT_X11)
        d.run()
        d.destroy()

    # ----- 檢查更新：讀 GitHub 最新 Release 的版本號，比本機新就提示更新。自動檢查每天最多一次 -----
    def check_update(self, forced):
        if self.checking_update:
            return False
        if not forced:
            if not S.get("autoCheckUpdate", True) or S.get("nextUpdateCheck", 0) > time.time():
                return False
        S.set("nextUpdateCheck", time.time() + 86400)
        self.checking_update = True

        def work():
            data, err = None, None
            try:
                req = urllib.request.Request("https://api.github.com/repos/%s/releases/latest" % REPO,
                                             headers={"Accept": "application/vnd.github+json", "User-Agent": "MDView/" + VERSION})
                with urllib.request.urlopen(req, timeout=15) as r:
                    data = json.loads(r.read().decode())
            except Exception as e:  # noqa: BLE001
                err = str(e)
            GLib.idle_add(self.update_result, forced, data, err)

        threading.Thread(target=work, daemon=True).start()
        return False

    def update_result(self, forced, data, err):
        self.checking_update = False
        parent = self.get_active_window()
        tag = (data or {}).get("tag_name")
        if not tag:
            if forced:
                alert(parent, "無法檢查更新", "可能沒有網路連線或伺服器沒有回應。\n\n%s" % (err or ""), kind=Gtk.MessageType.WARNING)
            return False
        latest = tag[1:] if tag.startswith("v") else tag

        def ver(s):
            return [int(x) if x.isdigit() else 0 for x in s.split(".")]

        if ver(VERSION) >= ver(latest):
            if forced:
                alert(parent, "已是最新版本", "目前使用的 MDView %s 就是最新版本。" % VERSION)
            return False
        if not forced and S.get("skippedVersion") == latest:
            return False
        page = data.get("html_url") or "https://github.com/%s/releases/latest" % REPO
        tgz = next((a.get("browser_download_url") for a in data.get("assets", []) if a.get("name", "").endswith("-linux.tar.gz")), None)
        buttons = ([("立即更新", 1)] if tgz else []) + [("查看說明", 2), ("略過這個版本", 3), ("稍後再說", 4)]
        r = alert(parent, "有新版 MDView %s" % latest, "目前使用的是 %s，要更新嗎？" % VERSION, buttons, Gtk.MessageType.QUESTION)
        if r == 1:
            self.install_update(tgz, latest)
        elif r == 2:
            launch_uri(page)
        elif r == 3:
            S.set("skippedVersion", latest)
        return False

    def install_update(self, url, latest):
        """下載 Release 的 Linux 套件，解開後執行裡面的 install.sh（只裝到目前使用者，不需 sudo）"""
        def work():
            msg = None
            tmp = tempfile.mkdtemp(prefix="mdview-update-")
            try:
                tgz = os.path.join(tmp, "mdview.tar.gz")
                req = urllib.request.Request(url, headers={"User-Agent": "MDView/" + VERSION})
                with urllib.request.urlopen(req, timeout=60) as r, open(tgz, "wb") as f:
                    shutil.copyfileobj(r, f)
                dest = os.path.join(tmp, "x")
                with tarfile.open(tgz) as t:
                    if hasattr(tarfile, "data_filter"):
                        t.extractall(dest, filter="data")
                    else:
                        t.extractall(dest)
                inst = next((os.path.join(d, "install.sh") for d, _s, fs in os.walk(dest) if "install.sh" in fs), None)
                if not inst:
                    raise RuntimeError("套件裡沒有 install.sh")
                p = subprocess.run(["bash", inst, "--no-default"], capture_output=True, text=True, timeout=120)
                if p.returncode != 0:
                    raise RuntimeError((p.stderr or p.stdout)[-800:])
            except Exception as e:  # noqa: BLE001
                msg = str(e)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            GLib.idle_add(self.update_installed, latest, msg)

        threading.Thread(target=work, daemon=True).start()

    def update_installed(self, latest, err):
        parent = self.get_active_window()
        if err:
            alert(parent, "更新失敗", err, kind=Gtk.MessageType.ERROR)
        else:
            alert(parent, "已更新到 MDView %s" % latest, "關閉所有 MDView 視窗後重新開啟即可使用新版。")
        return False


def main():
    if "--version" in sys.argv:
        print("MDView", VERSION)
        return 0
    # Wayland／X11 都能跑；WebKit 在部分虛擬機或舊顯卡上硬體加速會黑畫面，設 MDVIEW_NO_GPU=1 關掉
    if os.environ.get("MDVIEW_NO_GPU"):
        os.environ.setdefault("WEBKIT_DISABLE_COMPOSITING_MODE", "1")
        os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
    return App().run(sys.argv)


if __name__ == "__main__":
    sys.exit(main())

"""Cửa sổ chính VidMix Studio."""
from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPointF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPainter, QPixmap, QPolygonF, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton,
    QStackedWidget, QStyle, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from . import config, effects, storage
from .ffmpeg_tools import MediaInfo, ProbeCache
from .theme import build_qss, resolve_theme
from .ui_create import CreatePage
from .ui_misc import AboutPage, HistoryPage, PresetPage, SettingsPage
from .ui_queue import QueuePage
from .widgets import WheelGuard, make_button, scale_ui

PAGES: list[tuple[str, str]] = [
    ("create", "🎬  Tạo video"),
    ("queue", "📋  Hàng đợi"),
    ("preset", "⭐  Preset"),
    ("history", "🕘  Lịch sử"),
    ("settings", "⚙  Cài đặt"),
    ("about", "ℹ  Giới thiệu"),
]
THEME_LABELS = {"dark": "Tối", "light": "Sáng", "system": "Hệ thống"}


def build_app_icon(accent: str) -> QIcon:
    """Tạo icon ứng dụng đơn giản: ô bo góc màu nhấn + tam giác play."""
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(accent))
        r = size * 0.22
        p.drawRoundedRect(0, 0, size, size, r, r)
        p.setBrush(QColor("#ffffff"))
        tri = QPolygonF([QPointF(size * 0.38, size * 0.27), QPointF(size * 0.38, size * 0.73),
                         QPointF(size * 0.74, size * 0.50)])
        p.drawPolygon(tri)
        p.end()
        icon.addPixmap(pm)
    return icon


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{config.APP_NAME} {config.VERSION} — Trộn video ngẫu nhiên")
        self.setMinimumSize(1100, 720)
        self.resize(1320, 880)

        self.settings: dict = storage.load_settings()
        if not self.settings.get("output_dir"):
            self.settings["output_dir"] = str(config.BASE_DIR / "output")
        self.clips: list[MediaInfo] = []
        self.music: list[dict] = []
        self.queue_jobs: list = []
        self.probe_cache = ProbeCache()

        self._pages: dict[str, QWidget] = {}
        self.nav_buttons: dict[str, QPushButton] = {}
        self._tray: QSystemTrayIcon | None = None

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(600)
        self._save_timer.timeout.connect(self.save_settings_now)

        self._build_ui()
        self._wheel_guard = WheelGuard(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._wheel_guard)

        self.apply_theme()
        self._restore_geometry()
        self.show_page("create")
        self.create_page.load_saved_state()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        central = QWidget()
        central.setObjectName("root")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        self.sidebar = sidebar
        sl = QVBoxLayout(sidebar)
        sl.setContentsMargins(14, 18, 14, 14)
        sl.setSpacing(5)
        app_title = QLabel("🎬 VidMix Studio")
        app_title.setObjectName("appTitle")
        app_sub = QLabel("Trộn video ngẫu nhiên")
        app_sub.setObjectName("appSub")
        sl.addWidget(app_title)
        sl.addWidget(app_sub)
        sl.addSpacing(16)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)
        for key, label in PAGES:
            b = QPushButton(label)
            b.setObjectName("navBtn")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _checked=False, k=key: self.show_page(k))
            self.nav_group.addButton(b)
            self.nav_buttons[key] = b
            sl.addWidget(b)
        sl.addStretch(1)
        ver = QLabel(f"Phiên bản {config.VERSION}\nOffline • FFmpeg • PySide6")
        ver.setObjectName("hint")
        sl.addWidget(ver)
        root.addWidget(sidebar)

        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(22, 12, 22, 0)
        top.addStretch(1)
        self.btn_theme_quick = make_button("", "themeBtn", "Đổi nhanh giao diện: Tối → Sáng → Hệ thống")
        self.btn_theme_quick.clicked.connect(self.cycle_theme)
        self.btn_font_down = make_button("A−", "themeBtn", "Chữ nhỏ hơn (Ctrl + −)")
        self.btn_font_up = make_button("A+", "themeBtn", "Chữ to hơn (Ctrl + +)")
        self.btn_font_down.clicked.connect(lambda: self.step_font(-1))
        self.btn_font_up.clicked.connect(lambda: self.step_font(1))
        for keys, step in (("Ctrl+-", -1), ("Ctrl++", 1), ("Ctrl+=", 1)):
            QShortcut(QKeySequence(keys), self, activated=lambda d=step: self.step_font(d))
        top.addWidget(self.btn_font_down)
        top.addWidget(self.btn_font_up)
        top.addSpacing(8)
        top.addWidget(self.btn_theme_quick)
        right.addLayout(top)

        self.stack = QStackedWidget()
        self.create_page = CreatePage(self)
        self.queue_page = QueuePage(self)
        self.preset_page = PresetPage(self)
        self.history_page = HistoryPage(self)
        self.settings_page = SettingsPage(self)
        self.about_page = AboutPage(self)
        for key, page in (
            ("create", self.create_page), ("queue", self.queue_page), ("preset", self.preset_page),
            ("history", self.history_page), ("settings", self.settings_page), ("about", self.about_page),
        ):
            self._pages[key] = page
            self.stack.addWidget(page)
        right.addWidget(self.stack, 1)
        root.addLayout(right, 1)

    # -------------------------------------------------------------- theme
    def colors(self) -> dict:
        """Bảng màu hiện tại (đã quy đổi theme 'system' thành sáng/tối thực tế)."""
        return config.load_palette(resolve_theme(self.settings.get("theme", "dark")),
                                   self.settings.get("accent", "emerald"))

    def apply_theme(self) -> None:
        self.font_scale = config.FONT_SIZES.get(self.settings.get("font_size"), config.FONT_SIZES["medium"])[1]
        self.setStyleSheet(build_qss(self.settings.get("theme", "dark"), self.settings.get("accent", "emerald"),
                                     self.font_scale))
        scale_ui(self, self.font_scale)
        self.sidebar.setFixedWidth(round(212 * (1 + (self.font_scale - 1) * 0.75)))
        self.create_page.refresh_music_heights()
        keys = list(config.FONT_SIZES)
        self.btn_font_down.setEnabled(self.settings.get("font_size") != keys[0])
        self.btn_font_up.setEnabled(self.settings.get("font_size") != keys[-1])
        cur = self.settings.get("theme", "dark")
        self.btn_theme_quick.setText("Giao diện: " + THEME_LABELS.get(cur, "Tối"))
        palette = self.colors()
        self.setWindowIcon(build_app_icon(palette["accent"]))
        qp = getattr(self, "queue_page", None)
        if qp is not None:
            qp.refresh_theme()
        cp = getattr(self, "create_page", None)
        if cp is not None and getattr(cp, "_loading", False) is False:
            try:
                cp.refresh_preview()
            except Exception:
                pass

    def step_font(self, step: int) -> None:
        keys = list(config.FONT_SIZES)
        i = max(0, min(len(keys) - 1, keys.index(self.settings.get("font_size", "medium")) + step))
        if keys[i] != self.settings.get("font_size"):
            self.settings["font_size"] = keys[i]
            self.settings_page.sync_from_settings()
            self.apply_theme()
            self.schedule_save()

    def cycle_theme(self) -> None:
        order = ["dark", "light", "system"]
        cur = self.settings.get("theme", "dark")
        nxt = order[(order.index(cur) + 1) % 3] if cur in order else "dark"
        self.settings["theme"] = nxt
        self.settings_page.sync_from_settings()
        self.apply_theme()
        self.schedule_save()

    # --------------------------------------------------------- navigation
    def show_page(self, key: str) -> None:
        page = self._pages.get(key)
        if page is None:
            return
        self.stack.setCurrentWidget(page)
        btn = self.nav_buttons.get(key)
        if btn is not None:
            btn.setChecked(True)
        if hasattr(page, "on_show"):
            try:
                page.on_show()  # type: ignore[attr-defined]
            except Exception:
                pass

    # ------------------------------------------------------------- saving
    def schedule_save(self) -> None:
        self._save_timer.start()

    def save_settings_now(self) -> None:
        self._save_timer.stop()
        try:
            self.create_page.collect_settings()
        except Exception:
            pass
        try:
            self.settings["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode("ascii")
        except Exception:
            pass
        try:
            storage.save_settings(self.settings)
        except Exception:
            pass

    def reload_settings_into_ui(self) -> None:
        self.create_page.apply_settings_to_ui()
        self.settings_page.sync_from_settings()
        self.about_page.refresh_ffmpeg_summary()
        self.apply_theme()

    def apply_imported_settings(self, new_settings: dict, presets: list[dict]) -> None:
        runtime_keys = ("music_items", "selected_music", "source_files")
        keep = {k: self.settings.get(k) for k in runtime_keys}
        self.settings.clear()
        self.settings.update(new_settings)
        self.settings.update(keep)
        storage._validate_settings(self.settings)
        if presets:
            storage.save_presets(presets)
        storage.save_settings(self.settings)
        self.preset_page.reload()
        self.reload_settings_into_ui()
        self.create_page.refresh_preview()

    def _restore_geometry(self) -> None:
        geom = self.settings.get("window_geometry") or ""
        if geom:
            try:
                from PySide6.QtCore import QByteArray
                self.restoreGeometry(QByteArray.fromBase64(geom.encode("ascii")))
            except Exception:
                pass

    # ------------------------------------------------------------ history
    def record_history(self, job) -> None:
        try:
            entry = {
                "name": job.name + ".mp4",
                "path": job.out_path,
                "duration": round(float(job.duration), 2),
                "method": job.method_used,
                "clips": len(job.segments),
                "finished_at": datetime.fromtimestamp(job.finished_at).isoformat(timespec="seconds")
                if job.finished_at else datetime.now().isoformat(timespec="seconds"),
                "music": os.path.basename(job.spec.music_path) if job.spec.music_path else "",
                "effects": effects.describe_effects(getattr(job, "effects", None)),
            }
            storage.add_history([entry])
        except Exception:
            pass

    # ------------------------------------------------------- notification
    def notify(self, title: str, message: str) -> None:
        if not self.settings.get("notify_on_finish", True):
            return
        try:
            QApplication.alert(self, 4000)
        except Exception:
            pass
        try:
            if QSystemTrayIcon.isSystemTrayAvailable():
                self._hide_tray()
                icon = self.windowIcon() or self.style().standardIcon(QStyle.StandardPixmap.SP_MediaPlay)
                tray = QSystemTrayIcon(icon, self)
                self._tray = tray
                tray.show()
                tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 7000)
                QTimer.singleShot(8000, self._hide_tray)
        except Exception:
            pass

    def _hide_tray(self) -> None:
        if self._tray is not None:
            try:
                self._tray.hide()
                self._tray.deleteLater()
            except Exception:
                pass
            self._tray = None

    # --------------------------------------------------------------- close
    def closeEvent(self, event) -> None:  # noqa: N802
        if self.queue_page.is_running():
            ans = QMessageBox.question(
                self, "Đang xuất video",
                "Hàng đợi đang xuất video. Dừng tiến trình hiện tại, dọn file tạm và thoát?\n"
                "Các video đã hoàn tất vẫn được giữ lại.")
            if ans != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.queue_page.stop_and_wait(8000)
        self.create_page.shutdown()
        self.about_page.shutdown()
        self.save_settings_now()
        self._hide_tray()
        event.accept()


def run_self_test(win: "MainWindow", out_path: str) -> int:
    """Kiểm tra nhanh bản đóng gói/mã nguồn: tài nguyên, FFmpeg/FFprobe, encoder và khởi tạo giao diện.

    Dùng: VidMixStudio.exe --self-test <file.json>  (chạy offscreen, thoát ngay, trả mã 0 nếu đạt).
    """
    import json
    from . import ffmpeg_tools, theme

    rep = ffmpeg_tools.full_report(force=True)
    asset_dir = theme._asset_dir()
    need_assets = ("check_dark.svg", "check_light.svg", "chevron_down_dark.svg", "chevron_down_light.svg",
                   "chevron_up_dark.svg", "chevron_up_light.svg",
                   "overlays/snow.mp4", "overlays/dust.mp4", "overlays/light.mp4",
                   "overlays/snow_doc.mp4", "overlays/dust_doc.mp4", "overlays/light_doc.mp4")
    assets_ok = all((asset_dir / n).is_file() for n in need_assets)
    data = {
        "app": config.APP_NAME,
        "version": config.VERSION,
        "frozen": bool(getattr(sys, "frozen", False)),
        "base_dir": str(config.BASE_DIR),
        "resource_dir": str(config.RESOURCE_DIR),
        "bin_dir": str(config.BIN_DIR),
        "data_dir": str(config.DATA_DIR),
        "asset_dir": str(asset_dir),
        "assets_ok": assets_ok,
        "ffmpeg": rep,
        "pages": sorted(win._pages.keys()),
        "theme": win.settings.get("theme"),
        "qss_len": len(win.styleSheet()),
    }
    ok = bool(rep["ffmpeg_found"] and rep["ffprobe_found"] and rep["cpu_ok"] and assets_ok
              and {"create", "queue", "preset", "history", "settings", "about"} <= set(data["pages"])
              and data["qss_len"] > 1000)
    data["ok"] = ok
    try:
        Path(out_path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        ok = False
    return 0 if ok else 1


def main() -> None:
    args = sys.argv[1:]
    test_out = ""
    if "--self-test" in args:
        i = args.index("--self-test")
        test_out = args[i + 1] if i + 1 < len(args) else "vidmix_selftest.json"
        if not os.environ.get("QT_QPA_PLATFORM"):
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VidMixStudio.App")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(config.APP_ID)
    app.setOrganizationName(config.APP_ID)
    app.setApplicationDisplayName(config.APP_NAME)
    app.setStyle("Fusion")
    win = MainWindow()
    if test_out:
        app.processEvents()
        code = run_self_test(win, test_out)
        app.processEvents()
        sys.exit(code)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

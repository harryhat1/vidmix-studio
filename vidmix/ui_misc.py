"""Các trang Preset, Lịch sử, Cài đặt, Giới thiệu."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QMessageBox, QPlainTextEdit, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from . import config, storage
from .engine import cache_size, clear_cache
from .ffmpeg_tools import ffmpeg_path, ffmpeg_version, ffprobe_path
from .util import dir_size, fmt_bytes, fmt_duration, open_in_explorer
from .widgets import Card, hline, make_button
from .workers import ReportWorker


def page_title(text: str) -> QLabel:
    l = QLabel(text)
    l.setObjectName("cardTitle")
    return l


# ============================================================================
# Preset
# ============================================================================
class PresetPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.presets: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        root.addWidget(page_title("Preset cấu hình"))
        hint = QLabel("Lưu bộ cài đặt hiện tại theo kênh hoặc kiểu video để dùng lại nhanh. "
                      "Preset không lưu danh sách file nguồn/nhạc, thư mục xuất và giao diện.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        card = Card("Lưu preset mới")
        row = QHBoxLayout()
        row.setSpacing(8)
        self.edt_name = QLineEdit()
        self.edt_name.setPlaceholderText("Tên preset (ví dụ: Kênh nhạc chill, Video ngắn 9:16…)")
        self.btn_save = make_button("Lưu cấu hình hiện tại", "primary")
        row.addWidget(self.edt_name, 1)
        row.addWidget(self.btn_save)
        card.add_layout(row)
        root.addWidget(card)

        card2 = Card("Preset đã lưu")
        self.list_presets = QListWidget()
        self.list_presets.setMinimumHeight(180)
        card2.add_widget(self.list_presets)
        self.lbl_info = QLabel("Chọn một preset để xem thông tin.")
        self.lbl_info.setObjectName("hint")
        self.lbl_info.setWordWrap(True)
        card2.add_widget(self.lbl_info)
        row2 = QHBoxLayout()
        row2.setSpacing(8)
        self.btn_apply = make_button("Áp dụng preset", "primary")
        self.btn_delete = make_button("Xóa preset", "danger")
        row2.addWidget(self.btn_apply)
        row2.addWidget(self.btn_delete)
        row2.addStretch(1)
        card2.add_layout(row2)
        root.addWidget(card2)
        root.addStretch(1)

        self.btn_save.clicked.connect(self.save_current)
        self.btn_apply.clicked.connect(self.apply_selected)
        self.btn_delete.clicked.connect(self.delete_selected)
        self.list_presets.currentRowChanged.connect(self._on_selected)
        self.list_presets.itemDoubleClicked.connect(lambda _i: self.apply_selected())
        self.reload()

    def reload(self, select_name: str = "") -> None:
        self.presets = storage.load_presets()
        self.list_presets.blockSignals(True)
        self.list_presets.clear()
        sel = 0
        for i, p in enumerate(self.presets):
            self.list_presets.addItem(p.get("name", "?"))
            if select_name and p.get("name") == select_name:
                sel = i
        self.list_presets.blockSignals(False)
        if self.presets:
            self.list_presets.setCurrentRow(sel)
        self._on_selected(self.list_presets.currentRow())

    def _on_selected(self, row: int) -> None:
        if row < 0 or row >= len(self.presets):
            self.lbl_info.setText("Chọn một preset để xem thông tin." if self.presets else "Chưa có preset nào.")
            self.btn_apply.setEnabled(False)
            self.btn_delete.setEnabled(False)
            return
        p = self.presets[row]
        s = p.get("settings") or {}
        self.btn_apply.setEnabled(True)
        self.btn_delete.setEnabled(True)
        self.edt_name.setText(p.get("name", ""))
        created = str(p.get("created", ""))[:16].replace("T", " ")
        bits = []
        if "use_music" in s:
            bits.append("có nhạc" if s.get("use_music") else "không nhạc")
        if "duration_mode" in s:
            bits.append("thời lượng " + ("theo nhạc" if s.get("duration_mode") == "music" else "tùy chỉnh"))
        if "resolution" in s:
            bits.append(f"khung {s.get('frame_ratio', '16:9')} {s.get('resolution')}@{s.get('fps', '?')}fps")
        if "random_mode" in s:
            bits.append("random " + str(s.get("random_mode")))
        if "method" in s:
            bits.append("xử lý " + str(s.get("method")))
        if "aspect" in s:
            bits.append("khung " + str(s.get("aspect")))
        if "effects" in s:
            from .effects import describe_effects
            bits.append("hiệu ứng: " + (describe_effects(s.get("effects")) or "không"))
        self.lbl_info.setText((f"Tạo lúc {created} • " if created else "") + " • ".join(bits))

    def save_current(self) -> None:
        name = self.edt_name.text().strip()
        if not name:
            existing = {p.get("name") for p in self.presets}
            n = len(existing) + 1
            while f"Preset {n}" in existing:
                n += 1
            name = f"Preset {n}"
        for p in self.presets:
            if p.get("name", "").lower() == name.lower():
                ans = QMessageBox.question(self, "Ghi đè preset", f"Preset '{name}' đã tồn tại. Ghi đè bằng cấu hình hiện tại?")
                if ans != QMessageBox.StandardButton.Yes:
                    return
                break
        snap = storage.settings_snapshot_for_preset(self.main.settings)
        entry = {"name": name, "settings": snap, "created": datetime.now().isoformat(timespec="seconds")}
        new_list = [p for p in self.presets if p.get("name", "").lower() != name.lower()] + [entry]
        storage.save_presets(new_list)
        self.reload(select_name=name)
        QMessageBox.information(self, "Đã lưu preset", f"Đã lưu cấu hình hiện tại vào preset '{name}'.")

    def apply_selected(self) -> None:
        row = self.list_presets.currentRow()
        if row < 0 or row >= len(self.presets):
            return
        p = self.presets[row]
        s = p.get("settings") or {}
        skip = {"selected_music", "music_items", "source_files", "window_geometry", "output_dir", "theme", "accent"}
        for k, v in s.items():
            if k in self.main.settings and k not in skip:
                self.main.settings[k] = v
        storage._validate_settings(self.main.settings)
        self.main.reload_settings_into_ui()
        self.main.schedule_save()
        QMessageBox.information(self, "Đã áp dụng preset", f"Đã áp dụng preset '{p.get('name')}' vào cấu hình hiện tại.")

    def delete_selected(self) -> None:
        row = self.list_presets.currentRow()
        if row < 0 or row >= len(self.presets):
            return
        p = self.presets[row]
        ans = QMessageBox.question(self, "Xóa preset", f"Xóa preset '{p.get('name')}'?")
        if ans != QMessageBox.StandardButton.Yes:
            return
        new_list = [x for i, x in enumerate(self.presets) if i != row]
        storage.save_presets(new_list)
        self.reload()

    def on_show(self) -> None:
        self.reload(self.edt_name.text().strip())


# ============================================================================
# Lịch sử
# ============================================================================
HISTORY_COLS = ["Tên video", "Thời lượng", "Phương thức", "Số clip", "Hiệu ứng", "Hoàn tất", "Đường dẫn"]


class HistoryPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.entries: list[dict] = []
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        root.addWidget(page_title("Lịch sử video đã xuất"))
        hint = QLabel("Nhấn đúp để mở video. Xóa lịch sử không xóa video đã xuất.")
        hint.setObjectName("hint")
        root.addWidget(hint)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_open_video = make_button("▶  Mở video", "primary")
        self.btn_open_folder = make_button("Mở thư mục")
        self.btn_refresh = make_button("Làm mới")
        self.btn_clear = make_button("Xóa lịch sử", "danger")
        row.addWidget(self.btn_open_video)
        row.addWidget(self.btn_open_folder)
        row.addWidget(self.btn_refresh)
        row.addStretch(1)
        row.addWidget(self.btn_clear)
        root.addLayout(row)

        self.table = QTableWidget(0, len(HISTORY_COLS))
        self.table.setHorizontalHeaderLabels(HISTORY_COLS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        for col, w in ((1, 86), (2, 150), (3, 64), (4, 180), (5, 140)):
            self.table.setColumnWidth(col, w)
        self.table.verticalHeader().setDefaultSectionSize(32)
        root.addWidget(self.table, 1)

        self.btn_open_video.clicked.connect(self.open_video)
        self.btn_open_folder.clicked.connect(self.open_folder)
        self.btn_refresh.clicked.connect(self.reload)
        self.btn_clear.clicked.connect(self.clear_history)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self.open_video())
        self.reload()

    def reload(self) -> None:
        self.entries = storage.load_history()
        self.table.setRowCount(0)
        for r, h in enumerate(self.entries):
            self.table.insertRow(r)
            try:
                dur = fmt_duration(float(h.get("duration", 0)))
            except (TypeError, ValueError):
                dur = "—"
            fin = str(h.get("finished_at", "")).replace("T", " ")[:19]
            vals = [str(h.get("name", "?")), dur, str(h.get("method", "—")), str(h.get("clips", "—")),
                    str(h.get("effects", "") or "—"), fin, str(h.get("path", ""))]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                it.setToolTip(str(h.get("path", "")) if c in (0, 6) else v)
                if c in (1, 3, 4, 5):
                    it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(r, c, it)
        self.btn_clear.setEnabled(bool(self.entries))
        self._update_buttons()

    def _selected_entry(self) -> dict | None:
        r = self.table.currentRow()
        if 0 <= r < len(self.entries):
            return self.entries[r]
        return None

    def _update_buttons(self) -> None:
        has = self._selected_entry() is not None
        self.btn_open_video.setEnabled(has)
        self.btn_open_folder.setEnabled(has)

    def open_video(self) -> None:
        h = self._selected_entry()
        if not h:
            return
        p = h.get("path", "")
        if os.path.isfile(p):
            try:
                os.startfile(p)  # type: ignore[attr-defined]
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "Không mở được video", str(e))
        else:
            QMessageBox.warning(self, "Không tìm thấy video", f"File không còn tồn tại:\n{p}")

    def open_folder(self) -> None:
        h = self._selected_entry()
        if not h:
            return
        p = h.get("path", "")
        if os.path.isfile(p):
            try:
                open_in_explorer(p, select=True)
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "Không mở được thư mục", str(e))
        elif os.path.isdir(os.path.dirname(p)):
            open_in_explorer(os.path.dirname(p))

    def clear_history(self) -> None:
        ans = QMessageBox.question(self, "Xóa lịch sử",
                                   "Xóa toàn bộ lịch sử? Video đã xuất trên ổ đĩa không bị xóa.")
        if ans != QMessageBox.StandardButton.Yes:
            return
        storage.clear_history()
        self.reload()

    def on_show(self) -> None:
        self.reload()


# ============================================================================
# Cài đặt
# ============================================================================
class SettingsPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self._loading = True
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        root.addWidget(page_title("Cài đặt"))

        # Giao diện
        card = Card("Giao diện")
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(9)
        self.cmb_theme = QComboBox()
        self.cmb_theme.addItem("Tối (Dark)", "dark")
        self.cmb_theme.addItem("Sáng (Light)", "light")
        self.cmb_theme.addItem("Theo hệ thống (System)", "system")
        self.cmb_accent = QComboBox()
        for key in config.ACCENTS:
            self.cmb_accent.addItem(config.ACCENT_LABELS[key], key)
        grid.addWidget(QLabel("Chế độ hiển thị:"), 0, 0)
        grid.addWidget(self.cmb_theme, 0, 1)
        grid.addWidget(QLabel("Màu chủ đạo:"), 0, 2)
        grid.addWidget(self.cmb_accent, 0, 3)
        self.cmb_font = QComboBox()
        for key, (label, _k) in config.FONT_SIZES.items():
            self.cmb_font.addItem(label, key)
        grid.addWidget(QLabel("Cỡ chữ:"), 1, 0)
        grid.addWidget(self.cmb_font, 1, 1)
        grid.setColumnStretch(4, 1)
        card.add_layout(grid)
        hint = QLabel("Nút A− / A+ ở góc phải trên cùng đổi nhanh cỡ chữ. Nút Giao diện ở góc phải trên cùng đổi nhanh giữa Tối / Sáng / Hệ thống. "
                      "Lăn chuột trên menu và ô số chỉ cuộn trang, không làm đổi cài đặt.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        card.add_widget(hint)
        self.chk_notify = QCheckBox("Thông báo khi hàng đợi xuất xong")
        card.add_widget(self.chk_notify)
        root.addWidget(card)

        # Cache
        card = Card("Cache chuẩn hóa")
        self.lbl_cache = QLabel("Đang tính…")
        self.lbl_cache.setObjectName("hint")
        card.add_widget(self.lbl_cache)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_clear_cache = make_button("Xóa cache")
        self.btn_refresh_cache = make_button("Làm mới")
        row.addWidget(self.btn_clear_cache)
        row.addWidget(self.btn_refresh_cache)
        row.addStretch(1)
        card.add_layout(row)
        root.addWidget(card)

        # Thống kê sử dụng
        card = Card("Thống kê lượt dùng clip (chế độ Smart)")
        self.lbl_usage = QLabel("—")
        self.lbl_usage.setObjectName("hint")
        card.add_widget(self.lbl_usage)
        row = QHBoxLayout()
        self.btn_reset_usage = make_button("Đặt lại thống kê sử dụng")
        row.addWidget(self.btn_reset_usage)
        row.addStretch(1)
        card.add_layout(row)
        root.addWidget(card)

        # Dữ liệu & sao lưu
        card = Card("Dữ liệu & sao lưu cấu hình")
        self.lbl_data_path = QLabel(f"Thư mục dữ liệu: {config.DATA_DIR}")
        self.lbl_data_path.setObjectName("hint")
        self.lbl_data_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_data_path.setWordWrap(True)
        card.add_widget(self.lbl_data_path)
        self.lbl_data_size = QLabel("Dung lượng: đang tính…")
        self.lbl_data_size.setObjectName("hint")
        card.add_widget(self.lbl_data_size)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_open_data = make_button("Mở thư mục dữ liệu")
        self.btn_export_cfg = make_button("Xuất cấu hình (JSON)")
        self.btn_import_cfg = make_button("Nhập cấu hình (JSON)")
        row.addWidget(self.btn_open_data)
        row.addWidget(self.btn_export_cfg)
        row.addWidget(self.btn_import_cfg)
        row.addStretch(1)
        card.add_layout(row)
        hint = QLabel("settings.json, presets.json, history.json, usage.json, cache/ và logs/ nằm trong thư mục dữ liệu. "
                      "Khi nâng cấp phiên bản, giữ lại thư mục data/ và bin/.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        card.add_widget(hint)
        root.addWidget(card)
        root.addStretch(1)

        self.cmb_font.currentIndexChanged.connect(self._on_font_changed)
        self.cmb_theme.currentIndexChanged.connect(self._on_theme_changed)
        self.cmb_accent.currentIndexChanged.connect(self._on_accent_changed)
        self.chk_notify.toggled.connect(self._on_notify_changed)
        self.btn_clear_cache.clicked.connect(self.clear_cache_now)
        self.btn_refresh_cache.clicked.connect(self.refresh_cache_info)
        self.btn_reset_usage.clicked.connect(self.reset_usage)
        self.btn_open_data.clicked.connect(lambda: open_in_explorer(config.DATA_DIR) if config.DATA_DIR.is_dir() else None)
        self.btn_export_cfg.clicked.connect(self.export_config)
        self.btn_import_cfg.clicked.connect(self.import_config)
        self.sync_from_settings()
        self._loading = False
        self.refresh_cache_info()
        self.refresh_usage_info()

    def sync_from_settings(self) -> None:
        self._loading = True
        s = self.main.settings
        idx = self.cmb_theme.findData(s.get("theme", "dark"))
        self.cmb_theme.setCurrentIndex(idx if idx >= 0 else 0)
        idx = self.cmb_accent.findData(s.get("accent", "emerald"))
        self.cmb_accent.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_font.setCurrentIndex(max(0, self.cmb_font.findData(s.get("font_size", "medium"))))
        self.chk_notify.setChecked(bool(s.get("notify_on_finish", True)))
        self._loading = False

    def _on_font_changed(self, *_args) -> None:
        if not self._loading:
            self.main.settings["font_size"] = self.cmb_font.currentData()
            self.main.apply_theme()
            self.main.schedule_save()

    def _on_theme_changed(self, *_args) -> None:
        if self._loading:
            return
        self.main.settings["theme"] = self.cmb_theme.currentData()
        self.main.apply_theme()
        self.main.schedule_save()

    def _on_accent_changed(self, *_args) -> None:
        if self._loading:
            return
        self.main.settings["accent"] = self.cmb_accent.currentData()
        self.main.apply_theme()
        self.main.schedule_save()

    def _on_notify_changed(self, checked: bool) -> None:
        if self._loading:
            return
        self.main.settings["notify_on_finish"] = bool(checked)
        self.main.schedule_save()

    def refresh_cache_info(self) -> None:
        count, total = cache_size()
        self.lbl_cache.setText(f"{count} file chuẩn hóa • {fmt_bytes(total)}. "
                               "Cache giúp lần xuất sau nhanh hơn; có thể xóa bất cứ lúc nào.")
        self.btn_clear_cache.setEnabled(count > 0)

    def clear_cache_now(self) -> None:
        ans = QMessageBox.question(self, "Xóa cache chuẩn hóa",
                                   "Xóa toàn bộ cache chuẩn hóa? Các lần xuất sau sẽ chậm hơn lúc đầu.")
        if ans != QMessageBox.StandardButton.Yes:
            return
        freed = clear_cache()
        self.refresh_cache_info()
        QMessageBox.information(self, "Đã xóa cache", f"Đã giải phóng {fmt_bytes(freed)}.")

    def refresh_usage_info(self) -> None:
        counts = storage.load_usage()
        if counts:
            total = sum(counts.values())
            self.lbl_usage.setText(f"Đã ghi nhận {total} lượt dùng của {len(counts)} clip. "
                                   "Bật 'Lưu lượt dùng clip cho chế độ Smart' trong Tùy chọn nâng cao để dùng số liệu này.")
        else:
            self.lbl_usage.setText("Chưa có thống kê. Bật 'Lưu lượt dùng clip cho chế độ Smart' trong Tùy chọn nâng cao.")

    def reset_usage(self) -> None:
        ans = QMessageBox.question(self, "Đặt lại thống kê", "Xóa toàn bộ thống kê lượt dùng clip?")
        if ans != QMessageBox.StandardButton.Yes:
            return
        storage.reset_usage()
        self.refresh_usage_info()

    def refresh_data_info(self) -> None:
        self.lbl_data_size.setText(f"Dung lượng thư mục dữ liệu: {fmt_bytes(dir_size(config.DATA_DIR))}")

    def export_config(self) -> None:
        default = str(config.BASE_DIR / f"vidmix_config_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json")
        path, _ = QFileDialog.getSaveFileName(self, "Xuất cấu hình", default, "JSON (*.json);;Tất cả (*.*)")
        if not path:
            return
        try:
            storage.export_config(path, self.main.settings)
            QMessageBox.information(self, "Đã xuất cấu hình", f"Đã lưu cấu hình tại:\n{path}")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Không xuất được cấu hình", str(e))

    def import_config(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Nhập cấu hình", str(config.BASE_DIR), "JSON (*.json);;Tất cả (*.*)")
        if not path:
            return
        try:
            new_settings, presets = storage.import_config(path)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "File cấu hình không hợp lệ", str(e))
            return
        ans = QMessageBox.question(self, "Nhập cấu hình",
                                   "Thay thế cấu hình hiện tại bằng cấu hình trong file?\n"
                                   "Danh sách nhạc đã chọn sẽ được giữ theo file nếu còn tồn tại.")
        if ans != QMessageBox.StandardButton.Yes:
            return
        self.main.apply_imported_settings(new_settings, presets)
        QMessageBox.information(self, "Đã nhập cấu hình", "Đã áp dụng cấu hình mới.")

    def on_show(self) -> None:
        self.refresh_cache_info()
        self.refresh_usage_info()
        self.refresh_data_info()


# ============================================================================
# Giới thiệu
# ============================================================================
class AboutPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self._worker: ReportWorker | None = None
        self.ffmpeg_info = ""
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)
        root.addWidget(page_title(f"Giới thiệu — {config.APP_NAME} {config.VERSION}"))

        card = Card()
        desc = QLabel(
            "Ứng dụng Windows offline để ghép ngẫu nhiên các clip ngắn thành video dài và xuất hàng loạt theo từng bài nhạc. "
            "Không upload lên máy chủ, không sửa hoặc xóa source gốc.\n\n"
            "Mọi xử lý diễn ra cục bộ trên máy bạn. Chỉ bước cài FFmpeg hoặc tải thư viện build cần kết nối mạng."
        )
        desc.setWordWrap(True)
        card.add_widget(desc)
        guide = QLabel(
            "Hướng dẫn nhanh:\n"
            "1. Tạo video: thêm clip nguồn (file/thư mục), thêm nhạc và tích các bài muốn xuất.\n"
            "2. Chọn thời lượng (theo bài nhạc hoặc tùy chỉnh), số phiên bản, cách đặt tên và thư mục lưu.\n"
            "3. Tùy chọn nâng cao: chế độ random, âm thanh, phương thức xử lý, khung hình và tỷ lệ.\n"
            "4. Xem trước / Lập hàng đợi để kiểm tra, rồi Chạy hàng đợi hoặc Bắt đầu xuất.\n"
            "5. Hàng đợi hiển thị tiến độ, bộ mã hóa thực tế, thời gian xử lý và dự kiến xong; có thể tạm dừng hoặc dừng."
        )
        guide.setObjectName("hint")
        guide.setWordWrap(True)
        guide.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card.add_widget(guide)
        root.addWidget(card)

        card2 = Card("FFmpeg & GPU")
        self.lbl_ff = QLabel("")
        self.lbl_ff.setWordWrap(True)
        self.lbl_ff.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card2.add_widget(self.lbl_ff)
        row = QHBoxLayout()
        self.btn_check = make_button("Kiểm tra FFmpeg/GPU", "primary",
                                     "Kiểm tra phiên bản và encode thử từng bộ mã hóa CPU/GPU")
        row.addWidget(self.btn_check)
        row.addStretch(1)
        card2.add_layout(row)
        self.txt_report = QPlainTextEdit()
        self.txt_report.setReadOnly(True)
        self.txt_report.setMinimumHeight(150)
        self.txt_report.setPlaceholderText("Nhấn 'Kiểm tra FFmpeg/GPU' để xem chi tiết.")
        card2.add_widget(self.txt_report)
        root.addWidget(card2)

        card3 = Card("Dữ liệu ứng dụng")
        self.lbl_data = QLabel("")
        self.lbl_data.setObjectName("hint")
        self.lbl_data.setWordWrap(True)
        self.lbl_data.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card3.add_widget(self.lbl_data)
        row = QHBoxLayout()
        self.btn_open_data = make_button("Mở thư mục dữ liệu")
        row.addWidget(self.btn_open_data)
        row.addStretch(1)
        card3.add_layout(row)
        root.addWidget(card3)
        root.addStretch(1)

        self.btn_check.clicked.connect(self.run_check)
        self.btn_open_data.clicked.connect(lambda: open_in_explorer(config.DATA_DIR) if config.DATA_DIR.is_dir() else None)
        self.refresh_ffmpeg_summary()
        self.refresh_data_info()

    def refresh_ffmpeg_summary(self) -> None:
        if ffmpeg_path() and ffprobe_path():
            ver = ffmpeg_version() or "FFmpeg"
            self.ffmpeg_info = ver
            self.lbl_ff.setText(f"✓ {ver}\nFFmpeg: {ffmpeg_path()}\nFFprobe: {ffprobe_path()}")
        else:
            self.ffmpeg_info = "Chưa có FFmpeg"
            self.lbl_ff.setText("✗ Chưa tìm thấy FFmpeg/FFprobe. Hãy chạy Setup-FFmpeg.bat trong thư mục ứng dụng "
                                "hoặc đặt ffmpeg.exe, ffprobe.exe vào thư mục bin/.")

    def refresh_data_info(self) -> None:
        self.lbl_data.setText(f"Thư mục dữ liệu: {config.DATA_DIR}\n"
                              f"Kích thước: {fmt_bytes(dir_size(config.DATA_DIR))} • "
                              f"Gồm settings.json, presets.json, history.json, usage.json, cache/, logs/")

    def run_check(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        self.btn_check.setEnabled(False)
        self.txt_report.setPlainText("Đang kiểm tra (encode thử từng bộ mã hóa)…")
        self._worker = ReportWorker(self)
        self._worker.report_ready.connect(self._on_report)
        self._worker.finished.connect(lambda: self.btn_check.setEnabled(True))
        self._worker.start()

    def _on_report(self, rep: dict) -> None:
        if "error" in rep:
            self.txt_report.setPlainText(f"Lỗi kiểm tra: {rep['error']}")
            return
        lines: list[str] = []
        if not rep.get("ffmpeg_found"):
            lines.append("✗ Không tìm thấy FFmpeg. Chạy Setup-FFmpeg.bat hoặc đặt ffmpeg.exe vào bin/.")
        else:
            lines.append(f"✓ FFmpeg: {rep.get('ffmpeg_version') or 'không rõ phiên bản'}")
            lines.append(f"  {rep.get('ffmpeg_path')}")
            lines.append(f"✓ FFprobe: {rep.get('ffprobe_path')}")
            lines.append("")
            lines.append("Bộ mã hóa H.264 có trong FFmpeg: " + (", ".join(rep.get("encoders_listed") or []) or "không có"))
            lines.append("Kiểm tra encode thử thực tế:")
            names = {"libx264": "CPU libx264", "h264_nvenc": "GPU NVIDIA NVENC",
                     "h264_amf": "GPU AMD AMF", "h264_qsv": "GPU Intel Quick Sync (QSV)"}
            for key, label in names.items():
                res = (rep.get("encoders_tested") or {}).get(key)
                if res is None:
                    lines.append(f"  – {label}: không có trong FFmpeg")
                elif res.get("ok"):
                    lines.append(f"  ✓ {label}: Hoạt động")
                else:
                    lines.append(f"  ✗ {label}: {res.get('message')}")
            lines.append("")
            working = rep.get("working_gpu") or []
            if working:
                pretty = [config.GPU_ENCODERS.get(k, k) for k in working]
                lines.append("GPU encoder hoạt động: " + ", ".join(pretty))
            else:
                lines.append("Không có GPU encoder hoạt động — hãy dùng Auto hoặc CPU Render.")
            lines.append("Phương thức Auto sẽ tự chọn Fast Mix (nếu source phù hợp) → GPU khả dụng → CPU libx264.")
        self.ffmpeg_info = rep.get("ffmpeg_version") or "Chưa có FFmpeg"
        self.txt_report.setPlainText("\n".join(lines))

    def on_show(self) -> None:
        self.refresh_ffmpeg_summary()
        self.refresh_data_info()

    def shutdown(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            try:
                self._worker.wait(1000)
            except Exception:
                pass

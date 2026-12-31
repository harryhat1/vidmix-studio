"""Giao diện hiệu ứng video: bảng điều khiển dùng chung (trang Tạo video) và hộp thoại (Hàng đợi)."""
from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QSpinBox,
    QVBoxLayout, QWidget,
)

from . import effects as fx
from . import storage
from .engine import ExportEngine
from .widgets import make_button, scale_ui

_BOOL_LABELS: list[tuple[str, str, str]] = [
    ("grayscale", "Đen trắng", "Chuyển video sang thang độ xám (không màu)."),
    ("sepia", "Sepia", "Tông màu nâu cổ điển (ảnh cũ)."),
    ("mirror", "Lật ngang", "Lật hình theo chiều ngang (như soi gương)."),
    ("vignette", "Tối góc", "Làm tối bốn góc khung hình để nổi bật chủ thể."),
    ("sharpen", "Làm nét", "Tăng độ sắc nét nhẹ (unsharp)."),
    ("grain", "Nhiễu phim", "Thêm hạt nhiễu chuyển động kiểu phim nhựa."),
]


OVERLAY_FILTER = "Lớp phủ (*.mov *.mp4 *.m4v *.mkv *.avi *.png);;Tất cả file (*.*)"
FILE_KEY = "file:"     # mục lớp phủ là file của người dùng
ADD_KEY = "+add"       # mục "Thêm file từ máy…"
PREVIEW_W, PREVIEW_H = 400, 226


class _PreviewWorker(QThread):
    """Dựng một khung hình xem thử ngoài luồng giao diện."""

    done = Signal(int, bytes, str)

    def __init__(self, ticket: int, clip, settings: dict, values: dict, parent=None):
        super().__init__(parent)
        self.ticket, self.clip, self.settings, self.values = ticket, clip, dict(settings), dict(values)

    def run(self) -> None:  # noqa: D401
        try:
            self.done.emit(self.ticket, ExportEngine().render_preview(self.clip, self.settings, self.values), "")
        except Exception as e:  # noqa: BLE001
            self.done.emit(self.ticket, b"", str(e))


class PreviewBox(QWidget):
    """Ô xem thử: dựng lại khi hiệu ứng đổi, mỗi lúc chỉ chạy một tiến trình FFmpeg."""

    def __init__(self, sample: Callable[[], tuple | None], parent: QWidget | None = None):
        super().__init__(parent)
        self._sample = sample          # trả về (clip, settings) hoặc None
        self._values: dict = fx.default_effects()
        self._ticket = 0
        self._shown = 0
        self._worker: _PreviewWorker | None = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.image = QLabel("Xem thử")
        self.image.setObjectName("previewBox")
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image.setWordWrap(True)
        self.image.setFixedSize(PREVIEW_W, PREVIEW_H)
        self.note = QLabel("")
        self.note.setObjectName("hint")
        self.note.setWordWrap(True)
        self.note.setFixedWidth(PREVIEW_W)
        self.note.setMinimumHeight(36)
        self.note.setAlignment(Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.image)
        lay.addWidget(self.note)
        lay.addStretch(1)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(350)
        self._timer.timeout.connect(self._start)

    def request(self, values: dict) -> None:
        self._values = fx.normalize_effects(values)
        self._ticket += 1
        if self.isVisible():
            self._timer.start()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._timer.start()

    def _start(self) -> None:
        if self._worker is not None or not self.isVisible():
            return   # đang dựng: khi xong sẽ tự dựng lại nếu cấu hình đã đổi
        sample = self._sample()
        if not sample:
            self.image.setPixmap(QPixmap())
            self.image.setText("Thêm clip hoặc ảnh vào kho nguồn để xem thử")
            self.note.setText("")
            return
        clip, settings = sample
        self.note.setText("Đang dựng khung xem thử…")
        self._worker = _PreviewWorker(self._ticket, clip, settings, self._values, self)
        self._worker.done.connect(self._on_done)
        self._worker.finished.connect(self._on_finished)
        self._worker.start()

    def _on_done(self, ticket: int, png: bytes, err: str) -> None:
        self._shown = ticket
        pm = QPixmap()
        if png and pm.loadFromData(png, "PNG"):
            self.image.setPixmap(pm.scaled(PREVIEW_W, PREVIEW_H, Qt.AspectRatioMode.KeepAspectRatio,
                                           Qt.TransformationMode.SmoothTransformation))
            clip = self._worker.clip if self._worker else None
            self.note.setText((f"Khung hình từ {os.path.basename(clip.path)}. " if clip else "")
                              + "Fade, chuyển cảnh, chuyển động ảnh chỉ thấy khi xuất.")
        else:
            self.image.setPixmap(QPixmap())
            self.image.setText("Không dựng được khung xem thử")
            self.note.setText(err[:140])
            self.note.setToolTip(err)

    def _on_finished(self) -> None:
        w, self._worker = self._worker, None
        if w is not None:
            w.deleteLater()
        if self._shown != self._ticket:
            self._timer.start()

    def shutdown(self) -> None:
        self._timer.stop()
        if self._worker is not None:
            self._worker.wait(65000)


class EffectsPanel(QWidget):
    """Bảng điều khiển hiệu ứng dùng chung cho trang Tạo video và Hàng đợi."""

    changed = Signal(dict)

    def __init__(self, sample: Callable[[], tuple | None] | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self._loading = False
        self._overlay_index = 0
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(16)
        root = QVBoxLayout()
        root.setSpacing(10)
        outer.addLayout(root, 1)
        self.preview: PreviewBox | None = None
        if sample is not None:
            self.preview = PreviewBox(sample)
            outer.addWidget(self.preview)


        def lab(text: str, tip: str = "") -> QLabel:
            l = QLabel(text)
            if tip:
                l.setToolTip(tip)
            return l

        self.spin_fade_in = self._dspin(0.0, fx.FADE_MAX, 0.25, " s",
                                        "Hiệu ứng mờ dần vào đầu video (0 = tắt), tối đa 5 giây.")
        self.spin_fade_out = self._dspin(0.0, fx.FADE_MAX, 0.25, " s",
                                         "Hiệu ứng mờ dần ra cuối video (0 = tắt), tối đa 5 giây.")
        self.spin_border = self._spin(0, fx.BORDER_MAX, " px",
                                      "Thêm viền trắng bao quanh hình, đơn vị pixel (0 = tắt).")
        self.spin_bright = self._spin(-fx.PCT_VOLUME_MAX, fx.PCT_VOLUME_MAX, " %",
                                      "Tăng/giảm độ sáng (-50% … +50%).")
        self.spin_contrast = self._spin(-fx.PCT_VOLUME_MAX, fx.PCT_VOLUME_MAX, " %",
                                        "Tăng/giảm độ tương phản (-50% … +50%).")
        self.spin_sat = self._spin(-fx.PCT_SAT_MAX, fx.PCT_SAT_MAX, " %",
                                   "Tăng/giảm độ bão hòa màu (-100% … +100%).")

        style = QGridLayout()
        style.setHorizontalSpacing(10)
        style.setVerticalSpacing(8)
        style.setColumnStretch(4, 1)
        self.cmb_look = self._combo(fx.LOOKS, "Tông màu dựng sẵn cho cả video.")
        self.cmb_transition = self._combo(fx.TRANSITIONS, "Hiệu ứng ở chỗ nối giữa các clip / ảnh trong video.")
        self.cmb_overlay = self._combo({}, "Lớp hiệu ứng chuyển động phủ lên toàn bộ video, tự lặp liền mạch.\n"
                                           "File bạn thêm (MOV nền trong suốt, video nền đen, PNG trong suốt) "
                                           "được nhớ lại cho lần sau.")
        self.cmb_overlay.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cmb_overlay.view().setMinimumWidth(320)
        self._reload_overlays("none")
        self.spin_opacity = self._spin(fx.OPACITY_MIN, fx.OPACITY_MAX, " %", "Độ đậm của lớp phủ.")
        self.spin_opacity.setValue(100)
        self.btn_overlay_file = make_button("Bỏ khỏi danh sách", "", "Xóa file này khỏi danh sách lớp phủ (không xóa file gốc trên máy)")
        self.btn_overlay_file.clicked.connect(self._remove_overlay_file)
        self.lbl_overlay_file = QLabel("")
        self.lbl_overlay_file.setObjectName("hint")
        style.addWidget(lab("Tông màu:"), 0, 0)
        style.addWidget(self.cmb_look, 0, 1)
        style.addWidget(lab("Chuyển cảnh:"), 0, 2)
        style.addWidget(self.cmb_transition, 0, 3)
        style.addWidget(lab("Lớp phủ:"), 1, 0)
        style.addWidget(self.cmb_overlay, 1, 1)
        style.addWidget(lab("Độ đậm:"), 1, 2)
        style.addWidget(self.spin_opacity, 1, 3)
        style.addWidget(self.btn_overlay_file, 2, 1)
        style.addWidget(self.lbl_overlay_file, 2, 2, 1, 3)
        style.addWidget(lab("Fade vào:", "Mờ dần từ đen ở đầu video"), 3, 0)
        style.addWidget(self.spin_fade_in, 3, 1)
        style.addWidget(lab("Fade ra:", "Mờ dần về đen ở cuối video"), 3, 2)
        style.addWidget(self.spin_fade_out, 3, 3)
        style.addWidget(lab("Viền trắng:", "Viền trắng bao quanh khung hình"), 4, 0)
        style.addWidget(self.spin_border, 4, 1)

        style.addWidget(lab("Độ sáng:", "Độ sáng hình ảnh"), 4, 2)
        style.addWidget(self.spin_bright, 4, 3)
        style.addWidget(lab("Tương phản:", "Độ tương phản hình ảnh"), 5, 0)
        style.addWidget(self.spin_contrast, 5, 1)
        style.addWidget(lab("Bão hòa:", "Độ bão hòa màu"), 5, 2)
        style.addWidget(self.spin_sat, 5, 3)

        root.addLayout(style)

        checks = QGridLayout()
        checks.setHorizontalSpacing(16)
        checks.setVerticalSpacing(8)
        self.checks: dict[str, QCheckBox] = {}
        for key, text, tip in _BOOL_LABELS:
            cb = QCheckBox(text)
            cb.setToolTip(tip)
            cb.toggled.connect(self._on_control)
            self.checks[key] = cb
            n = len(self.checks) - 1
            checks.addWidget(cb, n // 3, n % 3)
        checks.setColumnStretch(3, 1)
        root.addLayout(checks)

        foot = QHBoxLayout()
        foot.setSpacing(10)
        self.btn_reset = make_button("Đặt lại mặc định", "link", "Tắt toàn bộ hiệu ứng (đưa các thanh trượt về 0).")
        self.btn_reset.clicked.connect(self.reset)
        self.lbl_desc = QLabel("")
        self.lbl_desc.setObjectName("hint")
        self.lbl_desc.setWordWrap(True)
        foot.addWidget(self.btn_reset)
        foot.addWidget(self.lbl_desc, 1)
        root.addLayout(foot)

        for sp in (self.spin_fade_in, self.spin_fade_out, self.spin_border,
                   self.spin_bright, self.spin_contrast, self.spin_sat, self.spin_opacity):
            sp.valueChanged.connect(self._on_control)
        self.cmb_look.currentIndexChanged.connect(self._on_control)
        self.cmb_transition.currentIndexChanged.connect(self._on_control)
        self.cmb_overlay.currentIndexChanged.connect(self._on_overlay_changed)
        self.cmb_overlay.activated.connect(self._on_overlay_activated)
        root.addStretch(1)
        self._refresh()

    @staticmethod
    def _combo(items: dict[str, str], tip: str) -> QComboBox:
        cmb = QComboBox()
        for key, text in items.items():
            cmb.addItem(text, key)
        cmb.setMinimumWidth(150)
        cmb.setToolTip(tip)
        return cmb

    def _reload_overlays(self, kind: str, path: str = "") -> None:
        """Dựng lại danh sách lớp phủ: có sẵn + file đã thêm trước đây, rồi chọn mục (kind, path)."""
        cmb = self.cmb_overlay
        cmb.blockSignals(True)
        cmb.clear()
        for key, text in fx.OVERLAYS.items():
            if key != "custom":
                cmb.addItem(text, key)
        saved = [p for p in storage.load_overlays() if os.path.isfile(p)]
        if kind == "custom" and path and path not in saved:
            saved.insert(0, path)
        if saved:
            cmb.insertSeparator(cmb.count())
        want = cmb.findData(kind) if kind != "custom" else -1
        for p in saved:
            cmb.addItem(os.path.basename(p) + ("" if os.path.isfile(p) else "  (không tìm thấy file)"), FILE_KEY + p)
            cmb.setItemData(cmb.count() - 1, p, Qt.ItemDataRole.ToolTipRole)
            if kind == "custom" and p == path:
                want = cmb.count() - 1
        cmb.insertSeparator(cmb.count())
        cmb.addItem("＋ Thêm file từ máy…", ADD_KEY)
        cmb.setCurrentIndex(max(0, want))
        self._overlay_index = cmb.currentIndex()
        cmb.blockSignals(False)

    def _overlay_choice(self) -> tuple[str, str]:
        """(kiểu lớp phủ, đường dẫn file riêng)."""
        data = str(self.cmb_overlay.currentData() or "none")
        if data.startswith(FILE_KEY):
            return "custom", data[len(FILE_KEY):]
        return ("none", "") if data == ADD_KEY else (data, "")

    def _on_overlay_changed(self, *_args) -> None:
        if self.cmb_overlay.currentData() == ADD_KEY:
            return   # xử lý ở _on_overlay_activated
        self._overlay_index = self.cmb_overlay.currentIndex()
        self._on_control()

    def _on_overlay_activated(self, _index: int) -> None:
        if self.cmb_overlay.currentData() != ADD_KEY:
            return
        self.cmb_overlay.setCurrentIndex(self._overlay_index)   # bấm Hủy thì giữ lựa chọn cũ
        saved = storage.load_overlays()
        files, _ = QFileDialog.getOpenFileNames(self, "Thêm file lớp phủ (chọn được nhiều file)",
                                                os.path.dirname(saved[0]) if saved else "", OVERLAY_FILTER)
        if files:
            self.add_overlay_files(files)

    def add_overlay_files(self, files: list[str]) -> None:
        files = [os.path.normpath(f) for f in files]
        storage.add_overlays(files)
        self._reload_overlays("custom", files[0])
        self._on_control()

    def _remove_overlay_file(self) -> None:
        kind, path = self._overlay_choice()
        if kind == "custom":
            storage.remove_overlay(path)
            self._reload_overlays("none")
            self._on_control()

    def showEvent(self, event) -> None:  # noqa: N802
        """Nhận các file vừa được thêm ở nơi khác (trang Tạo video / hộp thoại Hàng đợi)."""
        super().showEvent(event)
        self._reload_overlays(*self._overlay_choice())
        self._refresh()

    def _refresh_overlay_row(self) -> None:
        kind, path = self._overlay_choice()
        self.spin_opacity.setEnabled(kind != "none")
        self.btn_overlay_file.setVisible(kind == "custom")
        self.lbl_overlay_file.setVisible(kind == "custom")
        self.lbl_overlay_file.setText(path)
        self.lbl_overlay_file.setToolTip(path)

    def _refresh(self) -> None:
        self._refresh_overlay_row()
        self._update_desc()
        if self.preview is not None:
            self.preview.request(self.values())

    def shutdown(self) -> None:
        if self.preview is not None:
            self.preview.shutdown()

    @staticmethod
    def _dspin(lo: float, hi: float, step: float, suffix: str, tip: str) -> QDoubleSpinBox:
        sp = QDoubleSpinBox()
        sp.setRange(lo, hi)
        sp.setSingleStep(step)
        sp.setDecimals(2 if step < 1 else 1)
        sp.setSuffix(suffix)
        sp.setFixedWidth(102)
        sp.setToolTip(tip)
        return sp

    @staticmethod
    def _spin(lo: int, hi: int, suffix: str, tip: str) -> QSpinBox:
        sp = QSpinBox()
        sp.setRange(lo, hi)
        sp.setSuffix(suffix)
        sp.setFixedWidth(94)
        sp.setToolTip(tip)
        return sp

    # ------------------------------------------------------------- values
    def values(self) -> dict:
        raw = {
            "fade_in": self.spin_fade_in.value(),
            "fade_out": self.spin_fade_out.value(),
            "brightness": self.spin_bright.value(),
            "contrast": self.spin_contrast.value(),
            "saturation": self.spin_sat.value(),
            "border": self.spin_border.value(),
            "look": self.cmb_look.currentData(),
            "transition": self.cmb_transition.currentData(),
            "overlay": self._overlay_choice()[0],
            "overlay_file": self._overlay_choice()[1],
            "overlay_opacity": self.spin_opacity.value(),
        }
        for key, cb in self.checks.items():
            raw[key] = cb.isChecked()
        return fx.normalize_effects(raw)

    def set_values(self, values) -> None:
        f = fx.normalize_effects(values)
        self._loading = True
        try:
            self.spin_fade_in.setValue(float(f["fade_in"]))
            self.spin_fade_out.setValue(float(f["fade_out"]))
            self.spin_bright.setValue(int(f["brightness"]))
            self.spin_contrast.setValue(int(f["contrast"]))
            self.spin_sat.setValue(int(f["saturation"]))
            self.spin_border.setValue(int(f["border"]))
            for key, cb in self.checks.items():
                cb.setChecked(bool(f[key]))
            if f["overlay"] == "custom" and os.path.isfile(f["overlay_file"]):
                storage.add_overlays([f["overlay_file"]] if f["overlay_file"] not in storage.load_overlays() else [])
            self._reload_overlays(f["overlay"], f["overlay_file"])
            self.spin_opacity.setValue(int(f["overlay_opacity"]))
            for cmb, key in ((self.cmb_look, "look"), (self.cmb_transition, "transition")):
                cmb.setCurrentIndex(max(0, cmb.findData(f[key])))
        finally:
            self._loading = False
        self._refresh()

    def reset(self) -> None:
        self.set_values(fx.default_effects())
        self._on_control()

    def _on_control(self, *_args) -> None:
        if self._loading:
            return
        self._refresh()
        self.changed.emit(self.values())

    def _update_desc(self) -> None:
        desc = fx.describe_effects(self.values())
        self.lbl_desc.setText(("Đang bật: " + desc) if desc else "Không có hiệu ứng nào được bật.")


class EffectsDialog(QDialog):
    """Hộp thoại chọn bộ hiệu ứng cho một video hoặc áp dụng hàng loạt ở Hàng đợi."""

    def __init__(self, parent: QWidget | None, title: str, values=None, bulk: bool = False,
                 initial_target: str = "all", sample: Callable[[], tuple | None] | None = None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(1000 if sample else 640)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(12)

        head = QLabel(title)
        head.setObjectName("cardTitle")
        lay.addWidget(head)

        self.cmb_target: QComboBox | None = None
        if bulk:
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(QLabel("Áp dụng cho:"))
            self.cmb_target = QComboBox()
            self.cmb_target.addItem("Tất cả video trong hàng đợi", "all")
            self.cmb_target.addItem("Chỉ video chưa hoàn thành (Chờ / Lỗi / Đã dừng)", "undone")
            self.cmb_target.addItem("Các video đang chọn trong bảng", "selected")
            idx = self.cmb_target.findData(initial_target)
            self.cmb_target.setCurrentIndex(idx if idx >= 0 else 0)
            row.addWidget(self.cmb_target, 1)
            lay.addLayout(row)
            hint = QLabel("Video đã xuất mà bị đổi hiệu ứng sẽ được chuyển về trạng thái 'Chờ' "
                          "để xuất lại khi bấm Chạy hàng đợi.")
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            lay.addWidget(hint)

        self.panel = EffectsPanel(sample)
        self.finished.connect(lambda _r: self.panel.shutdown())
        self.panel.set_values(values)
        lay.addWidget(self.panel)
        scale_ui(self, getattr(parent.window(), "font_scale", 1.0) if parent is not None else 1.0)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        self.btn_cancel = make_button("Hủy")
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_ok = make_button("Đồng ý", "primary")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_ok)
        lay.addLayout(btns)

    def get_effects(self) -> dict:
        return self.panel.values()

    def target(self) -> str:
        if self.cmb_target is None:
            return ""
        return str(self.cmb_target.currentData() or "all")

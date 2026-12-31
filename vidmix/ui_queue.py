"""Trang 'Hàng đợi': bảng tiến độ, chạy/tạm dừng/dừng, xuất log."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QCursor
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QFrame, QHBoxLayout, QHeaderView, QLabel, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import config, storage
from .effects import default_effects, describe_effects, normalize_effects
from .engine import ExportCancelled
from .planner import MixJob, spread_motions
from .ui_effects import EffectsDialog
from .ui_pairs import build_motion_menu
from .util import fmt_duration, open_in_explorer
from .widgets import FillTable, make_button
from .workers import ExportWorker

COLUMNS = ["#", "Tên video", "Thời lượng", "Số clip", "Hiệu ứng", "Chuyển động ảnh", "Phương thức", "Tiến độ", "TG xử lý",
           "Dự kiến xong", "Trạng thái"]
COL_IDX, COL_NAME, COL_DUR, COL_CLIPS, COL_FX, COL_MOTION, COL_METHOD, COL_PROGRESS, COL_ELAPSED, COL_ETA, COL_STATUS = range(11)
TARGET_LABELS = {"all": "tất cả video", "undone": "video chưa hoàn thành", "selected": "video đang chọn"}


def fx_cell_text(fx) -> str:
    return describe_effects(fx) or "—"


class QueuePage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.jobs: list[MixJob] = []
        self.worker: ExportWorker | None = None
        self.queue_elapsed_total = 0.0
        self._run_started = 0.0
        self._run_indices: set[int] = set()
        self._log_lines: list[str] = []
        self._build_ui()
        self.timer = QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._update_buttons()
        self._tick()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        header = QHBoxLayout()
        title = QLabel("Hàng đợi xuất video")
        title.setObjectName("cardTitle")
        header.addWidget(title)
        header.addStretch(1)
        self.btn_open_out = make_button("Mở thư mục xuất", "", "Mở thư mục chứa video trong Windows Explorer")
        self.btn_log = make_button("Xuất log", "", "Lưu nhật ký hàng đợi và lỗi ra file .txt")
        header.addWidget(self.btn_open_out)
        header.addWidget(self.btn_log)
        root.addLayout(header)

        # thanh tổng quan
        bar = QFrame()
        bar.setObjectName("card")
        bl = QVBoxLayout(bar)
        bl.setContentsMargins(16, 10, 16, 10)
        bl.setSpacing(4)
        row1 = QHBoxLayout()
        self.lbl_total = QLabel("Chưa có video trong hàng đợi")
        self.lbl_total.setObjectName("summary")
        self.lbl_done = QLabel("")
        self.lbl_done.setObjectName("badge")
        row1.addWidget(self.lbl_total)
        row1.addStretch(1)
        row1.addWidget(self.lbl_done)
        bl.addLayout(row1)
        row2 = QHBoxLayout()
        self.lbl_time = QLabel("Tổng thời gian đã chạy: 0:00")
        self.lbl_time.setObjectName("hint")
        self.lbl_eta = QLabel("Dự kiến còn: —")
        self.lbl_eta.setObjectName("hint")
        row2.addWidget(self.lbl_time)
        row2.addStretch(1)
        row2.addWidget(self.lbl_eta)
        bl.addLayout(row2)
        root.addWidget(bar)

        # nút điều khiển
        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.btn_run = make_button("▶  Chạy hàng đợi", "primary", "Xuất các video chưa hoàn thành (kể cả video lỗi)")
        self.btn_pause = make_button("⏸  Tạm dừng", "", "Tạm dừng sau khi video hiện tại xử lý xong")
        self.btn_stop = make_button("⏹  Dừng", "danger", "Hủy tiến trình FFmpeg hiện tại, dọn file tạm, giữ video đã xong")
        self.btn_clear = make_button("Xóa hàng đợi", "", "Xóa danh sách trong hàng đợi (không xóa video đã xuất)")
        controls.addWidget(self.btn_run)
        controls.addWidget(self.btn_pause)
        controls.addWidget(self.btn_stop)
        controls.addStretch(1)
        controls.addWidget(self.btn_clear)
        root.addLayout(controls)

        # hiệu ứng: hàng loạt hoặc riêng từng video
        fx_row = QHBoxLayout()
        fx_row.setSpacing(8)
        self.btn_fx_bulk = make_button("✨  Hiệu ứng hàng loạt…", "",
                                       "Chọn bộ hiệu ứng rồi áp dụng cho nhiều video trong hàng đợi "
                                       "(tất cả, video chưa xong hoặc các video đang chọn)")
        self.btn_fx_row = make_button("Hiệu ứng video đang chọn…", "",
                                      "Sửa hiệu ứng riêng cho (các) video đang chọn trong bảng.\n"
                                      "Nhấp đúp vào một dòng cũng mở hộp thoại này.")
        self.btn_motion = make_button("Chuyển động ảnh ▾", "", "Chọn kiểu chuyển động ảnh cho (các) video đang chọn trong bảng")
        self.lbl_fx_hint = QLabel("Video đã xuất mà đổi hiệu ứng sẽ về 'Chờ' để xuất lại.")
        self.lbl_fx_hint.setObjectName("hint")
        fx_row.addWidget(self.btn_fx_bulk)
        fx_row.addWidget(self.btn_fx_row)
        fx_row.addWidget(self.btn_motion)
        self.lbl_fx_hint.setWordWrap(True)
        fx_row.addWidget(self.lbl_fx_hint, 1)
        root.addLayout(fx_row)

        # bảng
        self.table = FillTable(0, len(COLUMNS))
        self.table.fill_column = COL_NAME
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        hh.moveSection(COL_STATUS, COL_NAME + 1)      # trạng thái đứng ngay sau tên để luôn nhìn thấy
        hh.moveSection(hh.visualIndex(COL_PROGRESS), COL_NAME + 2)
        for col, w in ((COL_IDX, 38), (COL_STATUS, 104), (COL_DUR, 82), (COL_CLIPS, 60), (COL_FX, 110), (COL_MOTION, 126), (COL_METHOD, 100),
                       (COL_PROGRESS, 84), (COL_ELAPSED, 72), (COL_ETA, 104)):
            self.table.setColumnWidth(col, w)
        self.table.verticalHeader().setDefaultSectionSize(36)
        root.addWidget(self.table, 1)

        # nhật ký
        log_head = QHBoxLayout()
        lt = QLabel("Nhật ký")
        lt.setObjectName("hint")
        log_head.addWidget(lt)
        log_head.addStretch(1)
        root.addLayout(log_head)
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMaximumHeight(110)
        self.txt_log.setPlaceholderText("Nhật ký xử lý và lỗi sẽ hiện ở đây…")
        root.addWidget(self.txt_log)

        # tín hiệu
        self.btn_run.clicked.connect(self.start_run)
        self.btn_pause.clicked.connect(self.toggle_pause)
        self.btn_stop.clicked.connect(self.stop_run)
        self.btn_clear.clicked.connect(self.clear_queue)
        self.btn_log.clicked.connect(self.export_log)
        self.btn_open_out.clicked.connect(self.open_output_folder)
        self.btn_fx_bulk.clicked.connect(self.on_bulk_effects)
        self.btn_fx_row.clicked.connect(lambda: self.on_row_effects())
        self.btn_motion.clicked.connect(lambda: self.on_motion_menu())
        self.table.cellDoubleClicked.connect(self._on_cell_double_clicked)
        self.table.itemSelectionChanged.connect(self._update_buttons)

    # ------------------------------------------------------------- helpers
    def is_running(self) -> bool:
        return self.worker is not None and self.worker.isRunning()

    def set_jobs(self, jobs: list[MixJob], ask_replace: bool = True) -> bool:
        if self.is_running():
            QMessageBox.information(self, "Hàng đợi đang chạy",
                                    "Không thể thay hàng đợi khi đang xuất. Hãy đợi hoàn tất hoặc bấm Dừng.")
            return False
        unfinished = [j for j in self.jobs if j.status != "done"]
        if ask_replace and self.jobs and unfinished:
            ans = QMessageBox.question(
                self, "Thay thế hàng đợi",
                f"Hàng đợi hiện tại còn {len(unfinished)} video chưa hoàn thành.\n"
                "Thay thế bằng hàng đợi mới? (Video đã xuất vẫn được giữ.)")
            if ans != QMessageBox.StandardButton.Yes:
                return False
        self.jobs = list(jobs)
        self.main.queue_jobs = self.jobs
        self.queue_elapsed_total = 0.0
        self._run_started = 0.0
        self._run_indices = set()
        self._log_lines = []
        self.txt_log.clear()
        self._rebuild_table()
        self._update_buttons()
        self._tick()
        return True

    def _rebuild_table(self) -> None:
        self.table.setRowCount(0)
        for i, job in enumerate(self.jobs):
            self.table.insertRow(i)
            self._fill_row(i, job)

    def _set_item(self, row: int, col: int, text: str, tooltip: str = "",
                  align: Qt.AlignmentFlag | None = None) -> QTableWidgetItem:
        it = self.table.item(row, col)
        if it is None:
            it = QTableWidgetItem()
            if align is not None:
                it.setTextAlignment(align)
            self.table.setItem(row, col, it)
        it.setText(text)
        it.setToolTip(tooltip or text)
        return it

    def _fill_row(self, row: int, job: MixJob) -> None:
        fx_text = fx_cell_text(getattr(job, "effects", None))
        fx_tip = ("Hiệu ứng của video này: " + fx_text) if fx_text != "—" else \
            "Chưa có hiệu ứng. Nhấp đúp vào dòng hoặc dùng nút 'Hiệu ứng video đang chọn…' để thêm."
        self._set_item(row, COL_IDX, str(row + 1), align=Qt.AlignmentFlag.AlignCenter)
        self._set_item(row, COL_NAME, job.name + ".mp4", job.out_path)
        self._set_item(row, COL_DUR, fmt_duration(job.duration), align=Qt.AlignmentFlag.AlignCenter)
        self._set_item(row, COL_CLIPS, str(len(job.segments)), align=Qt.AlignmentFlag.AlignCenter)
        self._set_item(row, COL_FX, fx_text, fx_tip, align=Qt.AlignmentFlag.AlignCenter)
        self._set_motion_cell(row)
        self._set_item(row, COL_METHOD, job.method_used or "—", align=Qt.AlignmentFlag.AlignCenter)
        self._set_item(row, COL_ELAPSED, "—", align=Qt.AlignmentFlag.AlignCenter)
        self._set_item(row, COL_ETA, "—", align=Qt.AlignmentFlag.AlignCenter)
        status = "Chờ" if job.status == "pending" else job.status
        self._set_item(row, COL_STATUS, status)
        bar = QProgressBar()
        bar.setRange(0, 1000)
        bar.setValue(0)
        bar.setTextVisible(True)
        bar.setFormat("%p%")
        bar.setFixedHeight(16)
        wrap = QWidget()
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(4, 2, 4, 2)
        wl.addWidget(bar)
        self.table.setCellWidget(row, COL_PROGRESS, wrap)
        self._progress_bar(row).setValue(0)

    def _progress_bar(self, row: int) -> QProgressBar:
        w = self.table.cellWidget(row, COL_PROGRESS)
        return w.findChild(QProgressBar) if w is not None else None  # type: ignore[return-value]

    def _set_progress(self, row: int, frac: float) -> None:
        bar = self._progress_bar(row)
        if bar is not None:
            bar.setValue(int(max(0.0, min(1.0, frac)) * 1000))

    def _update_buttons(self) -> None:
        running = self.is_running()
        paused = bool(self.worker is not None and self.worker.is_paused())
        has_pending = any(j.status != "done" for j in self.jobs)
        self.btn_run.setEnabled((not running) and bool(self.jobs) and has_pending)
        self.btn_pause.setEnabled(running)
        self.btn_pause.setText("▶  Tiếp tục" if paused else "⏸  Tạm dừng")
        self.btn_stop.setEnabled(running)
        self.btn_clear.setEnabled((not running) and bool(self.jobs))
        self.btn_log.setEnabled(bool(self.jobs) or bool(self._log_lines))
        self.btn_fx_bulk.setEnabled((not running) and bool(self.jobs))
        self.btn_fx_row.setEnabled((not running) and bool(self._selected_rows()))
        self.btn_motion.setEnabled((not running) and bool(self._selected_rows()))
        self.lbl_fx_hint.setEnabled(bool(self.jobs))

    # ---------------------------------------------------- effects helpers
    def _selected_rows(self) -> list[int]:
        """Các dòng đang chọn (hoặc dòng hiện tại nếu chưa chọn dòng nào)."""
        rows: set[int] = set()
        try:
            sel = self.table.selectionModel()
            if sel is not None:
                rows = {i.row() for i in sel.selectedRows()}
        except Exception:
            rows = set()
        if not rows:
            cur = self.table.currentRow()
            if cur >= 0:
                rows = {cur}
        return sorted(r for r in rows if 0 <= r < len(self.jobs))

    def _mark_pending(self, row: int) -> None:
        """Đưa 1 video về trạng thái 'Chờ' để lần chạy tới sẽ xuất lại."""
        job = self.jobs[row]
        job.status = "pending"
        job.error = ""
        job.method_used = ""
        job.work_done = 0.0
        job.work_total = max(job.duration + 1.0, 1.0)
        job.started_at = 0.0
        job.finished_at = 0.0
        job.elapsed = 0.0
        self._set_progress(row, 0.0)
        self._set_item(row, COL_METHOD, "—", align=Qt.AlignmentFlag.AlignCenter)
        self._set_item(row, COL_ELAPSED, "—", align=Qt.AlignmentFlag.AlignCenter)
        self._set_item(row, COL_ETA, "—", align=Qt.AlignmentFlag.AlignCenter)
        it = self._set_item(row, COL_STATUS, "Chờ")
        it.setData(Qt.ItemDataRole.ForegroundRole, None)
        it.setToolTip(self.jobs[row].out_path)

    def _apply_effects_to_row(self, row: int, fx: dict) -> tuple[bool, bool]:
        """Áp dụng bộ hiệu ứng cho 1 video. Trả về (có thay đổi, video đã xuất cần xuất lại)."""
        if not (0 <= row < len(self.jobs)):
            return False, False
        job = self.jobs[row]
        new = normalize_effects(fx)
        if new == normalize_effects(getattr(job, "effects", None)):
            return False, False
        was_done = job.status == "done"
        job.effects = new
        text = fx_cell_text(new)
        tip = ("Hiệu ứng của video này: " + text) if text != "—" else "Không có hiệu ứng."
        self._set_item(row, COL_FX, text, tip, align=Qt.AlignmentFlag.AlignCenter)
        if was_done:
            self._mark_pending(row)
        return True, was_done

    def apply_effects_to_rows(self, rows: list[int], fx: dict) -> tuple[int, int]:
        """Áp dụng hiệu ứng cho nhiều dòng; trả về (số video thay đổi, số video đã xuất cần xuất lại)."""
        changed = requeued = 0
        for r in rows:
            ch, rq = self._apply_effects_to_row(r, fx)
            changed += int(ch)
            requeued += int(rq)
        if changed:
            self._update_buttons()
            self._tick()
        return changed, requeued

    def _log_effects_change(self, prefix: str, fx: dict, changed: int, total: int, requeued: int) -> None:
        desc = describe_effects(fx) or "Không hiệu ứng"
        msg = f"{prefix}: {changed}/{total} video thay đổi → {desc}."
        if requeued:
            msg += f" {requeued} video đã xuất được đánh dấu 'Chờ' để xuất lại."
        self._append_log(msg)

    def _preview_sample(self, row: int) -> tuple | None:
        """Clip đầu của video + cấu hình khung hình, dùng cho ô xem thử trong hộp thoại hiệu ứng."""
        if 0 <= row < len(self.jobs) and self.jobs[row].segments:
            return self.jobs[row].segments[0].clip, self.main.settings
        return None

    def _default_fx_for_dialog(self) -> dict:
        rows = self._selected_rows()
        if len(rows) == 1:
            return normalize_effects(getattr(self.jobs[rows[0]], "effects", None))
        for job in self.jobs:
            f = normalize_effects(getattr(job, "effects", None))
            if f != default_effects():
                return f
        return default_effects()

    # ------------------------------------------------- chuyển động ảnh
    @staticmethod
    def _has_image(job: MixJob) -> bool:
        return any(s.clip.is_image for s in job.segments)

    def _set_motion_cell(self, row: int) -> None:
        job = self.jobs[row]
        if self._has_image(job):
            text = config.VIDEO_MOTIONS.get(job.motion, "Theo chung")
            tip = "Nhấp đúp để chọn kiểu chuyển động ảnh cho video này."
        else:
            text, tip = "—", "Video này không dùng ảnh."
        self._set_item(row, COL_MOTION, text, tip, align=Qt.AlignmentFlag.AlignCenter)

    def on_motion_menu(self, clicked: int | None = None) -> None:
        if self.is_running():
            return
        picked = self._selected_rows()
        if clicked is not None and clicked not in picked:
            picked = [clicked]
        picked = [r for r in picked if self._has_image(self.jobs[r])]
        if not picked:
            QMessageBox.information(self, "Video không dùng ảnh",
                                    "Chuyển động chỉ áp dụng cho ảnh; các video đang chọn chỉ gồm clip.")
            return
        kinds = {self.jobs[r].motion for r in picked}
        pool = config.motion_pool(self.main.settings)
        menu = build_motion_menu(self, len(picked), kinds.pop() if len(kinds) == 1 else None, len(pool),
                                 lambda k: self.apply_motion(picked, [k] * len(picked)),
                                 lambda: self.apply_motion(picked, spread_motions(len(picked), pool)))
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(QCursor.pos())

    def apply_motion(self, rows: list[int], kinds: list[str]) -> None:
        if self.is_running():
            return
        changed = requeued = 0
        for r, kind in zip(rows, kinds):
            job = self.jobs[r]
            if job.motion == kind:
                continue
            job.motion = kind
            changed += 1
            self._set_motion_cell(r)
            if job.status == "done":
                self._mark_pending(r)
                requeued += 1
        if changed:
            self._append_log(f"Chuyển động ảnh: đổi {changed} video."
                             + (f" {requeued} video đã xuất được đánh dấu 'Chờ' để xuất lại." if requeued else ""))
            self._update_buttons()
            self._tick()

    def _on_cell_double_clicked(self, row: int, col: int) -> None:
        if self.is_running() or not (0 <= row < len(self.jobs)):
            return
        if col == COL_MOTION:
            self.on_motion_menu(row)
            return
        self.on_row_effects(rows=[row])

    def on_row_effects(self, rows: list[int] | None = None) -> None:
        """Sửa hiệu ứng riêng cho (các) video đang chọn."""
        if self.is_running():
            QMessageBox.information(self, "Hàng đợi đang chạy",
                                    "Không thể sửa hiệu ứng khi hàng đợi đang xuất. Hãy đợi hoàn tất hoặc bấm Dừng.")
            return
        if not self.jobs:
            QMessageBox.information(self, "Hàng đợi trống", "Chưa có video nào trong hàng đợi.")
            return
        targets = sorted({r for r in (rows if rows is not None else self._selected_rows())
                          if 0 <= r < len(self.jobs)})
        if not targets:
            QMessageBox.information(self, "Chưa chọn video",
                                    "Hãy bấm chọn một hoặc nhiều dòng trong bảng trước, "
                                    "hoặc nhấp đúp vào dòng muốn sửa hiệu ứng.")
            return
        if len(targets) == 1:
            job = self.jobs[targets[0]]
            title = f"Hiệu ứng cho: {job.name}.mp4"
            initial = normalize_effects(getattr(job, "effects", None))
        else:
            title = f"Hiệu ứng cho {len(targets)} video đang chọn"
            initial = normalize_effects(getattr(self.jobs[targets[0]], "effects", None))
        dlg = EffectsDialog(self, title, initial, bulk=False, sample=lambda: self._preview_sample(targets[0]))
        if dlg.exec() != EffectsDialog.DialogCode.Accepted:
            return
        fx = dlg.get_effects()
        changed, requeued = self.apply_effects_to_rows(targets, fx)
        self._log_effects_change(f"Hiệu ứng riêng ({len(targets)} video)", fx, changed, len(targets), requeued)

    def on_bulk_effects(self) -> None:
        """Áp dụng một bộ hiệu ứng cho nhiều video trong hàng đợi."""
        if self.is_running():
            QMessageBox.information(self, "Hàng đợi đang chạy",
                                    "Không thể sửa hiệu ứng khi hàng đợi đang xuất. Hãy đợi hoàn tất hoặc bấm Dừng.")
            return
        if not self.jobs:
            QMessageBox.information(self, "Hàng đợi trống", "Chưa có video nào trong hàng đợi.")
            return
        has_done = any(j.status == "done" for j in self.jobs)
        dlg = EffectsDialog(self, "Hiệu ứng hàng loạt", self._default_fx_for_dialog(), bulk=True,
                            initial_target="undone" if has_done else "all",
                            sample=lambda: self._preview_sample((self._selected_rows() or [0])[0]))
        if dlg.exec() != EffectsDialog.DialogCode.Accepted:
            return
        fx = dlg.get_effects()
        target = dlg.target()
        if target == "all":
            targets = list(range(len(self.jobs)))
        elif target == "undone":
            targets = [i for i, j in enumerate(self.jobs) if j.status != "done"]
        else:
            targets = self._selected_rows()
            if not targets:
                QMessageBox.information(self, "Chưa chọn video",
                                        "Bạn chọn áp dụng cho 'Các video đang chọn trong bảng' nhưng chưa chọn "
                                        "video nào. Hãy chọn video trong bảng rồi thử lại.")
                return
        if not targets:
            QMessageBox.information(self, "Không có video phù hợp",
                                    "Không có video nào thuộc nhóm đã chọn để áp dụng hiệu ứng.")
            return
        changed, requeued = self.apply_effects_to_rows(targets, fx)
        self._log_effects_change(f"Hiệu ứng hàng loạt ({TARGET_LABELS.get(target, target)})",
                                 fx, changed, len(targets), requeued)

    # --------------------------------------------------------------- run
    def start_run(self) -> None:
        if self.is_running():
            return
        if not self.jobs:
            QMessageBox.information(self, "Hàng đợi trống", "Chưa có video nào trong hàng đợi.")
            return
        pending = [j for j in self.jobs if j.status != "done"]
        if not pending:
            QMessageBox.information(self, "Đã hoàn tất", "Tất cả video trong hàng đợi đã được xuất xong.")
            return
        if not config.CACHE_DIR.exists():
            try:
                config.CACHE_DIR.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        # đặt lại hiển thị các job sẽ chạy lại
        for i, job in enumerate(self.jobs):
            if job.status != "done":
                self._mark_pending(i)
        self._run_indices = set()
        self.worker = ExportWorker(self.jobs, dict(self.main.settings), cache_dir=config.CACHE_DIR, parent=self)
        self.worker.job_started.connect(self._on_job_started)
        self.worker.job_progress.connect(self._on_job_progress)
        self.worker.job_method.connect(self._on_job_method)
        self.worker.job_status.connect(self._on_job_status)
        self.worker.job_finished.connect(self._on_job_finished)
        self.worker.job_cancelled.connect(self._on_job_cancelled)
        self.worker.log.connect(self._on_log)
        self.worker.queue_finished.connect(self._on_queue_finished)
        self._run_started = time.monotonic()
        self._append_log(f"Bắt đầu hàng đợi: {len(pending)} video chưa hoàn thành.")
        self.worker.start()
        self._update_buttons()
        self._tick()

    def toggle_pause(self) -> None:
        if not self.is_running() or self.worker is None:
            return
        if self.worker.is_paused():
            self.worker.resume()
            self._append_log("Tiếp tục hàng đợi.")
        else:
            self.worker.pause()
            self._append_log("Tạm dừng: sẽ dừng sau khi video hiện tại xử lý xong.")
        self._update_buttons()

    def stop_run(self) -> None:
        if not self.is_running() or self.worker is None:
            return
        self.worker.stop()
        self._append_log("Đang dừng: hủy tiến trình FFmpeg hiện tại, dọn file tạm…")
        self.btn_stop.setEnabled(False)

    def clear_queue(self) -> None:
        if self.is_running():
            return
        if self.jobs:
            ans = QMessageBox.question(self, "Xóa hàng đợi",
                                       "Xóa toàn bộ danh sách trong hàng đợi? Video đã xuất không bị xóa.")
            if ans != QMessageBox.StandardButton.Yes:
                return
        self.jobs = []
        self.main.queue_jobs = self.jobs
        self.queue_elapsed_total = 0.0
        self._run_started = 0.0
        self._log_lines = []
        self.txt_log.clear()
        self._rebuild_table()
        self._update_buttons()
        self._tick()

    def stop_and_wait(self, ms: int = 8000) -> None:
        """Dùng khi đóng ứng dụng."""
        if self.is_running() and self.worker is not None:
            self.worker.stop()
            self.worker.wait(ms)

    # ------------------------------------------------------------ signals
    def _on_job_started(self, i: int) -> None:
        if i >= len(self.jobs):
            return
        job = self.jobs[i]
        self._run_indices.add(i)
        self._set_item(i, COL_STATUS, "Đang chạy…")
        self._set_item(i, COL_ETA, "~ …", align=Qt.AlignmentFlag.AlignCenter)
        self.table.scrollToItem(self.table.item(i, COL_NAME))

    def _on_job_progress(self, i: int, frac: float, text: str) -> None:
        if i >= len(self.jobs):
            return
        self._set_progress(i, frac)
        if self.jobs[i].status == "running":
            self._set_item(i, COL_STATUS, text or "Đang chạy…")

    def _on_job_method(self, i: int, label: str) -> None:
        if i < len(self.jobs):
            self._set_item(i, COL_METHOD, label, align=Qt.AlignmentFlag.AlignCenter)

    def _on_job_status(self, i: int, text: str) -> None:
        if i >= len(self.jobs):
            return
        it = self._set_item(i, COL_STATUS, text)
        if text.startswith("Lỗi"):
            it.setToolTip(self.jobs[i].error or text)
            it.setForeground(self._status_color("danger"))
        elif text.startswith("Đã dừng"):
            it.setForeground(self._status_color("warn"))
        elif text == "Hoàn tất":
            it.setForeground(self._status_color("ok"))

    def _status_color(self, kind: str) -> QColor:
        """Màu trạng thái theo theme hiện tại (ok / danger / warn)."""
        try:
            return QColor(self.main.colors()[kind])
        except Exception:
            return QColor("#8fa3bf")

    def refresh_theme(self) -> None:
        """Tô lại màu chữ trạng thái khi đổi theme sáng/tối."""
        for i, job in enumerate(self.jobs):
            it = self.table.item(i, COL_STATUS)
            if it is None:
                continue
            if job.status == "done":
                it.setForeground(self._status_color("ok"))
            elif job.status == "error":
                it.setForeground(self._status_color("danger"))
            elif job.status == "cancelled":
                it.setForeground(self._status_color("warn"))

    def _on_job_finished(self, i: int, ok: bool, err: str, elapsed: float) -> None:
        if i >= len(self.jobs):
            return
        job = self.jobs[i]
        self._set_item(i, COL_ELAPSED, fmt_duration(elapsed), align=Qt.AlignmentFlag.AlignCenter)
        if ok:
            self._set_progress(i, 1.0)
            it = self._set_item(i, COL_STATUS, "Hoàn tất")
            it.setForeground(self._status_color("ok"))
            it.setToolTip(job.out_path)
            self._set_item(i, COL_ETA, datetime.fromtimestamp(job.finished_at).strftime("%H:%M:%S"),
                           align=Qt.AlignmentFlag.AlignCenter)
            self._set_item(i, COL_METHOD, job.method_used or "—", align=Qt.AlignmentFlag.AlignCenter)
            self.main.record_history(job)
        else:
            it = self._set_item(i, COL_STATUS, f"Lỗi: {err}")
            it.setForeground(self._status_color("danger"))
            it.setToolTip(err)
            self._set_item(i, COL_ETA, "—", align=Qt.AlignmentFlag.AlignCenter)
        self._update_buttons()

    def _on_job_cancelled(self, i: int) -> None:
        if i < len(self.jobs):
            it = self._set_item(i, COL_STATUS, "Đã dừng — chưa xong")
            it.setForeground(self._status_color("warn"))
            self._set_item(i, COL_ETA, "—", align=Qt.AlignmentFlag.AlignCenter)

    def _on_log(self, line: str) -> None:
        self._append_log(line)

    def _append_log(self, line: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        full = f"[{stamp}] {line}" if not line.startswith("[") else line
        self._log_lines.append(full)
        if len(self._log_lines) > 2000:
            self._log_lines = self._log_lines[-1000:]
        self.txt_log.appendPlainText(full)

    def _on_queue_finished(self, cancelled: bool) -> None:
        worker = self.worker
        if worker is not None:
            try:
                worker.wait(2000)
            except Exception:
                pass
        now = time.monotonic()
        if self._run_started:
            self.queue_elapsed_total += max(0.0, now - self._run_started)
            self._run_started = 0.0
        self.worker = None
        if worker is not None:
            worker.deleteLater()
        done_run = sum(1 for i in self._run_indices if i < len(self.jobs) and self.jobs[i].status == "done")
        err_run = sum(1 for i in self._run_indices if i < len(self.jobs) and self.jobs[i].status == "error")
        if cancelled:
            self._append_log(f"Đã dừng hàng đợi. Hoàn tất trong lượt này: {done_run + err_run} video.")
        else:
            self._append_log(f"Hàng đợi kết thúc: {done_run} thành công"
                             + (f", {err_run} lỗi" if err_run else "") + ".")
            if done_run:
                msg = f"Đã xuất xong {done_run}/{len(self._run_indices)} video"
                if err_run:
                    msg += f", {err_run} video lỗi (xem tab Hàng đợi)."
                else:
                    msg += "."
                self.main.notify("Hàng đợi hoàn tất", msg)
        self._update_buttons()
        self._tick()

    # ---------------------------------------------------------------- tick
    def _tick(self) -> None:
        jobs = self.jobs
        running = self.is_running()
        now = time.monotonic()
        wall = time.time()
        elapsed_total = self.queue_elapsed_total + ((now - self._run_started) if (running and self._run_started) else 0.0)
        self.lbl_time.setText(f"Tổng thời gian đã chạy: {fmt_duration(elapsed_total)}")
        if not jobs:
            self.lbl_total.setText("Chưa có video trong hàng đợi")
            self.lbl_done.setText("")
            self.lbl_eta.setText("Dự kiến còn: —")
            return
        n = len(jobs)
        done = sum(1 for j in jobs if j.status == "done")
        err = sum(1 for j in jobs if j.status == "error")
        total_dur = sum(j.duration for j in jobs)
        self.lbl_total.setText(f"{n} video • tổng thời lượng {fmt_duration(total_dur)}")
        self.lbl_done.setText(f"Hoàn tất {done}/{n}" + (f" • lỗi {err}" if err else ""))

        # tốc độ trung bình (đơn vị công việc / giây) từ các job đã xong & đang chạy
        units = 0.0
        spent = 0.0
        for j in jobs:
            if j.status == "done":
                units += j.work_total
                spent += max(j.elapsed, 0.001)
            elif j.status == "running" and j.started_at > 0:
                el = max(now - j.started_at, 0.001)
                units += min(j.work_done, j.work_total)
                spent += el
        avg_speed = units / spent if spent >= 0.8 and units > 0 else 0.0

        # ETA cho từng hàng
        cum_remaining = 0.0
        run_remaining = 0.0
        for i, j in enumerate(jobs):
            if j.status == "running":
                el = now - j.started_at
                self._set_item(i, COL_ELAPSED, fmt_duration(el), align=Qt.AlignmentFlag.AlignCenter)
                frac = min(1.0, max(0.0, j.work_done / j.work_total)) if j.work_total > 0 else 0.0
                self._set_progress(i, frac)
                speed = j.work_done / el if el > 0.8 and j.work_done > 0 else avg_speed
                if speed > 0:
                    rem = max(0.0, j.work_total - j.work_done) / speed
                    run_remaining = rem
                    eta_wall = wall + rem
                    self._set_item(i, COL_ETA, f"~{fmt_duration(rem)} • {datetime.fromtimestamp(eta_wall).strftime('%H:%M:%S')}",
                                   align=Qt.AlignmentFlag.AlignCenter)
                else:
                    self._set_item(i, COL_ETA, "~ đang ước tính…", align=Qt.AlignmentFlag.AlignCenter)
            elif j.status == "pending":
                if avg_speed > 0:
                    cum_remaining += j.work_total / avg_speed
                    rem = run_remaining + cum_remaining
                    eta_wall = wall + rem
                    self._set_item(i, COL_ETA, f"~{fmt_duration(rem)} • {datetime.fromtimestamp(eta_wall).strftime('%H:%M:%S')}",
                                   align=Qt.AlignmentFlag.AlignCenter)
                else:
                    self._set_item(i, COL_ETA, "~ --:--", align=Qt.AlignmentFlag.AlignCenter)
            elif j.status == "done":
                self._set_item(i, COL_ELAPSED, fmt_duration(j.elapsed), align=Qt.AlignmentFlag.AlignCenter)
                if j.finished_at:
                    self._set_item(i, COL_ETA, datetime.fromtimestamp(j.finished_at).strftime("%H:%M:%S"),
                                   align=Qt.AlignmentFlag.AlignCenter)
            else:
                self._set_item(i, COL_ELAPSED, fmt_duration(j.elapsed) if j.elapsed else "—", align=Qt.AlignmentFlag.AlignCenter)
                self._set_item(i, COL_ETA, "—", align=Qt.AlignmentFlag.AlignCenter)

        pending_left = any(j.status in ("pending", "running") for j in jobs)
        if running and avg_speed > 0 and pending_left:
            # tổng thời gian còn lại: phần còn của job đang chạy + các job chờ
            rest = run_remaining
            if rest <= 0:
                for j in jobs:
                    if j.status == "running":
                        el = max(now - j.started_at, 0.001)
                        sp = j.work_done / el if el > 0.8 and j.work_done > 0 else avg_speed
                        rest = max(0.0, j.work_total - j.work_done) / sp if sp > 0 else 0.0
            for j in jobs:
                if j.status == "pending":
                    rest += j.work_total / avg_speed
            # tránh cộng đôi cum_remaining đã tính cho pending: tính lại độc lập
            rest = 0.0
            for j in jobs:
                if j.status == "pending":
                    rest += j.work_total / avg_speed
                elif j.status == "running":
                    el = max(now - j.started_at, 0.001)
                    sp = j.work_done / el if el > 0.8 and j.work_done > 0 else avg_speed
                    if sp > 0:
                        rest += max(0.0, j.work_total - j.work_done) / sp
            eta_wall = wall + rest
            self.lbl_eta.setText(f"Dự kiến còn ~{fmt_duration(rest)} • xong lúc {datetime.fromtimestamp(eta_wall).strftime('%H:%M:%S')}")
        elif pending_left:
            self.lbl_eta.setText("Dự kiến còn: đang ước tính…")
        else:
            self.lbl_eta.setText(f"Đã kết thúc • tổng thời gian chạy {fmt_duration(elapsed_total)}")

    # -------------------------------------------------------------- extras
    def open_output_folder(self) -> None:
        folder = ""
        if self.jobs:
            folder = os.path.dirname(self.jobs[0].out_path)
        if not folder:
            folder = str(self.main.settings.get("output_dir", "") or "")
        if folder and os.path.isdir(folder):
            open_in_explorer(folder)
        else:
            QMessageBox.information(self, "Chưa có thư mục xuất", "Chưa có thư mục xuất nào để mở.")

    def export_log(self) -> None:
        default = str(config.BASE_DIR / f"export_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
        path, _ = QFileDialog.getSaveFileName(self, "Xuất log", default, "Text (*.txt);;Tất cả (*.*)")
        if not path:
            return
        lines = [
            f"{config.APP_NAME} {config.VERSION} — log hàng đợi",
            f"Thời điểm xuất log: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Thư mục dữ liệu: {config.DATA_DIR}",
            f"FFmpeg: {self.main.about_page.ffmpeg_info if hasattr(self.main, 'about_page') else ''}",
            "",
            "=== TỔNG QUAN ===",
            self.lbl_total.text(),
            self.lbl_done.text(),
            self.lbl_time.text(),
            self.lbl_eta.text(),
            "",
            "=== VIDEO ===",
        ]
        for i, j in enumerate(self.jobs):
            fx_desc = describe_effects(getattr(j, "effects", None)) or "không"
            lines.append(f"{i + 1}. {j.name}.mp4 | {fmt_duration(j.duration)} | {len(j.segments)} clip | "
                         f"hiệu ứng={fx_desc} | trạng thái={j.status} | phương thức={j.method_used} | "
                         f"lỗi={j.error} | {j.out_path}")
        lines += ["", "=== CẤU HÌNH ===", json.dumps(self.main.settings, ensure_ascii=False, indent=2)]
        lines += ["", "=== NHẬT KÝ PHIÊN ==="] + self._log_lines
        try:
            engine_log = config.LOG_DIR / "vidmix.log"
            if engine_log.is_file():
                tail = engine_log.read_text(encoding="utf-8", errors="replace").splitlines()[-150:]
                lines += ["", "=== NHẬT KÝ ENGINE (150 dòng cuối) ==="] + tail
        except OSError:
            pass
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("\n".join(lines))
            QMessageBox.information(self, "Đã xuất log", f"Đã lưu log tại:\n{path}")
        except OSError as e:
            QMessageBox.warning(self, "Không lưu được log", str(e))

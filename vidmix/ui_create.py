"""Trang 'Tạo video': chọn nguồn, nhạc, cấu hình, đặt tên và xuất."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel,
    QLineEdit, QListWidgetItem, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QRadioButton,
    QScrollArea, QSizePolicy, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import config
from .effects import describe_effects, normalize_effects
from .engine import IMAGE_LOOP_SECONDS
from .ffmpeg_tools import MediaInfo, ProbeCache, tools_available
from .planner import (
    PlanError, assign_names, build_job_specs, existing_stems, in_request_order, move_rows, music_enabled, natural_key, new_pair_row, pair_mode,
    pair_name_problems, plan_batch, plan_pairs, row_effects, row_motion, sort_pair_rows, spread_motions, sync_pair_rows,
)
from . import storage
from .ui_effects import OVERLAY_FILTER, EffectsPanel
from .ui_pairs import (
    COL_IMAGE, COL_MOTION, COL_MUSIC, COL_OVERLAY, MusicPicker, PairTable, build_motion_menu, build_overlay_menu,
    parse_pasted_names,
)
from .ui_preview import PreviewSpec, overlay_title
from .ui_picker import ImagePicker, ThumbWorker, tile_icon
from .util import fmt_duration, open_in_explorer
from .widgets import Card, CollapsibleSection, DropListWidget, hline, make_button
from .workers import ScanWorker, is_under


def hrow(*items) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(8)
    for it in items:
        if it is None:
            lay.addStretch(1)
        elif isinstance(it, int):
            lay.addSpacing(it)
        elif isinstance(it, QHBoxLayout):
            lay.addLayout(it)
        else:
            lay.addWidget(it)
    return lay


class MusicRowWidget(QWidget):
    def __init__(self, info: MediaInfo, checked: bool, on_toggle, on_play):
        super().__init__()
        self.path = info.path
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 3, 6, 3)
        lay.setSpacing(8)
        self.check = QCheckBox()
        self.check.setChecked(checked)
        self.check.setToolTip("Tích để xuất video cho bài này")
        self.name = QLabel(Path(info.path).name)
        self.name.setToolTip(info.path)
        self.name.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.dur = QLabel(fmt_duration(info.duration))
        self.dur.setObjectName("hint")
        self.dur.setMinimumWidth(46)
        self.dur.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.play = make_button("▶", "iconBtn", "Nghe thử bằng trình phát mặc định")
        self.play.setMinimumWidth(34)
        lay.addWidget(self.check)
        lay.addWidget(self.name, 1)
        lay.addWidget(self.dur)
        lay.addWidget(self.play)
        self.check.toggled.connect(lambda c: on_toggle(info.path, c))
        self.play.clicked.connect(lambda: on_play(info.path))


class CreatePage(QWidget):
    """Trang chính để chọn nguồn, nhạc, cấu hình và bắt đầu xuất."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.settings: dict = main.settings
        self.clips: list[MediaInfo] = main.clips
        self.music: list[dict] = main.music
        self.probe_cache: ProbeCache = main.probe_cache
        self._loading = True
        self._video_worker: ScanWorker | None = None
        self._music_worker: ScanWorker | None = None
        self._pending_video: list[list[str]] = []
        self._pending_music: list[tuple[list[str], dict | None]] = []
        self._music_rows: dict[str, MusicRowWidget] = {}
        self._music_items: dict[str, QListWidgetItem] = {}
        self._music_checks_queue: dict[str, bool] | None = None
        self._restore_music_naming = False
        self._last_duration_mode = "music"
        self._build_ui()

    # ================================================================== UI
    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setObjectName("page")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        content.setObjectName("root")
        self.cards = QVBoxLayout(content)
        self.cards.setContentsMargins(22, 18, 22, 18)
        self.cards.setSpacing(14)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        self._build_mode_card()
        self._build_source_card()
        self._build_music_card()
        self._build_pair_card()
        self._build_config_card()
        self._build_effects_card()
        self._build_advanced_card()
        self.cards.addStretch(1)

        # ----- thanh dưới luôn hiển thị -----
        bottom_wrap = QWidget()
        bw = QVBoxLayout(bottom_wrap)
        bw.setContentsMargins(22, 0, 22, 16)
        bw.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("bottombar")
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(16, 10, 12, 10)
        bl.setSpacing(10)
        self.lbl_bottom_summary = QLabel("—")
        self.lbl_bottom_summary.setObjectName("summary")
        self.lbl_bottom_summary.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.btn_preview = make_button("Xem trước / Lập hàng đợi", "", "Kiểm tra tên, thời lượng, số clip rồi đưa vào hàng đợi")
        self.btn_start = make_button("Bắt đầu xuất", "primary", "Lập hàng đợi và bắt đầu xuất ngay")
        self.btn_preview.clicked.connect(self.on_preview_queue)
        self.btn_start.clicked.connect(self.on_start_export)
        bl.addWidget(self.lbl_bottom_summary, 1)
        bl.addWidget(self.btn_preview)
        bl.addWidget(self.btn_start)
        bw.addWidget(bar)
        outer.addWidget(bottom_wrap)

        self._connect_signals()
        self.apply_settings_to_ui()

    # ----------------------------------------------------------- mode card
    def _build_mode_card(self) -> None:
        card = Card("Cách tạo video")
        self.cmb_mode = QComboBox()
        for key, text in config.BUILD_MODES.items():
            self.cmb_mode.addItem(text, key)
        self.cmb_mode.setMinimumWidth(430)
        card.add_layout(hrow(self.cmb_mode, None))
        self.lbl_mode = QLabel("")
        self.lbl_mode.setObjectName("hint")
        self.lbl_mode.setWordWrap(True)
        card.add_widget(self.lbl_mode)
        self.cards.addWidget(card)

    # ----------------------------------------------------------- pair card
    def _build_pair_card(self) -> None:
        self.pair_card = Card("Các cặp ảnh + nhạc", "Mỗi dòng là một video")
        self.lbl_pairs = QLabel("0 cặp")
        self.lbl_pairs.setObjectName("badge")
        self.pair_card.add_header_widget(self.lbl_pairs)
        self.tbl_pairs = PairTable()
        self.tbl_pairs.setMinimumHeight(500)
        self.tbl_pairs.setMaximumHeight(680)
        self.btn_pair_paste = make_button("Dán danh sách tên", "primary",
                                          "Copy cột tên trong Excel / Google Sheets rồi bấm nút này.\n"
                                          "Tên trùng với tên ảnh hoặc nhạc sẽ tự vào đúng dòng đó; nếu không trùng thì điền từ dòng 1 xuống.\n"
                                          "Muốn điền từ dòng khác: bấm chọn dòng đó rồi nhấn Ctrl+V.")
        self.btn_pair_from_image = make_button("Lấy tên theo ảnh", "", "Đặt tên video bằng đúng tên file ảnh, khỏi phải dán")
        self.chk_pair_sort = QCheckBox("Tự xếp theo tên file")
        self.chk_pair_sort.setToolTip("Mỗi khi thêm ảnh hoặc nhạc, bảng tự xếp theo tên file (1, 2, 10…).\n"
                                      "Tự tắt khi bạn kéo dòng để xếp theo thứ tự riêng.")
        self.btn_pair_clear_names = make_button("Xóa hết tên", "", "Xóa cột tên để dán lại từ đầu")
        self.btn_pair_motion = make_button("Chuyển động ▾", "",
                                           "Chọn kiểu chuyển động ảnh cho các dòng đang chọn (Ctrl+A để chọn hết)")
        self.btn_pair_up = make_button("▲ Lên", "", "Chuyển các dòng đang chọn lên (có thể kéo thả dòng bằng chuột)")
        self.btn_pair_down = make_button("▼ Xuống", "", "Chuyển các dòng đang chọn xuống")
        self.btn_pair_remove = make_button("Bỏ dòng đã chọn", "", "Bỏ ảnh, nhạc và tên của các dòng đang chọn (không xóa file gốc)")
        self.btn_pair_auto = make_button("Ghép lại từ đầu", "link",
                                         "Ghép lại từ đầu: trùng tên đi với nhau, còn lại ghép lần lượt theo tên; bỏ các cặp đã đổi tay.")
        self.btn_pair_overlay = make_button("Lớp phủ ▾", "", "Chọn lớp phủ và độ đậm cho các dòng đang chọn (Ctrl+A để chọn hết)")
        self.chk_pair_live = QCheckBox("Hình thu nhỏ chuyển động")
        self.chk_pair_live.setChecked(True)
        self.chk_pair_live.setToolTip("Tắt nếu bạn muốn hình đứng yên. Rê chuột lên hình vẫn xem được bản lớn có chuyển động.")
        self.pair_card.add_layout(hrow(self.btn_pair_paste, self.btn_pair_from_image, self.btn_pair_clear_names,
                                       self.btn_pair_up, self.btn_pair_down, self.btn_pair_remove, None))
        self.pair_card.add_layout(hrow(QLabel("Cho các dòng đang chọn:"), self.btn_pair_motion, self.btn_pair_overlay,
                                       None, self.btn_pair_auto))
        self.pair_card.add_layout(hrow(self.chk_pair_sort, 12, self.chk_pair_live, None))
        self.pair_card.add_widget(self.tbl_pairs)
        self.lbl_pair_note = QLabel("")
        self.lbl_pair_note.setObjectName("hint")
        self.lbl_pair_note.setWordWrap(True)
        self.pair_card.add_widget(self.lbl_pair_note)
        self.cards.addWidget(self.pair_card)
        self._thumbs: dict[str, QIcon] = {}
        self._thumb_worker: ThumbWorker | None = None
        self._picker: ImagePicker | None = None
        self._pair_shown: tuple | None = None
        self._names_shown: tuple | None = None
        self._name_stash: dict[str, str] = {}
        self._rows_ready = False      # chỉ đồng bộ bảng sau khi khôi phục xong danh sách đã lưu

    def _load_thumbs(self) -> None:
        """Đọc ảnh thu nhỏ còn thiếu ở luồng nền; xong từng ảnh thì hiện ngay."""
        missing = [c for c in self.clips if c.path not in self._thumbs]
        if not missing or self._thumb_worker is not None:
            return
        self._thumb_worker = ThumbWorker(missing, self)
        self._thumb_worker.ready.connect(self._on_thumb)
        self._thumb_worker.finished.connect(self._on_thumbs_done)
        self._thumb_worker.start()

    def _on_thumb(self, path: str, img) -> None:
        self._thumbs[path] = tile_icon(img)
        self.tbl_pairs.live.set_image(path, img)
        self.tbl_pairs._repaint_images()
        if self._picker is not None:
            self._picker.set_icon(path, self._thumbs[path])

    def _on_thumbs_done(self) -> None:
        w, self._thumb_worker = self._thumb_worker, None
        if w is not None:
            w.deleteLater()
        if pair_mode(self.settings):
            self._load_thumbs()   # nguồn vừa được thêm trong lúc đang đọc

    def _scanning(self) -> bool:
        return bool(self._video_worker or self._music_worker or self._pending_video or self._pending_music)

    def _scan_settled(self) -> None:
        """Gọi khi đọc xong mọi file đang chờ: lúc này danh sách đã đủ để đồng bộ bảng cặp."""
        if not self._scanning():
            self._rows_ready = True
            self.refresh_preview()

    def refresh_music_heights(self) -> None:
        """Chiều cao dòng nhạc theo cỡ chữ mới."""
        for key, item in self._music_items.items():
            row = self._music_rows.get(key)
            if row is not None:
                row.ensurePolished()
                item.setSizeHint(row.sizeHint())

    def _pair_rows(self) -> list[dict]:
        if self._rows_ready and not self._scanning():
            old = self.settings.get("pair_rows") or []
            before = {r[k] for r in old for k in ("image", "music") if r[k]}
            if not before:
                self.settings["pair_touched"] = False
            rows = sync_pair_rows(old, [c.path for c in self.clips],
                                  [t.path for t in self._selected_tracks()], self._name_stash)
            added = {r[k] for r in rows for k in ("image", "music") if r[k]} - before
            if added and self.settings.get("pair_autosort", True):
                rows = sort_pair_rows(rows, bool(self.settings.get("pair_touched")))
            self.settings["pair_rows"] = rows
        return self.settings["pair_rows"]

    def _active_pairs(self) -> list[tuple[MediaInfo, MediaInfo, str, dict]]:
        """(ảnh/clip, nhạc, tên, dòng) của các dòng đủ điều kiện xuất, theo thứ tự trong bảng."""
        clips = {c.path: c for c in self.clips}
        tracks = {t.path: t for t in self._selected_tracks()}
        return [(clips[r["image"]], tracks[r["music"]], r["name"], r) for r in self._pair_rows()
                if r["image"] in clips and r["music"] in tracks]

    def _set_pair_rows(self, rows: list[dict]) -> None:
        self.settings["pair_rows"] = rows
        self.refresh_preview()
        self.main.schedule_save()

    def _refresh_pairs(self) -> None:
        on = pair_mode(self.settings)
        self.pair_card.setVisible(on)
        if not on:
            return
        rows = self._pair_rows()
        problems = pair_name_problems(rows)
        colors = self.main.colors()
        info = {**{c.path: c for c in self.clips}, **{m["info"].path: m["info"] for m in self.music}}
        choices, specs, captions = self._pair_choices(rows, info)
        names = (tuple(r["name"] for r in rows), tuple(problems.items()))
        shown = (tuple(tuple(v for k, v in r.items() if k != "name") for r in rows), tuple(choices),
                 tuple(colors.get(k) for k in ("danger", "muted", "input", "border", "text")), len(info))
        if shown != self._pair_shown:
            self._pair_shown = shown
            self.tbl_pairs.fill(rows, info, choices, problems, colors, fmt_duration)
        elif names != self._names_shown:
            self.tbl_pairs.update_names(rows, problems)
        self._names_shown = names
        if specs != self.tbl_pairs.specs or captions != self.tbl_pairs.captions:
            self.tbl_pairs.set_specs(specs, captions)
        self._load_thumbs()
        full = sum(1 for r in rows if r["image"] and r["music"])
        named = sum(1 for r in rows if r["name"])
        self.lbl_pairs.setText(f"{full} video • {named} tên")
        no_img = [str(i) for i, r in enumerate(rows, 1) if r["music"] and not r["image"]]
        no_mus = [str(i) for i, r in enumerate(rows, 1) if r["image"] and not r["music"]]
        only_name = [str(i) for i, r in enumerate(rows, 1) if r["name"] and not r["image"] and not r["music"]]
        blank = [str(i + 1) for i in problems if not rows[i]["name"]]
        dup = [str(i + 1) for i in sorted(problems) if rows[i]["name"]]
        note = ["Bấm vào ô tên để gõ, Enter để xuống dòng dưới. Nhấp đúp vào ảnh, nhạc, chuyển động hoặc lớp phủ để đổi. Rê chuột lên hình để xem bản lớn. Kéo dòng lên xuống để đổi thứ tự. "
                "Chọn một dòng rồi nhấn Ctrl+V để dán tên từ dòng đó."]
        for nums, text in ((no_img, "thiếu ảnh, sẽ không xuất"), (no_mus, "thiếu nhạc, sẽ không xuất"),
                           (only_name, "chỉ có tên, sẽ không xuất"), (blank, "chưa có tên"), (dup, "trùng tên")):
            if nums:
                note.append(f"⚠ {len(nums)} dòng {text}: dòng {self._short_list(nums)}")
        self.lbl_pair_note.setText("\n".join(note))
        for b in (self.btn_pair_from_image, self.btn_pair_motion, self.btn_pair_overlay, self.btn_pair_up, self.btn_pair_down, self.btn_pair_remove, self.btn_pair_auto):
            b.setEnabled(bool(rows))
        self.btn_pair_clear_names.setEnabled(bool(named))

    def _pair_choices(self, rows: list[dict], info: dict) -> tuple[list, list, list]:
        """Chữ hiện ở cột Chuyển động / Lớp phủ và thông số vẽ hình xem thử của từng dòng."""
        s = self.settings
        size = config.frame_size(s)
        choices, specs, captions = [], [], []
        for r in rows:
            c, t = info.get(r["image"]), info.get(r["music"])
            f = row_effects(r, s.get("effects"))
            title = overlay_title(f["overlay"], f["overlay_file"])
            missing = f["overlay"] == "custom" and not os.path.isfile(f["overlay_file"])
            notes = [] if r["overlay"] else ["theo chung"]
            if f["overlay"] != "none" and f["overlay_opacity"] < 100:
                notes.append(f"đậm {f['overlay_opacity']}%")
            if missing:
                notes = ["không thấy file"]
            if c is not None and c.is_image:
                kind, note = row_motion(r, s)
            else:
                kind, note = "none", "clip" if c is not None else "ngẫu nhiên"
            label = config.VIDEO_MOTIONS[kind] if note != "clip" else "Theo clip"
            choices.append((label, note if note != "clip" else "", title, " • ".join(notes), missing))
            if c is None:
                specs.append(None)
                captions.append("")
                continue
            seconds = float(t.duration) if t is not None and s.get("duration_mode") == "music" else 30.0
            # bài dài hơn một vòng thì bản xuất lặp vòng 24 giây: xem thử đúng một vòng đó
            seconds = float(IMAGE_LOOP_SECONDS) if seconds > IMAGE_LOOP_SECONDS else max(seconds, 0.5)
            specs.append(PreviewSpec(c.path, kind, seconds, "none" if missing else f["overlay"], f["overlay_file"],
                                     f["overlay_opacity"], size or (c.width or 1920, c.height or 1080),
                                     str(s.get("aspect", "letterbox"))))
            captions.append(f"{label}  •  Lớp phủ: {title}"
                            + (f" {f['overlay_opacity']}%" if f["overlay_opacity"] < 100 else ""))
        return choices, specs, captions

    @staticmethod
    def _short_list(nums: list[str]) -> str:
        return ", ".join(nums[:12]) + ("…" if len(nums) > 12 else "")

    # ---- tên video
    def on_name_edited(self, row: int, name: str) -> None:
        rows = self.settings["pair_rows"]
        if 0 <= row < len(rows):
            rows[row]["name"] = name
            # dựng lại bảng sau khi ô sửa đã đóng hẳn
            QTimer.singleShot(0, lambda: self._set_pair_rows(rows))

    def on_paste_names(self, start: int = 0) -> None:
        names = parse_pasted_names(QGuiApplication.clipboard().text())
        if not names:
            QMessageBox.information(self, "Chưa có gì để dán",
                                    "Hãy copy cột tên trong Excel, Google Sheets hoặc Notepad (mỗi dòng một tên) rồi thử lại.")
            return
        rows = [dict(r) for r in self._pair_rows()]
        if start == 0 and self._paste_by_match(rows, names):
            return
        room = len(rows) - start
        if rows and len(names) > room:
            ans = QMessageBox.question(
                self, "Dư tên", f"Bạn dán {len(names)} tên nhưng từ dòng {start + 1} chỉ còn {room} dòng.\n\n"
                                f"Thêm {len(names) - room} dòng mới cho các tên dư (để chọn thêm ảnh và nhạc sau)?\n"
                                "Chọn No để bỏ các tên dư.")
            if ans != QMessageBox.StandardButton.Yes:
                names = names[:room]
        for i, name in enumerate(names, start=start):
            if i >= len(rows):
                rows.append(new_pair_row())
            rows[i]["name"] = name
        self._set_pair_rows(rows)

    def _paste_by_match(self, rows: list[dict], names: list[str]) -> bool:
        """Tên dán trùng tên ảnh/nhạc: đưa đúng vào dòng đó, bất kể thứ tự. False nếu phần lớn không trùng."""
        total = sum(1 for n in names if n)
        filled, hit, left = assign_names(rows, names)
        if hit * 2 < total or not hit:
            return False
        if left:
            blank = [r for r in filled if not r["name"]]
            extra = len(left) - len(blank)
            for r, name in zip(blank, left):
                r["name"] = name
            spots = [str(i) for i, r in enumerate(filled, 1) if any(r is b for b in blank[:len(left)])]
            msg = f"{hit} tên đã vào đúng dòng có ảnh/nhạc trùng tên.\n\n{len(left)} tên không trùng với file nào"
            msg += f", đã điền tạm vào các dòng còn trống: dòng {self._short_list(spots)}. Hãy kiểm tra lại." if spots else "."
            if extra > 0:
                msg += f"\n\nKhông còn dòng cho {extra} tên: " + ", ".join(left[len(blank):][:5]) + ("…" if extra > 5 else "")
            self._set_pair_rows(filled)
            QMessageBox.information(self, "Kiểm tra lại tên", msg)
        else:
            self._set_pair_rows(filled)
        return True

    def on_names_from_images(self) -> None:
        """Đặt tên video theo tên file ảnh của từng dòng."""
        rows = [dict(r) for r in self._pair_rows()]
        if any(r["name"] and r["image"] for r in rows) and QMessageBox.question(
                self, "Lấy tên theo ảnh", "Thay các tên đang có trong bảng bằng tên file ảnh?") \
                != QMessageBox.StandardButton.Yes:
            return
        for r in rows:
            if r["image"]:
                r["name"] = Path(r["image"]).stem
        self._set_pair_rows(rows)

    def on_autosort_toggled(self, on: bool) -> None:
        if self._loading:
            return
        self.settings["pair_autosort"] = on
        if on:
            self._set_pair_rows(sort_pair_rows(self._pair_rows(), bool(self.settings.get("pair_touched"))))
        self.main.schedule_save()

    def on_clear_names(self) -> None:
        if QMessageBox.question(self, "Xóa hết tên", "Xóa toàn bộ tên đã nhập trong bảng?") \
                == QMessageBox.StandardButton.Yes:
            self._name_stash.clear()
            self._set_pair_rows([{**r, "name": ""} for r in self._pair_rows()])

    # ---- thứ tự dòng
    def on_rows_moved(self, picked: list, target: int) -> None:
        rows, first = move_rows(self._pair_rows(), picked, target)
        self.settings["pair_touched"] = True
        self.chk_pair_sort.setChecked(False)     # đã tự xếp tay thì không xếp lại theo tên nữa
        self._set_pair_rows(rows)
        self.tbl_pairs.select_rows(list(range(first, first + len(picked))))

    def on_shift_rows(self, step: int) -> None:
        picked = self.tbl_pairs.selected_rows()
        if not picked:
            QMessageBox.information(self, "Chưa chọn dòng", "Hãy bấm chọn dòng cần chuyển trước.")
            return
        target = picked[0] - 1 if step < 0 else picked[-1] + 2
        if 0 <= target <= len(self._pair_rows()):
            self.on_rows_moved(picked, target)

    def on_remove_rows(self) -> None:
        picked = self.tbl_pairs.selected_rows()
        if not picked:
            QMessageBox.information(self, "Chưa chọn dòng", "Hãy bấm chọn các dòng muốn bỏ trước (giữ Ctrl hoặc Shift để chọn nhiều).")
            return
        if QMessageBox.question(self, "Bỏ dòng đã chọn",
                                f"Bỏ {len(picked)} dòng cùng ảnh và nhạc của chúng khỏi danh sách? "
                                "File gốc trên ổ đĩa không bị xóa.") != QMessageBox.StandardButton.Yes:
            return
        rows = self._pair_rows()
        gone = [rows[i] for i in picked]
        images = {r["image"] for r in gone if r["image"]}
        music = {r["music"] for r in gone if r["music"]}
        self.settings["pair_rows"] = [r for i, r in enumerate(rows) if i not in set(picked)]
        self.clips[:] = [c for c in self.clips if c.path not in images]
        self.refresh_source_summary()
        self._remove_music([m for m in self.music if m["info"].path in music])

    def on_auto_pair(self) -> None:
        """Ghép và xếp lại từ đầu theo tên file; tên trùng file đi theo file, lựa chọn riêng đi theo ảnh."""
        old = self._pair_rows()
        mine = {r["image"]: r for r in old if r["image"]}
        rows = sort_pair_rows([{**new_pair_row(), "image": r["image"], "music": r["music"]} for r in old], False)
        rows = [r for r in rows if r["image"] or r["music"]]
        for r in rows:
            for k in ("motion", "overlay", "opacity"):
                r[k] = mine.get(r["image"], r)[k]
        names = [r["name"] for r in old]
        filled, hit, left = assign_names(rows, names)
        if hit and hit * 2 >= sum(1 for n in names if n):
            for r, name in zip([r for r in filled if not r["name"]], left):
                r["name"] = name
            rows = filled
        else:                                    # tên không liên quan tới tên file: giữ theo số dòng
            rows += [new_pair_row() for _ in range(len(names) - len(rows))]
            for r, name in zip(rows, names):
                r["name"] = name
        self.settings["pair_touched"] = False
        self._set_pair_rows([r for r in rows if r["image"] or r["music"] or r["name"]])

    # ---- chuyển động riêng từng video
    def on_pair_motion(self, clicked: int | None = None) -> None:
        """Mở menu chọn chuyển động cho các dòng đang chọn (hoặc dòng vừa nhấp đúp)."""
        rows = self._pair_rows()
        picked = self.tbl_pairs.selected_rows()
        if clicked is not None and clicked not in picked:
            picked = [clicked]
        clips = {c.path for c in self.clips if not c.is_image}
        picked = [i for i in picked if 0 <= i < len(rows) and rows[i]["image"] not in clips]
        if not picked:
            QMessageBox.information(self, "Chưa chọn dòng", "Hãy bấm chọn các dòng dùng ảnh trước (giữ Ctrl hoặc Shift để "
                                                             "chọn nhiều, Ctrl+A để chọn hết). Clip video không cần chuyển động.")
            return
        kinds = {rows[i]["motion"] for i in picked}
        pool = config.motion_pool(self.settings)
        menu = build_motion_menu(self, len(picked), kinds.pop() if len(kinds) == 1 else None, len(pool),
                                 lambda k: self.set_pair_motion(picked, [k] * len(picked)),
                                 lambda: self.set_pair_motion(picked, spread_motions(len(picked), pool)),
                                 default_text="Ngẫu nhiên (mặc định)" if self.settings.get("image_motion")
                                 not in config.IMAGE_MOTION_KINDS else
                                 f"Theo chung ({config.IMAGE_MOTIONS[self.settings['image_motion']]})")
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(QCursor.pos())

    # ---- lớp phủ riêng từng video
    def on_pair_overlay(self, clicked: int | None = None) -> None:
        rows = self._pair_rows()
        picked = self.tbl_pairs.selected_rows()
        if clicked is not None and clicked not in picked:
            picked = [clicked]
        if not picked:
            QMessageBox.information(self, "Chưa chọn dòng",
                                    "Hãy bấm chọn các dòng trước (giữ Ctrl hoặc Shift để chọn nhiều, Ctrl+A để chọn hết).")
            return
        f = normalize_effects(self.settings.get("effects"))
        kinds, dens = {rows[i]["overlay"] for i in picked}, {rows[i]["opacity"] for i in picked}
        saved = [p for p in storage.load_overlays() if os.path.isfile(p)]

        def add_file() -> None:
            files, _ = QFileDialog.getOpenFileNames(self, "Thêm file lớp phủ (chọn được nhiều file)",
                                                    os.path.dirname(saved[0]) if saved else "", OVERLAY_FILTER)
            if files:
                files = [os.path.normpath(x) for x in files]
                storage.add_overlays(files)
                self.set_pair_field(picked, "overlay", "file:" + files[0])
        menu = build_overlay_menu(self, len(picked), kinds.pop() if len(kinds) == 1 else None,
                                  dens.pop() if len(dens) == 1 else None, overlay_title(f["overlay"], f["overlay_file"]),
                                  saved, lambda v: self.set_pair_field(picked, "overlay", v), add_file,
                                  lambda v: self.set_pair_field(picked, "opacity", v))
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.popup(QCursor.pos())

    def set_pair_field(self, picked: list[int], key: str, value: str) -> None:
        rows = [dict(r) for r in self._pair_rows()]
        for i in picked:
            rows[i][key] = value
        self._set_pair_rows(rows)

    def set_pair_motion(self, picked: list[int], kinds: list[str]) -> None:
        rows = [dict(r) for r in self._pair_rows()]
        for i, kind in zip(picked, kinds):
            rows[i]["motion"] = kind
        self._set_pair_rows(rows)

    # ---- đổi ảnh / nhạc
    def on_pair_cell(self, row: int, col: int) -> None:
        rows = self._pair_rows()
        if not (0 <= row < len(rows)):
            return
        if col == COL_IMAGE:
            self._pick_image(row, rows)
        elif col == COL_MUSIC:
            self._pick_music(row, rows)
        elif col == COL_MOTION:
            self.on_pair_motion(row)
        elif col == COL_OVERLAY:
            self.on_pair_overlay(row)

    def _pick_image(self, row: int, rows: list[dict]) -> None:
        used = {r["image"]: f"Dòng {i}" + (f" • {os.path.basename(r['music'])}" if r["music"] else "")
                for i, r in enumerate(rows, 1) if r["image"]}
        order = {r["image"]: i for i, r in enumerate(rows) if r["image"]}
        clips = sorted(self.clips, key=lambda c: order.get(c.path, len(rows)))
        cur = rows[row]["image"]
        title = f"Ảnh cho dòng {row + 1}" + (f": {os.path.basename(rows[row]['music'])}" if rows[row]["music"] else "")
        self._picker = ImagePicker(self, title, [(c, used.get(c.path, "")) for c in clips], self._thumbs, cur)
        ok = self._picker.exec() == ImagePicker.DialogCode.Accepted
        path = self._picker.selected()
        self._picker.deleteLater()
        self._picker = None
        if ok and path and path != cur:
            self.swap_cell(row, "image", path)

    def _pick_music(self, row: int, rows: list[dict]) -> None:
        used = {r["music"]: f"dòng {i}" for i, r in enumerate(rows, 1) if r["music"]}
        cur = rows[row]["music"]
        dlg = MusicPicker(self, f"Bài nhạc cho dòng {row + 1}",
                          [(t.path, used.get(t.path, "")) for t in self._selected_tracks()], cur)
        ok = dlg.exec() == MusicPicker.DialogCode.Accepted
        path = dlg.selected()
        dlg.deleteLater()
        if ok and path and path != cur:
            self.swap_cell(row, "music", path)

    def swap_cell(self, row: int, key: str, path: str) -> None:
        """Đặt ảnh/nhạc cho một dòng; nếu nó đang ở dòng khác thì hai dòng đổi cho nhau. Tên video không đổi."""
        rows = [dict(r) for r in self._pair_rows()]
        old = rows[row][key]
        for r in rows:
            if r[key] == path:
                r[key] = old
        rows[row][key] = path
        self.settings["pair_touched"] = True
        self._set_pair_rows(rows)

    @staticmethod
    def _short_names(items: list[MediaInfo]) -> str:
        names = [os.path.basename(i.path) for i in items]
        return ", ".join(names[:5]) + (f"… (+{len(names) - 5})" if len(names) > 5 else "")

    # --------------------------------------------------------- source card
    def _build_source_card(self) -> None:
        card = Card("Nguồn video & ảnh", "Clip ngắn hoặc ảnh tĩnh để ghép ngẫu nhiên")
        self.lbl_source_summary = QLabel("0 clip")
        self.lbl_source_summary.setObjectName("badge")
        card.add_header_widget(self.lbl_source_summary)

        self.btn_add_files = make_button("+ File", "", "Chọn một hoặc nhiều file video / ảnh (giữ Ctrl/Shift để chọn nhiều)")
        self.btn_add_folder = make_button("+ Thư mục", "", "Thêm cả thư mục làm kho nguồn (quét cả video và ảnh)")
        self.btn_remove_source = make_button("Bỏ clip đã chọn", "", "Bỏ mục đang chọn khỏi danh sách (không xóa file gốc)")
        self.btn_clear_sources = make_button("Xóa hết", "danger", "Xóa toàn bộ danh sách nguồn (không xóa file gốc)")
        self.chk_recursive = QCheckBox("Quét thư mục con")
        row = hrow(self.btn_add_files, self.btn_add_folder, self.btn_remove_source, self.btn_clear_sources, None,
                   self.chk_recursive)
        card.add_layout(row)

        self.list_sources = DropListWidget()
        self.list_sources.setObjectName("dropZone")
        self.list_sources.setMinimumHeight(130)
        self.list_sources.setMaximumHeight(170)
        self.list_sources.setToolTip("Kéo thả file hoặc thư mục video / ảnh vào đây")
        card.add_widget(self.list_sources)

        self.spin_img_dur = QDoubleSpinBox()
        self.spin_img_dur.setRange(config.IMAGE_DURATION_MIN, config.IMAGE_DURATION_MAX)
        self.spin_img_dur.setSingleStep(0.5)
        self.spin_img_dur.setDecimals(1)
        self.spin_img_dur.setSuffix(" giây")
        self.spin_img_dur.setValue(config.IMAGE_DURATION_DEFAULT)
        self.spin_img_dur.setFixedWidth(104)
        self.spin_img_dur.setToolTip("Thời lượng hiển thị của mỗi ảnh khi dùng ảnh làm nguồn video "
                                     f"({config.IMAGE_DURATION_MIN:g}–{config.IMAGE_DURATION_MAX:g} giây).")
        self.cmb_img_motion = QComboBox()
        for key, text in config.IMAGE_MOTIONS.items():
            self.cmb_img_motion.addItem(text, key)
        self.cmb_img_motion.setToolTip("Cho ảnh tĩnh chuyển động chậm trong lúc hiển thị để video sinh động hơn.\n"
                                       "Chỉ áp dụng cho ảnh; chuẩn hóa ảnh sẽ lâu hơn một chút.")
        row_img = hrow(QLabel("Mỗi ảnh hiện:"), self.spin_img_dur, QLabel("Chuyển động ảnh:"),
                       self.cmb_img_motion, None)
        card.add_layout(row_img)
        # bảng tích các kiểu, chỉ hiện khi chọn "Ngẫu nhiên trong các kiểu tôi chọn"
        self.box_motions = QFrame()
        self.box_motions.setObjectName("motionBox")
        bm = QGridLayout(self.box_motions)
        bm.setContentsMargins(12, 10, 12, 10)
        bm.setHorizontalSpacing(22)
        bm.setVerticalSpacing(8)
        self.chk_motions: dict[str, QCheckBox] = {}
        for i, key in enumerate(config.IMAGE_MOTION_KINDS):
            cb = QCheckBox(config.IMAGE_MOTIONS[key])
            self.chk_motions[key] = cb
            bm.addWidget(cb, i // 4, i % 4)
        bm.setColumnStretch(4, 1)
        self.btn_motion_all = make_button("Chọn tất cả", "link")
        self.btn_motion_none = make_button("Bỏ chọn tất cả", "link")
        self.lbl_motions = QLabel("")
        self.lbl_motions.setObjectName("hint")
        bm.addLayout(hrow(self.btn_motion_all, self.btn_motion_none, self.lbl_motions, None), 3, 0, 1, 5)
        card.add_widget(self.box_motions)

        self.scan_progress = QProgressBar()
        self.scan_progress.setVisible(False)
        self.scan_progress.setTextVisible(False)
        card.add_widget(self.scan_progress)
        self.lbl_scan = QLabel("Kéo thả file / thư mục video hoặc ảnh vào đây. Hỗ trợ video MP4, MOV, MKV, AVI, WebM, M4V, "
                               "MTS, TS, WMV… và ảnh JPG, PNG, WEBP, BMP, TIF…")
        self.lbl_scan.setObjectName("hint")
        self.lbl_scan.setWordWrap(True)
        card.add_widget(self.lbl_scan)
        self.cards.addWidget(card)

    # ---------------------------------------------------------- music card
    def _build_music_card(self) -> None:
        card = Card("Nhạc nền", "Mỗi bài nhạc tạo ra các video riêng")
        self.lbl_music_total = QLabel("0 bài")
        self.lbl_music_total.setObjectName("badge")
        card.add_header_widget(self.lbl_music_total)

        self.chk_music = QCheckBox("Dùng nhạc nền")
        self.chk_music.setToolTip("Tắt để xuất video không nhạc; danh sách nhạc vẫn được giữ nguyên")
        self.btn_music_files = make_button("Thêm file", "", "Chọn một hoặc nhiều file nhạc")
        self.btn_music_folder = make_button("+ Thư mục", "", "Quét thư mục nhạc")
        self.edt_music_search = QLineEdit()
        self.edt_music_search.setPlaceholderText("🔍 Tìm bài…")
        self.edt_music_search.setClearButtonEnabled(True)
        self.edt_music_search.setMaximumWidth(220)
        self.btn_music_check_all = make_button("Chọn tất cả", "link", "Tích tất cả bài đang hiển thị theo bộ lọc")
        self.btn_music_uncheck_all = make_button("Bỏ chọn tất cả", "link", "Bỏ tích tất cả bài đang hiển thị theo bộ lọc")
        self.btn_music_remove = make_button("Bỏ bài đã chọn", "", "Bỏ các bài đang tích khỏi danh sách (không xóa file gốc)")
        self.btn_music_clear = make_button("Xóa hết", "danger", "Xóa toàn bộ danh sách nhạc (không xóa file gốc)")
        card.add_layout(hrow(self.chk_music, self.btn_music_files, self.btn_music_folder, self.btn_music_remove,
                             self.btn_music_clear, None, self.edt_music_search))

        self.list_music = DropListWidget()
        self.list_music.setObjectName("dropZone")
        self.list_music.setMinimumHeight(150)
        self.list_music.setMaximumHeight(210)
        self.list_music.setToolTip("Kéo thả file hoặc thư mục nhạc vào đây")
        card.add_widget(self.list_music)

        self.lbl_music_status = QLabel("Chưa có bài nhạc nào. Kéo thả file/thư mục nhạc vào đây "
                                       "(MP3, WAV, FLAC, M4A, AAC, OGG, OPUS…).")
        self.lbl_music_status.setObjectName("hint")
        self.lbl_music_status.setWordWrap(True)
        card.add_layout(hrow(self.lbl_music_status, None, self.btn_music_check_all, self.btn_music_uncheck_all))
        self.cards.addWidget(card)

    # --------------------------------------------------------- config card
    def _build_config_card(self) -> None:
        card = Card("Cấu hình video & đặt tên")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(7, 1)

        def lab(t: str, tip: str = "") -> QLabel:
            l = QLabel(t)
            if tip:
                l.setToolTip(tip)
            return l

        # --- thời lượng
        grid.addWidget(lab("Thời lượng:"), 0, 0)
        self.rb_dur_music = QRadioButton("Theo từng bài nhạc (clip cuối được cắt)")
        self.rb_dur_custom = QRadioButton("Tùy chỉnh")
        row_dur = QHBoxLayout()
        row_dur.setSpacing(14)
        row_dur.addWidget(self.rb_dur_music)
        row_dur.addWidget(self.rb_dur_custom)
        row_dur.addStretch(1)
        grid.addLayout(row_dur, 0, 1, 1, 7)

        self.spin_h = QSpinBox(); self.spin_h.setRange(0, 24); self.spin_h.setSuffix(" giờ"); self.spin_h.setFixedWidth(86)
        self.spin_m = QSpinBox(); self.spin_m.setRange(0, 59); self.spin_m.setSuffix(" phút"); self.spin_m.setFixedWidth(92)
        self.spin_s = QSpinBox(); self.spin_s.setRange(0, 59); self.spin_s.setSuffix(" giây"); self.spin_s.setFixedWidth(92)
        self.cmb_short = QComboBox()
        self.cmb_short.addItem("Lặp lại nhạc (Loop)", "loop")
        self.cmb_short.addItem("Để trống phần dư (Silence)", "silence")
        self.cmb_short.setToolTip("Khi nhạc ngắn hơn thời lượng tùy chỉnh")
        row_custom = QHBoxLayout()
        row_custom.setSpacing(8)
        row_custom.addWidget(self.spin_h); row_custom.addWidget(self.spin_m); row_custom.addWidget(self.spin_s)
        row_custom.addSpacing(8)
        row_custom.addWidget(lab("Nhạc ngắn hơn:", "Khi bài nhạc ngắn hơn thời lượng tùy chỉnh"))
        row_custom.addWidget(self.cmb_short)
        row_custom.addStretch(1)
        grid.addLayout(row_custom, 1, 1, 1, 7)

        # --- đặt tên
        grid.addWidget(lab("Đặt tên:"), 2, 0)
        self.lbl_pair_naming = QLabel("Theo cột 'Tên video' trong bảng Các cặp ảnh + nhạc ở trên.")
        self.lbl_pair_naming.setObjectName("hint")
        self.cmb_naming = QComboBox()
        self.cmb_naming.setMinimumWidth(250)
        self.lbl_versions = lab("Số phiên bản / bài:")
        self.spin_versions = QSpinBox(); self.spin_versions.setRange(1, 100); self.spin_versions.setFixedWidth(76)
        self.lbl_count = lab("Số video:")
        self.spin_count = QSpinBox(); self.spin_count.setRange(1, 5000); self.spin_count.setFixedWidth(86)
        row_name = QHBoxLayout()
        row_name.setSpacing(8)
        row_name.addWidget(self.cmb_naming)
        row_name.addWidget(self.lbl_pair_naming)
        row_name.addSpacing(8)
        row_name.addWidget(self.lbl_versions); row_name.addWidget(self.spin_versions)
        row_name.addWidget(self.lbl_count); row_name.addWidget(self.spin_count)
        row_name.addStretch(1)
        grid.addLayout(row_name, 2, 1, 1, 7)

        self.txt_names = QPlainTextEdit()
        self.txt_names.setPlaceholderText("Mỗi dòng một tên, bỏ dòng trống.\n"
                                          "Có nhạc: nhập đúng một tên cho mỗi bài đã chọn, theo thứ tự trong danh sách nhạc.\n"
                                          "Không nhạc: mỗi dòng là một video.")
        self.txt_names.setFixedHeight(78)
        self.txt_names.setTabChangesFocus(True)
        grid.addWidget(self.txt_names, 3, 1, 1, 7)

        self.edt_prefix = QLineEdit()
        self.edt_prefix.setPlaceholderText("Tiền tố (nguyên văn, để trống nếu không dùng)")
        self.edt_suffix = QLineEdit()
        self.edt_suffix.setPlaceholderText("Hậu tố (nguyên văn, để trống nếu không dùng)")
        grid.addWidget(lab("Tiền tố:"), 4, 0)
        row_aff = QHBoxLayout(); row_aff.setSpacing(8)
        row_aff.addWidget(self.edt_prefix); row_aff.addWidget(self.edt_suffix)
        grid.addLayout(row_aff, 4, 1, 1, 7)

        # --- nơi lưu
        grid.addWidget(lab("Lưu tại:"), 5, 0)
        self.edt_output = QLineEdit()
        self.edt_output.setPlaceholderText("Chọn thư mục lưu video…")
        self.btn_browse_output = make_button("Chọn thư mục…")
        row_out = QHBoxLayout(); row_out.setSpacing(8)
        row_out.addWidget(self.edt_output); row_out.addWidget(self.btn_browse_output)
        grid.addLayout(row_out, 5, 1, 1, 7)

        # --- khung hình
        self.cmb_ratio = QComboBox()
        for key, (label, _a, _b) in config.FRAME_RATIOS.items():
            self.cmb_ratio.addItem(label, key)
        self.cmb_ratio.setMinimumWidth(300)
        self.cmb_ratio.setToolTip("Tỷ lệ khung hình của video xuất ra.")
        self.cmb_res = QComboBox()
        self.cmb_res.setToolTip("Độ phân giải tính theo cạnh ngắn.\nGốc: lấy đúng kích thước của clip/ảnh đầu tiên trong mỗi video.")
        self._fill_resolutions("16:9")
        self.spin_w = QSpinBox(); self.spin_h_px = QSpinBox()
        for sp, tip in ((self.spin_w, "Chiều rộng"), (self.spin_h_px, "Chiều cao")):
            sp.setRange(config.FRAME_MIN, config.FRAME_MAX); sp.setSingleStep(2); sp.setSuffix(" px")
            sp.setFixedWidth(112)
            sp.setKeyboardTracking(False)
            sp.setToolTip(f"{tip} video, {config.FRAME_MIN}–{config.FRAME_MAX} px (số lẻ được làm tròn thành số chẵn)")
        self.lbl_times = QLabel("×")
        self.cmb_aspect = QComboBox()
        for key in config.ASPECTS:
            self.cmb_aspect.addItem(config.ASPECT_LABELS[key], key)
        self.cmb_aspect.setToolTip("Cách xử lý khi clip có tỷ lệ khung khác video xuất:\n\n"
                                   + "\n\n".join(config.ASPECT_TIPS[k] for k in config.ASPECTS))
        self.lbl_frame = QLabel("")
        self.lbl_frame.setObjectName("hint")
        grid.addWidget(lab("Khung hình:"), 7, 0)
        row_frame = QHBoxLayout(); row_frame.setSpacing(8)
        for x in (self.cmb_ratio, self.cmb_res, self.spin_w, self.lbl_times, self.spin_h_px):
            row_frame.addWidget(x)
        row_frame.addStretch(1)
        grid.addLayout(row_frame, 7, 1, 1, 7)
        grid.addWidget(lab("Khi khác tỷ lệ:", "Cách xử lý khi clip/ảnh có tỷ lệ khác khung video"), 8, 0)
        row_fit = QHBoxLayout(); row_fit.setSpacing(8)
        row_fit.addWidget(self.cmb_aspect); row_fit.addWidget(self.lbl_frame, 1)
        grid.addLayout(row_fit, 8, 1, 1, 7)

        # --- xem trước
        self.lbl_preview_summary = QLabel("—")
        self.lbl_preview_summary.setObjectName("summary")
        self.lbl_preview_names = QLabel("")
        self.lbl_preview_names.setObjectName("hint")
        self.lbl_preview_names.setWordWrap(True)
        self.lbl_preview_names.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        grid.addWidget(lab("Xem trước:"), 9, 0, Qt.AlignmentFlag.AlignTop)
        prev = QVBoxLayout(); prev.setSpacing(2)
        prev.addWidget(self.lbl_preview_summary); prev.addWidget(self.lbl_preview_names)
        grid.addLayout(prev, 9, 1, 1, 7)

        card.add_layout(grid)
        self.cards.addWidget(card)

    # -------------------------------------------------------- effects card
    def _build_effects_card(self) -> None:
        card = Card("Hiệu ứng video", "Áp dụng khi ghép hình + nhạc; có thể sửa riêng hoặc hàng loạt ở bước Hàng đợi")
        self.lbl_fx_summary = QLabel("Không hiệu ứng")
        self.lbl_fx_summary.setObjectName("badge")
        card.add_header_widget(self.lbl_fx_summary)

        self.fx_section = CollapsibleSection("Tùy chỉnh hiệu ứng (lớp phủ, tông màu, chuyển cảnh, fade, viền…)", expanded=False)
        self.fx_panel = EffectsPanel(lambda: (self.clips[0], self.settings) if self.clips else None)
        self.fx_panel.set_values(self.settings.get("effects"))
        self.fx_section.content_layout.addWidget(self.fx_panel)
        note = QLabel("Fast Mix chỉ ghép không mã hóa lại, vì vậy khi bật hiệu ứng video sẽ được mã hóa lại bằng GPU/CPU. "
                      "Sau khi đưa vào hàng đợi, bạn vẫn có thể đổi hiệu ứng cho từng video hoặc hàng loạt ở tab Hàng đợi.")
        note.setObjectName("hint")
        note.setWordWrap(True)
        self.fx_section.content_layout.addWidget(note)
        card.add_widget(self.fx_section)
        self.cards.addWidget(card)

    # ------------------------------------------------------- advanced card
    def _build_advanced_card(self) -> None:
        card = Card()
        self.adv_section = CollapsibleSection("Tùy chọn nâng cao: random, âm thanh, xử lý, FPS", expanded=False)
        card.add_widget(self.adv_section)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(7, 1)

        def lab(t: str, tip: str = "") -> QLabel:
            l = QLabel(t)
            if tip:
                l.setToolTip(tip)
            return l

        # khung hình
        self.cmb_fps = QComboBox()
        for key, label in [("24", "24"), ("25", "25"), ("30", "30"), ("50", "50"), ("60", "60"),
                           ("original", "Gốc (theo clip đầu)")]:
            self.cmb_fps.addItem(label, key)
        self.cmb_fps.setToolTip("Khung hình mỗi giây của video xuất.\nGốc: theo clip đầu tiên của mỗi job.")
        r = 0
        grid.addWidget(lab("FPS:"), r, 0); grid.addWidget(self.cmb_fps, r, 1)
        r += 1

        # random
        self.cmb_random = QComboBox()
        for key in config.RANDOM_MODES:
            self.cmb_random.addItem(config.RANDOM_LABELS[key], key)
        self.cmb_random.setToolTip("\n\n".join(config.RANDOM_TIPS[k] for k in config.RANDOM_MODES))
        self.chk_loop = QCheckBox("Lặp khi dùng hết kho")
        self.chk_loop.setToolTip("Bật: dùng hết kho clip thì quay vòng lại từ đầu.\n"
                                 "Tắt: nếu kho clip không đủ cho batch, ứng dụng báo lỗi khi lập kế hoạch.")
        self.chk_avoid = QCheckBox("Không lặp clip liền kề")
        self.chk_avoid.setToolTip("Tránh đặt hai clip giống nhau sát nhau trong cùng một video (khi kho có từ 2 clip trở lên).")
        grid.addWidget(lab("Random:"), r, 0); grid.addWidget(self.cmb_random, r, 1, 1, 4)
        r += 1
        grid.addLayout(hrow(self.chk_loop, 12, self.chk_avoid, None), r, 1, 1, 6)
        r += 1

        # phương thức
        self.cmb_method = QComboBox()
        for key in config.METHODS:
            self.cmb_method.addItem(config.METHOD_LABELS[key], key)
        self.cmb_gpu = QComboBox()
        for key, label in config.GPU_ENCODERS.items():
            self.cmb_gpu.addItem(label, key)
        self.cmb_gpu.setToolTip("GPU encoder dùng khi phương thức là GPU hoặc khi Auto không dùng được Fast Mix.\n"
                                "Tự động: thử lần lượt các GPU encoder thực sự hoạt động trên máy.")
        self.cmb_method.setToolTip("\n\n".join(config.METHOD_TIPS[k] for k in config.METHODS))
        grid.addWidget(lab("Phương thức:"), r, 0); grid.addWidget(self.cmb_method, r, 1, 1, 4)
        r += 1
        grid.addWidget(lab("GPU:"), r, 0); grid.addWidget(self.cmb_gpu, r, 1, 1, 4)
        r += 1

        # âm thanh
        self.chk_keep_audio = QCheckBox("Giữ âm gốc của video")
        self.spin_orig_vol = QSpinBox(); self.spin_orig_vol.setRange(0, 200); self.spin_orig_vol.setSuffix(" %"); self.spin_orig_vol.setFixedWidth(84)
        self.spin_music_vol = QSpinBox(); self.spin_music_vol.setRange(0, 200); self.spin_music_vol.setSuffix(" %"); self.spin_music_vol.setFixedWidth(84)
        grid.addWidget(self.chk_keep_audio, r, 0, 1, 2)
        grid.addWidget(lab("Âm lượng gốc:"), r, 2); grid.addWidget(self.spin_orig_vol, r, 3)
        grid.addWidget(lab("Âm lượng nhạc:"), r, 4); grid.addWidget(self.spin_music_vol, r, 5)
        r += 1

        # cache & thống kê
        self.chk_cache = QCheckBox("Dùng cache chuẩn hóa")
        self.chk_cache.setToolTip("Cache theo đường dẫn, kích thước, thời gian sửa, cấu hình và bộ mã hóa; cần dung lượng ổ đĩa")
        self.chk_save_usage = QCheckBox("Lưu lượt dùng clip cho chế độ Smart")
        grid.addWidget(self.chk_cache, r, 0, 1, 4)
        grid.addWidget(self.chk_save_usage, r, 4, 1, 3)
        r += 1

        note = QLabel("Mặc định 1080p 30 FPS. 'Original' lấy kích thước/FPS của clip đầu tiên trong mỗi job; "
                      "clip khác được chuẩn hóa theo tùy chọn khung hình, không bao giờ kéo giãn méo hình. "
                      "Muốn giữ nguyên tỷ lệ lạ (ví dụ 21:9), chọn kích thước Gốc và chỉ dùng source cùng tỷ lệ.")
        note.setObjectName("hint")
        note.setWordWrap(True)
        grid.addWidget(note, r, 0, 1, 8)

        self.adv_section.content_layout.addLayout(grid)
        self.cards.addWidget(card)

    # ============================================================ signals
    def _connect_signals(self) -> None:
        self.cmb_mode.currentIndexChanged.connect(self._on_changed)
        self.btn_pair_paste.clicked.connect(lambda: self.on_paste_names(0))
        self.btn_pair_from_image.clicked.connect(self.on_names_from_images)
        self.chk_pair_sort.toggled.connect(self.on_autosort_toggled)
        self.btn_pair_clear_names.clicked.connect(self.on_clear_names)
        self.btn_pair_motion.clicked.connect(lambda: self.on_pair_motion())
        self.btn_pair_overlay.clicked.connect(lambda: self.on_pair_overlay())
        self.chk_pair_live.toggled.connect(self.tbl_pairs.set_playing)
        self.btn_pair_up.clicked.connect(lambda: self.on_shift_rows(-1))
        self.btn_pair_down.clicked.connect(lambda: self.on_shift_rows(1))
        self.btn_pair_remove.clicked.connect(self.on_remove_rows)
        self.btn_pair_auto.clicked.connect(self.on_auto_pair)
        self.tbl_pairs.cellDoubleClicked.connect(self.on_pair_cell)
        self.tbl_pairs.paste_requested.connect(self.on_paste_names)
        self.tbl_pairs.name_edited.connect(self.on_name_edited)
        self.tbl_pairs.rows_moved.connect(self.on_rows_moved, Qt.ConnectionType.QueuedConnection)
        self.btn_add_files.clicked.connect(self.on_add_files)
        self.btn_add_folder.clicked.connect(self.on_add_folder)
        self.btn_remove_source.clicked.connect(self.on_remove_selected_source)
        self.btn_clear_sources.clicked.connect(self.on_clear_sources)
        self.list_sources.paths_dropped.connect(lambda p: self.add_sources(sorted(p, key=natural_key)))
        self.chk_recursive.toggled.connect(self._on_changed)
        self.spin_img_dur.valueChanged.connect(self._on_image_dur_changed)
        self.cmb_img_motion.currentIndexChanged.connect(self._on_changed)
        for cb in self.chk_motions.values():
            cb.toggled.connect(self._on_changed)
        self.btn_motion_all.clicked.connect(lambda: self._check_all_motions(True))
        self.btn_motion_none.clicked.connect(lambda: self._check_all_motions(False))
        self.fx_panel.changed.connect(self._on_fx_changed)

        self.chk_music.toggled.connect(self._on_music_toggled)
        self.btn_music_files.clicked.connect(self.on_add_music_files)
        self.btn_music_folder.clicked.connect(self.on_add_music_folder)
        self.list_music.paths_dropped.connect(lambda p: self.add_music_paths(sorted(p, key=natural_key)))
        self.edt_music_search.textChanged.connect(self._apply_music_filter)
        self.btn_music_remove.clicked.connect(self.on_remove_checked_music)
        self.btn_music_clear.clicked.connect(self.on_clear_music)
        self.btn_music_check_all.clicked.connect(lambda: self._set_visible_music_checked(True))
        self.btn_music_uncheck_all.clicked.connect(lambda: self._set_visible_music_checked(False))

        self.rb_dur_music.toggled.connect(self._on_duration_mode_changed)
        self.rb_dur_custom.toggled.connect(self._on_duration_mode_changed)
        self.cmb_short.currentIndexChanged.connect(self._on_changed)
        for sp in (self.spin_h, self.spin_m, self.spin_s, self.spin_versions, self.spin_count):
            sp.valueChanged.connect(self._on_changed)

        self.cmb_naming.currentIndexChanged.connect(self._on_naming_changed)
        self.txt_names.textChanged.connect(self._on_changed)
        for e in (self.edt_prefix, self.edt_suffix):
            e.textChanged.connect(self._on_changed)
        self.edt_output.textChanged.connect(self._on_output_changed)
        self.btn_browse_output.clicked.connect(self.on_browse_output)

        self.cmb_ratio.currentIndexChanged.connect(self._on_ratio_changed)
        for w in (self.cmb_res.currentIndexChanged, self.cmb_aspect.currentIndexChanged,
                  self.spin_w.valueChanged, self.spin_h_px.valueChanged):
            w.connect(self._on_frame_changed)
        for cmb in (self.cmb_fps, self.cmb_random, self.cmb_method, self.cmb_gpu):
            cmb.currentIndexChanged.connect(self._on_changed)
        for chk in (self.chk_loop, self.chk_avoid, self.chk_keep_audio, self.chk_cache, self.chk_save_usage):
            chk.toggled.connect(self._on_changed)
        for sp in (self.spin_orig_vol, self.spin_music_vol):
            sp.valueChanged.connect(self._on_changed)
        self.chk_keep_audio.toggled.connect(lambda _c: self.refresh_enabled_states())

    # ==================================================== apply / collect
    def apply_settings_to_ui(self) -> None:
        """Đưa settings hiện tại lên các điều khiển."""
        self._loading = True
        s = self.settings
        try:
            with_music = music_enabled(s)
            self.chk_music.setChecked(with_music)
            self.chk_recursive.setChecked(bool(s.get("scan_recursive", True)))
            self._rebuild_naming_combo()

            dur_mode = s.get("duration_mode", "music")
            if not with_music:
                dur_mode = "custom"
            self.rb_dur_music.setChecked(dur_mode == "music")
            self.rb_dur_custom.setChecked(dur_mode != "music")
            self.spin_h.setValue(int(s.get("custom_h", 0)))
            self.spin_m.setValue(int(s.get("custom_m", 0)))
            self.spin_s.setValue(int(s.get("custom_s", 0)))
            self._set_combo_data(self.cmb_short, s.get("custom_short", "loop"))
            self.spin_versions.setValue(int(s.get("versions", 1)))
            self.spin_count.setValue(int(s.get("no_music_count", 1)))
            self.txt_names.setPlainText(str(s.get("name_list", "")))
            self.edt_prefix.setText(str(s.get("prefix", "")))
            self.edt_suffix.setText(str(s.get("suffix", "")))
            self.edt_output.setText(str(s.get("output_dir", "")))

            self._set_combo_data(self.cmb_mode, s.get("build_mode", "mix"))
            self.chk_pair_sort.setChecked(bool(s.get("pair_autosort", True)))
            self._set_combo_data(self.cmb_ratio, s.get("frame_ratio", "16:9"))
            self._fill_resolutions(s.get("frame_ratio", "16:9"))
            self._set_combo_data(self.cmb_res, s.get("resolution", "1080p"))
            self.spin_w.setValue(int(s.get("custom_width", 1920)))
            self.spin_h_px.setValue(int(s.get("custom_height", 1080)))
            self._set_combo_data(self.cmb_fps, str(s.get("fps", "30")))
            self._set_combo_data(self.cmb_aspect, s.get("aspect", "letterbox"))
            self._set_combo_data(self.cmb_random, s.get("random_mode", "normal"))
            self._set_combo_data(self.cmb_method, s.get("method", "auto"))
            self._set_combo_data(self.cmb_gpu, s.get("gpu_encoder", "auto"))
            self.chk_loop.setChecked(bool(s.get("loop_when_empty", True)))
            self.chk_avoid.setChecked(bool(s.get("avoid_adjacent", True)))
            self.chk_keep_audio.setChecked(bool(s.get("keep_original_audio", False)))
            self.spin_orig_vol.setValue(int(s.get("original_volume", 100)))
            self.spin_music_vol.setValue(int(s.get("music_volume", 100)))
            self.chk_cache.setChecked(bool(s.get("use_cache", True)))
            self.chk_save_usage.setChecked(bool(s.get("save_usage", False)))
            try:
                img_d = float(s.get("image_duration", config.IMAGE_DURATION_DEFAULT))
            except (TypeError, ValueError):
                img_d = config.IMAGE_DURATION_DEFAULT
            self.spin_img_dur.setValue(max(config.IMAGE_DURATION_MIN,
                                           min(config.IMAGE_DURATION_MAX, img_d)))
            self._set_combo_data(self.cmb_img_motion, s.get("image_motion", "none"))
            for key, cb in self.chk_motions.items():
                cb.setChecked(key in (s.get("image_motion_set") or []))
            self.fx_panel.set_values(s.get("effects"))
            if str(s.get("naming_mode")) in ("music", "number", "list"):
                self._set_combo_data(self.cmb_naming, s.get("naming_mode"))
        finally:
            self._loading = False
        self.refresh_enabled_states()
        self.refresh_music_summary()
        self.refresh_source_summary()
        self.refresh_effects_summary()
        self.refresh_preview()

    @staticmethod
    def _set_combo_data(cmb: QComboBox, value) -> None:
        idx = cmb.findData(value)
        if idx >= 0:
            cmb.setCurrentIndex(idx)

    def _rebuild_naming_combo(self) -> None:
        with_music = bool(self.settings.get("use_music", True)) and self.chk_music.isChecked()
        wanted = self.settings.get("naming_mode", "number")
        if not with_music and wanted == "music":
            wanted = "number"
        self.cmb_naming.blockSignals(True)
        self.cmb_naming.clear()
        if with_music:
            self.cmb_naming.addItem("Theo tên file nhạc", "music")
        self.cmb_naming.addItem("Tự đánh số (Video_001, Video_002…)", "number")
        self.cmb_naming.addItem("Nhập danh sách tên", "list")
        idx = self.cmb_naming.findData(wanted)
        self.cmb_naming.setCurrentIndex(idx if idx >= 0 else 0)
        self.cmb_naming.blockSignals(False)

    def collect_settings(self) -> None:
        """Đọc giá trị các điều khiển vào settings (không ghi đĩa)."""
        s = self.settings
        with_music = self.chk_music.isChecked()
        s["use_music"] = with_music
        s["build_mode"] = self.cmb_mode.currentData() or "mix"
        s["scan_recursive"] = self.chk_recursive.isChecked()
        if not with_music:
            s["duration_mode"] = "custom"
        else:
            s["duration_mode"] = "music" if self.rb_dur_music.isChecked() else "custom"
        s["custom_h"] = self.spin_h.value()
        s["custom_m"] = self.spin_m.value()
        s["custom_s"] = self.spin_s.value()
        s["custom_short"] = self.cmb_short.currentData() or "loop"
        s["versions"] = self.spin_versions.value()
        s["no_music_count"] = self.spin_count.value()
        naming = self.cmb_naming.currentData() or "number"
        s["naming_mode"] = naming if (with_music or naming != "music") else "number"
        s["name_list"] = self.txt_names.toPlainText()
        s["prefix"] = self.edt_prefix.text()
        s["suffix"] = self.edt_suffix.text()
        s["output_dir"] = self.edt_output.text().strip()
        s["frame_ratio"] = self.cmb_ratio.currentData() or "16:9"
        s["custom_width"] = self.spin_w.value() // 2 * 2
        s["custom_height"] = self.spin_h_px.value() // 2 * 2
        s["resolution"] = self.cmb_res.currentData() or "1080p"
        s["fps"] = str(self.cmb_fps.currentData() or "30")
        s["aspect"] = self.cmb_aspect.currentData() or "letterbox"
        s["random_mode"] = self.cmb_random.currentData() or "normal"
        s["method"] = self.cmb_method.currentData() or "auto"
        s["gpu_encoder"] = self.cmb_gpu.currentData() or "auto"
        s["loop_when_empty"] = self.chk_loop.isChecked()
        s["avoid_adjacent"] = self.chk_avoid.isChecked()
        s["keep_original_audio"] = self.chk_keep_audio.isChecked()
        s["original_volume"] = self.spin_orig_vol.value()
        s["music_volume"] = self.spin_music_vol.value()
        s["use_cache"] = self.chk_cache.isChecked()
        s["save_usage"] = self.chk_save_usage.isChecked()
        s["image_duration"] = float(self.spin_img_dur.value())
        s["image_motion"] = self.cmb_img_motion.currentData() or "none"
        s["image_motion_set"] = [k for k, cb in self.chk_motions.items() if cb.isChecked()]
        s["effects"] = normalize_effects(self.fx_panel.values())
        self.sync_music_to_settings()

    def sync_music_to_settings(self) -> None:
        self.settings["music_items"] = [{"path": m["info"].path, "checked": bool(m["checked"])} for m in self.music]
        self.settings["selected_music"] = [m["info"].path for m in self.music if m["checked"]]
        self.settings["source_files"] = [c.path for c in self.clips]

    # ============================================================ handlers
    def _on_changed(self, *_args) -> None:
        if self._loading:
            return
        self.collect_settings()
        self.refresh_enabled_states()
        self.refresh_effects_summary()
        self.refresh_preview()
        self.main.schedule_save()

    def _fill_resolutions(self, ratio: str) -> None:
        """Ghi rõ kích thước thật của từng độ phân giải theo tỷ lệ đang chọn."""
        cur = self.cmb_res.currentData() or "1080p"
        self.cmb_res.blockSignals(True)
        self.cmb_res.clear()
        for key in config.RESOLUTIONS:
            size = config.frame_size({"frame_ratio": ratio if ratio != "custom" else "16:9", "resolution": key})
            self.cmb_res.addItem(f"{key} ({size[0]}×{size[1]})" if size else "Gốc (theo clip/ảnh đầu)", key)
        self._set_combo_data(self.cmb_res, cur)
        self.cmb_res.blockSignals(False)

    def _on_ratio_changed(self, *_args) -> None:
        if not self._loading:
            self._fill_resolutions(self.cmb_ratio.currentData() or "16:9")
            self._on_frame_changed()

    def _on_frame_changed(self, *_args) -> None:
        if self._loading:
            return
        for sp in (self.spin_w, self.spin_h_px):
            if sp.value() % 2:
                sp.blockSignals(True)
                sp.setValue(sp.value() - 1)   # H.264 cần kích thước chẵn
                sp.blockSignals(False)
        self._on_changed()
        if self.fx_panel.preview is not None:
            self.fx_panel.preview.request(self.fx_panel.values())   # xem thử theo khung mới

    def _check_all_motions(self, on: bool) -> None:
        self._loading = True
        for cb in self.chk_motions.values():
            cb.setChecked(on)
        self._loading = False
        self._on_changed()

    def _on_image_dur_changed(self, *_args) -> None:
        if self._loading:
            return
        self.refresh_source_summary()
        self._on_changed()

    def _on_fx_changed(self, *_args) -> None:
        if self._loading:
            return
        self._on_changed()

    def refresh_effects_summary(self) -> None:
        desc = describe_effects(self.settings.get("effects"))
        self.lbl_fx_summary.setText(desc if desc else "Không hiệu ứng")
        self.lbl_fx_summary.setToolTip(desc if desc else "Chưa bật hiệu ứng nào cho batch mới")

    def _on_duration_mode_changed(self, *_args) -> None:
        if self._loading:
            return
        self._on_changed()

    def _on_naming_changed(self, *_args) -> None:
        if self._loading:
            return
        self._on_changed()

    def _on_output_changed(self, *_args) -> None:
        if self._loading:
            return
        self._on_changed()

    def _on_music_toggled(self, checked: bool) -> None:
        if self._loading:
            return
        s = self.settings
        s["use_music"] = bool(checked)
        if checked:
            # khôi phục lựa chọn trước đó khi bật lại nhạc
            s["duration_mode"] = "music" if self._last_duration_mode == "music" else "custom"
            if self._restore_music_naming:
                s["naming_mode"] = "music"
                self._restore_music_naming = False
        else:
            self._last_duration_mode = "music" if s.get("duration_mode") == "music" else "custom"
            s["duration_mode"] = "custom"
            if s.get("naming_mode") == "music":
                s["naming_mode"] = "number"
                self._restore_music_naming = True
        self._loading = True
        try:
            self._rebuild_naming_combo()
            if s.get("duration_mode") == "music":
                self.rb_dur_music.setChecked(True)
            else:
                self.rb_dur_custom.setChecked(True)
        finally:
            self._loading = False
        self._on_changed()

    def refresh_enabled_states(self) -> None:
        s = self.settings
        music_on = self.chk_music.isChecked()
        # phần nhạc
        for w in (self.btn_music_files, self.btn_music_folder, self.edt_music_search, self.list_music,
                  self.btn_music_check_all, self.btn_music_uncheck_all, self.btn_music_remove, self.btn_music_clear):
            w.setEnabled(music_on)
        self.lbl_music_total.setEnabled(music_on)
        self.list_music.setProperty("dragOver", False)
        self.list_music.setAcceptDrops(music_on)
        self.rb_dur_music.setEnabled(music_on)
        if not music_on:
            self.rb_dur_custom.setChecked(True)
        custom_on = (not music_on) or self.rb_dur_custom.isChecked()
        for w in (self.spin_h, self.spin_m, self.spin_s):
            w.setEnabled(custom_on)
        self.cmb_short.setEnabled(custom_on and music_on)

        naming = self.cmb_naming.currentData() or "number"
        self.txt_names.setEnabled(naming == "list")
        pair_on = self.cmb_mode.currentData() == "pair"
        table_names = pair_on and music_on
        self.cmb_naming.setVisible(not table_names)
        self.txt_names.setVisible(not table_names)
        self.lbl_pair_naming.setVisible(table_names)
        if pair_on and not music_on:
            self.lbl_mode.setText("⚠ Ghép cặp cần nhạc: hãy bật 'Dùng nhạc nền'. Đang tắt nhạc nên app vẫn trộn kho nguồn.")
        elif pair_on:
            self.lbl_mode.setText("10 ảnh + 10 bài nhạc = 10 video, đặt tên riêng từng video trong bảng bên dưới. Ảnh hiện suốt bài. "
                                  "Không trộn với ảnh khác.")
        else:
            self.lbl_mode.setText("Mỗi video được ghép từ nhiều clip/ảnh lấy ngẫu nhiên trong kho nguồn.")
        # các tùy chọn chỉ dành cho kiểu trộn
        for w in (self.cmb_random, self.chk_loop, self.chk_avoid, self.spin_img_dur):
            w.setEnabled(not (pair_on and music_on))
        show_versions = music_on and naming != "list" and not pair_on
        self.lbl_versions.setVisible(show_versions)
        self.spin_versions.setVisible(show_versions)
        show_count = (not music_on) and naming == "number"
        self.lbl_count.setVisible(show_count)
        self.spin_count.setVisible(show_count)

        self.box_motions.setVisible(self.cmb_img_motion.currentData() == "random_set")
        n_motion = sum(cb.isChecked() for cb in self.chk_motions.values())
        self.lbl_motions.setText(f"Mỗi ảnh lấy ngẫu nhiên 1 trong {n_motion} kiểu đã tích." if n_motion
                                 else "⚠ Chưa tích kiểu nào: ảnh sẽ đứng yên.")
        custom_frame = self.cmb_ratio.currentData() == "custom"
        self.cmb_res.setVisible(not custom_frame)
        for w in (self.spin_w, self.lbl_times, self.spin_h_px):
            w.setVisible(custom_frame)
        original = not custom_frame and self.cmb_res.currentData() == "original"
        self.lbl_frame.setText("Đang chọn 'Gốc': video giữ kích thước của clip/ảnh đầu tiên, không theo tỷ lệ bên trên."
                               if original else "Áp dụng cho ảnh/clip có tỷ lệ khác khung video.")

        self.spin_orig_vol.setEnabled(self.chk_keep_audio.isChecked())
        self.spin_music_vol.setEnabled(music_on)
        method = self.cmb_method.currentData() or "auto"
        self.cmb_gpu.setEnabled(method in ("auto", "gpu"))
        self.lbl_music_status.setEnabled(True)

    # ============================================================ preview
    def _selected_tracks(self) -> list[MediaInfo]:
        return [m["info"] for m in self.music if m["checked"]]

    def _plan_specs(self, out: str):
        """(specs, ghép cặp hoặc None) theo cách tạo video đang chọn."""
        s = self.settings
        tracks = self._selected_tracks()
        if not pair_mode(s):
            return build_job_specs(s, tracks, out, reserved=existing_stems(out)), None
        pairs = self._active_pairs()
        if tracks and not pairs:
            raise PlanError("Chưa có dòng nào đủ cả ảnh và nhạc. Hãy thêm vào mục Nguồn video & ảnh.")
        names = [name or Path(t.path).stem for _c, t, name, _m in pairs]
        specs = build_job_specs({**s, "versions": 1, "naming_mode": "list", "name_list": "\n".join(names)},
                                [t for _c, t, _n, _m in pairs], out, reserved=existing_stems(out))
        return specs, pairs

    def refresh_preview(self) -> None:
        self._refresh_pairs()
        s = self.settings
        out = str(s.get("output_dir", "") or "").strip()
        try:
            if not out:
                raise PlanError("Chưa chọn thư mục lưu video (mục 'Lưu tại').")
            specs, _pg = self._plan_specs(out)
            n = len(specs)
            total = sum(sp.duration for sp in specs)
            summary = f"{n} video • tổng thời lượng {fmt_duration(total)}"
            names = [sp.name + ".mp4" for sp in specs]
            shown = "  •  ".join(names[:6])
            if len(names) > 6:
                shown += f"  •  … (+{len(names) - 6} video)"
            self.lbl_preview_summary.setText(summary)
            self.lbl_preview_names.setText(shown)
            self.lbl_preview_names.setStyleSheet("")
            self.lbl_bottom_summary.setText(f"Sẵn sàng: {n} video • {fmt_duration(total)} • {Path(out).name or out}")
            ready = bool(self.clips)
            if not self.clips:
                self.lbl_bottom_summary.setText(f"{n} video • {fmt_duration(total)} • chưa có clip nguồn")
            self.btn_preview.setEnabled(ready)
            self.btn_start.setEnabled(ready)
        except PlanError as e:
            self.lbl_preview_summary.setText("Chưa sẵn sàng")
            self.lbl_preview_names.setText(str(e))
            self.lbl_preview_names.setStyleSheet(f"color: {self.main.colors().get('warn', '#f59e0b')};")
            self.lbl_bottom_summary.setText(str(e))
            self.btn_preview.setEnabled(False)
            self.btn_start.setEnabled(False)

    # ======================================================= source list
    def _clip_seconds(self, c: MediaInfo) -> float:
        """Thời lượng một lượt dùng clip: ảnh tĩnh dùng thời lượng mỗi ảnh đang đặt."""
        if c.is_image:
            return float(self.spin_img_dur.value())
        return float(c.duration)

    def _refresh_source_list_widget(self) -> None:
        self.list_sources.blockSignals(True)
        self.list_sources.clear()
        for c in self.clips:
            if c.is_image:
                text = (f"{os.path.basename(c.path)}    •    Ảnh {self._clip_seconds(c):g}s    •    "
                        f"{c.width}×{c.height}    —    {c.path}")
            else:
                minutes = fmt_duration(c.duration)
                text = f"{os.path.basename(c.path)}    •    {minutes}    •    {c.width}×{c.height} @ {c.fps:.2f} fps    —    {c.path}"
            it = QListWidgetItem(text)
            it.setToolTip(c.path)
            self.list_sources.addItem(it)
        self.list_sources.blockSignals(False)

    def refresh_source_summary(self) -> None:
        n = len(self.clips)
        n_img = sum(1 for c in self.clips if c.is_image)
        total = sum(self._clip_seconds(c) for c in self.clips)
        if n:
            img_part = f" ({n_img} ảnh)" if n_img else ""
            self.lbl_source_summary.setText(f"{n} clip{img_part} • {fmt_duration(total)}")
        else:
            self.lbl_source_summary.setText("0 clip")
        self._refresh_source_list_widget()

    def on_browse_output(self) -> None:
        start = self.settings.get("output_dir") or str(Path.home())
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục lưu video", start)
        if d:
            self.edt_output.setText(os.path.normpath(d))

    def on_add_files(self) -> None:
        all_exts = sorted(config.VIDEO_EXTS | config.IMAGE_EXTS)
        files, _ = QFileDialog.getOpenFileNames(
            self, "Chọn video hoặc ảnh nguồn", self._dialog_start(),
            "Video & ảnh (" + " ".join("*" + e for e in all_exts) + ");;Tất cả file (*.*)")
        if files:
            self.add_sources(sorted((os.path.normpath(f) for f in files), key=natural_key))

    def on_add_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục nguồn (video + ảnh)", self._dialog_start())
        if d:
            self.add_sources([os.path.normpath(d)])

    def _dialog_start(self) -> str:
        out = self.settings.get("output_dir", "")
        if out and os.path.isdir(out):
            return out
        if self.clips:
            return os.path.dirname(self.clips[0].path)
        return str(Path.home())

    def on_remove_selected_source(self) -> None:
        row = self.list_sources.currentRow()
        if 0 <= row < len(self.clips):
            del self.clips[row]
            self.refresh_source_summary()
            self.sync_music_to_settings()
            self.refresh_preview()
            self.main.schedule_save()

    def on_clear_sources(self) -> None:
        if not self.clips:
            return
        if QMessageBox.question(self, "Xóa danh sách nguồn",
                                "Bỏ toàn bộ clip khỏi danh sách? File gốc trên ổ đĩa không bị xóa.") \
                != QMessageBox.StandardButton.Yes:
            return
        self.clips.clear()
        self.refresh_source_summary()
        self.sync_music_to_settings()
        self.refresh_preview()
        self.main.schedule_save()

    # ====================================================== source scan
    def add_sources(self, paths: list[str]) -> None:
        out = str(self.settings.get("output_dir", "") or "").strip()
        valid: list[str] = []
        for p in paths:
            if not p:
                continue
            if os.path.isdir(p) and out and os.path.normcase(os.path.abspath(p)) == os.path.normcase(os.path.abspath(out)):
                QMessageBox.warning(self, "Thư mục xuất trùng thư mục nguồn",
                                    f"'{p}' đang là thư mục xuất. Hãy chọn thư mục xuất khác hoặc đổi 'Lưu tại'.")
                continue
            valid.append(p)
        if not valid:
            return
        if not tools_available():
            QMessageBox.warning(self, "Chưa có FFmpeg/FFprobe",
                                "Hãy chạy Setup-FFmpeg.bat trong thư mục ứng dụng để tải FFmpeg, rồi thử lại.")
            return
        self._pending_video.append(valid)
        self._pump_video_queue()

    def _pump_video_queue(self) -> None:
        if self._video_worker is not None and self._video_worker.isRunning():
            return
        if not self._pending_video:
            self._scan_settled()
            return
        paths = self._pending_video.pop(0)
        out = str(self.settings.get("output_dir", "") or "").strip()
        w = ScanWorker("video", paths, bool(self.settings.get("scan_recursive", True)), self.probe_cache,
                       exclude_dir=out if out and os.path.isdir(out) else "", parent=self)
        self._video_worker = w
        w.progress.connect(self._on_video_scan_progress)
        w.finished_ok.connect(self._on_video_scan_done)
        w.failed.connect(self._on_video_scan_failed)
        self.scan_progress.setVisible(True)
        self.scan_progress.setRange(0, 0)
        self.lbl_scan.setText("Đang chuẩn bị quét nguồn…")
        w.start()

    def _on_video_scan_progress(self, done: int, total: int, path: str, cached: bool) -> None:
        if total <= 0:
            self.scan_progress.setRange(0, 0)
            self.lbl_scan.setText("Không tìm thấy file video hợp lệ trong đường dẫn đã chọn.")
            return
        self.scan_progress.setRange(0, total)
        self.scan_progress.setValue(done)
        name = os.path.basename(path)
        if done >= total:
            self.lbl_scan.setText(f"Đã đọc {done}/{total} file…")
        else:
            self.lbl_scan.setText(f"Đang đọc {done}/{total}: {name}" + ("  (từ cache)" if cached else ""))

    def _on_video_scan_done(self, kind: str, clips: list, errors: list) -> None:
        self.scan_progress.setVisible(False)
        existing = {os.path.normcase(os.path.abspath(c.path)) for c in self.clips}
        added = 0
        for c in in_request_order(clips, self._video_worker.paths if self._video_worker else []):
            key = os.path.normcase(os.path.abspath(c.path))
            if key not in existing:
                self.clips.append(c)
                existing.add(key)
                added += 1
        self.refresh_source_summary()
        self.sync_music_to_settings()
        self.refresh_preview()
        self.main.schedule_save()
        if errors:
            try:
                config.LOG_DIR.mkdir(parents=True, exist_ok=True)
                with open(config.LOG_DIR / "scan.log", "a", encoding="utf-8") as f:
                    for p, msg in errors:
                        f.write(f"{p}\t{msg}\n")
            except OSError:
                pass
        if added == 0 and not errors and self._pending_video:
            pass
        self.lbl_scan.setText(
            f"Đã thêm {added} clip" + (f" • bỏ qua {len(errors)} file lỗi (xem data/logs/scan.log)" if errors else "")
            + ("  •  Kéo thả file / thư mục video vào đây." if not errors else ""))
        if errors and added == 0:
            sample = "\n".join(f"• {os.path.basename(p)}: {msg}" for p, msg in errors[:6])
            more = f"\n… và {len(errors) - 6} file khác." if len(errors) > 6 else ""
            QMessageBox.warning(self, "Một số file bị bỏ qua",
                                f"Không đọc được các file sau (đã ghi vào data/logs/scan.log):\n\n{sample}{more}")
        elif errors:
            QMessageBox.information(self, "Một số file bị bỏ qua",
                                    f"Đã thêm {added} clip. Bỏ qua {len(errors)} file lỗi "
                                    f"(chi tiết trong data/logs/scan.log).")
        self._video_worker = None
        QTimer.singleShot(0, self._pump_video_queue)

    def _on_video_scan_failed(self, msg: str) -> None:
        self.scan_progress.setVisible(False)
        self.lbl_scan.setText(f"Lỗi quét nguồn: {msg}")
        self._video_worker = None
        QMessageBox.warning(self, "Lỗi quét nguồn video", msg)
        QTimer.singleShot(0, self._pump_video_queue)

    # ============================================================== music
    def _dialog_music_start(self) -> str:
        if self.music:
            return os.path.dirname(self.music[-1]["info"].path)
        out = self.settings.get("output_dir", "")
        return out if out and os.path.isdir(out) else str(Path.home())

    def on_add_music_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "Chọn file nhạc", self._dialog_music_start(),
            "Nhạc (" + " ".join("*" + e for e in sorted(config.AUDIO_EXTS)) + ");;Tất cả file (*.*)")
        if files:
            self.add_music_paths(sorted((os.path.normpath(f) for f in files), key=natural_key))

    def on_add_music_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Chọn thư mục nhạc", self._dialog_music_start())
        if d:
            self.add_music_paths([os.path.normpath(d)])

    def add_music_paths(self, paths: list[str], checks: dict[str, bool] | None = None) -> None:
        if not self.chk_music.isChecked():
            return
        if not tools_available():
            QMessageBox.warning(self, "Chưa có FFmpeg/FFprobe",
                                "Hãy chạy Setup-FFmpeg.bat trong thư mục ứng dụng để tải FFmpeg, rồi thử lại.")
            return
        self._pending_music.append((list(paths), checks))
        self._pump_music_queue()

    def _pump_music_queue(self) -> None:
        if self._music_worker is not None and self._music_worker.isRunning():
            return
        if not self._pending_music:
            self._scan_settled()
            return
        paths, checks = self._pending_music.pop(0)
        self._music_checks_queue = checks
        w = ScanWorker("music", paths, bool(self.settings.get("scan_recursive", True)), self.probe_cache, parent=self)
        self._music_worker = w
        w.finished_ok.connect(self._on_music_scan_done)
        w.failed.connect(self._on_music_scan_failed)
        self.lbl_music_status.setText("Đang đọc thông tin nhạc…")
        w.start()

    def _on_music_scan_done(self, kind: str, tracks: list, errors: list) -> None:
        checks = self._music_checks_queue or {}
        self._music_checks_queue = None
        existing = {os.path.normcase(os.path.abspath(m["info"].path)) for m in self.music}
        added = 0
        for t in in_request_order(tracks, self._music_worker.paths if self._music_worker else []):
            key = os.path.normcase(os.path.abspath(t.path))
            if key in existing:
                continue
            checked = bool(checks.get(t.path, checks.get(os.path.normcase(os.path.abspath(t.path)), True)))
            self._add_music_row({"info": t, "checked": checked})
            existing.add(key)
            added += 1
        self.sync_music_to_settings()
        self.refresh_music_summary()
        self.refresh_enabled_states()
        self.refresh_preview()
        self.main.schedule_save()
        if errors:
            try:
                config.LOG_DIR.mkdir(parents=True, exist_ok=True)
                with open(config.LOG_DIR / "scan.log", "a", encoding="utf-8") as f:
                    for p, msg in errors:
                        f.write(f"{p}\t{msg}\n")
            except OSError:
                pass
        msg = f"Đã thêm {added} bài nhạc" if added else "Không có bài nhạc mới"
        if errors:
            msg += f" • bỏ qua {len(errors)} file lỗi (data/logs/scan.log)"
        self.lbl_music_status.setText(msg)
        if errors and added == 0:
            sample = "\n".join(f"• {os.path.basename(p)}: {m}" for p, m in errors[:6])
            QMessageBox.warning(self, "Một số file nhạc bị bỏ qua",
                                f"Không đọc được các file sau:\n\n{sample}")
        self._music_worker = None
        QTimer.singleShot(0, self._pump_music_queue)

    def _on_music_scan_failed(self, msg: str) -> None:
        self.lbl_music_status.setText(f"Lỗi đọc nhạc: {msg}")
        self._music_worker = None
        QMessageBox.warning(self, "Lỗi đọc nhạc", msg)
        QTimer.singleShot(0, self._pump_music_queue)

    def _add_music_row(self, entry: dict) -> None:
        info: MediaInfo = entry["info"]
        self.music.append(entry)
        path_key = os.path.normcase(os.path.abspath(info.path))
        row = MusicRowWidget(info, entry["checked"], self._on_music_row_toggled, self._play_music)
        item = QListWidgetItem(self.list_music)
        item.setSizeHint(row.sizeHint())
        item.setData(Qt.ItemDataRole.UserRole, info.path)
        self.list_music.setItemWidget(item, row)
        # item đã được setItemWidget chiếm widget; item rỗng vẫn cần giữ chỗ
        self._music_rows[path_key] = row
        self._music_items[path_key] = item
        self._apply_music_filter()

    def on_remove_checked_music(self) -> None:
        gone = [m for m in self.music if m["checked"]]
        if not gone:
            QMessageBox.information(self, "Chưa chọn bài nào", "Hãy tích các bài muốn bỏ khỏi danh sách trước.")
            return
        if QMessageBox.question(self, "Bỏ bài đã chọn",
                                f"Bỏ {len(gone)} bài đang tích khỏi danh sách? File gốc trên ổ đĩa không bị xóa.") \
                == QMessageBox.StandardButton.Yes:
            self._remove_music(gone)

    def on_clear_music(self) -> None:
        if not self.music:
            return
        if QMessageBox.question(self, "Xóa danh sách nhạc",
                                f"Bỏ toàn bộ {len(self.music)} bài khỏi danh sách? File gốc trên ổ đĩa không bị xóa.") \
                == QMessageBox.StandardButton.Yes:
            self._remove_music(list(self.music))

    def _remove_music(self, entries: list[dict]) -> None:
        for m in entries:
            key = os.path.normcase(os.path.abspath(m["info"].path))
            item = self._music_items.pop(key, None)
            self._music_rows.pop(key, None)
            if item is not None:
                self.list_music.takeItem(self.list_music.row(item))
        ids = {id(m) for m in entries}
        self.music[:] = [m for m in self.music if id(m) not in ids]
        self.sync_music_to_settings()
        self.refresh_music_summary()
        if not self.music:
            self.lbl_music_status.setText("Danh sách nhạc đang trống. Kéo thả file/thư mục nhạc vào đây.")
        self.refresh_preview()
        self.main.schedule_save()

    def _on_music_row_toggled(self, path: str, checked: bool) -> None:
        for m in self.music:
            if m["info"].path == path:
                m["checked"] = bool(checked)
                break
        self.sync_music_to_settings()
        self.refresh_music_summary()
        self.refresh_preview()
        self.main.schedule_save()

    def _play_music(self, path: str) -> None:
        try:
            if os.path.isfile(path):
                os.startfile(path)  # type: ignore[attr-defined]
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Không mở được nhạc", str(e))

    def _apply_music_filter(self, *_args) -> None:
        q = self.edt_music_search.text().strip().lower()
        for m in self.music:
            path = m["info"].path
            key = os.path.normcase(os.path.abspath(path))
            item = self._music_items.get(key)
            if item is not None:
                item.setHidden(bool(q) and q not in os.path.basename(path).lower())

    def _visible_music(self) -> list[dict]:
        out = []
        for m in self.music:
            key = os.path.normcase(os.path.abspath(m["info"].path))
            item = self._music_items.get(key)
            if item is not None and not item.isHidden():
                out.append(m)
        return out

    def _set_visible_music_checked(self, checked: bool) -> None:
        changed = False
        for m in self._visible_music():
            if bool(m["checked"]) != checked:
                m["checked"] = checked
                key = os.path.normcase(os.path.abspath(m["info"].path))
                row = self._music_rows.get(key)
                if row is not None:
                    row.check.blockSignals(True)
                    row.check.setChecked(checked)
                    row.check.blockSignals(False)
                changed = True
        if changed:
            self.sync_music_to_settings()
            self.refresh_music_summary()
            self.refresh_preview()
            self.main.schedule_save()

    def refresh_music_summary(self) -> None:
        n_all = len(self.music)
        sel = [m for m in self.music if m["checked"]]
        total = sum(m["info"].duration for m in sel)
        if n_all == 0:
            self.lbl_music_total.setText("0 bài")
        else:
            self.lbl_music_total.setText(f"Đã chọn {len(sel)}/{n_all} bài • {fmt_duration(total)}")
        if n_all:
            self.lbl_music_status.setText(
                f"{n_all} bài trong danh sách. Tích/bỏ tích ở cột chọn; chỉ bài đã tích mới xuất. "
                "Nhấn ▶ để nghe thử.")

    # ========================================================= lập & xuất
    def _build_jobs(self):
        s = self.settings
        self.collect_settings()
        if not tools_available():
            QMessageBox.warning(self, "Chưa có FFmpeg/FFprobe",
                                "Hãy chạy Setup-FFmpeg.bat trong thư mục ứng dụng để tải FFmpeg, rồi thử lại.")
            return None
        if not self.clips:
            QMessageBox.warning(self, "Chưa có clip nguồn",
                                "Hãy thêm clip video hoặc ảnh (MP4, MOV, MKV, AVI, WebM… / JPG, PNG…) "
                                "vào mục Nguồn video & ảnh trước.")
            return None
        out = str(s.get("output_dir", "") or "").strip()
        if not out:
            QMessageBox.warning(self, "Chưa chọn thư mục lưu", "Hãy chọn thư mục lưu video (mục 'Lưu tại').")
            return None
        if os.path.exists(out) and not os.path.isdir(out):
            QMessageBox.warning(self, "Thư mục lưu không hợp lệ", f"'{out}' không phải là thư mục.")
            return None
        try:
            os.makedirs(out, exist_ok=True)
        except OSError as e:
            QMessageBox.warning(self, "Không tạo được thư mục lưu", f"{out}\n{e}")
            return None
        if any(is_under(c.path, out) for c in self.clips):
            ans = QMessageBox.question(
                self, "Clip nằm trong thư mục xuất",
                "Một số clip nguồn đang nằm trong thư mục lưu video. Nên tách nguồn và thư mục xuất để tránh nhầm lẫn.\n\nTiếp tục?"
            )
            if ans != QMessageBox.StandardButton.Yes:
                return None
        selected = self._selected_tracks()
        if music_enabled(s) and not selected:
            QMessageBox.warning(self, "Chưa chọn bài nhạc",
                                "Đang bật nhạc nền nhưng chưa tích bài nào. Hãy tích ít nhất một bài hoặc tắt 'Dùng nhạc nền'.")
            return None
        try:
            specs, pairs = self._plan_specs(out)
            if pairs is not None:
                rows = self._pair_rows()
                problems = pair_name_problems(rows)
                warn = []
                short = [str(i) for i, r in enumerate(rows, 1) if not (r["image"] and r["music"])]
                blank = [str(i + 1) for i in sorted(problems) if not rows[i]["name"]]
                dup = [str(i + 1) for i in sorted(problems) if rows[i]["name"]]
                if short:
                    warn.append(f"• {len(short)} dòng thiếu ảnh hoặc nhạc, sẽ KHÔNG xuất: dòng {self._short_list(short)}")
                if blank:
                    warn.append(f"• {len(blank)} dòng chưa có tên, sẽ dùng tên file nhạc: dòng {self._short_list(blank)}")
                if dup:
                    warn.append(f"• {len(dup)} dòng trùng tên, sẽ tự thêm số (2), (3)…: dòng {self._short_list(dup)}")
                if warn:
                    ans = QMessageBox.question(self, "Kiểm tra bảng ghép cặp",
                                               "\n".join(warn) + f"\n\nVẫn tiếp tục với {len(pairs)} video?")
                    if ans != QMessageBox.StandardButton.Yes:
                        return None
                batch = plan_pairs(specs, [(c, t) for c, t, _n, _m in pairs], s)
                for job, (clip, _t, _n, row) in zip(batch.jobs, pairs):
                    job.motion = row_motion(row, s)[0] if clip.is_image else ""
                    job.effects = row_effects(row, s.get("effects"))
            else:
                usage = storage.load_usage() if s.get("save_usage") else {}
                batch = plan_batch(specs, self.clips, s, usage_counts=usage)
        except PlanError as e:
            QMessageBox.warning(self, "Chưa thể lập kế hoạch", str(e))
            return None
        if s.get("save_usage"):
            try:
                storage.merge_usage(batch.usage_delta)
            except Exception:
                pass
        return batch

    def on_preview_queue(self) -> None:
        if self.main.queue_page.is_running():
            QMessageBox.information(self, "Hàng đợi đang chạy",
                                    "Hàng đợi đang xuất. Hãy đợi hoàn tất hoặc dừng hàng đợi trước khi lập hàng đợi mới.")
            return
        batch = self._build_jobs()
        if not batch:
            return
        if not self.main.queue_page.set_jobs(batch.jobs, ask_replace=True):
            return
        self.main.show_page("queue")

    def on_start_export(self) -> None:
        if self.main.queue_page.is_running():
            QMessageBox.information(self, "Hàng đợi đang chạy",
                                    "Hàng đợi đang xuất. Hãy đợi hoàn tất hoặc dừng hàng đợi trước.")
            return
        batch = self._build_jobs()
        if not batch:
            return
        if not self.main.queue_page.set_jobs(batch.jobs, ask_replace=True):
            return
        self.main.show_page("queue")
        self.main.queue_page.start_run()

    # ========================================================= lifecycle
    def load_saved_state(self) -> None:
        """Khôi phục danh sách nhạc và clip đã lưu (sau khi giao diện sẵn sàng)."""
        items = self.settings.get("music_items") or []
        existing: list[str] = []
        checks: dict[str, bool] = {}
        for it in items:
            if not isinstance(it, dict):
                continue
            p = str(it.get("path", ""))
            if p and os.path.isfile(p):
                existing.append(p)
                checks[p] = bool(it.get("checked", True))
        if existing:
            self._pending_music.append((existing, checks))
            self._pump_music_queue()
        src_files = [p for p in (self.settings.get("source_files") or []) if isinstance(p, str) and os.path.isfile(p)]
        if src_files:
            self._pending_video.append(src_files)
            self._pump_video_queue()
        self._scan_settled()

    def shutdown(self) -> None:
        self.fx_panel.shutdown()
        self.tbl_pairs.shutdown()
        for w in (self._video_worker, self._music_worker, self._thumb_worker):
            try:
                if w is not None and w.isRunning():
                    w.cancel()
                    w.wait(1500)
            except Exception:
                pass

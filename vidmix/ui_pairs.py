"""Bảng ghép cặp: mỗi dòng là một video gồm ảnh, bài nhạc và tên riêng."""
from __future__ import annotations

import csv
import io
import os
import time

from PySide6.QtCore import QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QGuiApplication, QKeySequence, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu,
    QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import config, effects
from .ui_preview import FPS, LivePreview, PreviewSpec
from .widgets import FillTable, make_button

COL_NO, COL_IMAGE, COL_MUSIC, COL_NAME, COL_MOTION, COL_OVERLAY, COL_TIME = range(7)
THUMB_BOX = QSize(136, 77)       # khung hình nhỏ trong bảng
POPUP_BOX = QSize(520, 520)      # khung hình lớn khi rê chuột


def parse_pasted_names(text: str) -> list[str]:
    """Tách văn bản dán từ Excel / Google Sheets / Notepad thành từng tên.

    Giữ dòng trống ở giữa để tên không bị lệch dòng; nếu dán nhiều cột thì lấy cột đầu tiên.
    """
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if '"' in text:
        try:
            cells = [r[0] if r else "" for r in csv.reader(io.StringIO(text), dialect="excel-tab", strict=True)]
        except csv.Error:
            cells = [ln.split("\t")[0] for ln in lines]
    else:
        cells = [ln.split("\t")[0] for ln in lines]
    names = [" ".join(c.split()) for c in cells]
    while names and not names[-1]:
        names.pop()
    return names


class _NameEditor(QLineEdit):
    """Ô sửa tên; dán nhiều dòng thì chuyển cho bảng điền xuống các dòng dưới."""

    multi_paste = Signal()
    go = Signal(int)          # +1 xuống dòng dưới, -1 lên dòng trên

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.matches(QKeySequence.StandardKey.Paste) \
                and len(parse_pasted_names(QGuiApplication.clipboard().text())) > 1:
            self.multi_paste.emit()
            return
        step = {Qt.Key.Key_Return: 1, Qt.Key.Key_Enter: 1, Qt.Key.Key_Down: 1, Qt.Key.Key_Up: -1}.get(event.key())
        if step:
            self.go.emit(step)
            return
        super().keyPressEvent(event)


class _NameDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):  # noqa: N802
        ed = _NameEditor(parent)
        table = self.parent()
        row = index.row()

        def paste() -> None:
            self.closeEditor.emit(ed, QStyledItemDelegate.EndEditHint.RevertModelCache)
            table.paste_requested.emit(row)
        ed.multi_paste.connect(paste, Qt.ConnectionType.QueuedConnection)

        def go(step: int) -> None:
            if table.editing_row == row:      # Enter đã được Qt tự lưu và đóng ô
                self.commitData.emit(ed)
                self.closeEditor.emit(ed, QStyledItemDelegate.EndEditHint.NoHint)
            QTimer.singleShot(0, lambda: table.edit_name(row + step))
        ed.go.connect(lambda step: QTimer.singleShot(0, lambda: go(step)))
        ed.setPlaceholderText("Nhập tên video…")
        table.editing_row = row
        return ed

    def destroyEditor(self, editor, index) -> None:  # noqa: N802
        if self.parent().editing_row == index.row():
            self.parent().editing_row = -1
        super().destroyEditor(editor, index)

    def box(self, rect) -> QRect:
        h = min(rect.height() - 8, round(38 * self.parent().scale))
        return QRect(rect.x() + 4, rect.y() + (rect.height() - h) // 2, rect.width() - 10, h)

    def paint(self, painter, option, index) -> None:
        """Vẽ như một ô nhập để thấy ngay là gõ được."""
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        text, opt.text = opt.text, ""
        opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        c = self.parent().colors
        r = self.box(option.rect)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(c.get("border", "#808080")))
        painter.setBrush(QColor(c.get("input", "#00000000")))
        painter.drawRoundedRect(r, 6, 6)
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        painter.setPen(brush.color() if brush else QColor(c.get("text", "#ffffff")))
        painter.setFont(opt.font)
        text = painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, r.width() - 18)
        painter.drawText(r.adjusted(9, 0, -9, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        painter.restore()

    def updateEditorGeometry(self, editor, option, index) -> None:  # noqa: N802
        editor.setGeometry(self.box(option.rect))


class _LiveDelegate(QStyledItemDelegate):
    """Vẽ khung hình đang chuyển động + tên file bên dưới."""

    def paint(self, painter, option, index) -> None:
        table: PairTable = self.parent()
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        name, opt.text = opt.text, ""
        opt.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        r = option.rect
        row = index.row()
        spec = table.specs[row] if row < len(table.specs) else None
        img = table.live.render(spec, THUMB_BOX, table.now()) if spec is not None else None
        top = r.y() + 6
        if img is not None:
            painter.drawImage(r.x() + (r.width() - img.width()) // 2, top + (THUMB_BOX.height() - img.height()) // 2, img)
        painter.save()
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        painter.setPen(brush.color() if brush else opt.palette.text().color())
        font = QFont(opt.font)
        font.setPointSizeF(max(7.0, opt.font.pointSizeF() - 1.0) if opt.font.pointSizeF() > 0 else 8.0)
        painter.setFont(font)
        if spec is None:
            painter.drawText(r, Qt.AlignmentFlag.AlignCenter, name)
        else:
            text = painter.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, r.width() - 10)
            painter.drawText(r.x(), top + THUMB_BOX.height(), r.width(), r.bottom() - top - THUMB_BOX.height(),
                             Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class _NameItem(QTableWidgetItem):
    """Ô tên: khi trống thì hiện gợi ý mờ nhưng giá trị thật vẫn là rỗng."""

    def __init__(self, name: str, hint: str):
        super().__init__(name)
        self.hint = hint

    def data(self, role: int):
        if role == Qt.ItemDataRole.DisplayRole:
            return super().data(Qt.ItemDataRole.EditRole) or self.hint
        return super().data(role)


class PairTable(FillTable):
    fill_column = COL_NAME
    rows_moved = Signal(list, int)        # các dòng được kéo, vị trí chèn
    paste_requested = Signal(int)         # dán tên bắt đầu từ dòng này
    name_edited = Signal(int, str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(0, 7, parent)
        self._filling = False
        self.scale = 1.0
        self.editing_row = -1
        self.colors: dict = {}
        self.setHorizontalHeaderLabels(["#", "Ảnh / clip", "Bài nhạc", "Tên video", "Chuyển động", "Lớp phủ", "Thời lượng"])
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(106)
        self.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked | QAbstractItemView.EditTrigger.EditKeyPressed)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDragDropOverwriteMode(False)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setAlternatingRowColors(True)
        hh = self.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.setColumnWidth(COL_NO, 40)
        self.setColumnWidth(COL_IMAGE, 156)
        self.setColumnWidth(COL_MOTION, 136)
        self.setColumnWidth(COL_OVERLAY, 116)
        self.setColumnWidth(COL_TIME, 82)
        self.setItemDelegateForColumn(COL_NAME, _NameDelegate(self))
        self.itemChanged.connect(self._on_item_changed)
        self.itemClicked.connect(self._on_clicked)
        # hình xem thử sống
        self.live = LivePreview(self)
        self.live.changed.connect(self._repaint_images)
        self.specs: list[PreviewSpec | None] = []
        self.captions: list[str] = []
        self.playing = True
        self._t0 = time.monotonic()
        self._still = 0.0
        self._hover = -1
        self.setItemDelegateForColumn(COL_IMAGE, _LiveDelegate(self))
        self.setMouseTracking(True)
        self._popup = QLabel(None, Qt.WindowType.ToolTip)
        self._popup.setObjectName("livePopup")
        self._popup.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._timer = QTimer(self)
        self._timer.setInterval(int(1000 / FPS))
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ---- xem thử sống
    def now(self) -> float:
        return time.monotonic() - self._t0 if self.playing else self._still

    def set_playing(self, on: bool) -> None:
        if on and not self.playing:
            self._t0 = time.monotonic() - self._still
        elif not on and self.playing:
            self._still = time.monotonic() - self._t0
        self.playing = on
        self._repaint_images()

    def set_specs(self, specs: list, captions: list[str]) -> None:
        self.specs, self.captions = specs, captions
        self._repaint_images()

    def _repaint_images(self) -> None:
        self.viewport().update(self.columnViewportPosition(COL_IMAGE), 0, self.columnWidth(COL_IMAGE),
                               self.viewport().height())

    def _tick(self) -> None:
        """Chỉ vẽ lại khi bảng đang thật sự hiện trên màn hình để không tốn máy lúc xuất video."""
        if not self.isVisible() or self.window().isMinimized() or self.viewport().visibleRegion().isEmpty():
            self._hide_popup()
            return
        if self.playing:
            self._repaint_images()
        if self._hover >= 0:
            self._draw_popup()

    def _hide_popup(self) -> None:
        self._hover = -1
        if self._popup.isVisible():
            self._popup.hide()

    def _draw_popup(self) -> None:
        spec = self.specs[self._hover] if self._hover < len(self.specs) else None
        img = self.live.render(spec, POPUP_BOX, time.monotonic() - self._t0) if spec else None
        if img is None:
            self._hide_popup()
            return
        cap = 26
        pm = QPixmap(img.width(), img.height() + cap)
        pm.fill(QColor(12, 18, 30))
        p = QPainter(pm)
        p.drawImage(0, 0, img)
        p.setPen(QColor(235, 240, 248))
        text = p.fontMetrics().elidedText(self.captions[self._hover], Qt.TextElideMode.ElideRight, img.width() - 16)
        p.drawText(8, img.height(), img.width() - 16, cap, Qt.AlignmentFlag.AlignVCenter, text)
        p.end()
        self._popup.setPixmap(pm)
        self._popup.resize(pm.size())
        if not self._popup.isVisible():
            self._popup.show()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        super().mouseMoveEvent(event)
        idx = self.indexAt(event.position().toPoint())
        row = idx.row() if idx.isValid() and idx.column() == COL_IMAGE and not event.buttons() else -1
        if row == self._hover:
            return
        self._hide_popup()
        if row >= 0 and row < len(self.specs) and self.specs[row] is not None:
            self._hover = row
            self._draw_popup()
            cell = self.visualRect(idx)
            pos = self.viewport().mapToGlobal(cell.topRight())
            area = self.screen().availableGeometry()
            size = self._popup.size()
            x = min(pos.x() + 10, area.right() - size.width())
            y = max(area.top(), min(pos.y() - size.height() // 3, area.bottom() - size.height()))
            self._popup.move(x, y)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hide_popup()
        super().leaveEvent(event)

    def wheelEvent(self, event) -> None:  # noqa: N802
        self._hide_popup()
        super().wheelEvent(event)

    def shutdown(self) -> None:
        self._timer.stop()
        self._hide_popup()
        self._popup.deleteLater()
        self.live.shutdown()

    def fit(self) -> None:
        """Phần rộng còn lại chia cho tên video (nhiều hơn) và bài nhạc."""
        used = sum(self.columnWidth(c) for c in range(self.columnCount()) if c not in (COL_MUSIC, COL_NAME))
        rest = self.viewport().width() - used
        name = max(round(150 * self.scale), round(rest * 0.58))
        self.setColumnWidth(COL_NAME, name)
        self.setColumnWidth(COL_MUSIC, max(round(110 * self.scale), rest - name))

    def set_scale(self, k: float) -> None:
        self.scale = k
        self.setColumnWidth(COL_IMAGE, 156)            # cột hình giữ nguyên, chỉ phần chữ dưới hình cao thêm
        self.verticalHeader().setDefaultSectionSize(round(82 + 26 * k))

    def _on_clicked(self, item: QTableWidgetItem) -> None:
        if item.column() == COL_NAME and not (QGuiApplication.keyboardModifiers()
                                              & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)):
            self.edit_name(item.row())

    def edit_name(self, row: int) -> None:
        """Mở ô nhập tên của một dòng và cuộn tới đó."""
        if not (0 <= row < self.rowCount()) or self.editing_row == row:
            return
        it = self.item(row, COL_NAME)
        self.setCurrentCell(row, COL_NAME)
        self.scrollToItem(it)
        self.editItem(it)

    def _style_name(self, it: _NameItem, name: str, music: str, problem: str) -> None:
        stem = os.path.splitext(os.path.basename(music))[0] if music else ""
        it.hint = "Chưa có tên" if problem else "Nhập tên…" + (f" (trống: {stem})" if stem else "")
        key = "danger" if problem else ("text" if name else "muted")
        it.setForeground(QBrush(QColor(self.colors.get(key, "#888888"))))
        it.setToolTip(problem or name or "Bấm để nhập tên. Để trống thì dùng tên file nhạc.")

    def update_names(self, rows: list[dict], problems: dict[int, str]) -> None:
        """Chỉ cập nhật cột tên, không dựng lại bảng: ô đang gõ không bị đóng."""
        self._filling = True
        for r, row in enumerate(rows):
            it = self.item(r, COL_NAME)
            if r == self.editing_row or it is None:
                continue
            if it.data(Qt.ItemDataRole.EditRole) != row["name"]:
                it.setText(row["name"])
            self._style_name(it, row["name"], row["music"], problems.get(r, ""))
        self._filling = False
        self.viewport().update()

    def selected_rows(self) -> list[int]:
        return sorted({i.row() for i in self.selectionModel().selectedRows()})

    def fill(self, rows: list[dict], info: dict, choices: list[tuple], problems: dict[int, str],
             colors: dict, fmt) -> None:
        """rows: [{'image','music','name'}]; info: đường dẫn -> MediaInfo; problems: dòng -> lỗi về tên;
        choices: mỗi dòng (chuyển động, ghi chú, lớp phủ, ghi chú, lớp phủ bị lỗi)."""
        bad = QBrush(QColor(colors.get("danger", "#ef4444")))
        muted = QBrush(QColor(colors.get("muted", "#888888")))
        self.colors = colors
        keep = self.selected_rows()
        scroll = self.verticalScrollBar().value()
        same_size = self.rowCount() == len(rows)
        fixed = Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsDragEnabled
        self._filling = True
        self.setUpdatesEnabled(False)
        try:
            self.setRowCount(len(rows))
            for r, row in enumerate(rows):
                img, mus, name = row["image"], row["music"], row["name"]
                no = QTableWidgetItem(str(r + 1))
                no.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                a = QTableWidgetItem(os.path.basename(img) if img else "Chưa có ảnh")
                b = QTableWidgetItem(os.path.basename(mus) if mus else "Chưa có nhạc")
                b.setToolTip(mus or "Nhấp đúp để chọn nhạc cho dòng này")
                if not img:
                    a.setForeground(bad)
                if not mus:
                    b.setForeground(bad)
                c = _NameItem(name, "")
                self._style_name(c, name, mus, problems.get(r, ""))
                t = QTableWidgetItem(fmt(info[mus].duration) if mus in info else "")
                motion, m_note, overlay, o_note, o_bad = choices[r]
                m = QTableWidgetItem(f"{motion}  ▾" + (f"\n{m_note}" if m_note else ""))
                m.setToolTip("Nhấp đúp để chọn kiểu chuyển động (chọn nhiều dòng thì đổi cùng lúc). "
                             "Không chọn thì lấy ngẫu nhiên.")
                o = QTableWidgetItem(f"{overlay}  ▾" + (f"\n{o_note}" if o_note else ""))
                o.setToolTip(overlay + "\nNhấp đúp để chọn lớp phủ và độ đậm (chọn nhiều dòng thì đổi cùng lúc).")
                if m_note:
                    m.setForeground(muted)
                if o_bad:
                    o.setForeground(bad)
                elif o_note:
                    o.setForeground(muted)
                for col, it in enumerate((no, a, b, c, m, o, t)):
                    it.setFlags(fixed | (Qt.ItemFlag.ItemIsEditable if col == COL_NAME else Qt.ItemFlag.NoItemFlags))
                    self.setItem(r, col, it)
        finally:
            self._filling = False
            self.setUpdatesEnabled(True)
        if same_size:
            self.select_rows(keep)
        self.verticalScrollBar().setValue(scroll)

    def select_rows(self, rows: list[int]) -> None:
        from PySide6.QtCore import QItemSelectionModel
        sm = self.selectionModel()
        sm.clearSelection()
        for r in rows:
            if 0 <= r < self.rowCount():
                sm.select(self.model().index(r, 0),
                          QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        if rows and 0 <= rows[0] < self.rowCount():
            sm.setCurrentIndex(self.model().index(rows[0], COL_NAME), QItemSelectionModel.SelectionFlag.NoUpdate)

    def _on_item_changed(self, item: QTableWidgetItem) -> None:
        if not self._filling and item.column() == COL_NAME:
            self.name_edited.emit(item.row(), " ".join(str(item.data(Qt.ItemDataRole.EditRole) or "").split()))

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.matches(QKeySequence.StandardKey.Paste):
            self.paste_requested.emit(max(0, self.currentRow()))
            return
        super().keyPressEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        """Tự xử lý kéo thả dòng (Qt mặc định sẽ chép đè từng ô)."""
        if event.source() is not self:
            event.ignore()
            return
        pos = event.position().toPoint()
        idx = self.indexAt(pos)
        target = self.rowCount()
        if idx.isValid():
            rect = self.visualRect(idx)
            target = idx.row() + (1 if pos.y() > rect.center().y() else 0)
        event.setDropAction(Qt.DropAction.IgnoreAction)   # không để Qt tự xóa dòng nguồn
        event.accept()
        rows = self.selected_rows()
        if rows:
            self.rows_moved.emit(rows, target)


def build_motion_menu(parent: QWidget, count: int, current: str | None, pool_size: int, on_pick, on_random,
                      default_text: str = "Theo chung (mục Nguồn video & ảnh)") -> QMenu:
    """Menu chọn chuyển động ảnh cho count video; current = kiểu chung của các dòng (None nếu khác nhau)."""
    menu = QMenu(parent)
    head = menu.addAction(f"Áp dụng cho {count} video" if count > 1 else "Chuyển động ảnh")
    head.setEnabled(False)
    menu.addSeparator()
    for key, text in config.VIDEO_MOTIONS.items():
        act = menu.addAction(default_text if not key else text)
        act.setCheckable(True)
        act.setChecked(key == current)
        act.triggered.connect(lambda _c=False, k=key: on_pick(k))
        if key in ("", "none"):
            menu.addSeparator()
    menu.addSeparator()
    menu.addAction(f"🎲  Bốc ngẫu nhiên cho từng video ({pool_size} kiểu)").triggered.connect(lambda: on_random())
    return menu


def build_overlay_menu(parent: QWidget, count: int, current: str | None, opacity: str | None, common: str,
                       saved: list[str], on_pick, on_add, on_opacity) -> QMenu:
    """Menu chọn lớp phủ + độ đậm cho count video. Giá trị: '' = theo chung, khóa có sẵn hoặc 'file:<đường dẫn>'."""
    menu = QMenu(parent)
    head = menu.addAction(f"Áp dụng cho {count} video" if count > 1 else "Lớp phủ")
    head.setEnabled(False)
    menu.addSeparator()

    def add(value: str, text: str, tip: str = "") -> None:
        act = menu.addAction(text.replace("&", "&&"))
        act.setCheckable(True)
        act.setChecked(value == current)
        act.setToolTip(tip)
        act.triggered.connect(lambda _c=False: on_pick(value))
    add("", f"Theo hiệu ứng chung ({common})")
    for key, text in effects.OVERLAYS.items():
        if key != "custom":
            add(key, "Không dùng lớp phủ" if key == "none" else text)
    if saved:
        menu.addSeparator()
        for path in saved:
            add("file:" + path, os.path.basename(path), path)
    menu.addAction("＋  Thêm file từ máy…").triggered.connect(lambda: on_add())
    menu.addSeparator()
    sub = menu.addMenu("Độ đậm lớp phủ")
    for v in ("", "100", "80", "60", "40", "20"):
        act = sub.addAction(f"{v}%" if v else "Theo hiệu ứng chung")
        act.setCheckable(True)
        act.setChecked(v == opacity)
        act.triggered.connect(lambda _c=False, x=v: on_opacity(x))
    return menu


class MusicPicker(QDialog):
    """Chọn bài nhạc cho một dòng, có ô tìm nhanh."""

    def __init__(self, parent: QWidget, title: str, items: list[tuple[str, str]], current: str = ""):
        """items: (đường dẫn, ghi chú đang dùng ở dòng nào hoặc '')."""
        super().__init__(parent)
        self.setWindowTitle("Chọn bài nhạc")
        self.resize(620, 560)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        head = QLabel(title)
        head.setObjectName("cardTitle")
        lay.addWidget(head)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Tìm bài…")
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        self.list = QListWidget()
        for path, used in items:
            it = QListWidgetItem(os.path.basename(path) + (f"      ({used})" if used else "      (chưa dùng)"))
            it.setData(Qt.ItemDataRole.UserRole, path)
            it.setToolTip(path)
            self.list.addItem(it)
            if path == current:
                self.list.setCurrentItem(it)
        lay.addWidget(self.list, 1)
        foot = QHBoxLayout()
        hint = QLabel("Chọn bài đang ở dòng khác thì hai dòng đổi bài cho nhau.")
        hint.setObjectName("hint")
        cancel = make_button("Hủy")
        cancel.clicked.connect(self.reject)
        self.btn_ok = make_button("Chọn bài này", "primary")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        foot.addWidget(hint, 1)
        foot.addWidget(cancel)
        foot.addWidget(self.btn_ok)
        lay.addLayout(foot)
        self.list.itemDoubleClicked.connect(lambda _i: self.accept())
        self.list.itemSelectionChanged.connect(lambda: self.btn_ok.setEnabled(bool(self.selected())))
        self.btn_ok.setEnabled(bool(self.selected()))

    def _filter(self, text: str) -> None:
        q = text.strip().lower()
        for i in range(self.list.count()):
            it = self.list.item(i)
            it.setHidden(bool(q) and q not in os.path.basename(it.data(Qt.ItemDataRole.UserRole)).lower())
            if it.isHidden():
                it.setSelected(False)

    def selected(self) -> str:
        items = self.list.selectedItems()
        return str(items[0].data(Qt.ItemDataRole.UserRole)) if items else ""

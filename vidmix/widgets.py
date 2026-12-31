"""Widget dùng chung cho giao diện."""
from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractScrollArea, QAbstractSpinBox, QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel, QListWidget,
    QPushButton, QSizePolicy, QTableWidget, QVBoxLayout, QWidget,
)


class FillTable(QTableWidget):
    """Bảng có một cột chiếm phần rộng còn lại nhưng không bao giờ hẹp hơn mức tối thiểu (khi đó bảng cuộn ngang)."""

    fill_column = 1
    fill_min = 200

    def fit(self) -> None:
        used = sum(self.columnWidth(c) for c in range(self.columnCount()) if c != self.fill_column)
        k = float(self.property("uiScale") or 1.0)
        self.setColumnWidth(self.fill_column, max(round(self.fill_min * k), self.viewport().width() - used))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.fit()


def scale_ui(root: QWidget, k: float) -> None:
    """Nới các ô có bề rộng cố định và cột bảng theo cỡ chữ để chữ to không bị cắt."""
    for cls in (QAbstractSpinBox, QPushButton):
        for w in root.findChildren(cls):
            base = w.property("baseWidth")
            if base is None:
                if w.minimumWidth() != w.maximumWidth():
                    continue
                base = w.minimumWidth()
                w.setProperty("baseWidth", base)
            w.setFixedWidth(round(int(base) * k))
    for t in root.findChildren(QTableWidget):
        if t.property("uiScale") == k:
            continue
        hh = t.horizontalHeader()
        base = t.property("baseColumns")
        if base is None:
            base = [t.columnWidth(c) for c in range(t.columnCount())] + [t.verticalHeader().defaultSectionSize()]
            t.setProperty("baseColumns", base)
        for c in range(t.columnCount()):
            if hh.sectionResizeMode(c) != QHeaderView.ResizeMode.Stretch:
                t.setColumnWidth(c, round(int(base[c]) * k))
        t.setProperty("uiScale", k)
        if hasattr(t, "set_scale"):
            t.set_scale(k)
        else:
            t.verticalHeader().setDefaultSectionSize(round(int(base[-1]) * k))
        if isinstance(t, FillTable):
            t.fit()


class Card(QFrame):
    """Thẻ nội dung bo góc có tiêu đề."""

    def __init__(self, title: str = "", subtitle: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 14, 16, 14)
        self.body.setSpacing(10)
        self.header_row: QHBoxLayout | None = None
        self.title_label: QLabel | None = None
        if title:
            self.header_row = QHBoxLayout()
            self.header_row.setSpacing(8)
            self.title_label = QLabel(title)
            self.title_label.setObjectName("cardTitle")
            self.header_row.addWidget(self.title_label)
            if subtitle:
                sub = QLabel(subtitle)
                sub.setObjectName("hint")
                sub.setMinimumWidth(1)          # cửa sổ hẹp thì phần chú thích co lại trước
                sub.setToolTip(subtitle)
                self.header_row.addWidget(sub)
            self.header_row.addStretch(1)
            self.body.addLayout(self.header_row)

    def add_header_widget(self, w: QWidget) -> None:
        if self.header_row is not None:
            self.header_row.addWidget(w)

    def add_widget(self, w: QWidget, stretch: int = 0) -> None:
        self.body.addWidget(w, stretch)

    def add_layout(self, lay) -> None:
        self.body.addLayout(lay)

    def add_stretch(self) -> None:
        self.body.addStretch(1)


class DropListWidget(QListWidget):
    """QListWidget nhận kéo thả file/thư mục từ ngoài."""

    paths_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setDragDropMode(QListWidget.DragDropMode.DropOnly)
        self.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.setUniformItemSizes(False)

    def _set_over(self, over: bool) -> None:
        self.setProperty("dragOver", over)
        self.style().unpolish(self)
        self.style().polish(self)
        self.viewport().update()

    @staticmethod
    def _paths(event) -> list[str]:
        md = event.mimeData()
        if not md or not md.hasUrls():
            return []
        out = []
        for u in md.urls():
            if u.isLocalFile():
                p = u.toLocalFile()
                if p:
                    out.append(os.path.normpath(p))
        return out

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._paths(event):
            event.acceptProposedAction()
            self._set_over(True)
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if self._paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self._set_over(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802
        self._set_over(False)
        paths = self._paths(event)
        if paths:
            event.acceptProposedAction()
            self.paths_dropped.emit(paths)
        else:
            event.ignore()


class CollapsibleSection(QWidget):
    """Phần nội dung có thể thu gọn/mở rộng."""

    def __init__(self, title: str, expanded: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.toggle = QPushButton()
        self.toggle.setCheckable(True)
        self.toggle.setObjectName("link")
        self.toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.toggle.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._title = title
        self.content = QWidget()
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(10)
        lay.addWidget(self.toggle)
        lay.addWidget(self.content)
        self.toggle.toggled.connect(self._on_toggled)
        self.set_expanded(expanded)

    def _on_toggled(self, checked: bool) -> None:
        self.content.setVisible(checked)
        self.toggle.setText(("▾  " if checked else "▸  ") + self._title)

    def set_expanded(self, expanded: bool) -> None:
        self.toggle.setChecked(expanded)
        self._on_toggled(expanded)

    def is_expanded(self) -> bool:
        return self.toggle.isChecked()


class WheelGuard(QObject):
    """Chặn lăn chuột làm đổi giá trị combo/spin; thay vào đó cuộn trang chứa nó."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.Wheel and isinstance(obj, (QComboBox, QAbstractSpinBox)):
            try:
                delta = event.angleDelta().y() or event.pixelDelta().y()
            except Exception:
                delta = 0
            parent = obj.parentWidget()
            while parent is not None and not isinstance(parent, QAbstractScrollArea):
                parent = parent.parentWidget()
            if parent is not None:
                bar = parent.verticalScrollBar()
                steps = delta / 120.0
                bar.setValue(int(bar.value() - steps * bar.singleStep() * 3))
            return True
        return False


def make_button(text: str, object_name: str = "", tooltip: str = "") -> QPushButton:
    b = QPushButton(text)
    if object_name:
        b.setObjectName(object_name)
    if tooltip:
        b.setToolTip(tooltip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def hline() -> QFrame:
    f = QFrame()
    f.setFrameShape(QFrame.Shape.HLine)
    f.setStyleSheet("color: rgba(128,128,128,0.25);")
    f.setFixedHeight(1)
    return f

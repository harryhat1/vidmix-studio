"""Ảnh thu nhỏ của nguồn và hộp thoại chọn ảnh bằng hình."""
from __future__ import annotations

import os
import subprocess

from PySide6.QtCore import QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget,
)

from .engine import CREATE_NO_WINDOW
from .ffmpeg_tools import MediaInfo, ffmpeg_path
from .widgets import make_button

THUMB = QSize(320, 180)


def load_thumb(clip: MediaInfo) -> QImage:
    """Ảnh thu nhỏ; ảnh đọc bằng Qt, video (hoặc ảnh Qt không đọc được) lấy một khung bằng FFmpeg."""
    if clip.is_image:
        rd = QImageReader(clip.path)
        rd.setAutoTransform(True)
        size = rd.size()
        if size.isValid():
            rd.setScaledSize(size.scaled(480, 480, Qt.AspectRatioMode.KeepAspectRatio))
        img = rd.read()
        if not img.isNull():
            return img
    ff = ffmpeg_path()
    if not ff:
        return QImage()
    seek = [] if clip.is_image else ["-ss", f"{min(1.0, clip.duration / 2):.2f}"]
    try:
        p = subprocess.run([ff, "-v", "error", "-nostdin", *seek, "-i", clip.path, "-frames:v", "1",
                            "-vf", "scale=480:480:force_original_aspect_ratio=decrease",
                            "-c:v", "png", "-f", "image2pipe", "-"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                           timeout=20, creationflags=CREATE_NO_WINDOW)
        return QImage.fromData(p.stdout, "PNG")
    except (OSError, subprocess.TimeoutExpired):
        return QImage()


class ThumbWorker(QThread):
    """Đọc ảnh thu nhỏ ngoài luồng giao diện để danh sách lớn không làm treo app."""

    ready = Signal(str, QImage)

    def __init__(self, clips: list[MediaInfo], parent=None):
        super().__init__(parent)
        self.clips = list(clips)
        self._cancel = False

    def cancel(self) -> None:
        self._cancel = True

    def run(self) -> None:  # noqa: D401
        for c in self.clips:
            if self._cancel:
                return
            self.ready.emit(c.path, load_thumb(c))


def tile_icon(img: QImage) -> QIcon:
    """Đặt ảnh vào giữa ô 16:9 để các ô thẳng hàng dù ảnh dọc hay ngang."""
    if img.isNull():
        return QIcon()
    pm = QPixmap(THUMB)
    pm.fill(QColor(0, 0, 0, 90))
    fit = img.scaled(THUMB, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    p = QPainter(pm)
    p.drawImage((THUMB.width() - fit.width()) // 2, (THUMB.height() - fit.height()) // 2, fit)
    p.end()
    icon = QIcon(pm)
    icon.addPixmap(pm, QIcon.Mode.Selected)   # không phủ màu lên hình khi đang chọn
    return icon


class ImagePicker(QDialog):
    """Lưới ảnh thu nhỏ: bấm để chọn, nhấp đúp để chọn và đóng."""

    def __init__(self, parent: QWidget, title: str, items: list[tuple[MediaInfo, str]], icons: dict[str, QIcon],
                 current: str = ""):
        """items: (nguồn, tên bài đang ghép hoặc '' nếu chưa dùng)."""
        super().__init__(parent)
        self.setWindowTitle("Chọn ảnh")
        self.resize(980, 660)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)
        top = QHBoxLayout()
        head = QLabel(title)
        head.setObjectName("cardTitle")
        self.chk_free = QCheckBox("Chỉ hiện ảnh chưa dùng")
        self.chk_free.toggled.connect(self._filter)
        self.chk_free.setVisible(any(not used for _c, used in items))
        top.addWidget(head, 1)
        top.addWidget(self.chk_free)
        lay.addLayout(top)
        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.grid.setMovement(QListWidget.Movement.Static)
        self.grid.setIconSize(QSize(208, 117))
        self.grid.setGridSize(QSize(228, 176))
        self.grid.setWordWrap(True)
        self.grid.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.grid.setUniformItemSizes(True)
        self.grid.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        for clip, used in items:
            it = QListWidgetItem(icons.get(clip.path, QIcon()),
                                 f"{os.path.basename(clip.path)}\n" + (f"♪ {used}" if used else "Chưa dùng"))
            it.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
            it.setToolTip(clip.path + (f"\nĐang ghép với: {used}" if used else "\nChưa dùng"))
            it.setData(Qt.ItemDataRole.UserRole, clip.path)
            it.setData(Qt.ItemDataRole.UserRole + 1, bool(used))
            self.grid.addItem(it)
            if clip.path == current:
                self.grid.setCurrentItem(it)
        lay.addWidget(self.grid, 1)
        foot = QHBoxLayout()
        hint = QLabel("Chọn ảnh đang thuộc bài khác thì hai bài đổi ảnh cho nhau.")
        hint.setObjectName("hint")
        cancel = make_button("Hủy")
        cancel.clicked.connect(self.reject)
        self.btn_ok = make_button("Chọn ảnh này", "primary")
        self.btn_ok.setDefault(True)
        self.btn_ok.clicked.connect(self.accept)
        foot.addWidget(hint, 1)
        foot.addWidget(cancel)
        foot.addWidget(self.btn_ok)
        lay.addLayout(foot)
        self.grid.itemDoubleClicked.connect(lambda _i: self.accept())
        self.grid.itemSelectionChanged.connect(lambda: self.btn_ok.setEnabled(bool(self.selected())))
        self.btn_ok.setEnabled(bool(self.selected()))

    def _filter(self, only_free: bool) -> None:
        for i in range(self.grid.count()):
            it = self.grid.item(i)
            it.setHidden(only_free and bool(it.data(Qt.ItemDataRole.UserRole + 1)))
            if it.isHidden():
                it.setSelected(False)

    def set_icon(self, path: str, icon: QIcon) -> None:
        for i in range(self.grid.count()):
            if self.grid.item(i).data(Qt.ItemDataRole.UserRole) == path:
                self.grid.item(i).setIcon(icon)

    def selected(self) -> str:
        items = self.grid.selectedItems()
        return str(items[0].data(Qt.ItemDataRole.UserRole)) if items else ""

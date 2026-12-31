"""Xem thử sống: vẽ chuyển động ảnh + lớp phủ của từng video ngay trên hình thu nhỏ, không cần xuất."""
from __future__ import annotations

import math
import os
import subprocess
from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import QObject, QRectF, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QImage, QPainter

from .engine import CREATE_NO_WINDOW, ExportEngine, motion_exprs
from .ffmpeg_tools import ffmpeg_path, probe_media

FPS = 12                    # tốc độ xem thử
OVERLAY_SECONDS = 8         # chỉ đọc 8 giây đầu của lớp phủ rồi lặp
OVERLAY_SIDE = 320
BASE_SIDE = 480
_EXPR_FPS = 30              # biểu thức chuyển động tính theo số khung ở 30 fps


@dataclass(frozen=True)
class PreviewSpec:
    """Những gì cần để vẽ một dòng."""
    image: str = ""
    motion: str = "none"
    seconds: float = 10.0
    overlay: str = "none"          # none / snow / dust / light / custom
    overlay_file: str = ""
    opacity: int = 100
    frame: tuple[int, int] = (1920, 1080)
    aspect: str = "crop"


_COMPILED: dict[tuple, tuple] = {}


def motion_at(kind: str, seconds: float, t: float) -> tuple[float, float, float]:
    """(độ phóng, vị trí ngang 0..1, vị trí dọc 0..1) tại giây t — dùng chung công thức với bản xuất thật."""
    if kind in ("", "none"):
        return 1.0, 0.5, 0.5
    key = (kind, round(seconds, 2))
    if key not in _COMPILED:
        if len(_COMPILED) > 500:
            _COMPILED.clear()
        _COMPILED[key] = tuple(compile(e, "motion", "eval") for e in motion_exprs(kind, seconds, _EXPR_FPS))
    env = {"on": (t % max(seconds, 0.1)) * _EXPR_FPS, "sin": math.sin, "cos": math.cos, "PI": math.pi, "__builtins__": {}}
    z, x, y = (float(eval(c, env)) for c in _COMPILED[key])  # noqa: S307 - công thức cố định trong engine.py
    return max(1.0, z), min(1.0, max(0.0, x)), min(1.0, max(0.0, y))


def fitted(frame: tuple[int, int], box: QSize) -> QSize:
    s = QSize(max(1, frame[0]), max(1, frame[1])).scaled(box, Qt.AspectRatioMode.KeepAspectRatio)
    return QSize(max(2, s.width()), max(2, s.height()))


class _OverlayLoader(QThread):
    loaded = Signal(object, object, bool)      # khóa, [QImage], có kênh trong suốt

    def __init__(self, key: tuple, parent=None):
        super().__init__(parent)
        self.key = key

    def run(self) -> None:  # noqa: D401
        kind, path, portrait = self.key
        frames: list[QImage] = []
        alpha = False
        try:
            src = ExportEngine._overlay_source({"overlay": kind, "overlay_file": path}, portrait)
            ff = ffmpeg_path()
            if src and ff:
                file, alpha = src
                info = probe_media(file)
                k = OVERLAY_SIDE / max(info.width, info.height, 1)
                w, h = max(2, round(info.width * k)), max(2, round(info.height * k))
                p = subprocess.run([ff, "-v", "error", "-nostdin", "-t", str(OVERLAY_SECONDS), "-i", file, "-an",
                                    "-vf", f"fps={FPS},scale={w}:{h}:flags=area", "-f", "rawvideo", "-pix_fmt",
                                    "bgra" if alpha else "bgr0", "-"],
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                   timeout=60, creationflags=CREATE_NO_WINDOW)
                size = w * h * 4
                fmt = QImage.Format.Format_ARGB32 if alpha else QImage.Format.Format_RGB32
                for i in range(len(p.stdout) // size):
                    img = QImage(p.stdout[i * size:(i + 1) * size], w, h, w * 4, fmt)
                    frames.append(img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied) if alpha else img.copy())
        except Exception:  # noqa: BLE001 - xem thử hỏng thì chỉ thiếu lớp phủ trên hình nhỏ
            frames = []
        self.loaded.emit(self.key, frames, alpha)


class LivePreview(QObject):
    """Giữ ảnh gốc thu nhỏ + khung hình lớp phủ và vẽ từng thời điểm."""

    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.images: dict[str, QImage] = {}
        self._base: OrderedDict[tuple, QImage] = OrderedDict()
        self._overlays: OrderedDict[tuple, tuple[list[QImage], bool]] = OrderedDict()
        self._wanted: list[tuple] = []
        self._loader: _OverlayLoader | None = None
        self._closing = False

    def set_image(self, path: str, img: QImage) -> None:
        self.images[path] = img
        for k in [k for k in self._base if k[0] == path]:
            del self._base[k]

    def busy(self) -> bool:
        return self._loader is not None or bool(self._wanted)

    # ---- lớp phủ
    def _overlay(self, spec: PreviewSpec) -> tuple[list[QImage], bool]:
        if spec.overlay == "none":
            return [], False
        key = (spec.overlay, spec.overlay_file, spec.frame[1] > spec.frame[0])
        if key in self._overlays:
            self._overlays.move_to_end(key)
            return self._overlays[key]
        if key not in self._wanted and not (self._loader and self._loader.key == key):
            self._wanted.append(key)
            self._pump()
        return [], False

    def _pump(self) -> None:
        if self._loader is None and self._wanted and not self._closing:
            self._loader = _OverlayLoader(self._wanted.pop(0), self)
            self._loader.loaded.connect(self._on_loaded)
            self._loader.finished.connect(self._on_finished)
            self._loader.start()

    def _on_loaded(self, key, frames, alpha: bool) -> None:
        self._overlays[key] = (frames, alpha)
        while len(self._overlays) > 8:
            self._overlays.popitem(last=False)
        self.changed.emit()

    def _on_finished(self) -> None:
        w, self._loader = self._loader, None
        if w is not None:
            w.deleteLater()
        self._pump()

    def shutdown(self) -> None:
        self._closing = True
        if self._loader is not None:
            self._loader.wait(5000)

    # ---- khung nền
    def _base_image(self, spec: PreviewSpec) -> QImage | None:
        src = self.images.get(spec.image)
        if src is None or src.isNull():
            return None
        size = fitted(spec.frame, QSize(BASE_SIDE, BASE_SIDE))
        key = (spec.image, size.width(), size.height(), spec.aspect)
        if key in self._base:
            self._base.move_to_end(key)
            return self._base[key]
        out = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        out.fill(QColor(0, 0, 0))
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        smooth = Qt.TransformationMode.SmoothTransformation

        def put(img: QImage, mode) -> None:
            s = img.scaled(size, mode, smooth)
            p.drawImage((size.width() - s.width()) // 2, (size.height() - s.height()) // 2, s)
        if spec.aspect == "crop":
            put(src, Qt.AspectRatioMode.KeepAspectRatioByExpanding)
        else:
            if spec.aspect == "blur":
                put(src.scaled(QSize(24, 24), Qt.AspectRatioMode.KeepAspectRatio, smooth),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            put(src, Qt.AspectRatioMode.KeepAspectRatio)
        p.end()
        self._base[key] = out
        while len(self._base) > 40:
            self._base.popitem(last=False)
        return out

    def render(self, spec: PreviewSpec, box: QSize, t: float) -> QImage | None:
        """Khung hình tại giây t, vừa trong box; None nếu chưa có ảnh."""
        base = self._base_image(spec)
        if base is None:
            return None
        size = fitted(spec.frame, box)
        out = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        target = QRectF(0, 0, size.width(), size.height())
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        z, x, y = motion_at(spec.motion, spec.seconds, t)
        w, h = base.width() / z, base.height() / z
        p.drawImage(target, base, QRectF((base.width() - w) * x, (base.height() - h) * y, w, h))
        frames, alpha = self._overlay(spec)
        if frames:
            f = frames[int(t * FPS) % len(frames)]
            k = min(f.width() / size.width(), f.height() / size.height())
            w, h = size.width() * k, size.height() * k
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver if alpha
                                 else QPainter.CompositionMode.CompositionMode_Screen)
            p.setOpacity(spec.opacity / 100.0)
            p.drawImage(target, f, QRectF((f.width() - w) / 2, (f.height() - h) / 2, w, h))
        p.end()
        return out


def overlay_title(kind: str, path: str) -> str:
    from . import effects
    return os.path.splitext(os.path.basename(path))[0] if kind == "custom" else effects.OVERLAYS.get(kind, "Không")

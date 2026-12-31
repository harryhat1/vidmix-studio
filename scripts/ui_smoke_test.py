"""Kiểm tra giao diện + luồng xuất thật ở chế độ offscreen (dùng cho QA tự động).

Chạy: python scripts/ui_smoke_test.py
- Dùng thư mục dữ liệu tạm (VIDMIX_DATA_DIR), không đụng data/ thật.
- Sinh vài clip/nhạc thử bằng FFmpeg, thêm vào giao diện, lập hàng đợi, xuất thật,
  chụp ảnh màn hình vào thư mục truyền vào (mặc định temp) để kiểm tra bố cục.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="vidmix_uismoke_"))
os.environ["VIDMIX_DATA_DIR"] = str(TMP / "data")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] else TMP / "shots"
SHOTS.mkdir(parents=True, exist_ok=True)


def wait_until(app, cond, timeout=60.0, label="điều kiện"):
    t0 = time.monotonic()
    while not cond():
        app.processEvents()
        time.sleep(0.02)
        if time.monotonic() - t0 > timeout:
            raise TimeoutError(f"Hết thời gian chờ {label}")


def main() -> int:
    from tests.test_engine import make_audio, make_mp3, make_video
    from PySide6.QtWidgets import QApplication, QMessageBox
    # Ở chế độ offscreen không có người bấm hộp thoại: tự trả lời Yes/OK và ghi lại lời gọi
    dialogs: list[tuple] = []

    def _fake_static(kind):
        def _fn(parent, title, text, *args, **kwargs):
            dialogs.append((kind, title, text))
            return QMessageBox.StandardButton.Yes if kind == "question" else QMessageBox.StandardButton.Ok
        return _fn

    for _kind in ("question", "information", "warning", "critical"):
        setattr(QMessageBox, _kind, staticmethod(_fake_static(_kind)))

    from vidmix import storage
    from vidmix.app import MainWindow

    clips_dir = TMP / "clips"
    music_dir = TMP / "music"
    out_dir = TMP / "out"
    for d in (clips_dir, music_dir, out_dir):
        d.mkdir(parents=True, exist_ok=True)
    make_video(str(clips_dir / "beach.mp4"), 1280, 720, 30, 2.5, "testsrc2", audio=True)
    make_video(str(clips_dir / "city.mp4"), 1280, 720, 30, 2.0, "testsrc2", audio=False, extra_v=["-vf", "hflip"])
    make_video(str(clips_dir / "wide.mp4"), 1280, 540, 25, 1.6, "testsrc2", audio=True, extra_v=["-vf", "hue=h=90"])
    make_video(str(clips_dir / "tall.mp4"), 720, 1280, 30, 1.8, "testsrc2", audio=True, extra_v=["-vf", "negate"])
    make_audio(str(music_dir / "Midnight Love.wav"), 6.0)
    make_mp3(str(music_dir / "Sunrise.mp3"), 5.0, 500)

    app = QApplication(sys.argv)
    w = MainWindow()
    w.resize(1320, 900)
    w.show()
    app.processEvents()
    cp = w.create_page

    # 1) thêm nguồn
    cp.add_sources([str(clips_dir)])
    wait_until(app, lambda: cp._video_worker is None and len(w.clips) == 4, 40, "quét nguồn")
    print("clips:", len(w.clips), cp.lbl_source_summary.text())

    # 2) thêm nhạc
    cp.add_music_paths([str(music_dir)])
    wait_until(app, lambda: cp._music_worker is None and len(w.music) == 2, 40, "quét nhạc")
    print("music:", len(w.music), cp.lbl_music_total.text())

    # 3) chọn thư mục xuất + cấu hình
    cp.edt_output.setText(str(out_dir))
    cp.txt_names.setPlainText("")
    cp._set_combo_data(cp.cmb_res, "1080p")
    cp.cmb_res.currentIndexChanged.emit(cp.cmb_res.currentIndex())
    app.processEvents()
    print("preview:", cp.lbl_preview_summary.text(), "|", cp.lbl_preview_names.text())
    assert "2 video" in cp.lbl_preview_summary.text(), cp.lbl_preview_summary.text()
    # bật tùy chọn nâng cao để chụp
    cp.adv_section.set_expanded(True)
    app.processEvents()
    w.grab().save(str(SHOTS / "01_create_dark.png"))

    # thử tắt nhạc -> chuyển custom, bật lại -> khôi phục
    cp.chk_music.setChecked(False)
    app.processEvents()
    assert cp.collect_settings() is None and w.settings["duration_mode"] == "custom"
    assert w.settings["naming_mode"] == "number"
    preview_off = cp.lbl_preview_summary.text()
    cp.chk_music.setChecked(True)
    app.processEvents()
    assert w.settings["duration_mode"] == "music" and w.settings["naming_mode"] == "music"
    assert cp.lbl_preview_summary.text() == "2 video • tổng thời lượng 0:11", cp.lbl_preview_summary.text()
    print("toggle nhạc OK; preview khi tắt nhạc:", preview_off)

    # thử chế độ danh sách tên + tiền/hậu tố
    cp._set_combo_data(cp.cmb_naming, "list")
    cp.txt_names.setPlainText("Bài Một\nBài Hai")
    cp.edt_prefix.setText(" [Kênh] ")
    app.processEvents()
    assert "Kênh" in cp.lbl_preview_names.text(), cp.lbl_preview_names.text()
    cp.edt_prefix.setText("")
    cp._set_combo_data(cp.cmb_naming, "music")
    app.processEvents()
    assert cp.lbl_preview_summary.text() == "2 video • tổng thời lượng 0:11"

    # 4) lập hàng đợi
    cp.on_preview_queue()
    app.processEvents()
    qp = w.queue_page
    assert len(w.queue_jobs) == 2, len(w.queue_jobs)
    print("queue jobs:", [(j.name, j.duration, len(j.segments)) for j in w.queue_jobs])
    w.grab().save(str(SHOTS / "02_queue_pending.png"))

    # 5) chạy thật
    qp.start_run()
    wait_until(app, lambda: not qp.is_running() and qp.worker is None, 180, "xuất hàng đợi")
    app.processEvents()
    statuses = [j.status for j in w.queue_jobs]
    print("statuses:", statuses, "| methods:", [j.method_used for j in w.queue_jobs])
    print("queue summary:", qp.lbl_total.text(), "|", qp.lbl_done.text(), "|", qp.lbl_eta.text())
    for j in w.queue_jobs:
        print("  out:", j.out_path, os.path.isfile(j.out_path), "size", os.path.getsize(j.out_path) if os.path.isfile(j.out_path) else 0, "err:", j.error)
    app.processEvents()
    w.grab().save(str(SHOTS / "03_queue_done.png"))

    # 6) lịch sử
    w.show_page("history")
    app.processEvents()
    assert w.history_page.table.rowCount() == 2, w.history_page.table.rowCount()
    w.grab().save(str(SHOTS / "04_history.png"))

    # 7) preset
    w.show_page("preset")
    w.preset_page.edt_name.setText("Kênh thử")
    w.preset_page.save_current()
    app.processEvents()
    assert len(storage.load_presets()) == 1
    w.grab().save(str(SHOTS / "05_preset.png"))

    # 8) cài đặt + đổi theme sáng
    w.show_page("settings")
    app.processEvents()
    w.grab().save(str(SHOTS / "06_settings_dark.png"))
    w.settings_page.cmb_theme.setCurrentIndex(w.settings_page.cmb_theme.findData("light"))
    app.processEvents()
    w.show_page("create")
    app.processEvents()
    w.grab().save(str(SHOTS / "07_create_light.png"))
    w.show_page("queue")
    app.processEvents()
    w.grab().save(str(SHOTS / "08_queue_light.png"))

    # 9) giới thiệu + kiểm tra ffmpeg/gpu
    w.show_page("about")
    w.about_page.run_check()
    wait_until(app, lambda: w.about_page._worker is None or not w.about_page._worker.isRunning(), 60, "kiểm tra ffmpeg")
    app.processEvents()
    print("report:\n" + w.about_page.txt_report.toPlainText())
    w.grab().save(str(SHOTS / "09_about.png"))

    # 10) theme cycle
    w.cycle_theme()
    app.processEvents()
    print("theme after cycle:", w.settings["theme"], w.btn_theme_quick.text())

    w.show_page("create")
    app.processEvents()
    w.close()
    app.processEvents()
    print("settings saved:", os.path.isfile(TMP / "data" / "settings.json"))
    print("dialogs:", [(k, t) for k, t, _x in dialogs])
    print("SHOTS:", SHOTS)
    print("UI_SMOKE_OK", flush=True)
    return 0 if statuses == ["done", "done"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)

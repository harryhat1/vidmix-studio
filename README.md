# VidMix Studio 1.11.0

Ứng dụng Windows **offline** để ghép ngẫu nhiên các clip video ngắn thành video dài và **xuất hàng loạt, mỗi bài nhạc một video**. Viết bằng Python + PySide6 + FFmpeg.

> Repository này trước đây là **Random Video Mixer**. Bản cũ vẫn tải được trong [Releases](https://github.com/harryhat1/vidmix-studio/releases) (v1.3.0 trở về trước).

- Không watermark, không upload lên máy chủ.
- Không sửa, không xóa clip hay file nhạc gốc; mọi thứ chạy cục bộ trên máy bạn.
- Giao diện tiếng Việt, có theme **Tối / Sáng / Hệ thống** và 7 màu nhấn (mặc định: Tối + Xanh lục bảo). Chỉnh **cỡ chữ** (Nhỏ / Vừa / Lớn / Rất lớn) bằng nút **A− / A+** ở góc phải trên, phím Ctrl + / Ctrl −, hoặc trong Cài đặt.

---

## 1. Tính năng

### Nguồn video
- Thêm **file** hoặc **thư mục** (kéo thả hoặc nút bấm); quét đệ quy tùy chọn.
- Hỗ trợ MP4, MOV, MKV, AVI, WebM, M4V, MTS, TS, WMV, MPG, MPEG, FLV, 3GP.
- Tự **bỏ trùng** đường dẫn, **bỏ qua file hỏng / không có hình** kèm lý do trong nhật ký, **bỏ qua clip nằm trong thư mục xuất** (tránh lấy video đã xuất làm nguyên liệu).
- **Cache thông tin probe** (ffprobe) theo đường dẫn + kích thước + thời gian sửa → lần mở sau quét rất nhanh.
- Danh sách hiển thị thời lượng, kích thước, FPS, đường dẫn.

- **Dùng ảnh làm video**: thêm JPG, PNG, WEBP, BMP, TIF chung với clip hoặc chỉ dùng ảnh. Chọn thời lượng mỗi ảnh (0,5–120 giây) và chuyển động: đứng yên, phóng to, thu nhỏ, lia 4 hướng, lia chéo, phóng to + lia, trôi bồng bềnh, nhịp thở, rung máy quay; ngẫu nhiên tất cả hoặc chỉ trong các kiểu bạn tích. Mỗi video có thể chọn kiểu riêng ở cột **Chuyển động** trong bảng ghép cặp hoặc ở Hàng đợi; không chọn thì lấy ngẫu nhiên.
- **Xem thử sống**: hình thu nhỏ trong bảng ghép cặp chạy đúng chuyển động và **lớp phủ riêng** của từng dòng; rê chuột lên hình để xem bản lớn.

### Cách tạo video
- **Trộn ngẫu nhiên** (mặc định): mỗi video ghép từ nhiều clip/ảnh trong kho nguồn.
- **Ghép cặp 1 ảnh + 1 bài nhạc**: mỗi dòng trong bảng là một video gồm ảnh, nhạc và **tên riêng**. Copy cột tên trong Excel / Google Sheets rồi bấm **Dán danh sách tên**, hoặc chọn một dòng và nhấn Ctrl+V để dán từ dòng đó. Bảng **tự xếp theo tên file** mỗi khi thêm ảnh/nhạc; tên dán vào trùng với tên ảnh hoặc nhạc sẽ tự vào đúng dòng. Bấm vào ô tên để gõ, Enter để xuống dòng dưới; nhấp đúp để đổi ảnh (chọn bằng hình) hoặc nhạc; kéo dòng để đổi thứ tự. Dòng thiếu ảnh/nhạc không được xuất; dòng thiếu tên hoặc trùng tên được tô đỏ.

### Hiệu ứng video
- **Lớp phủ**: tuyết rơi, bụi sáng vàng, lóa sáng ấm, hoặc **file của bạn** (MOV có nền trong suốt, video nền đen, ảnh PNG trong suốt); chỉnh độ đậm 10–100%, tự lặp hết video. File đã thêm được nhớ trong danh sách cho lần sau (app nhớ vị trí file, không sao chép).
- **Tông màu**: ấm áp, lạnh, hoài cổ, điện ảnh. **Chuyển cảnh** giữa các clip: mờ qua đen, chớp trắng.
- **Fade vào/ra**, độ sáng, tương phản, bão hòa, đen trắng, sepia, lật ngang, tối góc, làm nét, nhiễu phim, viền trắng.
- **Xem thử** một khung hình ngay khi chỉnh.
- Đặt hiệu ứng ở trang Tạo video, rồi đổi **hàng loạt** hoặc **riêng từng video** ở tab Hàng đợi (nhấp đúp vào dòng). Video đã xuất mà bị đổi hiệu ứng sẽ về trạng thái Chờ.
- Có hiệu ứng thì không dùng được Fast Mix, nên xuất lâu hơn; lớp phủ và tông màu là nặng nhất.

### Nhạc nền
- Thêm file / thư mục nhạc (MP3, WAV, FLAC, M4A, AAC, OGG, OPUS, WMA, AIFF, APE…), bỏ trùng, bỏ qua file lỗi.
- Mỗi bài có **checkbox** (chọn bài nào sẽ xuất), **tìm kiếm**, **Chọn tất cả / Bỏ chọn tất cả theo bộ lọc**, nút **nghe thử** bằng trình phát mặc định.
- Tùy chọn **Dùng nhạc nền**: tắt để xuất video không nhạc — danh sách nhạc vẫn được giữ nguyên và tự khôi phục khi bật lại.

### Thời lượng & số lượng
- **Theo từng bài nhạc**: mỗi video dài đúng bằng bài nhạc của nó (clip cuối được cắt cho vừa).
- **Tùy chỉnh**: giờ / phút / giây (tới 24 giờ). Khi nhạc ngắn hơn thời lượng:
  - **Lặp lại nhạc (Loop)**, hoặc
  - **Để trống phần dư (Silence)**.
- **Số phiên bản / bài** (1–100) khi có nhạc; **Số video** (1–5000) khi không nhạc.

### Đặt tên file
- **Theo tên file nhạc** (khi có nhạc), **Tự đánh số** (`Video_001`, `Video_002`…), hoặc **Nhập danh sách tên** (mỗi dòng một tên).
  - Có nhạc + danh sách tên: cần đúng một tên cho mỗi bài đã chọn, theo thứ tự trong danh sách nhạc.
  - Nhiều phiên bản (> 1, khi đặt tên theo tên nhạc): mỗi bản thêm `_01`, `_02`…; nếu chỉ 1 phiên bản thì giữ nguyên tên bài. Với cách đặt tên tự đánh số, các phiên bản được đánh số liên tiếp (`Video_001`, `Video_002`…).
- **Tiền tố / Hậu tố** giữ nguyên văn (kể cả khoảng trắng, dấu câu, số thứ tự tự viết).
- Tự thay ký tự cấm trong tên file Windows (`\ / : * ? " < > |`, ký tự điều khiển, khoảng trắng/dấu chấm cuối), tránh tên thiết bị dành riêng (`CON`, `PRN`, `AUX`, `NUL`, `COM1`…).
- Tự **thêm hậu tố `(2)`, `(3)`…** khi tên trùng (không phân biệt hoa thường) giữa các video trong batch, với file đã có sẵn trong thư mục xuất, hoặc file đang có trong hàng đợi.
- **Xem trước trực tiếp**: số video, tổng thời lượng, danh sách tên dự kiến, cảnh báo ngay khi cấu hình chưa hợp lệ.

### Random
- **Normal**: xáo trộn mỗi video, mỗi clip chỉ xuất hiện một lần trong một vòng; hết kho thì tạo vòng xáo trộn mới.
- **Smart**: ưu tiên clip có ít lượt dùng nhất (dựa trên `usage.json`, tùy chọn *Lưu lượt dùng clip cho chế độ Smart*).
- **Unique**: dùng hết toàn bộ kho clip theo một thứ tự xáo trộn chung cho cả batch trước khi bắt đầu vòng mới.
- **Lặp khi dùng hết kho**: khi tắt, batch không đủ clip sẽ báo lỗi rõ ràng ngay lúc lập kế hoạch.
- **Không lặp clip liền kề**: tránh hai clip giống nhau đứng sát nhau (áp dụng khi kho có từ 2 clip trở lên).

### Xuất video
- **Kích thước**: 720p, 1080p, 1440p, 2160p, hoặc **Gốc** (theo clip đầu tiên của mỗi job).
- **Tỷ lệ khung hình**: 16:9, 9:16, 1:1, 4:5, 3:4, 4:3, 21:9 hoặc **tùy chỉnh** rộng × cao (128–4096 px). Độ phân giải tính theo cạnh ngắn, ví dụ 9:16 ở 1080p là 1080×1920.
- **FPS**: 24 / 25 / 30 / 50 / 60, hoặc **Gốc** (theo clip đầu tiên). Mặc định 1080p 30 FPS.
- **Tỷ lệ khung khác** (không bao giờ kéo giãn méo hình):
  - **Viền đen** (letterbox): giữ trọn hình, thêm viền.
  - **Cắt đầy khung** (crop): phóng to kín khung, cắt phần thừa.
  - **Nền mờ** (blur): giữ trọn hình, phần dư là nền mờ.
- **Âm thanh**: tùy chọn **Giữ âm gốc của video** (mặc định tắt) với âm lượng gốc 0–200%, âm lượng nhạc 0–200%. Clip không có tiếng được chèn khoảng lặng để trộn đều. Có nhạc + tắt âm gốc: video chỉ có nhạc.
- **Phương thức**:
  - **Auto**: thử **Fast Mix** (nếu mọi clip đủ điều kiện) → **GPU** encoder đã kiểm tra hoạt động → **CPU libx264**.
  - **Fast Mix**: ghép (concat) không mã hóa lại hình ảnh — rất nhanh, gần như không mất chất lượng. Yêu cầu mọi clip là H.264, cùng kích thước, cùng FPS, cùng SPS/PPS (extradata), MP4 và đang tắt *Giữ âm gốc*.
  - **GPU Render**: NVIDIA NVENC (`h264_nvenc`), AMD AMF (`h264_amf`), Intel Quick Sync (`h264_qsv`) — có kiểm tra encode thử thực tế trước khi dùng.
  - **CPU Render**: `libx264`, CRF 18, preset `veryfast` — chạy được trên mọi máy.
- Video xuất: MP4 (H.264 + AAC 48 kHz stereo, `+faststart`).
- **Cache chuẩn hóa**: mỗi clip được chuẩn hóa một lần theo (đường dẫn, kích thước, thời gian sửa, cấu hình, encoder) rồi tái sử dụng cho mọi video và lần xuất sau. Có thể xem dung lượng và **xóa cache** bất cứ lúc nào.

### Hàng đợi
- Bảng tiến độ từng video: thời lượng, số clip, phương thức thực tế (Fast Mix / CPU x264 / GPU cụ thể), thanh tiến độ, thời gian xử lý, dự kiến xong, trạng thái.
- Tổng quan: số video, tổng thời lượng, số đã xong / lỗi, tổng thời gian đã chạy (cộng dồn qua các lần chạy), dự kiến còn lại.
- **Chạy** (tự chạy lại các video chưa xong / bị lỗi), **Tạm dừng / Tiếp tục** (dừng sau khi video hiện tại xong), **Dừng** (hủy tiến trình FFmpeg hiện tại, xóa file tạm `.part`, giữ nguyên video đã xong), **Xóa hàng đợi**, **Mở thư mục xuất**, **Xuất log** (`.txt` gồm tổng quan, trạng thái từng video, cấu hình, nhật ký phiên và 150 dòng log engine cuối).
- Video lỗi được đánh dấu đỏ kèm lý do; hàng đợi tiếp tục chạy các video kế tiếp.
- Thông báo (toast Windows + nhấp nháy taskbar) khi hàng đợi hoàn tất — có thể tắt trong Cài đặt.

### Preset · Lịch sử · Cài đặt · Giới thiệu
- **Preset**: lưu cấu hình hiện tại (không gồm danh sách file, thư mục xuất, giao diện), áp dụng, xóa; lưu trong `presets.json`.
- **Lịch sử**: các video đã xuất thành công; mở video / mở thư mục; **Xóa lịch sử** không xóa video trên ổ đĩa.
- **Cài đặt**: giao diện, màu nhấn, thông báo, cache chuẩn hóa, thống kê lượt dùng (đặt lại), thư mục dữ liệu, **xuất / nhập cấu hình JSON** (kèm preset).
- **Giới thiệu**: hướng dẫn nhanh, **Kiểm tra FFmpeg/GPU** (phiên bản, danh sách encoder H.264, encode thử thật từng encoder), đường dẫn và dung lượng thư mục dữ liệu.
- Lăn chuột trên hộp chọn (combo) / ô số chỉ cuộn trang, **không vô tình làm đổi giá trị**.
- Tự động lưu cấu hình và danh sách nhạc/nguồn đã nạp; lần mở sau khôi phục nguyên trạng.

---

## 2. Cài đặt & chạy nhanh (Windows 10/11 64-bit)

### Cách nhanh nhất
1. Nhấp đúp **`Run-Source.bat`**.
   - Tự tìm Python 3.10+ (ưu tiên `%LOCALAPPDATA%\Programs\Python\Python312\python.exe`); nếu chưa có sẽ thử cài bằng `winget`.
   - Tự cài `PySide6-Essentials` nếu còn thiếu (lần đầu cần Internet).
   - Hỏi và tự tải FFmpeg vào `bin\` nếu chưa có.
   - Mở ứng dụng.
2. Hoặc chạy thủ công:
   ```powershell
   py -3.12 -m pip install -r requirements.txt
   .\Setup-FFmpeg.bat
   py -3.12 main.py
   ```

### Yêu cầu
- Windows 10/11 x64.
- Python 3.10+ (khuyến nghị 3.12) — chỉ cần khi chạy từ mã nguồn.
- `PySide6-Essentials==6.8.3` (đã khai báo trong `requirements.txt`).
- **FFmpeg + FFprobe**: đặt `ffmpeg.exe`, `ffprobe.exe` trong thư mục `bin\` cạnh ứng dụng, hoặc bất kỳ đâu trong `PATH`.
  - `Setup-FFmpeg.bat` tải bản portable (BtbN `ffmpeg-master-latest-win64-gpl`, dự phòng gyan.dev essentials), giải nén và chép đúng 2 file vào `bin\`.

> **Lưu ý về GPU**: máy cần driver đồ họa hỗ trợ NVENC / AMF / QSV. Không có GPU vẫn dùng bình thường với Fast Mix hoặc CPU. Xem kết quả chính xác ở **Giới thiệu → Kiểm tra FFmpeg/GPU**.

---

## 3. Hướng dẫn sử dụng

1. **Nguồn video**: thêm clip ngắn (kéo thả hoặc `+ File` / `+ Thư mục`).
2. **Nhạc nền**: thêm nhạc, tích chọn các bài muốn xuất (hoặc tắt *Dùng nhạc nền* để xuất video không nhạc).
3. **Cấu hình**:
   - Thời lượng: *Theo từng bài nhạc* (mặc định) hoặc *Tùy chỉnh*.
   - Đặt tên: *Theo tên file nhạc* / *Tự đánh số* / *Nhập danh sách tên*; điền tiền tố, hậu tố nếu cần.
   - Chọn thư mục **Lưu tại** (mặc định `output\` cạnh ứng dụng).
   - Xem phần **Xem trước** để biết chắc số video và tên file.
4. **Tùy chọn nâng cao** (bấm để mở): random, âm thanh, phương thức xử lý, kích thước / FPS / tỷ lệ khung, cache, thống kê Smart.
5. Bấm **Xem trước / Lập hàng đợi** để đưa vào tab **Hàng đợi** rồi bấm **Chạy hàng đợi**, hoặc bấm thẳng **Bắt đầu xuất**.
6. Theo dõi tiến độ trong tab **Hàng đợi**; có thể **Tạm dừng** (sau khi video hiện tại xong) hoặc **Dừng** (hủy video đang làm, giữ các video đã xong). Bấm **Chạy hàng đợi** lần nữa để làm tiếp các video còn dở / bị lỗi.

### Mẹo chọn phương thức
| Tình huống | Nên chọn |
|---|---|
| Clip đã cắt từ cùng một nguồn, cùng độ phân giải/FPS, không cần âm gốc | **Auto** (thường ra Fast Mix) hoặc **Fast Mix** |
| Clip nhiều nguồn, nhiều kích thước/FPS, muốn nhanh | **Auto** / **GPU Render** (nếu máy có GPU hoạt động) |
| Máy không có GPU hoặc cần độ tương thích cao nhất | **CPU Render** |
| Muốn clip giữ nguyên khung hình, không bị cắt | Tỷ lệ khung **Viền đen** hoặc **Nền mờ** |

---

## 4. Dữ liệu ứng dụng

Thư mục dữ liệu mặc định là `data\` cạnh ứng dụng (nếu không ghi được, ví dụ đặt trong `Program Files`, sẽ dùng `%LOCALAPPDATA%\VidMixStudio\data`). Có thể ép buộc bằng biến môi trường `VIDMIX_DATA_DIR`.

| File / thư mục | Nội dung |
|---|---|
| `settings.json` | Toàn bộ cấu hình, giao diện, danh sách file nguồn / nhạc đã nạp, kích thước cửa sổ |
| `presets.json` | Các preset cấu hình |
| `history.json` | Lịch sử video đã xuất |
| `usage.json` | Thống kê lượt dùng clip cho chế độ Smart |
| `probe_cache.json` | Cache thông tin ffprobe |
| `cache\` | Clip đã chuẩn hóa dùng lại giữa các lần xuất |
| `logs\vidmix.log` | Nhật ký engine (lỗi, lệnh FFmpeg, thời gian xử lý) |

- **Sao lưu / chuyển máy**: sao chép cả thư mục `data\` (và `bin\` nếu chạy bản portable).
- **Xuất / nhập cấu hình**: tab **Cài đặt** → file JSON (gồm cả preset).
- **Nâng cấp phiên bản**: giữ lại `data\`, `bin\` và thay phần ứng dụng.

---

## 5. Đóng gói bản portable

```powershell
.\Build-Windows.bat
# hoặc
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build-windows.ps1
```

Kết quả:
- `dist\VidMixStudio\VidMixStudio.exe` — bản portable (PyInstaller onedir; `assets\` và `bin\ffmpeg.exe`, `bin\ffprobe.exe` nằm trong `_internal\`, kèm tài liệu, `data\` và thư mục `output\` được tạo khi chạy).
- `dist\VidMixStudio-1.11.0-win64.zip` — gói nén để chia sẻ.

Kiểm tra nhanh bản đóng gói (chạy offscreen, không mở cửa sổ, ghi kết quả JSON, mã thoát 0 nếu đạt — kiểm tra tìm thấy FFmpeg/FFprobe trong gói, thử encoder thật, icon/asset và khởi tạo đủ 6 trang):

```powershell
.\dist\VidMixStudio\VidMixStudio.exe --self-test "$env:TEMP\vidmix_selftest.json"
Get-Content "$env:TEMP\vidmix_selftest.json" -Encoding UTF8
```

Tùy chọn: `-SkipInstall` (không cài lại PyInstaller), `-SkipFfmpeg` (không tự tải FFmpeg), `-NoZip`.
Yêu cầu: Python 3.12 + `pip install -r requirements-build.txt` (script tự cài nếu bỏ trống `-SkipInstall`).

Workflow GitHub Actions **`.github/workflows/windows.yml`** tự động: cài phụ thuộc → chép FFmpeg vào `bin\` → chạy unit test + engine test + UI smoke test (offscreen, xuất video mẫu thật) → build → tải lên artifact `VidMixStudio-win64-portable`.

---

## 6. Kiểm thử

```powershell
# Toàn bộ unit test + test engine (cần FFmpeg trong bin\ hoặc PATH)
python -m unittest discover -s tests -v

# Chỉ test planner (không cần FFmpeg)
python -m unittest tests.test_planner -v

# Smoke test giao diện + xuất video thật ở chế độ offscreen
$env:QT_QPA_PLATFORM="offscreen"; $env:QT_QPA_FONTDIR="C:\Windows\Fonts"
python scripts\ui_smoke_test.py "$env:TEMP\vidmix_shots"

# Kiểm tra nhanh không mở cửa sổ (dùng cho mã nguồn hoặc exe đã build)
python main.py --self-test "$env:TEMP\vidmix_selftest.json"
```

- `tests\test_planner.py`: đặt tên, tiền/hậu tố, làm sạch tên, chống trùng, thời lượng, random Normal/Smart/Unique, loop, avoid-adjacent, lỗi lập kế hoạch.
- `tests\test_engine.py`: sinh clip/nhạc tổng hợp bằng FFmpeg; kiểm tra probe/cache, Fast Mix (kể cả quy tắc từ chối), Auto, GPU thực tế nếu có, render CPU với 3 kiểu tỷ lệ khung, âm gốc + nhạc, loop/silence, cache, hủy giữa chừng và dọn file tạm.
- `tests\test_workers.py`: luồng `ExportWorker` thật (QThread) — tạm dừng ở ranh giới video rồi tiếp tục, dừng giữa chừng giữ video đã xong và dọn `.part`, lỗi một video không chặn hàng đợi, dừng khi đang tạm dừng.
- `tests\test_storage.py`: đọc/ghi settings (sửa giá trị sai, file hỏng), preset, lịch sử (giới hạn 500), usage, xuất/nhập cấu hình JSON, tiện ích thời lượng/dung lượng/làm sạch tên file/ghi JSON nguyên tử.
- `scripts\ui_smoke_test.py`: dùng thư mục dữ liệu tạm, thêm nguồn/nhạc qua API giao diện, kiểm tra bật/tắt nhạc, xem trước, lập hàng đợi, xuất thật, lịch sử, preset, đổi theme, kiểm tra FFmpeg/GPU; lưu ảnh chụp màn hình để xem lại bố cục.

---

## 7. Cấu trúc mã nguồn

```
main.py                     Điểm khởi chạy
vidmix/
  config.py                 Hằng số, bảng màu, giá trị mặc định, đường dẫn dữ liệu
  util.py                   Định dạng thời lượng/dung lượng, làm sạch tên file, mở Explorer
  ffmpeg_tools.py           Tìm FFmpeg, probe media, ProbeCache, quét file, kiểm tra encoder, extradata hash
  effects.py                Dữ liệu hiệu ứng + chuỗi filter FFmpeg
  ui_effects.py             Bảng hiệu ứng, xem thử, hộp thoại ở Hàng đợi
  planner.py                Lập danh sách job (tên, thời lượng) + chọn chuỗi clip (Normal/Smart/Unique)
  engine.py                 Xuất video: Fast Mix, render GPU/CPU, chuẩn hóa + cache, trộn audio, hủy an toàn
  workers.py                QThread: quét file, xuất hàng đợi, kiểm tra FFmpeg/GPU
  storage.py                Đọc/ghi settings, preset, lịch sử, usage; xuất/nhập cấu hình
  theme.py                  Tạo QSS theo theme + màu nhấn
  widgets.py                Card, CollapsibleSection, DropListWidget, WheelGuard, nút bấm
  ui_create.py              Trang Tạo video
  ui_queue.py               Trang Hàng đợi
  ui_misc.py                Trang Preset, Lịch sử, Cài đặt, Giới thiệu
  app.py                    Cửa sổ chính, điều hướng, theme, tự lưu, thông báo, đóng ứng dụng
assets/                     Icon ứng dụng + icon SVG cho QSS
scripts/                    Script build, smoke test UI
tests/                      Unit test + test engine
Setup-FFmpeg.ps1/.bat       Tải FFmpeg portable vào bin\
Run-Source.bat              Chạy từ mã nguồn (tự cài phụ thuộc)
Build-Windows.bat           Đóng gói portable
```

---

## 8. Xử lý sự cố

| Hiện tượng | Cách xử lý |
|---|---|
| “Chưa tìm thấy FFmpeg/FFprobe” | Chạy `Setup-FFmpeg.bat` hoặc chép `ffmpeg.exe`, `ffprobe.exe` vào `bin\`; mở **Giới thiệu → Kiểm tra FFmpeg/GPU**. |
| Fast Mix không dùng được | Đọc lý do trong cột/nhật ký (khác kích thước, FPS, extradata, có âm gốc…). Dùng **Auto** hoặc **CPU/GPU Render**; muốn Fast Mix phải chuẩn hóa clip về cùng H.264, cùng kích thước/FPS và tắt *Giữ âm gốc*. |
| GPU encoder báo lỗi | Driver cũ hoặc GPU không hỗ trợ. Chạy lại **Kiểm tra FFmpeg/GPU**; chọn encoder khác hoặc dùng CPU. |
| “Không đủ clip…” khi lập kế hoạch | Đang tắt *Lặp khi dùng hết kho* nhưng kho clip không đủ cho tổng thời lượng. Bật lặp hoặc thêm clip. |
| Video xuất ra không có tiếng | Video không có nhạc và không bật *Giữ âm gốc*, hoặc tất cả clip nguồn đều không có tiếng. |
| Tên file bị thêm `(2)` | Đã có file trùng tên trong thư mục xuất hoặc trong batch. Ứng dụng không ghi đè file cũ. |
| Ứng dụng không lưu được cấu hình cạnh exe | Ứng dụng tự chuyển dữ liệu sang `%LOCALAPPDATA%\VidMixStudio\data` (xem đường dẫn thật ở **Cài đặt / Giới thiệu**). |
| Máy không có Internet | Cài sẵn Python + `pip install -r requirements.txt` và chép tay FFmpeg vào `bin\`. Sau đó mọi tính năng chạy hoàn toàn offline. |

---

## 9. Giới hạn đã biết

- Chỉ xuất MP4 (H.264 + AAC); chuyển cảnh chưa có kiểu chồng hình (crossfade); chưa có nhạc nền thứ hai, phụ đề hay overlay chữ.
- Chế độ Smart chỉ chính xác khi bật *Lưu lượt dùng clip cho chế độ Smart* (mặc định tắt).
- Fast Mix phụ thuộc hoàn toàn vào việc các clip có cùng tham số mã hóa; nếu không, engine tự chuyển sang render.
- Thống kê ETA mang tính ước lượng theo tốc độ các video đã xong.
- Bản build chưa ký số (SmartScreen có thể cảnh báo lần đầu chạy).
- Giao diện tiếng Việt; chưa có bản dịch ngôn ngữ khác.

---

## 10. Giấy phép & ghi công

Mã nguồn VidMix Studio phát hành theo giấy phép MIT (xem `LICENSE`). Xem `THIRD_PARTY_NOTICES.md` để biết chi tiết các thành phần bên thứ ba: PySide6/Qt, FFmpeg, PyInstaller và ý tưởng ban đầu từ Random Video Mixer (bản cũ của repository này).

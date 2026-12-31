# Giấy phép & thành phần bên thứ ba

VidMix Studio được viết mới từ đầu (mã nguồn trong thư mục `vidmix/`). Khi phát hành, bạn có thể áp dụng giấy phép MIT cho phần mã nguồn của mình. Dưới đây là các thành phần bên thứ ba được sử dụng hoặc đóng gói kèm bản portable:

## 1. PySide6 / Qt
- **PySide6-Essentials 6.8.3** — The Qt Company và cộng đồng Qt.
- Giấy phép: LGPL v3 (và GPL/commercial tùy chọn). PySide6 được dùng dưới dạng thư viện động.
- Trang chủ: https://doc.qt.io/qtforpython-6/ — https://www.qt.io/licensing/
- Khi phân phối bản build, cần giữ nguyên các thông báo giấy phép của Qt/PySide6 trong thư mục ứng dụng (PyInstaller sao chép các file giấy phép đi kèm gói).

## 2. FFmpeg / FFprobe
- `ffmpeg.exe`, `ffprobe.exe` trong `bin/` là bản build tĩnh từ dự án **FFmpeg** (https://ffmpeg.org) — bản BtbN `ffmpeg-master-latest-win64-gpl` (GPL v3), hoặc bản gyan.dev essentials nếu tải từ nguồn dự phòng.
- FFmpeg là phần mềm tự do theo giấy phép GPL/LGPL; bản build GPL chứa các thư viện như x264, x265, libmp3lame… theo giấy phép tương ứng.
- Mã nguồn FFmpeg: https://github.com/FFmpeg/FFmpeg — bản build BtbN: https://github.com/BtbN/FFmpeg-Builds
- Ứng dụng gọi FFmpeg/FFprobe như tiến trình độc lập; việc tải FFmpeg do người dùng hoặc script `Setup-FFmpeg.bat` thực hiện.
- Bản build FFmpeg không được sửa đổi; khi phân phối kèm, bạn có nghĩa vụ tuân thủ giấy phép GPL của bản build đó (kèm thông báo giấy phép và lời đề nghị cung cấp mã nguồn tương ứng).

## 3. PyInstaller
- Dùng để đóng gói bản portable (chỉ khi build, không nằm trong mã nguồn chạy).
- Giấy phép: GPL v2 kèm ngoại lệ cho phép phân phối sản phẩm đóng gói không bị ràng buộc bởi GPL.
- Trang chủ: https://pyinstaller.org

## 4. Icon
- `assets/app.ico` và các biểu tượng SVG trong `assets/` được tạo riêng cho dự án này bằng mã nguồn của ứng dụng; không lấy từ bên thứ ba.

## 5. Cảm hứng
- Ý tưởng tính năng tham khảo từ **Random Video Mixer**, ứng dụng trước đây của repository này (https://github.com/harryhat1/vidmix-studio/releases/tag/v1.3.0). VidMix Studio không sao chép mã nguồn của dự án đó.

## 6. Thư viện chuẩn Python
- Python 3.12 (PSF License) — chỉ cần khi chạy từ mã nguồn; bản portable đóng gói kèm runtime Python theo cơ chế của PyInstaller.

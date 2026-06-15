# Merge Auto

Ghép file video + audio tách rời bằng giao diện web chạy local.

## Yêu cầu
- Python 3.8+
- ffmpeg (có trong PATH)

## Chạy
```bash
python3 app.py
```
Trình duyệt tự mở tại `http://127.0.0.1:7341`

## Cách dùng
1. Nhập đường dẫn thư mục **đầu vào** (chứa video + audio cùng tên)
2. Nhập đường dẫn thư mục **đầu ra**
3. Nhấn **Quét file** → xem danh sách cặp được ghép
4. Nhấn **Bắt đầu ghép** → theo dõi tiến trình từng file

## Quy tắc ghép
- File khớp theo **tên trước dấu chấm** (stem):
  `clip01.mp4` + `clip01.wav` → `clip01_merged.mp4`
- Video: mp4, mkv, avi, mov, webm, m4v, flv, wmv, ts, mts
- Audio: mp3, wav, aac, m4a, flac, ogg, opus, ac3, eac3

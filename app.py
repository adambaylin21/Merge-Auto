#!/usr/bin/env python3
"""
Merge Auto — local HTTP server for merging video + audio files via ffmpeg.
No third-party Python dependencies required.
"""

import http.server
import json
import os
import re
import subprocess
import threading
import urllib.parse
import webbrowser
from pathlib import Path

PORT = 7341

VIDEO_EXT = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".flv", ".wmv", ".ts", ".mts"}
AUDIO_EXT = {".mp3", ".wav", ".aac", ".m4a", ".flac", ".ogg", ".opus", ".ac3", ".eac3"}

# ── active merge jobs ──────────────────────────────────────────────────────────
_job_lock  = threading.Lock()
_job_lines = []
_job_done  = False
_job_abort = False


def browse_dir(path: str):
    """Return info about a directory for the folder-picker UI."""
    p = Path(path).expanduser().resolve()
    if not p.exists():
        # Fall back to home if the requested path doesn't exist
        p = Path.home()

    dirs = []
    try:
        for child in sorted(p.iterdir(), key=lambda x: x.name.lower()):
            if child.is_dir() and not child.name.startswith("."):
                dirs.append(child.name)
    except PermissionError:
        pass

    # Build breadcrumb parts: each part has a label and the full path to navigate to
    parts = [{"label": p.parts[0] if p.parts else "/", "path": str(Path(p.parts[0]))}]
    acc = Path(p.parts[0])
    for part in p.parts[1:]:
        acc = acc / part
        parts.append({"label": part, "path": str(acc)})

    return {
        "path":   str(p),
        "parent": str(p.parent) if p.parent != p else None,
        "dirs":   dirs,
        "crumbs": parts,
    }


def scan_folder(folder: str):
    """Return list of {stem, video, audio, video_ext} dicts for matched pairs."""
    p = Path(folder)
    if not p.is_dir():
        return None, f"Folder not found: {folder}"

    videos, audios = {}, {}
    for f in p.iterdir():
        if not f.is_file():
            continue
        stem = f.stem
        ext  = f.suffix.lower()
        if ext in VIDEO_EXT:
            videos[stem] = f
        elif ext in AUDIO_EXT:
            audios[stem] = f

    pairs = []
    for stem, vf in sorted(videos.items()):
        if stem in audios:
            pairs.append({
                "stem":      stem,
                "video":     str(vf),
                "audio":     str(audios[stem]),
                "video_ext": vf.suffix.lower(),
            })
    return pairs, None


def run_merge(pairs, out_dir: str):
    """Run ffmpeg on every pair, push SSE lines into _job_lines."""
    global _job_done, _job_abort, _job_lines
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    total = len(pairs)

    def emit(data: dict):
        with _job_lock:
            _job_lines.append(f"data: {json.dumps(data)}\n\n")

    for idx, pair in enumerate(pairs):
        if _job_abort:
            emit({"type": "abort", "msg": "Merge aborted by user."})
            break

        stem      = pair["stem"]
        video_ext = pair["video_ext"]
        out_file  = out / f"{stem}_merged{video_ext}"

        emit({
            "type":    "start",
            "index":   idx,
            "total":   total,
            "stem":    stem,
            "outfile": str(out_file),
        })

        cmd = [
            "ffmpeg", "-y",
            "-i", pair["video"],
            "-i", pair["audio"],
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-c:v", "copy",
            "-c:a", "aac",
            "-b:a", "192k",
            "-movflags", "+faststart",
            str(out_file),
        ]

        try:
            proc = subprocess.Popen(
                cmd,
                stderr=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                text=True,
                errors="replace",
            )
            duration_s = None
            time_re    = re.compile(r"time=(\d+):(\d+):([\d.]+)")
            dur_re     = re.compile(r"Duration:\s*(\d+):(\d+):([\d.]+)")

            for line in proc.stderr:
                line = line.strip()
                if not duration_s:
                    m = dur_re.search(line)
                    if m:
                        h, mn, s = m.groups()
                        duration_s = int(h) * 3600 + int(mn) * 60 + float(s)

                m = time_re.search(line)
                if m and duration_s:
                    h, mn, s = m.groups()
                    cur = int(h) * 3600 + int(mn) * 60 + float(s)
                    pct = min(100, round(cur / duration_s * 100, 1))
                    emit({"type": "progress", "index": idx, "pct": pct, "stem": stem})

            proc.wait()
            if proc.returncode == 0:
                size_mb = round(out_file.stat().st_size / 1_048_576, 2)
                emit({"type": "done", "index": idx, "stem": stem, "size_mb": size_mb})
            else:
                emit({"type": "error", "index": idx, "stem": stem,
                      "msg": f"ffmpeg exited with code {proc.returncode}"})
        except Exception as exc:
            emit({"type": "error", "index": idx, "stem": stem, "msg": str(exc)})

    emit({"type": "finished", "total": total})
    with _job_lock:
        _job_done = True


# ── HTML (served from file) ────────────────────────────────────────────────────
HTML_PATH = Path(__file__).parent / "index.html"


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass  # suppress console noise

    def send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def send_html(self):
        body = HTML_PATH.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(length)) if length else {}

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path   = parsed.path
        qs     = urllib.parse.parse_qs(parsed.query)

        if path == "/":
            self.send_html()

        elif path == "/api/browse":
            req_path = qs.get("path", [str(Path.home())])[0]
            self.send_json(browse_dir(req_path))

        elif path == "/api/merge-stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()

            sent = 0
            import time
            while True:
                with _job_lock:
                    new  = _job_lines[sent:]
                    done = _job_done
                sent += len(new)
                for chunk in new:
                    try:
                        self.wfile.write(chunk.encode())
                        self.wfile.flush()
                    except Exception:
                        return
                if done and not new:
                    break
                time.sleep(0.05)

        else:
            self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        global _job_lines, _job_done, _job_abort

        parsed = urllib.parse.urlparse(self.path)
        path   = parsed.path
        body   = self.read_body()

        if path == "/api/scan":
            folder = body.get("folder", "").strip()
            pairs, err = scan_folder(folder)
            if err:
                self.send_json({"error": err}, 400)
            else:
                self.send_json({"pairs": pairs})

        elif path == "/api/merge":
            pairs   = body.get("pairs", [])
            out_dir = body.get("out_dir", "").strip()
            if not pairs or not out_dir:
                self.send_json({"error": "pairs and out_dir required"}, 400)
                return
            with _job_lock:
                _job_lines.clear()
                _job_done  = False
                _job_abort = False
            t = threading.Thread(target=run_merge, args=(pairs, out_dir), daemon=True)
            t.start()
            self.send_json({"ok": True})

        elif path == "/api/abort":
            with _job_lock:
                _job_abort = True
            self.send_json({"ok": True})

        else:
            self.send_json({"error": "not found"}, 404)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


def main():
    server = http.server.HTTPServer(("127.0.0.1", PORT), Handler)
    url    = f"http://127.0.0.1:{PORT}"
    print(f"\n  Merge Auto đang chạy tại  {url}")
    print("  Nhấn Ctrl+C để dừng.\n")
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n  Server đã dừng.")


if __name__ == "__main__":
    main()

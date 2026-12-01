# android/app/src/main/python/ytdlp_bridge.py

import yt_dlp
import json
import glob
import os
import tempfile
import threading
from contextlib import ExitStack
from yt_dlp.utils import DownloadCancelled


def get_backend_info() -> str:
    """Report packaged native support without making any network requests."""
    result = {"yt_dlp": yt_dlp.version.__version__}
    try:
        import curl_cffi
        from yt_dlp.networking import _curlcffi  # Verify yt-dlp can use it too.
        result["curl_cffi"] = curl_cffi.__version__
    except Exception as error:
        result["curl_cffi_error"] = str(error)
    return json.dumps(result)

# ─── Task-scoped download state ──────────────────────────────────────────────
_progress_by_task = {}
_cancel_events = {}
_task_files = {}
_task_lock = threading.Lock()


def _new_progress():
    return {
        "status": "idle",
        "percent": 0.0,
        "speed": "",
        "eta": "",
        "filename": "",
        "error": "",
    }


def _set_task_progress(task_id: str, progress):
    with _task_lock:
        _progress_by_task[task_id] = progress


def _update_task_progress(task_id: str, **updates):
    with _task_lock:
        progress = _progress_by_task.setdefault(task_id, _new_progress())
        progress.update(updates)


def _task_progress_snapshot(task_id: str):
    with _task_lock:
        return dict(_progress_by_task.get(task_id, _new_progress()))


def _cancel_event_for(task_id: str):
    with _task_lock:
        event = _cancel_events.get(task_id)
        if event is None:
            event = threading.Event()
            _cancel_events[task_id] = event
        _task_files.setdefault(task_id, set())
        return event


def cancel_download(task_id: str) -> bool:
    if not task_id:
        return False
    _cancel_event_for(task_id).set()
    return True


def _record_task_file(task_id: str, filename: str):
    if not filename:
        return
    with _task_lock:
        _task_files.setdefault(task_id, set()).add(filename)


def _cleanup_partial_files(task_id: str):
    with _task_lock:
        filenames = tuple(_task_files.get(task_id, ()))

    candidates = set()
    for filename in filenames:
        if filename.endswith((".part", ".ytdl")):
            candidates.add(filename)
        candidates.add(f"{filename}.part")
        candidates.add(f"{filename}.ytdl")
        candidates.update(glob.glob(f"{glob.escape(filename)}.part*"))

    for candidate in candidates:
        try:
            if os.path.isfile(candidate):
                os.remove(candidate)
        except OSError:
            pass


def _clear_task_tracking(task_id: str):
    with _task_lock:
        _cancel_events.pop(task_id, None)
        _task_files.pop(task_id, None)
        _progress_by_task.pop(task_id, None)


def get_progress(task_id: str):
    return json.dumps(_task_progress_snapshot(task_id))


def reset_progress(task_id: str):
    _set_task_progress(task_id, _new_progress())


# ─── JSON helper ─────────────────────────────────────────────────────────────
def _safe_json(obj):
    if isinstance(obj, dict):
        return {k: _safe_json(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_safe_json(i) for i in obj]
    if isinstance(obj, (str, int, float, bool)) or obj is None:
        return obj
    return str(obj)


# ─── Analyze ─────────────────────────────────────────────────────────────────
def _metadata_options(*, lazy_playlist=False, noplaylist=False):
    return {
        "quiet": True,
        "no_warnings": False,
        # Propagate extractor failures instead of replacing them with None.
        "ignoreerrors": False,
        "extract_flat": "in_playlist",
        "lazy_playlist": lazy_playlist,
        "noplaylist": noplaylist,
        "socket_timeout": 20,
        "retries": 1,
        "extractor_retries": 1,
    }


def analyze(url: str) -> str:
    try:
        # A watch URL with a list parameter is still a single video. Explicit
        # playlist URLs remain playlists. Do not fetch every playlist page just
        # to show its title; the picker loads entries when it is opened.
        opts = _metadata_options(lazy_playlist=True, noplaylist=True)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if info is None:
                raise ValueError("Extractor returned no metadata")

            if info.get("_type") in ("playlist", "multi_video"):
                result = {
                    "success": True,
                    "_type": "playlist",
                    "title": info.get("title", "Playlist"),
                    "thumbnail": (info.get("thumbnails") or [{}])[-1].get("url"),
                    "playlist_count": info.get("playlist_count") or info.get("n_entries"),
                    "skipped_count": 0,
                    "formats": [],
                }
                return json.dumps(_safe_json(result))

            # extract_flat=in_playlist already fully extracts standalone videos.
            # Reuse this result (and its cookies), rather than requesting twice.
            formats = []
            for f in (info.get("formats") or []):
                formats.append({
                    "format_id":       f.get("format_id", ""),
                    "ext":             f.get("ext", ""),
                    "resolution":      f.get("resolution") or f.get("format_note", ""),
                    "format_note":     f.get("format_note", ""),
                    "filesize":        f.get("filesize"),
                    "filesize_approx": f.get("filesize_approx"),
                    "vcodec":          f.get("vcodec", ""),
                    "acodec":          f.get("acodec", ""),
                    "fps":             f.get("fps"),
                    "tbr":             f.get("tbr"),
                    "abr":             f.get("abr"),
                    "height":          f.get("height"),
                    "width":           f.get("width"),
                })

            result = {
                "id":            info.get("id", ""),
                "title":         info.get("title", ""),
                "duration":      info.get("duration", 0),
                "thumbnail":     info.get("thumbnail", ""),
                "uploader":      info.get("uploader", ""),
                "formats":       formats,
                "skipped_count": 0,
            }
            return json.dumps(_safe_json(result))

    except Exception as e:
        return json.dumps({"error": str(e)})


# ─── Download ─────────────────────────────────────────────────────────────────
def _make_progress_hook(task_id: str, cancel_event):
    def hook(d):
        if cancel_event.is_set():
            raise DownloadCancelled("Download cancelled by user")

        status = d.get("status", "")
        filename = d.get("filename", "")
        _record_task_file(task_id, filename)

        if status == "downloading":
            downloaded = d.get("downloaded_bytes", 0) or 0
            total      = d.get("total_bytes") or d.get("total_bytes_estimate") or 1
            percent    = round(downloaded / total * 100, 1) if total else 0.0

            _set_task_progress(task_id, {
                "status":   "downloading",
                "percent":  percent,
                "speed":    d.get("_speed_str", "").strip(),
                "eta":      d.get("_eta_str", "").strip(),
                "filename": filename,
                "error":    "",
            })

        elif status == "finished":
            filename = d.get("filename", "")
            print(f"[YTDLP_BRIDGE] hook: finished → filename={filename}")
            _update_task_progress(
                task_id,
                status="finished",
                percent=100.0,
                filename=filename,
            )

        elif status == "error":
            error = str(d.get("error", "Unknown error"))
            _update_task_progress(task_id, status="error", error=error)
            print(f"[YTDLP_BRIDGE] hook: error → {error}")

    return hook


def _make_postprocessor_hook(task_id: str, cancel_event):
    def hook(d):
        _record_task_file(
            task_id,
            d.get("filepath", "") or (d.get("info_dict") or {}).get("filepath", ""),
        )
        if cancel_event.is_set():
            raise DownloadCancelled("Download cancelled by user")

    return hook


_playlist_file_locks = [threading.Lock() for _ in range(64)]


def download(task_id: str, url: str, format_id: str, output_path: str = "",
             playlist_entry: bool = False, existing_file_validator=None) -> str:
    print(f"[YTDLP_BRIDGE] download() called")
    print(f"[YTDLP_BRIDGE]   url       = {url}")
    print(f"[YTDLP_BRIDGE]   format_id = {format_id}")
    print(f"[YTDLP_BRIDGE]   output_path = {output_path}")

    reset_progress(task_id)
    cancel_event = _cancel_event_for(task_id)

    if not output_path:
        output_path = os.environ["HOME"]
        print(f"[YTDLP_BRIDGE]   output_path fallback to HOME = {output_path}")

    # Đảm bảo thư mục tồn tại
    os.makedirs(output_path, exist_ok=True)
    print(f"[YTDLP_BRIDGE]   output_path exists: {os.path.isdir(output_path)}")

    actual_format = format_id
    is_extract_audio = format_id in ("__extract_m4a__", "__extract_mp3__", "__extract_audio__")

    if is_extract_audio:
        actual_format = "bestvideo+bestaudio/best"
        print(f"[YTDLP_BRIDGE]   extract_audio mode → actual_format = {actual_format}")

    outtmpl = "%(title)s.%(ext)s"
    print(f"[YTDLP_BRIDGE]   outtmpl = {outtmpl}")

    skipped_videos = []

    ydl_opts = {
        "format":              actual_format,
        "outtmpl":             outtmpl,
        "quiet":               False,   # ← bật để thấy log yt-dlp trong console
        "no_warnings":         False,   # ← bật để thấy warnings
        "merge_output_format": "mp4",
        "progress_hooks":      [_make_progress_hook(task_id, cancel_event)],
        "postprocessor_hooks": [_make_postprocessor_hook(task_id, cancel_event)],
        "ignoreerrors":        not playlist_entry,
        "noplaylist":          True,  # A watch URL must not download its whole list.
        "paths":               {"home": output_path},
        # verbose log
        "verbose":             True,
    }
    try:
        if cancel_event.is_set():
            raise DownloadCancelled("Download cancelled by user")

        with ExitStack() as resources:
            staging_dir = None
            if existing_file_validator is not None and not is_extract_audio:
                staging_dir = resources.enter_context(
                    tempfile.TemporaryDirectory(prefix=".ytdlp-", dir=output_path)
                )
                ydl_opts["paths"] = {"home": staging_dir}

            ydl = resources.enter_context(yt_dlp.YoutubeDL(ydl_opts))
            if playlist_entry and "+" in actual_format and "/" in actual_format:
                from yt_dlp.postprocessor.ffmpeg import FFmpegMergerPP
                if not FFmpegMergerPP(ydl).available:
                    # Keep the preset's single-file alternative when merging is unavailable.
                    fallback_format = actual_format.rsplit("/", 1)[1]
                    ydl.format_selector = ydl.build_format_selector(fallback_format)
            if not playlist_entry:
                def patched_report_error(message, *args, **kwargs):
                    print(f"[YTDLP_BRIDGE]   report_error: {message}")
                    skipped_videos.append({"error": str(message)})
                ydl.report_error = patched_report_error

            skipped_path = None
            locked_target = None

            def check_playlist_file(info, *, incomplete):
                nonlocal locked_target, skipped_path
                if incomplete or locked_target is not None:
                    return None
                filename = ydl.prepare_filename(info)
                if not filename:
                    return None
                locked_target = os.path.join(os.path.realpath(output_path), os.path.basename(filename))
                if is_extract_audio:
                    locked_target = os.path.splitext(locked_target)[0] + ".m4a"
                resources.enter_context(_playlist_file_locks[hash(locked_target) % len(_playlist_file_locks)])
                if cancel_event.is_set():
                    raise DownloadCancelled("Download cancelled by user")

                duration = info.get("duration")
                if (staging_dir and duration and duration > 0
                        and os.path.isfile(locked_target) and not os.path.islink(locked_target)
                        and existing_file_validator.matches(
                            locked_target, float(duration),
                            info.get("vcodec") not in (None, "none"),
                            info.get("acodec") not in (None, "none"),
                        )):
                    skipped_path = locked_target
                    return "File đã có và đọc được"
                return None

            if playlist_entry:
                ydl.params["match_filter"] = check_playlist_file

            print(f"[YTDLP_BRIDGE] Starting extract_info (download=True)...")
            info = ydl.extract_info(url, download=True)

            if cancel_event.is_set():
                raise DownloadCancelled("Download cancelled by user")

            if skipped_path:
                return json.dumps({"success": True, "already_exists": True, "path": skipped_path})

            if info is None:
                print(f"[YTDLP_BRIDGE] extract_info returned None!")
                return json.dumps({"success": False, "error": "Không tải được"})

            print(f"[YTDLP_BRIDGE] extract_info done. _type={info.get('_type')}, title={info.get('title')}")

            if info.get("_type") == "playlist":
                entries = [e for e in (info.get("entries") or []) if e]
                print(f"[YTDLP_BRIDGE] Playlist: {len(entries)} downloaded, {len(skipped_videos)} skipped")
                return json.dumps({
                    "success":      True,
                    "title":        info.get("title", ""),
                    "downloaded":   len(entries),
                    "skipped":      len(skipped_videos),
                    "skipped_list": skipped_videos,
                    "path":         output_path,
                })

            if playlist_entry:
                # The processed filepath reflects merging and the final move.
                for requested in info.get("requested_downloads") or []:
                    filename = requested.get("filepath")
                    if filename and os.path.isfile(filename) and os.path.getsize(filename) > 0:
                        if staging_dir:
                            target = os.path.join(output_path, os.path.basename(filename))
                            os.replace(filename, target)
                            filename = target
                        return json.dumps({"success": True, "path": filename})
                return json.dumps({"success": False, "error": "Không tìm thấy file tải hoàn chỉnh"})

            # Single video
            raw_filename = ydl.prepare_filename(info)
            print(f"[YTDLP_BRIDGE] prepare_filename → {raw_filename}")

            # Fix: prepare_filename() không account cho merge_output_format
            # File thực tế luôn là .mp4 sau khi merge
            merge_fmt = ydl_opts.get("merge_output_format", "")
            filename = raw_filename

            if merge_fmt:
                base, old_ext = os.path.splitext(raw_filename)
                merged_filename = base + "." + merge_fmt
                if os.path.isfile(merged_filename):
                    filename = merged_filename

            # Fallback sang progress hook
            progress = _task_progress_snapshot(task_id)
            if not os.path.isfile(filename) and progress.get("filename") and os.path.isfile(progress["filename"]):
                filename = progress["filename"]

            # Fallback lấy file từ info nếu yt-dlp trả về
            if not os.path.isfile(filename) and "requested_downloads" in info:
                for req in info["requested_downloads"]:
                    if req.get("filepath") and os.path.isfile(req["filepath"]):
                        filename = req["filepath"]
                        break

            # Kiểm tra file có thực sự tồn tại không
            file_exists = os.path.isfile(filename)
            print(f"[YTDLP_BRIDGE] File exists on disk: {file_exists} → {filename}")

            if not file_exists:
                try:
                    files_in_dir = os.listdir(output_path)
                    print(f"[YTDLP_BRIDGE] Files in output dir: {files_in_dir}")
                except Exception as e:
                    print(f"[YTDLP_BRIDGE] Cannot list dir: {e}")
                return json.dumps({
                    "success": False,
                    "error": f"File không tồn tại sau khi tải: có thể do thiếu quyền ghi vào {output_path}"
                })

            result = {
                "success": True,
                "path":    filename,
                "title":   info.get("title", ""),
                "skipped": 0,
            }
            print(f"[YTDLP_BRIDGE] Returning success: {result}")
            return json.dumps(result)

    except DownloadCancelled:
        _update_task_progress(task_id, status="cancelled")
        return json.dumps({"success": False, "cancelled": True})
    except Exception as e:
        if cancel_event.is_set():
            _update_task_progress(task_id, status="cancelled")
            return json.dumps({"success": False, "cancelled": True})
        print(f"[YTDLP_BRIDGE] Exception: {e}")
        import traceback
        traceback.print_exc()
        _update_task_progress(task_id, status="error", error=str(e))
        return json.dumps({"success": False, "error": str(e)})
    finally:
        if cancel_event.is_set():
            _cleanup_partial_files(task_id)
        _clear_task_tracking(task_id)


def get_playlist_entries(url: str) -> str:
    ydl_opts = _metadata_options()
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if info is None:
                return json.dumps({"success": False, "error": "Không lấy được thông tin"})

            entries = []
            for e in (info.get("entries") or []):
                if not e or not any(e.get(key) for key in ("id", "title", "availability", "url", "webpage_url")):
                    continue
                video_id = e.get("id") or ""
                video_url = e.get("url") or e.get("webpage_url")
                if not video_url and video_id:
                    video_url = f"https://www.youtube.com/watch?v={video_id}"
                entries.append({
                    "id":        video_id,
                    "title":     e.get("title") or video_id or "Video không khả dụng",
                    "thumbnail": e.get("thumbnail") or (e.get("thumbnails", [{}])[-1].get("url") if e.get("thumbnails") else None),
                    "duration":  e.get("duration"),
                    "url":       video_url or "",
                    "uploader":  e.get("uploader") or e.get("channel", ""),
                    "availability": (
                        "unavailable"
                        if e.get("is_playable") is False and e.get("availability") in (None, "public", "unlisted")
                        else e.get("availability")
                    ),
                })

            return json.dumps(_safe_json({
                "success": True,
                "title":   info.get("title", "Playlist"),
                "total":   len(entries),
                "entries": entries,
            }))

    except Exception as e:
        return json.dumps({"success": False, "error": str(e)})

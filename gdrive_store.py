"""
gdrive_store.py

Per-user Google Drive storage for AI Technical Classroom Tutor.

Every signed-in user gets an `AI Technical Tutor Videos` folder created inside
their OWN Google Drive (using the non-sensitive `drive.file` scope). Each
generated lesson stores:
  - `<slug>_<run_id>.mp4`   (the rendered lesson video)
  - `<run_id>_lesson.json`  (linked via `appProperties.lesson_file_id` so
                             quizzes and study materials still work across
                             reloads and devices)

Downloaded videos are cached in a per-user subfolder inside the system temp
directory so `st.video(...)` plays smoothly and supports seeking without
re-downloading from Google Drive on every rerun.
"""

import hashlib
import io
import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Callable, Optional

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

APP_FOLDER_NAME = "AI Technical Tutor Videos"
APP_TAG = "ai_technical_tutor"
CHUNK_SIZE = 5 * 1024 * 1024  # 5 MB resumable upload/download chunks

CACHE_ROOT = Path(tempfile.gettempdir()) / "ai_technical_tutor_gdrive_cache"


def _slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return (slug or "video")[:max_len]


def _truncate_utf8(text: str, max_bytes: int = 90) -> str:
    """Google Drive enforces a 124-byte limit on each appProperty key+value pair."""
    encoded = (text or "").encode("utf-8")
    if len(encoded) <= max_bytes:
        return text or ""
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


def _drive_service(creds: Credentials):
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _format_http_error(exc: HttpError, action: str) -> RuntimeError:
    status = getattr(getattr(exc, "resp", None), "status", None)
    if status == 403 and "accessNotConfigured" in str(exc):
        return RuntimeError(
            "Google Drive API is not enabled for this Google Cloud project yet. "
            "Enable 'Google Drive API' in Google Cloud Console and try again."
        )
    if status == 401:
        return RuntimeError("Your Google session expired. Please sign out and sign in again.")
    return RuntimeError(f"Google Drive error while {action}: {exc}")


def user_cache_dir(user_email: str) -> Path:
    digest = hashlib.sha256((user_email or "anon").strip().lower().encode("utf-8")).hexdigest()[:16]
    path = CACHE_ROOT / digest
    path.mkdir(parents=True, exist_ok=True)
    return path


def clear_user_cache(user_email: str) -> None:
    """Deletes locally cached Drive videos for this user (called on sign-out)."""
    digest = hashlib.sha256((user_email or "anon").strip().lower().encode("utf-8")).hexdigest()[:16]
    path = CACHE_ROOT / digest
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)


def get_or_create_folder(creds: Credentials, folder_name: str = APP_FOLDER_NAME) -> str:
    """Returns the Drive folder ID for `folder_name`, creating it if missing."""
    service = _drive_service(creds)
    try:
        query = (
            f"name = '{folder_name}' "
            "and mimeType = 'application/vnd.google-apps.folder' "
            "and trashed = false"
        )
        resp = service.files().list(
            q=query,
            spaces="drive",
            fields="files(id, name)",
            pageSize=1,
        ).execute()
        files = resp.get("files", [])
        if files:
            return files[0]["id"]

        created = service.files().create(
            body={
                "name": folder_name,
                "mimeType": "application/vnd.google-apps.folder",
                "appProperties": {"app": APP_TAG, "kind": "folder"},
            },
            fields="id",
        ).execute()
        return created["id"]
    except HttpError as exc:
        raise _format_http_error(exc, "accessing your Google Drive folder") from exc


def upload_lesson_to_drive(
    creds: Credentials,
    folder_id: str,
    run_id: str,
    topic: str,
    video_path: Path,
    lesson_path: Optional[Path] = None,
    progress_callback: Optional[Callable[[float], None]] = None,
) -> dict:
    """Uploads `lesson.json` (if present) and `final_lesson.mp4` into the
    user's Google Drive folder. Returns the video metadata record matching
    `list_videos()`."""
    service = _drive_service(creds)
    lesson_file_id = ""

    try:
        if lesson_path is not None and Path(lesson_path).exists():
            lesson_meta = {
                "name": f"{run_id}_lesson.json",
                "parents": [folder_id],
                "appProperties": {
                    "app": APP_TAG,
                    "kind": "lesson",
                    "run_id": _truncate_utf8(run_id, 90),
                },
            }
            lesson_media = MediaFileUpload(str(lesson_path), mimetype="application/json", resumable=False)
            uploaded_lesson = service.files().create(
                body=lesson_meta,
                media_body=lesson_media,
                fields="id",
            ).execute()
            lesson_file_id = uploaded_lesson["id"]

        video_meta = {
            "name": f"{_slugify(topic)}_{run_id}.mp4",
            "description": topic,
            "parents": [folder_id],
            "appProperties": {
                "app": APP_TAG,
                "kind": "video",
                "run_id": _truncate_utf8(run_id, 90),
                "topic": _truncate_utf8(topic, 90),
                "lesson_file_id": lesson_file_id,
            },
        }
        video_media = MediaFileUpload(
            str(video_path),
            mimetype="video/mp4",
            chunksize=CHUNK_SIZE,
            resumable=True,
        )
        request = service.files().create(
            body=video_meta,
            media_body=video_media,
            fields="id, name, description, createdTime, size, webViewLink, appProperties",
        )
        response = None
        while response is None:
            status, response = request.next_chunk()
            if status and progress_callback:
                progress_callback(status.progress())

        if progress_callback:
            progress_callback(1.0)

        return _normalize_video_item(response)
    except HttpError as exc:
        raise _format_http_error(exc, "uploading the video to your Google Drive") from exc


def _normalize_video_item(item: dict) -> dict:
    props = item.get("appProperties") or {}
    name = item.get("name", "video.mp4")
    fallback_topic = Path(name).stem.replace("-", " ").replace("_", " ")
    topic = (item.get("description") or "").strip() or props.get("topic") or fallback_topic
    return {
        "id": item["id"],
        "run_id": props.get("run_id") or item["id"],
        "name": name,
        "topic": topic,
        "created_time": item.get("createdTime", ""),
        "size": int(item.get("size") or 0),
        "web_view_link": item.get("webViewLink") or f"https://drive.google.com/file/d/{item['id']}/view",
        "lesson_file_id": props.get("lesson_file_id") or "",
    }


def list_videos(creds: Credentials, folder_id: Optional[str] = None) -> list[dict]:
    """Lists all lesson videos stored by this app in the user's Google Drive,
    newest first."""
    service = _drive_service(creds)
    try:
        clauses = [
            f"appProperties has {{ key='app' and value='{APP_TAG}' }}",
            "appProperties has { key='kind' and value='video' }",
            "trashed = false",
        ]
        if folder_id:
            clauses.append(f"'{folder_id}' in parents")

        items = []
        page_token = None
        while True:
            resp = service.files().list(
                q=" and ".join(clauses),
                spaces="drive",
                orderBy="createdTime desc",
                pageSize=100,
                pageToken=page_token,
                fields="nextPageToken, files(id, name, description, createdTime, size, webViewLink, appProperties)",
            ).execute()
            items.extend(_normalize_video_item(f) for f in resp.get("files", []))
            page_token = resp.get("nextPageToken")
            if not page_token:
                break
        return items
    except HttpError as exc:
        raise _format_http_error(exc, "listing videos from your Google Drive") from exc


def download_video_to_cache(creds: Credentials, file_id: str, user_email: str) -> Path:
    """Downloads a video from the user's Google Drive to their local temp cache
    (or returns the cached path immediately if already downloaded)."""
    cache_path = user_cache_dir(user_email) / f"{file_id}.mp4"
    if cache_path.exists() and cache_path.stat().st_size > 0:
        return cache_path

    tmp_path = cache_path.with_suffix(".mp4.part")
    service = _drive_service(creds)
    try:
        request = service.files().get_media(fileId=file_id)
        with open(tmp_path, "wb") as fh:
            downloader = MediaIoBaseDownload(fh, request, chunksize=CHUNK_SIZE)
            done = False
            while not done:
                _, done = downloader.next_chunk()
        tmp_path.replace(cache_path)
        return cache_path
    except HttpError as exc:
        tmp_path.unlink(missing_ok=True)
        raise _format_http_error(exc, "downloading the video from your Google Drive") from exc


def load_lesson_json(creds: Credentials, lesson_file_id: str) -> Optional[dict]:
    """Downloads and parses the paired `lesson.json` from the user's Drive."""
    if not lesson_file_id:
        return None
    service = _drive_service(creds)
    try:
        request = service.files().get_media(fileId=lesson_file_id)
        buf = io.BytesIO()
        downloader = MediaIoBaseDownload(buf, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        buf.seek(0)
        return json.loads(buf.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - treat missing/unreadable lesson as unavailable
        return None


def delete_video(creds: Credentials, video_item: dict, user_email: str) -> None:
    """Moves the video (and its paired `lesson.json`) to Google Drive Trash
    so accidental deletes stay recoverable, and removes its local cache copy."""
    service = _drive_service(creds)
    try:
        service.files().update(fileId=video_item["id"], body={"trashed": True}).execute()
        lesson_file_id = video_item.get("lesson_file_id")
        if lesson_file_id:
            try:
                service.files().update(fileId=lesson_file_id, body={"trashed": True}).execute()
            except HttpError:
                pass
    except HttpError as exc:
        raise _format_http_error(exc, "deleting the video from your Google Drive") from exc
    finally:
        cache_path = user_cache_dir(user_email) / f"{video_item['id']}.mp4"
        cache_path.unlink(missing_ok=True)


def build_videos_zip(creds: Credentials, videos: list[dict], user_email: str) -> bytes:
    """Downloads any uncached videos from the user's Drive and bundles them
    into an in-memory ZIP archive (oldest -> newest numbering)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as zf:
        for i, video in enumerate(reversed(videos), start=1):
            local_path = download_video_to_cache(creds, video["id"], user_email)
            arcname = f"{i:02d}_{_slugify(video['topic'])}.mp4"
            zf.write(local_path, arcname=arcname)
    buffer.seek(0)
    return buffer.getvalue()

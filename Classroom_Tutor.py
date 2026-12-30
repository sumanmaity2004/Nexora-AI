"""
Classroom_Tutor.py

Streamlit front-end for the AI Technical Classroom Tutor.

- Paste a Groq API key and click Connect in the sidebar before generating
  anything -- the key is verified with a free metadata call and kept only
  in memory for this session (never written to disk). If GROQ_API_KEY is
  already set in .env, that's used as a fallback until you connect a
  pasted key, which always takes priority once set.
- Break a broad topic into subtopics/chapters, then generate a video for
  just one chapter instead of one giant video for the whole topic.
- On-screen text (titles, code, diagrams, etc.) always stays in English;
  narration can be spoken in any supported language (Hindi and others)
  while the visuals stay readable with the built-in Latin/Cyrillic fonts.
- Every generation is rendered in a temporary directory and uploaded
  straight to the signed-in user's own Google Drive (inside an
  `AI Technical Tutor Videos` folder), along with its `lesson.json` so
  quizzes and study materials persist across reloads and devices.
- Earlier videos stay listed/watchable in the sidebar WHILE a new video
  is rendering; full Drive controls return when generation finishes.
- The video list, player, Drive link, download and delete controls live
  in the SIDEBAR. The main page shows no video preview; it shows a quiz
  and study materials tied to whichever video is selected in the sidebar.
- YouTube-style keyboard shortcuts work on the sidebar video player
  (Space/K, J/L, arrows, M, F, 0-9, Shift+,/. for speed, etc.).

Run with:
    streamlit run Classroom_Tutor.py

Place this file in the same folder as composer.py / voice.py / document_tools.py
(the project root) so the existing imports resolve.
"""

import html
import json
import os
import random
import re
import shutil
import tempfile
import time
import traceback
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from agents.lesson_agent import (
    generate_lesson, generate_subtopics, generate_subtopics_from_document, generate_quiz,
    set_api_key, get_active_api_key, test_api_key,
)
from agents.youtube_agent import generate_study_pack, flowchart_to_dot, notes_to_markdown
from document_tools import extract_document_text
from google_auth import require_google_login, get_credentials, render_account_sidebar
from ui_theme import apply_theme, render_hero, render_feature_cards
import gdrive_store
import composer
import voice as voice_module


st.set_page_config(
    page_title="Nexora AI — Classroom Tutor",
    page_icon="🎓",
    layout="centered",
)

apply_theme()

# Public privacy policy page (no sign-in required) for Google OAuth Branding.
if st.query_params.get("page") == "privacy":
    _privacy_path = Path(__file__).with_name("PRIVACY.md")
    if _privacy_path.exists():
        st.markdown(_privacy_path.read_text(encoding="utf-8"))
    else:
        st.title("Privacy Policy")
        st.write(
            "This app uses Google Sign-In and the drive.file scope solely to save "
            "and manage lesson videos you create inside your own Google Drive."
        )
    st.stop()

current_user = require_google_login()
google_creds = get_credentials()
user_email = current_user["email"]


# ---------------------------------------------------------------------------
# YouTube-style keyboard shortcuts for the video player
# ---------------------------------------------------------------------------
# st.video has no keyboard support of its own, so we inject a small
# listener into the parent page (Streamlit's component iframe is
# same-origin, so it can reach the real document).
#
#   Space / K        play / pause
#   J / L            back / forward 10s
#   Left / Right     back / forward 5s
#   Up / Down        volume +/- 5%
#   M                mute
#   F                fullscreen
#   0-9              jump to 0%-90% of the video
#   Home / End       start / end
#   Shift+, / Shift+.  slower / faster playback
#   , / .            previous / next frame (while paused)
#
# Shortcuts are ignored while typing in text boxes / dropdowns, and quiz
# radio buttons keep their own Space/arrow behavior while focused. Buttons
# are blurred after a click so Space doesn't re-click a sidebar button.

def inject_youtube_shortcuts(autoplay_next: bool = True):
    script = """
        <script>
        (function () {
          const win = window.parent, doc = win.document;

          // clean up everything from the previous rerun
          if (win.__ytCleanup) win.__ytCleanup();

          let lastVideo = null;
          const onPlay = e => { if (e.target.tagName === "VIDEO") lastVideo = e.target; };
          const onClick = e => {
            if (e.target.tagName === "VIDEO") lastVideo = e.target;
            const b = e.target.closest && e.target.closest("button");
            if (b) setTimeout(() => b.blur(), 0);   // so Space doesn't re-click sidebar buttons
          };

          const activeVideo = () => {
            const vids = Array.from(doc.querySelectorAll("video"));
            return vids.find(v => !v.paused) || (lastVideo && doc.contains(lastVideo) ? lastVideo : vids[0]);
          };

          const speeds = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2];

          // ---- autoplay next video -------------------------------------
          const AUTONEXT = __AUTONEXT__;
          let pollId = null;

          const selectButtons = () =>
            Array.from(doc.querySelectorAll('[class*="st-key-select_"] button'));

          // After the sidebar button is clicked Streamlit reruns and swaps the
          // video; wait for the new one to appear, then start it.
          const startAutoplayPoll = () => {
            if (pollId) clearInterval(pollId);
            let tries = 0;
            pollId = setInterval(() => {
              tries++;
              const v = doc.querySelector("video");
              if (v && v.src && v.src !== win.__ytEndedSrc) {
                clearInterval(pollId); pollId = null;
                win.__ytAutoPlay = false;
                const p = v.play(); if (p && p.catch) p.catch(() => {});
              } else if (tries > 75) {          // give up after ~15s
                clearInterval(pollId); pollId = null;
                win.__ytAutoPlay = false;
              }
            }, 200);
          };

          const onEnded = e => {
            if (!AUTONEXT || !e.target || e.target.tagName !== "VIDEO") return;
            const btns = selectButtons();
            const cur = btns.findIndex(b => /primary/.test(b.getAttribute("data-testid") || ""));
            // Follow the sidebar list exactly as displayed: top -> bottom.
            if (cur >= 0 && cur < btns.length - 1) {
              win.__ytEndedSrc = e.target.src;
              win.__ytAutoPlay = true;
              btns[cur + 1].click();
              startAutoplayPoll();
            }
          };

          const onKey = e => {
            const t = e.target, tag = (t.tagName || "").toLowerCase(), type = (t.type || "").toLowerCase();
            const typing = tag === "textarea" || tag === "select" || t.isContentEditable ||
                           (tag === "input" && !["radio", "checkbox", "button"].includes(type));
            if (typing || e.ctrlKey || e.metaKey || e.altKey) return;

            // keep quiz radio buttons' own Space/arrow behaviour while one is focused
            if (tag === "input" && ["radio", "checkbox"].includes(type) &&
                [" ", "ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) return;

            const v = activeVideo();
            if (!v) return;

            const k = e.key, lk = k.toLowerCase();
            const dur = v.duration || 0;
            let handled = true;

            if (k === " " || lk === "k") v.paused ? v.play() : v.pause();
            else if (lk === "j") v.currentTime = Math.max(0, v.currentTime - 10);
            else if (lk === "l") v.currentTime = Math.min(dur, v.currentTime + 10);
            else if (k === "ArrowLeft") v.currentTime = Math.max(0, v.currentTime - 5);
            else if (k === "ArrowRight") v.currentTime = Math.min(dur, v.currentTime + 5);
            else if (k === "ArrowUp") v.volume = Math.min(1, v.volume + 0.05);
            else if (k === "ArrowDown") v.volume = Math.max(0, v.volume - 0.05);
            else if (lk === "m") v.muted = !v.muted;
            else if (lk === "f") doc.fullscreenElement ? doc.exitFullscreen() : v.requestFullscreen();
            else if (k >= "0" && k <= "9") v.currentTime = dur * (parseInt(k) / 10);
            else if (k === "Home") v.currentTime = 0;
            else if (k === "End") v.currentTime = dur;
            else if (k === "<" || k === ">") {
              let i = speeds.indexOf(v.playbackRate); if (i < 0) i = 3;
              i = k === ">" ? Math.min(speeds.length - 1, i + 1) : Math.max(0, i - 1);
              v.playbackRate = speeds[i];
            }
            else if ((k === "," || k === ".") && v.paused) v.currentTime += (k === "." ? 1 : -1) / 30;
            else handled = false;

            if (handled) e.preventDefault();
          };

          doc.addEventListener("play", onPlay, true);
          doc.addEventListener("click", onClick, true);
          doc.addEventListener("keydown", onKey, true);
          doc.addEventListener("ended", onEnded, true);
          win.__ytCleanup = () => {
            doc.removeEventListener("play", onPlay, true);
            doc.removeEventListener("click", onClick, true);
            doc.removeEventListener("keydown", onKey, true);
            doc.removeEventListener("ended", onEnded, true);
            if (pollId) clearInterval(pollId);
          };

          // if this script was re-injected mid-transition, keep waiting
          if (win.__ytAutoPlay) startAutoplayPoll();
        })();
        </script>
        """.replace("__AUTONEXT__", "true" if autoplay_next else "false")
    components.html(script, height=0)


inject_youtube_shortcuts(st.session_state.get("autoplay_next", True))

# ---------------------------------------------------------------------------
# Stored videos — per-user Google Drive (`AI Technical Tutor Videos` folder)
# ---------------------------------------------------------------------------
# Each signed-in Gmail user stores their own videos and paired lesson.json
# files in their own Google Drive. Locally, rendered scenes live only in a
# temporary folder that is deleted right after the upload succeeds; a copy
# of the final MP4 is cached in a per-user temp directory for smooth playback.

def _slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return (slug or "video")[:max_len]


def ensure_drive_folder(creds) -> str:
    folder_id = st.session_state.get("gdrive_folder_id")
    if folder_id:
        return folder_id
    folder_id = gdrive_store.get_or_create_folder(creds)
    st.session_state["gdrive_folder_id"] = folder_id
    return folder_id


def refresh_drive_videos(creds) -> list:
    folder_id = ensure_drive_folder(creds)
    videos = gdrive_store.list_videos(creds, folder_id=folder_id)
    st.session_state["gdrive_videos"] = videos
    st.session_state["gdrive_videos_loaded"] = True
    st.session_state["gdrive_zip_bytes"] = None
    st.session_state["gdrive_zip_count"] = 0
    return videos


def get_drive_videos(creds) -> list:
    if not st.session_state.get("gdrive_videos_loaded"):
        try:
            return refresh_drive_videos(creds)
        except Exception as exc:  # noqa: BLE001 - keep UI usable if Drive transiently fails
            st.sidebar.error(f"❌ {exc}")
            return []
    return st.session_state.get("gdrive_videos", [])


def make_run_id(topic: str) -> str:
    return f"{int(time.time() * 1000)}_{_slugify(topic)}"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def get_language_options():
    """[(key, display_name), ...] sorted by display name."""
    return voice_module.list_languages()


def run_pipeline(topic: str, language_key: str, language_label: str, gender: str,
                 progress_callback=None, upload_progress_callback=None, source_document: str = None):
    """Generates the lesson + renders the video inside a temporary directory,
    then uploads both `lesson.json` and `final_lesson.mp4` to the signed-in
    user's Google Drive. Returns (lesson, video_item, cached_video_path).

    The temp directory is deleted automatically once the upload completes;
    only a per-user playback cache copy of `final_lesson.mp4` is kept locally.
    """
    resolved_voice = voice_module.resolve_voice(language_key, gender)
    if resolved_voice != voice_module.DEFAULT_VOICE:
        voice_module.DEFAULT_VOICE = resolved_voice  # noqa: matches app.py's CLI behavior

    lesson = generate_lesson(
        topic, language=language_key, language_name=language_label, source_document=source_document,
    )

    run_id = make_run_id(topic)
    display_topic = lesson.get("topic") or topic
    folder_id = ensure_drive_folder(google_creds)

    with tempfile.TemporaryDirectory(prefix="tutor_run_") as tmp_dir_str:
        output_dir = Path(tmp_dir_str)
        lesson_path = output_dir / "lesson.json"
        lesson_path.write_text(json.dumps(lesson, indent=2), encoding="utf-8")

        final_video = composer.render_lesson(
            lesson, output_dir=output_dir, on_progress=progress_callback,
        )

        video_item = gdrive_store.upload_lesson_to_drive(
            creds=google_creds,
            folder_id=folder_id,
            run_id=run_id,
            topic=display_topic,
            video_path=final_video,
            lesson_path=lesson_path,
            progress_callback=upload_progress_callback,
        )

        cached_path = gdrive_store.user_cache_dir(user_email) / f"{video_item['id']}.mp4"
        shutil.copy2(final_video, cached_path)

    return lesson, video_item, cached_path


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

for key, default in {
    "groq_connected": False,
    "subtopics_result": None,   # {"topic": ..., "subtopics": [...]}
    "selected_subtopic_id": None,
    "lesson": None,
    "video_path": None,
    "document_key": None,       # "<filename>:<size>" of the currently-loaded document, for change detection
    "document_text": None,      # extracted plain text of the uploaded document
    "document_name": None,      # original filename, for display + as a fallback topic label
    "selected_run_name": None,  # Drive file ID of the video currently shown in the sidebar player
    "gdrive_folder_id": None,   # Drive folder ID for AI Technical Tutor Videos
    "gdrive_videos": [],        # cached list of video metadata dicts from the user's Drive
    "gdrive_videos_loaded": False,
    "gdrive_zip_bytes": None,   # prepared ZIP archive bytes (built only on click)
    "gdrive_zip_count": 0,
    "lesson_by_run": {},        # {drive_file_id: parsed lesson dict}
    "quiz_by_run": {},          # {drive_file_id: {"quiz": [...]}}
    "quiz_answers_by_run": {},  # {drive_file_id: {question_id: selected_option_string}}
    "quiz_submitted_by_run": {},  # {drive_file_id: bool}
    "study_by_run": {},         # {drive_file_id: study pack dict (summary/notes/flashcards/flowchart)}
    "study_fc_order": {},       # {drive_file_id: [flashcard indexes in display order]}
    "study_fc_pos": {},         # {drive_file_id: current flashcard position}
    "study_fc_show": {},        # {drive_file_id: bool, answer revealed}
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


def load_lesson_for_video(video_item: dict):
    """Loads the paired lesson.json from session cache or the user's Google
    Drive. Returns None on any problem so the quiz/study sections gracefully
    show unavailable instead of crashing."""
    file_id = video_item["id"]
    if file_id in st.session_state.lesson_by_run:
        return st.session_state.lesson_by_run[file_id]
    lesson_file_id = video_item.get("lesson_file_id")
    if not lesson_file_id:
        return None
    lesson = gdrive_store.load_lesson_json(google_creds, lesson_file_id)
    if lesson is not None:
        st.session_state.lesson_by_run[file_id] = lesson
    return lesson


def lesson_to_source_text(lesson: dict) -> str:
    """Flattens a saved lesson.json (objectives + every scene's title and
    narration) into plain text that the study-pack generator can read."""
    parts = [f"Topic: {lesson.get('topic', '')}"]
    objectives = lesson.get("learning_objectives") or []
    if objectives:
        parts.append("Learning objectives:\n" + "\n".join(f"- {o}" for o in objectives))
    for scene in lesson.get("scenes", []):
        parts.append(f"Scene {scene.get('id')}: {scene.get('title', '')}\n{scene.get('narration', '')}")
    return "\n\n".join(parts)


def _study_fc_move(run_key: str, delta: int):
    order = st.session_state.study_fc_order[run_key]
    st.session_state.study_fc_pos[run_key] = (st.session_state.study_fc_pos[run_key] + delta) % len(order)
    st.session_state.study_fc_show[run_key] = False


def _study_fc_flip(run_key: str):
    st.session_state.study_fc_show[run_key] = not st.session_state.study_fc_show[run_key]


def _study_fc_shuffle(run_key: str):
    random.shuffle(st.session_state.study_fc_order[run_key])
    st.session_state.study_fc_pos[run_key] = 0
    st.session_state.study_fc_show[run_key] = False


# ---------------------------------------------------------------------------
# Sidebar — signed-in Google account
# ---------------------------------------------------------------------------
render_account_sidebar(on_logout=gdrive_store.clear_user_cache, key_prefix="main")

# ---------------------------------------------------------------------------
# Sidebar — connect to Groq
# ---------------------------------------------------------------------------
# Paste an API key here and click Connect -- it's verified with a free
# metadata call (no tokens spent) before being activated, and is kept only
# in this process's memory (never written to disk). If a GROQ_API_KEY is
# already set in .env, that's used as a fallback until a pasted key is
# connected, which always takes priority once set (see
# agents/lesson_agent.py's set_api_key/get_active_api_key).

st.sidebar.header("🔑 Connect to Groq")

pasted_key = st.sidebar.text_input(
    "Groq API key",
    type="password",
    placeholder="gsk_...",
    help="Get one free at console.groq.com/keys. Kept only in your own browser "
         "session's memory — never shared with other users or written to disk.",
)

if st.sidebar.button("🔌 Connect", use_container_width=True):
    if not pasted_key.strip():
        st.sidebar.error("Paste a key first.")
    else:
        with st.sidebar:
            with st.spinner("Testing connection..."):
                try:
                    test_api_key(pasted_key)
                    set_api_key(pasted_key)
                    st.session_state.groq_connected = True
                except Exception as exc:  # noqa: BLE001
                    st.session_state.groq_connected = False
                    st.error(f"❌ {exc}")

groq_ready = bool(get_active_api_key())
if groq_ready:
    st.sidebar.success("🟢 Connected (your own key)")
    if st.sidebar.button("🔓 Disconnect key", use_container_width=True):
        set_api_key("")
        st.session_state.groq_connected = False
        st.rerun()
else:
    st.sidebar.caption("🔴 Not connected yet — paste your own Groq API key above and click Connect")

st.sidebar.markdown("---")

# ---------------------------------------------------------------------------
# Sidebar — inputs
# ---------------------------------------------------------------------------

st.sidebar.header("Lesson settings")

source_mode = st.sidebar.radio(
    "Lesson source",
    ["Type a topic", "Upload a document"],
    horizontal=True,
)

topic = ""

if source_mode == "Type a topic":
    topic = st.sidebar.text_input(
        "Topic",
        placeholder="e.g. Python for Beginners, Gradient Descent, TCP/IP",
    )
    # switching away from a loaded document shouldn't leave stale doc text
    # attached to a typed-topic generation.
    st.session_state.document_key = None
    st.session_state.document_text = None
    st.session_state.document_name = None
else:
    uploaded_doc = st.sidebar.file_uploader(
        "Upload a document",
        type=["pdf", "docx", "txt", "md", "png", "jpg", "jpeg", "webp", "bmp", "tiff"],
        help="PDF, Word (.docx), plain text/markdown, or an image (PNG/JPG/etc. — read via OCR). "
             "Scanned/photographed PDFs also fall back to OCR automatically. "
             "The lesson content will be grounded in what this document actually says.",
    )
    if uploaded_doc is not None:
        doc_key = f"{uploaded_doc.name}:{uploaded_doc.size}"
        if st.session_state.document_key != doc_key:
            with st.sidebar:
                with st.spinner("Reading document..."):
                    try:
                        extracted_text = extract_document_text(uploaded_doc)
                        st.session_state.document_text = extracted_text
                        st.session_state.document_name = uploaded_doc.name
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"❌ {exc}")
                        st.session_state.document_text = None
                        st.session_state.document_name = None
            st.session_state.document_key = doc_key
            # a fresh document invalidates any previous breakdown/video
            st.session_state.subtopics_result = None
            st.session_state.selected_subtopic_id = None
            st.session_state.lesson = None
            st.session_state.video_path = None

        if st.session_state.document_text:
            st.sidebar.caption(
                f"📄 Extracted {len(st.session_state.document_text):,} characters "
                f"from **{st.session_state.document_name}**"
            )
            # used as the "whole topic" fallback label (e.g. for the button
            # caption, and as `topic` if the user generates one video for
            # the entire document without breaking it into chapters first).
            topic = Path(st.session_state.document_name).stem.replace("_", " ").replace("-", " ")
    else:
        st.session_state.document_key = None
        st.session_state.document_text = None
        st.session_state.document_name = None

lang_options = get_language_options()
lang_labels = [name for _, name in lang_options]
lang_keys = [key for key, _ in lang_options]
default_idx = lang_keys.index("english") if "english" in lang_keys else 0

selected_label = st.sidebar.selectbox("Narration language", lang_labels, index=default_idx)
selected_lang_key = lang_keys[lang_labels.index(selected_label)]

if selected_lang_key != "english":
    st.sidebar.caption("On-screen text (titles, code, diagrams) stays in English — only the spoken narration changes.")

gender = st.sidebar.radio("Narrator voice", ["female", "male"], horizontal=True)

resolved_voice_preview = voice_module.resolve_voice(selected_lang_key, gender)
st.sidebar.caption(f"Voice: `{resolved_voice_preview}`")

if source_mode == "Upload a document":
    break_label = "🔍 Break document into subtopics"
    break_disabled = (not st.session_state.document_text) or (not groq_ready)
else:
    break_label = "🔍 Break into subtopics"
    break_disabled = not groq_ready

break_clicked = st.sidebar.button(break_label, use_container_width=True, disabled=break_disabled)

st.sidebar.markdown("---")
sidebar_drive_videos = get_drive_videos(google_creds)
existing_count = len(sidebar_drive_videos)
st.sidebar.caption(f"☁️ {existing_count} video{'s' if existing_count != 1 else ''} in your Google Drive")
st.sidebar.caption(f"Folder: `{gdrive_store.APP_FOLDER_NAME}`")

st.sidebar.markdown("---")
st.sidebar.caption(
    "Pipeline: topic or uploaded document → subtopics (optional) → lesson JSON (Groq, "
    "grounded in the document when one is uploaded) → per-scene narration (Edge TTS) → "
    "visual render → merge → upload to your Google Drive"
)

# ---------------------------------------------------------------------------
# Live sidebar list (shown while a generation is still running)
# ---------------------------------------------------------------------------
# Streamlit runs the whole script top-to-bottom while videos render, so the
# normal sidebar list (further down) can't appear until generation is done --
# and clicking any button mid-run would abort the generation. Instead, this
# temporary section holds plain expanders + players (no buttons), which are
# safe to open and watch while rendering continues:
#   - "Earlier videos": everything already stored, shown at the start of a run
#   - "Finished so far": each video completed during the current batch
# The section is cleared when the run ends and the full interactive list
# (with select / download / delete controls) takes over.

live_slot = st.sidebar.empty()
live_container = live_slot.container()
live_count = {"n": 0}


def show_existing_videos_while_generating():
    """Keeps already-cached Drive videos watchable (read-only, no buttons)
    while a new one renders, without triggering extra Drive downloads."""
    old = st.session_state.get("gdrive_videos", [])
    if not old:
        return
    cache_dir = gdrive_store.user_cache_dir(user_email)
    with live_container:
        st.markdown("---")
        st.subheader(f"☁️ Your Drive videos ({len(old)})")
        st.caption("Available while the new video renders. Full controls return when it's done.")
        for video in old:
            cached = cache_dir / f"{video['id']}.mp4"
            with st.expander(video["topic"], expanded=False):
                if cached.exists() and cached.stat().st_size > 0:
                    st.video(str(cached))
                else:
                    st.markdown(f"[Open in Google Drive]({video['web_view_link']})")


def show_live_video(label: str, video_path):
    with live_container:
        if live_count["n"] == 0:
            st.markdown("---")
            st.subheader("✅ Finished & uploaded so far")
            st.caption(
                "Open any video to watch it while the rest generate. Download, quiz and "
                "study tools appear once everything is done."
            )
        live_count["n"] += 1
        with st.expander(f"✅ {live_count['n']}. {label}", expanded=False):
            st.video(str(video_path))


def generate_one_video(label: str, chapter_topic: str, status, progress_slot=None):
    """Runs the full pipeline for one video and uploads it to the signed-in
    user's Google Drive. Returns (lesson, video_item, cached_video_path)."""
    if progress_slot is not None:
        progress_slot.progress(0, text=f"{label}: writing lesson plan…")

    def on_progress(scene_id, total_scenes, scene_title, success):
        if progress_slot is None:
            return
        pct = min(0.9, (scene_id / total_scenes) * 0.9)
        icon = "✓" if success else "⚠️"
        progress_slot.progress(
            pct, text=f"{label}: {icon} scene {scene_id}/{total_scenes} — {scene_title} ({pct * 100:.0f}%)"
        )

    def on_upload_progress(fraction):
        if progress_slot is None:
            return
        pct = 0.9 + (fraction * 0.1)
        progress_slot.progress(
            min(1.0, pct), text=f"{label}: ☁️ uploading to your Google Drive… ({fraction * 100:.0f}%)"
        )

    start = time.time()
    lesson, video_item, cached_path = run_pipeline(
        topic=chapter_topic,
        language_key=selected_lang_key,
        language_label=selected_label,
        gender=gender,
        progress_callback=on_progress if progress_slot is not None else None,
        upload_progress_callback=on_upload_progress if progress_slot is not None else None,
        source_document=st.session_state.document_text if source_mode == "Upload a document" else None,
    )
    st.session_state.lesson_by_run[video_item["id"]] = lesson
    videos = st.session_state.get("gdrive_videos", [])
    st.session_state["gdrive_videos"] = [video_item] + [v for v in videos if v["id"] != video_item["id"]]
    st.session_state["gdrive_videos_loaded"] = True
    st.session_state["gdrive_zip_bytes"] = None
    st.session_state["gdrive_zip_count"] = 0

    elapsed = time.time() - start
    if progress_slot is not None:
        progress_slot.progress(1.0, text=f"{label}: ✓ uploaded to Google Drive (100%)")
    status.write(f"✓ **{label}** uploaded to Google Drive in {elapsed:.0f}s ({len(lesson.get('scenes', []))} scenes)")
    return lesson, video_item, cached_path


# ---------------------------------------------------------------------------
# Main area
# ---------------------------------------------------------------------------

hero_pills = [
    (f"☁️ {existing_count} video{'s' if existing_count != 1 else ''} on Drive", "cyan"),
    ("🟢 Groq Connected" if groq_ready else "🔑 Connect Groq key", "green" if groq_ready else "amber"),
    (f"🎙️ {selected_label}", "indigo"),
]
render_hero(
    badge="🎓 Nexora AI · Classroom Tutor",
    title="AI Technical Classroom Tutor",
    subtitle=(
        "Turn any technical topic or uploaded document into narrated, animated lesson videos. "
        "Break it into chapters, save automatically to your Google Drive, and master it with quizzes & flashcards."
    ),
    pills=hero_pills,
)

if not groq_ready:
    st.warning(
        "🔑 Not connected to Groq yet. Paste **your own** Groq API key in the sidebar and click "
        "**Connect** before generating anything. Get a free key at "
        "[console.groq.com/keys](https://console.groq.com/keys)."
    )

# --- Step 1: break the topic into subtopics -------------------------------

if break_clicked:
    if source_mode == "Upload a document":
        doc_text = st.session_state.document_text or ""
        if not doc_text.strip():
            st.error("Please upload a document with extractable text first.")
        else:
            with st.spinner(f"Breaking **{st.session_state.document_name}** into subtopics..."):
                try:
                    result = generate_subtopics_from_document(
                        doc_text, filename=st.session_state.document_name,
                    )
                    st.session_state.subtopics_result = result
                    st.session_state.selected_subtopic_id = None
                    st.session_state.lesson = None
                    st.session_state.video_path = None
                except Exception as exc:  # noqa: BLE001
                    st.error(f"❌ Failed to break document into subtopics: {exc}")
                    with st.expander("Full traceback"):
                        st.code(traceback.format_exc())
    elif not topic.strip():
        st.error("Please enter a topic before breaking it into subtopics.")
    else:
        with st.spinner(f"Breaking **{topic}** into subtopics..."):
            try:
                result = generate_subtopics(topic.strip())
                st.session_state.subtopics_result = result
                st.session_state.selected_subtopic_id = None
                # a fresh topic breakdown invalidates any previously
                # generated video/lesson from a different topic
                st.session_state.lesson = None
                st.session_state.video_path = None
            except Exception as exc:  # noqa: BLE001
                st.error(f"❌ Failed to break topic into subtopics: {exc}")
                with st.expander("Full traceback"):
                    st.code(traceback.format_exc())

# --- Step 2: show chapter list, let the user pick one or several -----------

chosen_topic_for_video = topic.strip()  # falls back to the whole topic
batch_selection = []  # [(label, chapter_topic_string), ...] when batch mode is active

if st.session_state.subtopics_result:
    result = st.session_state.subtopics_result
    subtopics = result.get("subtopics", [])

    st.subheader(f"Chapters for: {result.get('topic')}")

    with st.expander("View all chapters", expanded=len(subtopics) > 1):
        for s in subtopics:
            st.markdown(f"- **{s['id']}. {s['title']}** — {s.get('description', '')}")

    if len(subtopics) == 1:
        st.info("This topic is narrow enough to teach in a single video — no need to split it.")
        chosen_topic_for_video = result.get("topic", chosen_topic_for_video)
    else:
        option_labels = [f"{s['id']}. {s['title']}" for s in subtopics]
        option_ids = [s["id"] for s in subtopics]

        gen_mode = st.radio(
            "Generate",
            ["One chapter at a time", "Batch — generate several chapters at once"],
            horizontal=True,
        )

        if gen_mode == "One chapter at a time":
            default_index = 0
            if st.session_state.selected_subtopic_id in option_ids:
                default_index = option_ids.index(st.session_state.selected_subtopic_id)

            picked_label = st.radio("Select a chapter to generate", option_labels, index=default_index)
            picked_id = option_ids[option_labels.index(picked_label)]
            st.session_state.selected_subtopic_id = picked_id

            picked_subtopic = next(s for s in subtopics if s["id"] == picked_id)
            st.markdown(f"**{picked_subtopic['title']}** — {picked_subtopic.get('description', '')}")

            chosen_topic_for_video = f"{picked_subtopic['title']} (part of {result.get('topic')})"

            generate_whole_topic = st.checkbox(
                "Ignore chapters — generate one video for the entire topic instead"
            )
            if generate_whole_topic:
                chosen_topic_for_video = topic.strip()
        else:
            selected_labels = st.multiselect(
                "Select chapters to generate (all chapters are selected by default)",
                option_labels,
                default=option_labels,
            )

            for lbl in selected_labels:
                sub = subtopics[option_labels.index(lbl)]
                batch_selection.append((sub["title"], f"{sub['title']} (part of {result.get('topic')})"))

st.markdown("---")

# --- Step 3: generate ------------------------------------------------------

if batch_selection:
    auto_batch = batch_selection

    batch_clicked = st.button(
        f"🎬 Generate all {len(auto_batch)} videos",
        type="primary",
        use_container_width=True,
        disabled=not batch_selection or not groq_ready,
    )

    if batch_clicked:
        show_existing_videos_while_generating()  # keep older videos watchable during the run
        overall_status = st.status(f"Generating {len(auto_batch)} videos...", expanded=True)
        completed = 0
        try:
            for i, (label, chapter_topic) in enumerate(auto_batch, start=1):
                overall_status.write(f"**Video {i}/{len(auto_batch)}: {label}**")
                progress_slot = st.empty()
                lesson, video_item, cached_path = generate_one_video(
                    label, chapter_topic, overall_status, progress_slot=progress_slot
                )
                st.session_state.lesson = lesson
                st.session_state.video_path = str(cached_path)
                st.session_state.selected_run_name = video_item["id"]
                completed += 1
                progress_slot.empty()  # clear the bar now that this video is playable
                show_live_video(label, cached_path)

            overall_status.update(
                label=f"✓ All {len(auto_batch)} videos uploaded to Google Drive",
                state="complete",
                expanded=False,
            )
        except Exception as exc:  # noqa: BLE001 - surface any pipeline error in the UI
            overall_status.update(
                label=f"Batch generation failed after {completed}/{len(auto_batch)} videos",
                state="error",
                expanded=True,
            )
            st.error(f"❌ {exc}")
            with st.expander("Full traceback"):
                st.code(traceback.format_exc())
else:
    generate_clicked = st.button(
        f"🎬 Generate video: *{chosen_topic_for_video or '...'}*",
        type="primary",
        use_container_width=True,
        disabled=not chosen_topic_for_video or not groq_ready,
    )

    if generate_clicked:
        if not chosen_topic_for_video:
            st.error("Please enter a topic first.")
        else:
            show_existing_videos_while_generating()  # keep older videos watchable during the run
            status = st.status(f"Generating lesson for **{chosen_topic_for_video}**...", expanded=True)
            progress_slot = st.empty()
            try:
                lesson, video_item, cached_path = generate_one_video(
                    chosen_topic_for_video, chosen_topic_for_video, status, progress_slot=progress_slot
                )
                st.session_state.lesson = lesson
                st.session_state.video_path = str(cached_path)
                st.session_state.selected_run_name = video_item["id"]
                status.update(label="Done — saved to your Google Drive", state="complete", expanded=False)
                progress_slot.empty()
            except Exception as exc:  # noqa: BLE001 - surface any pipeline error in the UI
                status.update(label="Generation failed", state="error", expanded=True)
                st.error(f"❌ {exc}")
                with st.expander("Full traceback"):
                    st.code(traceback.format_exc())

# ---------------------------------------------------------------------------
# Results — list of every video in the signed-in user's Google Drive
# ---------------------------------------------------------------------------
# Lives entirely in the SIDEBAR, below the "Lesson settings" controls above.
# Videos are fetched strictly from the signed-in Gmail user's Google Drive.

live_slot.empty()  # generation is over: the full interactive list below replaces the live one

newest_first_videos = get_drive_videos(google_creds)

with st.sidebar:
    st.markdown("---")
    hdr_col, ref_col = st.columns([4, 1], vertical_alignment="center")
    with hdr_col:
        st.subheader(f"Your Drive videos ({len(newest_first_videos)})")
    with ref_col:
        if st.button("🔄", help="Refresh video list from your Google Drive", key="refresh_gdrive"):
            try:
                refresh_drive_videos(google_creds)
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.error(f"❌ {exc}")

    if newest_first_videos:
        st.caption("Click a title to play it here. Stored in your Google Drive.")
        st.toggle(
            "▶️ Autoplay next video",
            value=True,
            key="autoplay_next",
            help="When a video ends, the next one down the list starts automatically.",
        )

        # Build the ZIP only when explicitly requested so reruns never re-download Drive files.
        if (
            st.session_state.gdrive_zip_bytes is not None
            and st.session_state.gdrive_zip_count == len(newest_first_videos)
        ):
            st.download_button(
                f"⬇️ Download all {len(newest_first_videos)} (.zip)",
                data=st.session_state.gdrive_zip_bytes,
                file_name="lesson_videos.zip",
                mime="application/zip",
                use_container_width=True,
            )
        elif st.button(
            f"📦 Prepare all {len(newest_first_videos)} (.zip)",
            use_container_width=True,
            key="prepare_zip_btn",
        ):
            with st.spinner("Bundling videos from your Google Drive..."):
                try:
                    st.session_state.gdrive_zip_bytes = gdrive_store.build_videos_zip(
                        google_creds, newest_first_videos, user_email,
                    )
                    st.session_state.gdrive_zip_count = len(newest_first_videos)
                    st.rerun()
                except Exception as exc:  # noqa: BLE001
                    st.error(f"❌ {exc}")

        video_ids = [v["id"] for v in newest_first_videos]
        if st.session_state.selected_run_name not in video_ids:
            st.session_state.selected_run_name = video_ids[0]

        for video in newest_first_videos:
            is_selected = video["id"] == st.session_state.selected_run_name
            label_text = video["topic"]
            if st.button(
                label_text,
                key=f"select_{video['id']}",
                use_container_width=True,
                type="primary" if is_selected else "secondary",
            ):
                st.session_state.selected_run_name = video["id"]
                st.rerun()

        selected_video = next(v for v in newest_first_videos if v["id"] == st.session_state.selected_run_name)
        run_topic = selected_video["topic"]

        st.markdown(f"**{run_topic}**")
        cached_file = gdrive_store.user_cache_dir(user_email) / f"{selected_video['id']}.mp4"
        local_video_path = None
        try:
            if cached_file.exists() and cached_file.stat().st_size > 0:
                local_video_path = cached_file
            else:
                with st.spinner("Loading video from your Google Drive..."):
                    local_video_path = gdrive_store.download_video_to_cache(
                        google_creds, selected_video["id"], user_email,
                    )
        except Exception as exc:  # noqa: BLE001
            st.error(f"❌ {exc}")

        if local_video_path is not None:
            st.video(str(local_video_path))
            st.caption("⌨️ Shortcuts: Space/K play · J/L ±10s · ←/→ ±5s · ↑/↓ volume · M mute · F fullscreen · 0-9 jump · Shift+,/. speed")

        st.link_button(
            "☁️ Open in Google Drive",
            url=selected_video["web_view_link"],
            use_container_width=True,
        )

        if local_video_path is not None:
            with open(local_video_path, "rb") as f:
                st.download_button(
                    "⬇️ Download",
                    data=f,
                    file_name=f"{_slugify(run_topic)}.mp4",
                    mime="video/mp4",
                    use_container_width=True,
                    key=f"dl_{selected_video['id']}",
                )
        if st.button("🗑️ Delete from Drive", use_container_width=True, key=f"del_{selected_video['id']}"):
            try:
                with st.spinner("Moving video to Google Drive Trash..."):
                    gdrive_store.delete_video(google_creds, selected_video, user_email)
                st.session_state.gdrive_videos = [
                    v for v in st.session_state.gdrive_videos if v["id"] != selected_video["id"]
                ]
                st.session_state.lesson_by_run.pop(selected_video["id"], None)
                st.session_state.gdrive_zip_bytes = None
                st.session_state.gdrive_zip_count = 0
                st.session_state.selected_run_name = None
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.error(f"❌ {exc}")
    else:
        st.caption("No videos in your Google Drive yet. Generate your first lesson to save it there!")

# ---------------------------------------------------------------------------
# Quiz — main page, based on whichever video is selected in the sidebar
# ---------------------------------------------------------------------------

if newest_first_videos and st.session_state.selected_run_name:
    quiz_video = next((v for v in newest_first_videos if v["id"] == st.session_state.selected_run_name), None)

    if quiz_video is not None:
        run_key = quiz_video["id"]
        run_topic = quiz_video["topic"]

        st.markdown("---")
        st.subheader(f"📝 Quiz: {run_topic}")

        existing_quiz = st.session_state.quiz_by_run.get(run_key)

        if existing_quiz is None:
            quiz_lesson = load_lesson_for_video(quiz_video)
            if quiz_lesson is None:
                st.caption("No saved lesson data for this video — can't generate a quiz.")
            else:
                num_q = st.slider(
                    "Number of questions", min_value=3, max_value=10, value=5, key=f"numq_{run_key}",
                )
                if st.button("🧠 Generate quiz for this video", key=f"genquiz_{run_key}", disabled=not groq_ready):
                    with st.spinner("Writing quiz questions..."):
                        try:
                            quiz_result = generate_quiz(quiz_lesson, num_questions=num_q)
                            st.session_state.quiz_by_run[run_key] = quiz_result
                            st.session_state.quiz_answers_by_run[run_key] = {}
                            st.session_state.quiz_submitted_by_run[run_key] = False
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"❌ Failed to generate quiz: {exc}")
                            with st.expander("Full traceback"):
                                st.code(traceback.format_exc())
        else:
            questions = existing_quiz["quiz"]
            answers = st.session_state.quiz_answers_by_run.setdefault(run_key, {})
            submitted = st.session_state.quiz_submitted_by_run.get(run_key, False)

            for q in questions:
                st.markdown(f"**{q['id']}. {q['question']}**")
                prev_choice = answers.get(q["id"])
                choice = st.radio(
                    "Select an answer",
                    q["options"],
                    index=q["options"].index(prev_choice) if prev_choice in q["options"] else None,
                    key=f"quiz_{run_key}_{q['id']}",
                    label_visibility="collapsed",
                    disabled=submitted,
                )
                if choice is not None:
                    answers[q["id"]] = choice

                if submitted:
                    correct_option = q["options"][q["correct_index"]]
                    if answers.get(q["id"]) == correct_option:
                        st.success(f"✓ Correct — {q['explanation']}")
                    else:
                        st.error(f"✗ Correct answer: **{correct_option}** — {q['explanation']}")
                st.write("")

            btn_col1, btn_col2, btn_col3 = st.columns(3)
            with btn_col1:
                if not submitted:
                    all_answered = len(answers) == len(questions)
                    if st.button(
                        "✅ Submit quiz", type="primary", use_container_width=True,
                        disabled=not all_answered, key=f"submit_{run_key}",
                    ):
                        st.session_state.quiz_submitted_by_run[run_key] = True
                        st.rerun()
                    if not all_answered:
                        st.caption(f"Answer all {len(questions)} to submit.")
            with btn_col2:
                if submitted:
                    if st.button("🔄 Retake", use_container_width=True, key=f"retake_{run_key}"):
                        st.session_state.quiz_answers_by_run[run_key] = {}
                        st.session_state.quiz_submitted_by_run[run_key] = False
                        st.rerun()
            with btn_col3:
                if st.button("🗑️ New quiz", use_container_width=True, key=f"newquiz_{run_key}"):
                    st.session_state.quiz_by_run.pop(run_key, None)
                    st.session_state.quiz_answers_by_run.pop(run_key, None)
                    st.session_state.quiz_submitted_by_run.pop(run_key, None)
                    st.rerun()

            if submitted:
                score = sum(
                    1 for q in questions
                    if answers.get(q["id"]) == q["options"][q["correct_index"]]
                )
                pct = score / len(questions) * 100
                st.markdown("---")
                st.metric("Your score", f"{score} / {len(questions)}", f"{pct:.0f}%")

# ---------------------------------------------------------------------------
# Study materials — summary, notes, flashcards, flowchart for the selected video
# ---------------------------------------------------------------------------

if newest_first_videos and st.session_state.selected_run_name:
    study_video = next((v for v in newest_first_videos if v["id"] == st.session_state.selected_run_name), None)

    if study_video is not None:
        s_key = study_video["id"]
        s_topic = study_video["topic"]

        st.markdown("---")
        st.subheader(f"📚 Study materials: {s_topic}")

        pack = st.session_state.study_by_run.get(s_key)

        if pack is None:
            study_lesson = load_lesson_for_video(study_video)
            if study_lesson is None:
                st.caption("No saved lesson data for this video — can't generate study materials.")
            else:
                st.caption("Get a summary, notes, flashcards and a flowchart built from this video's lesson.")
                num_cards = st.slider("Number of flashcards", 5, 20, 10, key=f"numfc_{s_key}")
                if st.button("✨ Generate study materials", key=f"genstudy_{s_key}", type="primary", disabled=not groq_ready):
                    with st.spinner("Writing summary, notes, flashcards and flowchart..."):
                        try:
                            new_pack = generate_study_pack(
                                lesson_to_source_text(study_lesson),
                                title=s_topic,
                                num_flashcards=num_cards,
                                num_questions=0,  # the quiz section above already covers this
                            )
                            st.session_state.study_by_run[s_key] = new_pack
                            st.session_state.study_fc_order[s_key] = list(range(len(new_pack["flashcards"])))
                            st.session_state.study_fc_pos[s_key] = 0
                            st.session_state.study_fc_show[s_key] = False
                            st.rerun()
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"❌ Failed to generate study materials: {exc}")
                            with st.expander("Full traceback"):
                                st.code(traceback.format_exc())
        else:
            tab_sum, tab_notes, tab_cards, tab_flow = st.tabs(
                ["📄 Summary", "🗒️ Notes", "🃏 Flashcards", "🔀 Flowchart"]
            )

            with tab_sum:
                st.write(pack["summary"])
                if pack["key_takeaways"]:
                    st.markdown("**Key takeaways**")
                    for t in pack["key_takeaways"]:
                        st.markdown(f"- {t}")

            with tab_notes:
                for sec in pack["notes"]:
                    st.markdown(f"#### {sec['heading']}")
                    for pt in sec["points"]:
                        st.markdown(f"- {pt}")
                st.download_button(
                    "⬇️ Download notes + flashcards (.md)",
                    data=notes_to_markdown(pack, s_topic, "AI Technical Classroom Tutor"),
                    file_name=f"{_slugify(s_topic)}_notes.md",
                    mime="text/markdown",
                    use_container_width=True,
                    key=f"dlnotes_{s_key}",
                )

            with tab_cards:
                cards = pack["flashcards"]
                if not cards:
                    st.caption("No flashcards were generated.")
                else:
                    order = st.session_state.study_fc_order[s_key]
                    pos = st.session_state.study_fc_pos[s_key]
                    card = cards[order[pos]]
                    revealed = st.session_state.study_fc_show[s_key]

                    st.progress((pos + 1) / len(order), text=f"Card {pos + 1} of {len(order)}")
                    back_html = (
                        f'<div class="nx-fc-back">{html.escape(card["back"])}</div>'
                        if revealed
                        else '<div class="nx-fc-back" style="color:#64748B;font-size:0.86rem;">Try to recall the answer, then click Reveal.</div>'
                    )
                    st.markdown(
                        f"""
                        <div class="nx-flashcard">
                            <div class="nx-fc-label">Flashcard {pos + 1} of {len(order)}</div>
                            <div class="nx-fc-front">{html.escape(card["front"])}</div>
                            {back_html}
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

                    fc1, fc2, fc3, fc4 = st.columns(4)
                    fc1.button("⬅️ Prev", on_click=_study_fc_move, args=(s_key, -1),
                               use_container_width=True, key=f"sfcp_{s_key}")
                    fc2.button("🙈 Hide" if revealed else "👀 Reveal", on_click=_study_fc_flip, args=(s_key,),
                               use_container_width=True, key=f"sfcf_{s_key}")
                    fc3.button("Next ➡️", on_click=_study_fc_move, args=(s_key, 1),
                               use_container_width=True, key=f"sfcn_{s_key}")
                    fc4.button("🔀 Shuffle", on_click=_study_fc_shuffle, args=(s_key,),
                               use_container_width=True, key=f"sfcs_{s_key}")

            with tab_flow:
                fc = pack["flowchart"]
                if not fc["nodes"]:
                    st.caption("No flowchart could be built for this video.")
                else:
                    if fc["title"]:
                        st.markdown(f"**{fc['title']}**")
                    dot = flowchart_to_dot(fc)
                    st.graphviz_chart(dot, use_container_width=True)
                    with st.expander("Graphviz source"):
                        st.code(dot, language="dot")

            if st.button("🗑️ New study materials", key=f"newstudy_{s_key}"):
                st.session_state.study_by_run.pop(s_key, None)
                st.session_state.study_fc_order.pop(s_key, None)
                st.session_state.study_fc_pos.pop(s_key, None)
                st.session_state.study_fc_show.pop(s_key, None)
                st.rerun()

if not st.session_state.subtopics_result and not newest_first_videos and not break_clicked:
    render_feature_cards([
        ("1️⃣", "Connect Groq Key", "Paste your free key from console.groq.com/keys in the sidebar to unlock AI generation."),
        ("2️⃣", "Topic or Document", "Type any technical topic or upload a PDF, DOCX, TXT, or image, then split into chapters."),
        ("3️⃣", "Generate & Save", "Watch narrated videos straight from your Google Drive and study with quizzes & notes."),
    ])
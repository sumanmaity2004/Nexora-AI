"""
Classroom_Tutor.py

Streamlit front-end for the AI Technical Classroom Tutor.

- Break a broad topic into subtopics/chapters, then generate a video for
  just one chapter instead of one giant video for the whole topic.
- On-screen text (titles, code, diagrams, etc.) always stays in English;
  narration can be spoken in any supported language (Hindi and others)
  while the visuals stay readable with the built-in Latin/Cyrillic fonts.
- Every generation gets its own timestamped folder under output/runs/.
  There is no cap on how many videos are kept: generate every chapter at
  once, and every video stays on disk (and in the sidebar list) until you
  delete it yourself.
- The video list, player, download and delete controls live in the
  SIDEBAR. The main page shows no video preview; it shows a quiz tied to
  whichever video is selected in the sidebar.
- YouTube-style keyboard shortcuts work on the sidebar video player
  (Space/K, J/L, arrows, M, F, 0-9, Shift+,/. for speed, etc.).

Run with:
    streamlit run Classroom_Tutor.py

Place this file in the same folder as app.py / composer.py / voice.py
(the project root) so the existing imports resolve.
"""

import io
import json
import os
import random
import re
import shutil
import time
import traceback
import zipfile
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from agents.lesson_agent import (
    generate_lesson, generate_subtopics, generate_subtopics_from_document, generate_quiz,
)
from agents.youtube_agent import generate_study_pack, flowchart_to_dot, notes_to_markdown
import composer
import voice as voice_module

# ---------------------------------------------------------------------------
# Document upload -> plain text extraction
# ---------------------------------------------------------------------------
# Supports PDF (PyMuPDF, with OCR fallback for scanned/image-only pages),
# Word (.docx via python-docx), plain text/markdown, and images (PNG/JPG/
# WEBP via OCR).
# Needs: pip install pymupdf python-docx pytesseract pillow
#   + the Tesseract OCR binary itself installed on the system (OCR can't
#     work from the Python package alone):
#       macOS:   brew install tesseract
#       Ubuntu:  sudo apt-get install tesseract-ocr
#       Windows: https://github.com/UB-Mannheim/tesseract/wiki

_OCR_DPI = 200  # good balance of OCR accuracy vs. speed/memory for scanned pages

# If Tesseract isn't on the system PATH, pytesseract has no way to find the
# `tesseract` binary and every OCR call fails with a generic error. Rather
# than requiring the user to edit their PATH, we look in a few places
# ourselves the first time OCR is used:
#   1. the TESSERACT_CMD environment variable, if set (an explicit override)
#   2. `tesseract`/`tesseract.exe` already on PATH (the normal case)
#   3. the default install locations the Windows/macOS/Linux installers use
_TESSERACT_FALLBACK_PATHS = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    "/usr/local/bin/tesseract",       # Homebrew (Intel Mac)
    "/opt/homebrew/bin/tesseract",    # Homebrew (Apple Silicon)
    "/usr/bin/tesseract",             # apt on Linux
]

_tesseract_configured = False


def _configure_tesseract():
    """Points pytesseract at a real `tesseract` binary if it isn't already
    resolvable on PATH. Runs once (cached via _tesseract_configured)."""
    global _tesseract_configured
    if _tesseract_configured:
        return
    _tesseract_configured = True

    import pytesseract

    env_override = os.environ.get("TESSERACT_CMD")
    if env_override and Path(env_override).exists():
        pytesseract.pytesseract.tesseract_cmd = env_override
        return

    if shutil.which("tesseract"):
        return  # already on PATH -- nothing to do

    for candidate in _TESSERACT_FALLBACK_PATHS:
        if Path(candidate).exists():
            pytesseract.pytesseract.tesseract_cmd = candidate
            return
    # If none of these match, we leave it alone -- pytesseract will raise
    # its usual error, and _ocr_image()'s except clause below still turns
    # that into an actionable message, now also mentioning TESSERACT_CMD.


def _ocr_image(image) -> str:
    """OCRs a single PIL Image to text. Raises a clear, actionable error if
    pytesseract or the underlying Tesseract binary isn't installed."""
    try:
        import pytesseract
    except ImportError as exc:
        raise RuntimeError(
            "Image/scanned-document support needs the `pytesseract` package: "
            "pip install pytesseract"
        ) from exc
    _configure_tesseract()
    try:
        return pytesseract.image_to_string(image).strip()
    except Exception as exc:  # noqa: BLE001 - almost always a missing/unfound Tesseract binary
        raise RuntimeError(
            "OCR failed -- Tesseract's binary couldn't be found or run. It's installed but "
            "not on your system PATH, and isn't at any of the default install locations "
            "this app checks either. Fix it by either adding Tesseract's install folder to "
            "your PATH, or setting the TESSERACT_CMD environment variable to the full path "
            "of the tesseract executable (e.g. on Windows: "
            r'set TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe'
            ") before running `streamlit run Classroom_Tutor.py`."
        ) from exc


def extract_document_text(uploaded_file) -> str:
    """Pulls plain text out of an uploaded Streamlit file (PDF/DOCX/TXT/MD/
    PNG/JPG) for topic breakdown and lesson grounding. Raises a clear,
    user-facing error on anything it can't parse rather than crashing the
    app.

    PDFs are read for their actual embedded text first; if a PDF has no
    selectable text at all (a scanned/photographed document with no text
    layer), every page is rasterized and OCR'd instead, so scanned PDFs
    work the same way plain images do.
    """
    name = uploaded_file.name.lower()
    data = uploaded_file.getvalue()

    if name.endswith(".pdf"):
        try:
            import fitz  # PyMuPDF
        except ImportError as exc:
            raise RuntimeError("PDF support needs the `PyMuPDF` package: pip install pymupdf") from exc

        with fitz.open(stream=data, filetype="pdf") as pdf:
            text = "\n\n".join(page.get_text() for page in pdf).strip()
            if text:
                return text

            # No embedded text at all -- likely a scanned/photographed PDF.
            # Rasterize each page and OCR it instead.
            from PIL import Image
            ocr_pages = []
            for page in pdf:
                pix = page.get_pixmap(dpi=_OCR_DPI)
                page_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                ocr_pages.append(_ocr_image(page_img))
            text = "\n\n".join(p for p in ocr_pages if p).strip()

        if not text:
            raise RuntimeError(
                "No text could be extracted from this PDF, even with OCR -- the "
                "scan quality may be too low, or the pages may be blank."
            )
        return text

    if name.endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff")):
        from PIL import Image
        image = Image.open(io.BytesIO(data)).convert("RGB")
        text = _ocr_image(image)
        if not text:
            raise RuntimeError(
                "No text could be detected in this image (OCR found nothing). "
                "Make sure it's a clear photo/screenshot of text, not a diagram or photo."
            )
        return text

    if name.endswith(".docx"):
        try:
            import docx
        except ImportError as exc:
            raise RuntimeError("Word support needs the `python-docx` package: pip install python-docx") from exc
        document = docx.Document(io.BytesIO(data))
        return "\n".join(p.text for p in document.paragraphs).strip()

    if name.endswith(".txt") or name.endswith(".md"):
        return data.decode("utf-8", errors="ignore").strip()

    raise RuntimeError(
        f"Unsupported file type: {uploaded_file.name} "
        "(use PDF, DOCX, TXT, MD, PNG, JPG, WEBP, BMP, or TIFF)"
    )


st.set_page_config(
    page_title="AI Technical Classroom Tutor",
    page_icon="🎓",
    layout="centered",
)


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
# Stored videos (no cap -- videos stay until you delete them)
# ---------------------------------------------------------------------------
# All generations live under RUNS_ROOT, one subfolder per video, named
# "<sortable-timestamp>_<topic-slug>" so simple alphabetical sorting of the
# folder names is also chronological order -- no separate manifest file
# needed. The filesystem itself is the source of truth, so the list
# survives a page refresh or a fresh `streamlit run`.

RUNS_ROOT = Path("output/runs")


def _slugify(text: str, max_len: int = 40) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", text.strip().lower()).strip("-")
    return (slug or "video")[:max_len]


def list_video_runs():
    """All existing run folders that actually contain a rendered video,
    oldest first (folder-name order == creation order)."""
    if not RUNS_ROOT.exists():
        return []
    runs = []
    for d in sorted(RUNS_ROOT.iterdir()):
        if d.is_dir() and (d / "final_lesson.mp4").exists():
            runs.append(d)
    return runs


def make_run_dir(topic: str) -> Path:
    """Creates a new, uniquely named folder for one generation."""
    run_id = f"{int(time.time() * 1000)}_{_slugify(topic)}"
    run_dir = RUNS_ROOT / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def delete_run(run_dir: Path):
    shutil.rmtree(run_dir, ignore_errors=True)


def run_display_topic(run_dir: Path) -> str:
    """Best-effort human-readable topic name for a run folder, preferring
    the saved lesson.json (has the real topic) over the folder name (a
    slug) when it's available."""
    fallback = run_dir.name.split("_", 1)[-1].replace("-", " ")
    lesson_path = run_dir / "lesson.json"
    if lesson_path.exists():
        try:
            return json.loads(lesson_path.read_text(encoding="utf-8")).get("topic", fallback)
        except Exception:  # noqa: BLE001 - display fallback only, never fatal
            return fallback
    return fallback


def build_videos_zip(run_dirs) -> bytes:
    """Bundles every run's final_lesson.mp4 into a single in-memory ZIP,
    named after each video's topic (with a numeric prefix so the archive
    also preserves generation order). Returns the raw ZIP bytes, ready to
    hand straight to st.download_button -- nothing is written to disk."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as zf:
        for i, run_dir in enumerate(run_dirs, start=1):
            video_path = run_dir / "final_lesson.mp4"
            if not video_path.exists():
                continue
            arcname = f"{i:02d}_{_slugify(run_display_topic(run_dir))}.mp4"
            zf.write(video_path, arcname=arcname)
    buffer.seek(0)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def get_language_options():
    """[(key, display_name), ...] sorted by display name."""
    return voice_module.list_languages()


def run_pipeline(topic: str, language_key: str, language_label: str, gender: str, output_dir: Path,
                  progress_callback=None, source_document: str = None):
    """Runs lesson generation + video rendering into `output_dir` (a fresh,
    unique folder per generation -- see make_run_dir). Returns
    (lesson, video_path).

    `language_key` / `language_label` are forwarded into generate_lesson()
    so the narration is actually written/spoken in that language -- on-screen
    text (titles, code, diagrams, etc.) always stays English regardless.

    `progress_callback`, if given, is forwarded straight to
    composer.render_lesson's on_progress hook -- called after each scene
    finishes so the UI can show live % completion instead of only a
    "done" message at the very end.

    `source_document`, if given (uploaded-document mode), is forwarded to
    generate_lesson() so this chapter's content stays grounded in the
    document's actual text instead of being invented purely from the topic.
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    resolved_voice = voice_module.resolve_voice(language_key, gender)
    if resolved_voice != voice_module.DEFAULT_VOICE:
        voice_module.DEFAULT_VOICE = resolved_voice  # noqa: matches app.py's CLI behavior

    lesson = generate_lesson(
        topic, language=language_key, language_name=language_label, source_document=source_document,
    )

    lesson_path = output_dir / "lesson.json"
    lesson_path.write_text(json.dumps(lesson, indent=2), encoding="utf-8")

    final_video = composer.render_lesson(lesson, output_dir=output_dir, on_progress=progress_callback)
    return lesson, final_video


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------

for key, default in {
    "subtopics_result": None,   # {"topic": ..., "subtopics": [...]}
    "selected_subtopic_id": None,
    "lesson": None,
    "video_path": None,
    "document_key": None,       # "<filename>:<size>" of the currently-loaded document, for change detection
    "document_text": None,      # extracted plain text of the uploaded document
    "document_name": None,      # original filename, for display + as a fallback topic label
    "selected_run_name": None,  # which run folder's video is currently shown in the sidebar player
    "quiz_by_run": {},          # {run_name: {"quiz": [...]}}
    "quiz_answers_by_run": {},  # {run_name: {question_id: selected_option_string}}
    "quiz_submitted_by_run": {},  # {run_name: bool}
    "study_by_run": {},         # {run_name: study pack dict (summary/notes/flashcards/flowchart)}
    "study_fc_order": {},       # {run_name: [flashcard indexes in display order]}
    "study_fc_pos": {},         # {run_name: current flashcard position}
    "study_fc_show": {},        # {run_name: bool, answer revealed}
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


def load_lesson_for_run(run_dir: Path):
    """Loads the saved lesson.json for a run folder, if present. Returns
    None (rather than raising) on any problem -- the quiz section treats
    that as "no quiz available for this video" instead of crashing."""
    lesson_path = run_dir / "lesson.json"
    if not lesson_path.exists():
        return None
    try:
        return json.loads(lesson_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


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
    break_disabled = not st.session_state.document_text
else:
    break_label = "🔍 Break into subtopics"
    break_disabled = False

break_clicked = st.sidebar.button(break_label, use_container_width=True, disabled=break_disabled)

st.sidebar.markdown("---")
existing_count = len(list_video_runs())
st.sidebar.caption(f"📼 {existing_count} video{'s' if existing_count != 1 else ''} stored")
st.sidebar.caption("Videos are kept until you delete them.")

st.sidebar.markdown("---")
st.sidebar.caption(
    "Pipeline: topic or uploaded document → subtopics (optional) → lesson JSON (Groq, "
    "grounded in the document when one is uploaded) → per-scene narration (Edge TTS) → "
    "visual render → merge → final_lesson.mp4"
)

# ---------------------------------------------------------------------------
# Live "finished so far" list (shown while a batch is still generating)
# ---------------------------------------------------------------------------
# Streamlit runs the whole script top-to-bottom while videos render, so the
# normal sidebar list (further down) can't appear until the batch is done --
# and clicking any button mid-run would abort the generation. Instead, each
# finished video is appended here as a plain expander + player (no buttons),
# which is safe to open and watch while the remaining chapters render. The
# section is cleared when the run ends and the full interactive list takes over.

live_slot = st.sidebar.empty()
live_container = live_slot.container()
live_count = {"n": 0}


def show_live_video(label: str, video_path):
    with live_container:
        if live_count["n"] == 0:
            st.markdown("---")
            st.subheader("✅ Finished so far")
            st.caption(
                "Open any video to watch it while the rest generate. Download, quiz and "
                "study tools appear once everything is done."
            )
        live_count["n"] += 1
        with st.expander(f"✅ {live_count['n']}. {label}", expanded=False):
            st.video(str(video_path))


def generate_one_video(label: str, chapter_topic: str, status, progress_slot=None):
    """Runs the full pipeline for one video into a fresh run folder.
    Used by both the single-video button and the batch-generate button so
    the two paths can never drift out of sync.

    `progress_slot`, if given, is an st.empty() placeholder that gets a
    live st.progress bar -- filling in (and re-labeled) after every scene
    finishes, so each video's own % completion animates in real time
    instead of the UI just sitting still until the whole thing is done.
    """
    if progress_slot is not None:
        progress_slot.progress(0, text=f"{label}: writing lesson plan…")

    def on_progress(scene_id, total_scenes, scene_title, success):
        if progress_slot is None:
            return
        pct = scene_id / total_scenes
        icon = "✓" if success else "⚠️"
        progress_slot.progress(
            pct, text=f"{label}: {icon} scene {scene_id}/{total_scenes} — {scene_title} ({pct * 100:.0f}%)"
        )

    output_dir = make_run_dir(chapter_topic)
    start = time.time()
    lesson, video_path = run_pipeline(
        topic=chapter_topic,
        language_key=selected_lang_key,
        language_label=selected_label,
        gender=gender,
        output_dir=output_dir,
        progress_callback=on_progress if progress_slot is not None else None,
        source_document=st.session_state.document_text if source_mode == "Upload a document" else None,
    )
    elapsed = time.time() - start
    if progress_slot is not None:
        progress_slot.progress(1.0, text=f"{label}: ✓ complete (100%)")
    status.write(f"✓ **{label}** done in {elapsed:.0f}s ({len(lesson.get('scenes', []))} scenes)")
    return lesson, video_path


# ---------------------------------------------------------------------------
# Main area
# ---------------------------------------------------------------------------

st.title("🎓 AI Technical Classroom Tutor")
st.write(
    "Turn any technical or academic topic -- or an uploaded document -- into a "
    "narrated, animated classroom-style video. Break it into chapters and "
    "generate one video per chapter instead of one giant video."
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
        disabled=not batch_selection,
    )

    if batch_clicked:
        overall_status = st.status(f"Generating {len(auto_batch)} videos...", expanded=True)
        completed = 0
        try:
            for i, (label, chapter_topic) in enumerate(auto_batch, start=1):
                overall_status.write(f"**Video {i}/{len(auto_batch)}: {label}**")
                progress_slot = st.empty()
                lesson, video_path = generate_one_video(label, chapter_topic, overall_status, progress_slot=progress_slot)
                st.session_state.lesson = lesson
                st.session_state.video_path = video_path
                st.session_state.selected_run_name = Path(video_path).parent.name
                completed += 1
                progress_slot.empty()  # clear the bar now that this video is playable
                show_live_video(label, video_path)

            overall_status.update(
                label=f"✓ All {len(auto_batch)} videos generated",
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
        disabled=not chosen_topic_for_video,
    )

    if generate_clicked:
        if not chosen_topic_for_video:
            st.error("Please enter a topic first.")
        else:
            status = st.status(f"Generating lesson for **{chosen_topic_for_video}**...", expanded=True)
            progress_slot = st.empty()
            try:
                lesson, video_path = generate_one_video(
                    chosen_topic_for_video, chosen_topic_for_video, status, progress_slot=progress_slot
                )
                st.session_state.lesson = lesson
                st.session_state.video_path = video_path
                st.session_state.selected_run_name = Path(video_path).parent.name
                status.update(label="Done", state="complete", expanded=False)
                progress_slot.empty()
            except Exception as exc:  # noqa: BLE001 - surface any pipeline error in the UI
                status.update(label="Generation failed", state="error", expanded=True)
                st.error(f"❌ {exc}")
                with st.expander("Full traceback"):
                    st.code(traceback.format_exc())

# ---------------------------------------------------------------------------
# Results — list of every stored video
# ---------------------------------------------------------------------------
# Lives entirely in the SIDEBAR, below the "Lesson settings" controls above
# -- not in the main content area. Clicking a title shows that video's
# player, download, and delete controls right there in the sidebar too;
# the main page never shows a video preview at all.

live_slot.empty()  # generation is over: the full interactive list below replaces the live one

video_runs = list_video_runs()  # oldest first
newest_first_runs = list(reversed(video_runs))

with st.sidebar:
    if newest_first_runs:
        st.markdown("---")
        st.subheader(f"Your videos ({len(newest_first_runs)})")
        st.caption("Click a title to preview it here.")
        st.toggle(
            "▶️ Autoplay next video",
            value=True,
            key="autoplay_next",
            help="When a video ends, the next one down the list starts automatically.",
        )

        st.download_button(
            f"⬇️ Download all {len(newest_first_runs)} (.zip)",
            data=build_videos_zip(newest_first_runs),
            file_name="lesson_videos.zip",
            mime="application/zip",
            use_container_width=True,
        )

        run_names = [r.name for r in newest_first_runs]

        # keep the selection valid across reruns: default to whatever was
        # just generated (video_path), else the newest video, else keep
        # whatever was selected before if it still exists.
        if st.session_state.selected_run_name not in run_names:
            if st.session_state.video_path and Path(st.session_state.video_path).parent.name in run_names:
                st.session_state.selected_run_name = Path(st.session_state.video_path).parent.name
            else:
                st.session_state.selected_run_name = run_names[0]

        for run_dir in newest_first_runs:
            is_selected = run_dir.name == st.session_state.selected_run_name
            is_current = (
                st.session_state.video_path
                and Path(st.session_state.video_path).resolve() == (run_dir / "final_lesson.mp4").resolve()
            )
            label_text = run_display_topic(run_dir) + ("  🆕" if is_current else "")
            if st.button(
                label_text,
                key=f"select_{run_dir.name}",
                use_container_width=True,
                type="primary" if is_selected else "secondary",
            ):
                st.session_state.selected_run_name = run_dir.name
                st.rerun()

        selected_run = next(r for r in newest_first_runs if r.name == st.session_state.selected_run_name)
        video_path = selected_run / "final_lesson.mp4"
        run_topic = run_display_topic(selected_run)

        st.markdown(f"**{run_topic}**")
        st.video(str(video_path))
        st.caption("⌨️ Shortcuts: Space/K play · J/L ±10s · ←/→ ±5s · ↑/↓ volume · M mute · F fullscreen · 0-9 jump · Shift+,/. speed")

        with open(video_path, "rb") as f:
            st.download_button(
                "⬇️ Download",
                data=f,
                file_name=f"{_slugify(run_topic)}.mp4",
                mime="video/mp4",
                use_container_width=True,
                key=f"dl_{selected_run.name}",
            )
        if st.button("🗑️ Delete", use_container_width=True, key=f"del_{selected_run.name}"):
            delete_run(selected_run)
            if st.session_state.video_path and Path(st.session_state.video_path).resolve() == video_path.resolve():
                st.session_state.video_path = None
                st.session_state.lesson = None
            st.session_state.selected_run_name = None
            st.rerun()

# ---------------------------------------------------------------------------
# Quiz — main page, based on whichever video is selected in the sidebar
# ---------------------------------------------------------------------------

if newest_first_runs and st.session_state.selected_run_name:
    quiz_run_dir = next((r for r in newest_first_runs if r.name == st.session_state.selected_run_name), None)

    if quiz_run_dir is not None:
        run_key = quiz_run_dir.name
        run_topic = run_display_topic(quiz_run_dir)

        st.markdown("---")
        st.subheader(f"📝 Quiz: {run_topic}")

        existing_quiz = st.session_state.quiz_by_run.get(run_key)

        if existing_quiz is None:
            quiz_lesson = load_lesson_for_run(quiz_run_dir)
            if quiz_lesson is None:
                st.caption("No saved lesson data for this video — can't generate a quiz.")
            else:
                num_q = st.slider(
                    "Number of questions", min_value=3, max_value=10, value=5, key=f"numq_{run_key}",
                )
                if st.button("🧠 Generate quiz for this video", key=f"genquiz_{run_key}"):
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

if newest_first_runs and st.session_state.selected_run_name:
    study_run_dir = next((r for r in newest_first_runs if r.name == st.session_state.selected_run_name), None)

    if study_run_dir is not None:
        s_key = study_run_dir.name
        s_topic = run_display_topic(study_run_dir)

        st.markdown("---")
        st.subheader(f"📚 Study materials: {s_topic}")

        pack = st.session_state.study_by_run.get(s_key)

        if pack is None:
            study_lesson = load_lesson_for_run(study_run_dir)
            if study_lesson is None:
                st.caption("No saved lesson data for this video — can't generate study materials.")
            else:
                st.caption("Get a summary, notes, flashcards and a flowchart built from this video's lesson.")
                num_cards = st.slider("Number of flashcards", 5, 20, 10, key=f"numfc_{s_key}")
                if st.button("✨ Generate study materials", key=f"genstudy_{s_key}", type="primary"):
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
                    with st.container(border=True):
                        st.markdown(f"### {card['front']}")
                        if revealed:
                            st.success(card["back"])
                        else:
                            st.caption("Try to recall the answer, then reveal it.")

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

if not st.session_state.subtopics_result and not newest_first_runs and not break_clicked:
    st.info(
        "Enter a topic, or switch to **Upload a document** in the sidebar. Click "
        "**Break into subtopics** to get a chapter list first, or just click "
        "**Generate video** below to make one video for the whole topic/document."
    )
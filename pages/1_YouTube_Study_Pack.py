"""
pages/1_YouTube_Study_Pack.py

Paste a YouTube URL -> summary, notes, flashcards, flowchart and quiz.

Streamlit picks this file up automatically as a second page (it shows in the
sidebar navigation) as long as it lives in a `pages/` folder next to
frontend.py. Run the app as usual:

    streamlit run frontend.py
"""

import html
import random
import re
import traceback

import streamlit as st

from agents.youtube_agent import (
    extract_video_id, fetch_title, fetch_transcript, generate_study_pack,
    flowchart_to_dot, notes_to_markdown,
)
from agents.lesson_agent import set_api_key, get_active_api_key, test_api_key
from google_auth import require_google_login, render_account_sidebar
from ui_theme import apply_theme, render_hero, render_feature_cards
import gdrive_store

st.set_page_config(page_title="Nexora AI — YouTube Study Pack", page_icon="▶️", layout="centered")

apply_theme()
require_google_login()
render_account_sidebar(on_logout=gdrive_store.clear_user_cache, key_prefix="yt")

st.sidebar.header("🔑 Groq")
if get_active_api_key():
    st.sidebar.success("🟢 Connected (your own key)")
    if st.sidebar.button("🔓 Disconnect key", use_container_width=True, key="yt_disconnect"):
        set_api_key("")
        st.session_state.groq_connected = False
        st.rerun()
else:
    yt_key = st.sidebar.text_input("Groq API key", type="password", placeholder="gsk_...", key="yt_groq_key")
    if st.sidebar.button("🔌 Connect", use_container_width=True, key="yt_connect"):
        try:
            test_api_key(yt_key)
            set_api_key(yt_key)
            st.session_state.groq_connected = True
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.sidebar.error(f"❌ {exc}")

# ---------------------------------------------------------------------------
# Session state (everything is cached per video id so tabs / reruns are cheap)
# ---------------------------------------------------------------------------

for key, default in {
    "yt_packs": {},        # {video_id: {"title", "url", "pack"}}
    "yt_current": None,    # video id currently displayed
    "yt_fc_order": {},     # {video_id: [card indexes in display order]}
    "yt_fc_pos": {},       # {video_id: position in that order}
    "yt_fc_show": {},      # {video_id: bool, answer revealed}
    "yt_quiz_round": {},   # {video_id: int, bumped on retake to reset radios}
    "yt_quiz_done": {},    # {video_id: bool}
}.items():
    if key not in st.session_state:
        st.session_state[key] = default

# ---------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------

render_hero(
    badge="▶️ Nexora AI · Video Notes",
    title="YouTube Study Pack",
    subtitle="Paste any YouTube lecture URL with captions to instantly generate a summary, structured notes, flashcards, flowchart, and quiz.",
    pills=[
        ("🟢 Groq Connected" if get_active_api_key() else "🔑 Connect Groq key", "green" if get_active_api_key() else "amber"),
        ("🃏 Interactive flashcards", "indigo"),
        ("📝 Auto-graded quiz", "cyan"),
    ],
)

url = st.text_input("YouTube URL", placeholder="https://www.youtube.com/watch?v=...")

col_a, col_b = st.columns(2)
num_flashcards = col_a.slider("Flashcards", 5, 20, 10)
num_questions = col_b.slider("Quiz questions", 3, 10, 5)

def _clean_subtitle_text(raw: str) -> str:
    """Strips SRT/VTT headers, cue numbers, and timestamps from uploaded transcript files."""
    lines = []
    for line in raw.splitlines():
        s = line.strip()
        if not s or s.upper() == "WEBVTT" or s.isdigit() or "-->" in s:
            continue
        s = re.sub(r"<[^>]+>", "", s)
        if s:
            lines.append(s)
    return " ".join(lines)


with st.expander("📋 Paste or upload transcript (use if auto-fetch is blocked on cloud)", expanded=st.session_state.get("yt_show_manual", False)):
    st.caption(
        "On YouTube: click **...more** under the video → **Show transcript** → copy the text and paste below "
        "(or upload a `.txt`, `.srt`, or `.vtt` transcript file)."
    )
    uploaded_transcript = st.file_uploader(
        "Upload transcript file (optional)",
        type=["txt", "srt", "vtt"],
        key="yt_transcript_file",
    )
    manual_transcript = st.text_area(
        "Transcript text",
        height=160,
        placeholder="Optional. If filled in (or uploaded above), this is used instead of fetching captions from YouTube.",
    )

if not get_active_api_key():
    st.warning("🔑 Connect your own Groq API key in the sidebar first.")

if st.button("✨ Generate study pack", type="primary", use_container_width=True, disabled=(not url.strip() or not get_active_api_key())):
    try:
        video_id = extract_video_id(url)
        with st.status("Working…", expanded=True) as status:
            status.write("Fetching transcript…")
            file_text = ""
            if uploaded_transcript is not None:
                raw_bytes = uploaded_transcript.read()
                file_text = _clean_subtitle_text(raw_bytes.decode("utf-8", errors="ignore"))
            transcript = manual_transcript.strip() or file_text.strip() or fetch_transcript(video_id)
            title = fetch_title(video_id)
            status.write(f"**{title}** — {len(transcript):,} characters of transcript.")

            pack = generate_study_pack(
                transcript, title=title,
                num_flashcards=num_flashcards, num_questions=num_questions,
                progress=status.write,
            )
            status.update(label="Study pack ready", state="complete", expanded=False)

        st.session_state.yt_show_manual = False
        st.session_state.yt_packs[video_id] = {"title": title, "url": url.strip(), "pack": pack}
        st.session_state.yt_current = video_id
        # fresh flashcard / quiz state for this video
        st.session_state.yt_fc_order[video_id] = list(range(len(pack["flashcards"])))
        st.session_state.yt_fc_pos[video_id] = 0
        st.session_state.yt_fc_show[video_id] = False
        st.session_state.yt_quiz_round[video_id] = st.session_state.yt_quiz_round.get(video_id, 0) + 1
        st.session_state.yt_quiz_done[video_id] = False
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        if "blocked the transcript request" in msg.lower():
            st.session_state.yt_show_manual = True
            st.warning(
                "YouTube blocks automatic transcript requests from cloud servers (like Streamlit Cloud). "
                "Open **Paste or upload transcript** above to paste the YouTube transcript (click **...more → Show transcript** on YouTube) "
                "or upload a `.txt` / `.srt` / `.vtt` file, then click **Generate study pack** again."
            )
        else:
            st.error(f"❌ {exc}")
            with st.expander("Full traceback"):
                st.code(traceback.format_exc())

# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

vid = st.session_state.yt_current
if not vid or vid not in st.session_state.yt_packs:
    render_feature_cards([
        ("🔗", "Paste a Link", "Works with any YouTube tutorial, lecture, or explainer video that has captions."),
        ("🗒️", "Notes & Flowchart", "Get crisp bullet notes you can download as Markdown plus a visual concept flowchart."),
        ("🧠", "Active Recall", "Test yourself right away with shuffled flashcards and a scored multiple-choice quiz."),
    ])
    st.stop()

entry = st.session_state.yt_packs[vid]
pack, title = entry["pack"], entry["title"]

st.markdown("---")
st.subheader(title)

if len(st.session_state.yt_packs) > 1:
    ids = list(st.session_state.yt_packs)
    chosen = st.selectbox(
        "Earlier study packs this session",
        ids,
        index=ids.index(vid),
        format_func=lambda i: st.session_state.yt_packs[i]["title"],
    )
    if chosen != vid:
        st.session_state.yt_current = chosen
        st.rerun()

tab_sum, tab_notes, tab_cards, tab_flow, tab_quiz = st.tabs(
    ["📄 Summary", "🗒️ Notes", "🃏 Flashcards", "🔀 Flowchart", "📝 Quiz"]
)

# --- Summary ---------------------------------------------------------------
with tab_sum:
    try:
        st.video(entry["url"])
    except Exception:  # noqa: BLE001 - embedding is a nicety only
        pass
    st.write(pack["summary"])
    if pack["key_takeaways"]:
        st.markdown("**Key takeaways**")
        for t in pack["key_takeaways"]:
            st.markdown(f"- {t}")

# --- Notes -----------------------------------------------------------------
with tab_notes:
    for sec in pack["notes"]:
        st.markdown(f"#### {sec['heading']}")
        for p in sec["points"]:
            st.markdown(f"- {p}")
    st.download_button(
        "⬇️ Download notes + flashcards (.md)",
        data=notes_to_markdown(pack, title, entry["url"]),
        file_name="study_notes.md",
        mime="text/markdown",
        use_container_width=True,
    )

# --- Flashcards ------------------------------------------------------------
def _fc_move(delta):
    order = st.session_state.yt_fc_order[vid]
    st.session_state.yt_fc_pos[vid] = (st.session_state.yt_fc_pos[vid] + delta) % len(order)
    st.session_state.yt_fc_show[vid] = False


def _fc_flip():
    st.session_state.yt_fc_show[vid] = not st.session_state.yt_fc_show[vid]


def _fc_shuffle():
    order = st.session_state.yt_fc_order[vid]
    random.shuffle(order)
    st.session_state.yt_fc_pos[vid] = 0
    st.session_state.yt_fc_show[vid] = False


with tab_cards:
    cards = pack["flashcards"]
    if not cards:
        st.caption("No flashcards were generated for this video.")
    else:
        order = st.session_state.yt_fc_order[vid]
        pos = st.session_state.yt_fc_pos[vid]
        card = cards[order[pos]]

        st.progress((pos + 1) / len(order), text=f"Card {pos + 1} of {len(order)}")
        yt_back_html = (
            f'<div class="nx-fc-back">{html.escape(card["back"])}</div>'
            if st.session_state.yt_fc_show[vid]
            else '<div class="nx-fc-back" style="color:#64748B;font-size:0.86rem;">Try to recall the answer, then click Reveal.</div>'
        )
        st.markdown(
            f'<div class="nx-flashcard">'
            f'<div class="nx-fc-label">Flashcard {pos + 1} of {len(order)}</div>'
            f'<div class="nx-fc-front">{html.escape(card["front"])}</div>'
            f'{yt_back_html}'
            f'</div>',
            unsafe_allow_html=True,
        )

        c1, c2, c3, c4 = st.columns(4)
        c1.button("⬅️ Prev", on_click=_fc_move, args=(-1,), use_container_width=True, key=f"fcp_{vid}")
        c2.button(
            "🙈 Hide" if st.session_state.yt_fc_show[vid] else "👀 Reveal",
            on_click=_fc_flip, use_container_width=True, key=f"fcf_{vid}",
        )
        c3.button("Next ➡️", on_click=_fc_move, args=(1,), use_container_width=True, key=f"fcn_{vid}")
        c4.button("🔀 Shuffle", on_click=_fc_shuffle, use_container_width=True, key=f"fcs_{vid}")

# --- Flowchart -------------------------------------------------------------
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

# --- Quiz ------------------------------------------------------------------
with tab_quiz:
    questions = pack["quiz"]
    if not questions:
        st.caption("No quiz questions were generated for this video.")
    else:
        rnd = st.session_state.yt_quiz_round.get(vid, 0)
        done = st.session_state.yt_quiz_done.get(vid, False)

        answers = {}
        for q in questions:
            st.markdown(f"**{q['id']}. {q['question']}**")
            choice = st.radio(
                "Select an answer", q["options"], index=None,
                key=f"ytq_{vid}_{rnd}_{q['id']}", label_visibility="collapsed", disabled=done,
            )
            answers[q["id"]] = choice

            if done:
                correct = q["options"][q["correct_index"]]
                if choice == correct:
                    st.success(f"✓ Correct — {q['explanation']}")
                else:
                    st.error(f"✗ Correct answer: **{correct}** — {q['explanation']}")
            st.write("")

        if not done:
            all_answered = all(a is not None for a in answers.values())
            if st.button("✅ Submit quiz", type="primary", use_container_width=True,
                         disabled=not all_answered, key=f"ytsub_{vid}_{rnd}"):
                st.session_state.yt_quiz_done[vid] = True
                st.rerun()
            if not all_answered:
                st.caption(f"Answer all {len(questions)} questions to submit.")
        else:
            score = sum(1 for q in questions if answers[q["id"]] == q["options"][q["correct_index"]])
            st.metric("Your score", f"{score} / {len(questions)}", f"{score / len(questions) * 100:.0f}%")
            if st.button("🔄 Retake", use_container_width=True, key=f"ytretake_{vid}_{rnd}"):
                st.session_state.yt_quiz_round[vid] = rnd + 1
                st.session_state.yt_quiz_done[vid] = False
                st.rerun()
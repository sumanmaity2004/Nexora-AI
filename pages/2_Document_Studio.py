"""
pages/2_Document_Studio.py

Upload a document, then: ask questions (hybrid RAG), get a summary, notes,
flashcards, a flowchart, and a quiz -- no video generation involved.
Long documents are condensed section-by-section first, so the study
materials cover the whole document.
"""

import random
import re
import traceback
from pathlib import Path

import streamlit as st

from document_tools import extract_document_text
from agents.lesson_agent import (
    generate_quiz, set_api_key, get_active_api_key, test_api_key,
)
from agents.youtube_agent import generate_study_pack, flowchart_to_dot, notes_to_markdown
from agents.document_agent import (
    answer_question, build_index, condense_document,
    semantic_search_available, MAX_CONDENSED_CHARS,
)
from google_auth import require_google_login, render_account_sidebar
from ui_theme import apply_theme, render_hero, render_feature_cards
import gdrive_store

st.set_page_config(page_title="Nexora AI — Document Studio", page_icon="📚", layout="centered")

apply_theme()
require_google_login()
render_account_sidebar(on_logout=gdrive_store.clear_user_cache, key_prefix="ds")


def _slug(text, n=40):
    return (re.sub(r"[^a-zA-Z0-9]+", "-", text.lower()).strip("-") or "document")[:n]


def document_as_lesson(text: str, title: str) -> dict:
    """Wraps raw document text in the lesson shape generate_quiz() expects."""
    parts = [text[i:i + 2500] for i in range(0, len(text), 2500)]
    return {
        "topic": title,
        "learning_objectives": [],
        "scenes": [{"title": f"Section {i}", "narration": p} for i, p in enumerate(parts, start=1)],
    }


# ---- session state ---------------------------------------------------------
DEFAULTS = {
    "ds_key": None, "ds_text": None, "ds_name": None,
    "ds_index": None,        # hybrid-RAG index (chunks + embeddings)
    "ds_condensed": None,    # map-reduce condensed text for long documents
    "ds_chat": [], "ds_pack": None, "ds_quiz": None,
    "ds_answers": {}, "ds_submitted": False, "ds_cards": [],
}
for k, v in DEFAULTS.items():
    st.session_state.setdefault(k, v)


def reset_outputs():
    st.session_state.update(
        ds_index=None, ds_condensed=None, ds_chat=[], ds_pack=None,
        ds_quiz=None, ds_answers={}, ds_submitted=False, ds_cards=[],
    )


# ---- sidebar: connect + upload --------------------------------------------
st.sidebar.header("🔑 Groq")
if get_active_api_key():
    st.sidebar.success("🟢 Connected (your own key)")
    if st.sidebar.button("🔓 Disconnect key", use_container_width=True, key="ds_disconnect"):
        set_api_key("")
        st.session_state.groq_connected = False
        st.rerun()
else:
    pasted = st.sidebar.text_input("Groq API key", type="password", placeholder="gsk_...")
    if st.sidebar.button("🔌 Connect", use_container_width=True):
        try:
            test_api_key(pasted)
            set_api_key(pasted)
            st.session_state.groq_connected = True
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.sidebar.error(f"❌ {exc}")

st.sidebar.markdown("---")
st.sidebar.header("📄 Document")
uploaded = st.sidebar.file_uploader(
    "Upload a document",
    type=["pdf", "docx", "txt", "md", "png", "jpg", "jpeg", "webp", "bmp", "tiff"],
)

if uploaded is not None:
    doc_key = f"{uploaded.name}:{uploaded.size}"
    if st.session_state.ds_key != doc_key:
        reset_outputs()
        with st.sidebar, st.spinner("Reading and indexing document..."):
            try:
                extracted = extract_document_text(uploaded)
                st.session_state.ds_text = extracted
                st.session_state.ds_name = uploaded.name
                st.session_state.ds_index = build_index(extracted)
            except Exception as exc:  # noqa: BLE001
                st.error(f"❌ {exc}")
                st.session_state.ds_text = None
                st.session_state.ds_name = None
        st.session_state.ds_key = doc_key
    if st.session_state.ds_text:
        idx = st.session_state.ds_index
        st.sidebar.caption(f"Extracted {len(st.session_state.ds_text):,} characters from **{uploaded.name}**")
        if idx and idx["chunks"]:
            mode = "semantic + keyword" if idx["vecs"] is not None else "keyword only"
            st.sidebar.caption(f"🔎 {len(idx['chunks'])} chunks indexed ({mode} search)")
        else:
            st.sidebar.caption("🔎 Short document — sent to the model whole")
elif st.session_state.ds_key is not None:
    st.session_state.update(ds_key=None, ds_text=None, ds_name=None)
    reset_outputs()

# ---- main -------------------------------------------------------------------
render_hero(
    badge="📚 Nexora AI · Document Studio",
    title="Document Studio",
    subtitle="Upload PDFs, Word docs, Markdown, or scanned images to chat with hybrid RAG search and generate complete study kits.",
    pills=[
        ("🟢 Groq Connected" if get_active_api_key() else "🔑 Connect Groq key", "green" if get_active_api_key() else "amber"),
        ("🔎 Hybrid RAG Q&A", "indigo"),
        ("🖼️ OCR support", "cyan"),
    ],
)

text, name = st.session_state.ds_text, st.session_state.ds_name

if not text:
    render_feature_cards([
        ("📄", "Upload Any File", "Supports PDF, DOCX, TXT, MD, and images (PNG/JPG/etc.) with automatic OCR fallback."),
        ("💬", "Ask Anything", "Chat directly with your document and inspect the exact excerpts used for each answer."),
        ("✨", "Study Pack + Quiz", "Long files are condensed section-by-section so summaries, notes, and quizzes cover it all."),
    ])
    st.stop()
if not get_active_api_key():
    st.warning("Connect your Groq API key in the sidebar (or on the main page) first.")
    st.stop()

title = Path(name).stem.replace("_", " ").replace("-", " ")


def get_study_source() -> str:
    """The text the study tools run on: the document itself if it's short,
    otherwise a map-reduce condensed version covering the whole document
    (computed once, then cached)."""
    if len(text) <= MAX_CONDENSED_CHARS:
        return text
    if st.session_state.ds_condensed is None:
        bar = st.progress(0, text="Condensing long document section by section…")

        def on_progress(done, total):
            bar.progress(done / total, text=f"Condensing long document… section {done}/{total}")

        st.session_state.ds_condensed = condense_document(text, progress_cb=on_progress)
        bar.empty()
    return st.session_state.ds_condensed


if len(text) > MAX_CONDENSED_CHARS and st.session_state.ds_condensed is None:
    st.caption(
        "ℹ️ This is a long document. The first time you generate study materials or a quiz, it "
        "is condensed section by section so they cover the whole thing (takes a minute)."
    )

tab_ask, tab_sum, tab_notes, tab_cards, tab_flow, tab_quiz = st.tabs(
    ["💬 Ask", "📄 Summary", "🗒️ Notes", "🃏 Flashcards", "🔀 Flowchart", "📝 Quiz"]
)

# --- Ask ---------------------------------------------------------------------
with tab_ask:
    def show_sources(sources):
        if sources:
            with st.expander(f"📎 {len(sources)} excerpts used"):
                for i, s in enumerate(sources, start=1):
                    st.caption(f"Excerpt {i}")
                    st.text(s if len(s) <= 700 else s[:700] + "…")

    for m in st.session_state.ds_chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            show_sources(m.get("sources"))

    question = st.chat_input("Ask something about this document...")
    if question:
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            with st.spinner("Thinking..."):
                try:
                    reply, sources = answer_question(
                        st.session_state.ds_index, question,
                        history=st.session_state.ds_chat, filename=name,
                    )
                except Exception as exc:  # noqa: BLE001
                    reply, sources = f"❌ {exc}", []
            st.markdown(reply)
            show_sources(sources)
        st.session_state.ds_chat += [
            {"role": "user", "content": question},
            {"role": "assistant", "content": reply, "sources": sources},
        ]

    if st.session_state.ds_chat and st.button("🗑️ Clear chat"):
        st.session_state.ds_chat = []
        st.rerun()

# --- Study pack: summary / notes / flashcards / flowchart share one generation ---
pack = st.session_state.ds_pack


def need_pack(label):
    st.caption(f"Generate the study pack to see {label}.")
    n = st.slider("Number of flashcards", 5, 20, 10, key=f"nfc_{label}")
    if st.button("✨ Generate study pack", type="primary", key=f"gen_{label}"):
        try:
            source = get_study_source()
            with st.spinner("Writing summary, notes, flashcards and flowchart..."):
                new_pack = generate_study_pack(
                    source, title=title, num_flashcards=n, num_questions=0,
                )
            st.session_state.ds_pack = new_pack
            st.session_state.ds_cards = list(range(len(new_pack["flashcards"])))
            st.rerun()
        except Exception as exc:  # noqa: BLE001
            st.error(f"❌ {exc}")
            with st.expander("Full traceback"):
                st.code(traceback.format_exc())


with tab_sum:
    if pack is None:
        need_pack("summary")
    else:
        st.write(pack["summary"])
        if pack["key_takeaways"]:
            st.markdown("**Key takeaways**")
            for t in pack["key_takeaways"]:
                st.markdown(f"- {t}")

with tab_notes:
    if pack is None:
        need_pack("notes")
    else:
        for sec in pack["notes"]:
            st.markdown(f"#### {sec['heading']}")
            for pt in sec["points"]:
                st.markdown(f"- {pt}")
        st.download_button(
            "⬇️ Download notes + flashcards (.md)",
            data=notes_to_markdown(pack, title, "Document Studio"),
            file_name=f"{_slug(title)}_notes.md", mime="text/markdown",
            use_container_width=True,
        )

with tab_cards:
    if pack is None:
        need_pack("flashcards")
    elif not pack["flashcards"]:
        st.caption("No flashcards were generated.")
    else:
        if st.button("🔀 Shuffle"):
            random.shuffle(st.session_state.ds_cards)
        for idx in st.session_state.ds_cards:
            card = pack["flashcards"][idx]
            with st.expander(card["front"]):
                st.success(card["back"])

with tab_flow:
    if pack is None:
        need_pack("flowchart")
    elif not pack["flowchart"]["nodes"]:
        st.caption("No flowchart could be built for this document.")
    else:
        fc = pack["flowchart"]
        if fc["title"]:
            st.markdown(f"**{fc['title']}**")
        dot = flowchart_to_dot(fc)
        st.graphviz_chart(dot, use_container_width=True)
        with st.expander("Graphviz source"):
            st.code(dot, language="dot")

    if pack is not None and st.button("🗑️ New study pack"):
        st.session_state.ds_pack = None
        st.session_state.ds_cards = []
        st.rerun()

# --- Quiz ---------------------------------------------------------------------
with tab_quiz:
    quiz = st.session_state.ds_quiz
    if quiz is None:
        num_q = st.slider("Number of questions", 3, 10, 5)
        if st.button("🧠 Generate quiz", type="primary"):
            try:
                source = get_study_source()
                with st.spinner("Writing quiz questions..."):
                    st.session_state.ds_quiz = generate_quiz(
                        document_as_lesson(source, title), num_questions=num_q,
                    )
                st.session_state.ds_answers = {}
                st.session_state.ds_submitted = False
                st.rerun()
            except Exception as exc:  # noqa: BLE001
                st.error(f"❌ {exc}")
                with st.expander("Full traceback"):
                    st.code(traceback.format_exc())
    else:
        questions = quiz["quiz"]
        answers, submitted = st.session_state.ds_answers, st.session_state.ds_submitted

        for q in questions:
            st.markdown(f"**{q['id']}. {q['question']}**")
            prev = answers.get(q["id"])
            choice = st.radio(
                "Select an answer", q["options"],
                index=q["options"].index(prev) if prev in q["options"] else None,
                key=f"dsq_{q['id']}", label_visibility="collapsed", disabled=submitted,
            )
            if choice is not None:
                answers[q["id"]] = choice
            if submitted:
                correct = q["options"][q["correct_index"]]
                if answers.get(q["id"]) == correct:
                    st.success(f"✓ Correct — {q['explanation']}")
                else:
                    st.error(f"✗ Correct answer: **{correct}** — {q['explanation']}")
            st.write("")

        c1, c2 = st.columns(2)
        with c1:
            if not submitted:
                if st.button("✅ Submit", type="primary", use_container_width=True,
                             disabled=len(answers) < len(questions)):
                    st.session_state.ds_submitted = True
                    st.rerun()
                if len(answers) < len(questions):
                    st.caption(f"Answer all {len(questions)} to submit.")
            elif st.button("🔄 Retake", use_container_width=True):
                st.session_state.ds_answers, st.session_state.ds_submitted = {}, False
                st.rerun()
        with c2:
            if st.button("🗑️ New quiz", use_container_width=True):
                st.session_state.ds_quiz = None
                st.session_state.ds_answers, st.session_state.ds_submitted = {}, False
                st.rerun()

        if submitted:
            score = sum(1 for q in questions if answers.get(q["id"]) == q["options"][q["correct_index"]])
            st.markdown("---")
            st.metric("Your score", f"{score} / {len(questions)}", f"{score / len(questions) * 100:.0f}%")
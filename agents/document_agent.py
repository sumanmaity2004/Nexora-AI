"""
agents/document_agent.py

Document Q&A (hybrid RAG) and long-document condensing (map-reduce).

Q&A:
  - Small documents (<= FULL_DOC_LIMIT chars) are sent to the model whole.
  - Larger ones are chunked; chunks are ranked by BOTH keyword (TF-IDF) and
    semantic similarity (sentence-transformers embeddings, if installed),
    merged with reciprocal rank fusion. Without sentence-transformers it
    silently falls back to keyword-only ranking.

Condensing:
  - condense_document() summarizes a long document section by section so
    summary / notes / flashcards / flowchart / quiz can cover the WHOLE
    document instead of only its head and tail.
"""

import math
import re
from collections import Counter

from agents.lesson_agent import _get_client, _call_groq

# ---- tuning knobs ----------------------------------------------------------
CHUNK_SIZE = 1500
CHUNK_OVERLAP = 200
TOP_K = 5
FULL_DOC_LIMIT = 12000        # chars; at or below this, skip retrieval entirely
MAX_HISTORY_TURNS = 6
EMBED_MODEL = "all-MiniLM-L6-v2"
RRF_K = 60                    # reciprocal-rank-fusion constant

SECTION_CHARS = 12000         # target size of each map-reduce section
MAX_SECTIONS = 20             # caps the number of Groq calls when condensing
MAX_CONDENSED_CHARS = 24000   # condensed output size (matches the page's study cap)

_STOP = set("""a an the and or but if of to in on at by for with from as is are was were be been
being it its this that these those i you he she we they what which who whom how why when where
do does did can could should would will shall may might not no so than then there about into
over under again more most such only own same too very""".split())

QA_SYSTEM_PROMPT = """You are a helpful teaching assistant answering questions about a document
the student uploaded.

Rules:
- Base your answer on the DOCUMENT CONTEXT provided. Quote or paraphrase it, and mention
  the excerpt number (e.g. [Excerpt 2]) when you rely on a specific excerpt.
- If the context does not contain the answer, say so plainly. You may then add a short,
  clearly labelled "From general knowledge:" note, but never present it as being from
  the document.
- Be clear and concise. Use short paragraphs or bullets, and code blocks for code.
"""

SECTION_SUMMARY_SYSTEM = """You condense one section of a larger document for a student's study
materials. Keep every important concept, definition, formula, step, example, name and number.
Drop filler and repetition. Write plain prose or tight bullet points. No preamble."""

SECTION_SUMMARY_USER = """Condense this section (part {i} of {n}) into at most {max_words} words:

\"\"\"
{section}
\"\"\"
"""

# ---- embeddings (optional) -------------------------------------------------
_embedder = None
_embedder_failed = False


def _get_embedder():
    """Lazily loads the sentence-transformers model once. Returns None if the
    package isn't installed (or fails to load) so callers fall back to
    keyword-only retrieval."""
    global _embedder, _embedder_failed
    if _embedder is not None or _embedder_failed:
        return _embedder
    try:
        from sentence_transformers import SentenceTransformer
        _embedder = SentenceTransformer(EMBED_MODEL)
    except Exception as exc:  # noqa: BLE001 - ImportError, download failure, etc.
        _embedder_failed = True
        print(f"⚠  Semantic search unavailable, using keyword search only ({exc})")
    return _embedder


def semantic_search_available() -> bool:
    return _get_embedder() is not None


# ---- chunking + indexing ---------------------------------------------------

def _tokens(text: str) -> list:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 1 and w not in _STOP]


def chunk_document(text: str) -> list:
    """Splits text into ~CHUNK_SIZE-char chunks with overlap, preferring to
    break at newlines/spaces rather than mid-word."""
    text = (text or "").strip()
    chunks, start = [], 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        if end < len(text):
            brk = text.rfind("\n", start + CHUNK_SIZE // 2, end)
            if brk == -1:
                brk = text.rfind(" ", start + CHUNK_SIZE // 2, end)
            if brk != -1:
                end = brk
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return [c for c in chunks if c]


def build_index(text: str) -> dict:
    """Prepares a document for Q&A. Call once per upload and reuse the result
    for every question (embedding is the slow part).

    Returns {"text", "chunks", "counters", "df", "vecs"}; "vecs" is a
    normalized numpy array, or None (small document / no embeddings).
    """
    text = (text or "").strip()
    index = {"text": text, "chunks": [], "counters": [], "df": Counter(), "vecs": None}
    if len(text) <= FULL_DOC_LIMIT:
        return index  # sent whole -- no retrieval structures needed

    chunks = chunk_document(text)
    counters = [Counter(_tokens(c)) for c in chunks]
    df = Counter()
    for ct in counters:
        df.update(ct.keys())
    index.update(chunks=chunks, counters=counters, df=df)

    embedder = _get_embedder()
    if embedder is not None:
        index["vecs"] = embedder.encode(chunks, normalize_embeddings=True, batch_size=32)
    return index


# ---- retrieval --------------------------------------------------------------

def _rank_keyword(index: dict, query: str) -> list:
    """Chunk indices ranked best-first by TF-IDF score (zero-score chunks omitted)."""
    q_tokens = set(_tokens(query))
    n, df = len(index["chunks"]), index["df"]
    scored = []
    for i, ct in enumerate(index["counters"]):
        score = sum(
            (1 + math.log(ct[t])) * math.log(1 + n / df[t])
            for t in q_tokens if t in ct
        )
        if score > 0:
            scored.append((score, i))
    return [i for _, i in sorted(scored, reverse=True)]


def _rank_semantic(index: dict, query: str) -> list:
    """Chunk indices ranked best-first by embedding cosine similarity."""
    embedder = _get_embedder()
    if embedder is None or index["vecs"] is None:
        return []
    import numpy as np
    q = embedder.encode([query], normalize_embeddings=True)[0]
    sims = index["vecs"] @ q
    return [int(i) for i in np.argsort(sims)[::-1]]


def retrieve(index: dict, query: str, top_k: int = TOP_K) -> list:
    """Hybrid retrieval: merges the keyword and semantic rankings with
    reciprocal rank fusion, returns the top_k chunks in document order."""
    fused = Counter()
    for ranking in (_rank_keyword(index, query), _rank_semantic(index, query)):
        for rank, chunk_id in enumerate(ranking[: top_k * 4]):
            fused[chunk_id] += 1.0 / (RRF_K + rank)

    if not fused:
        return index["chunks"][:top_k]
    best = [i for i, _ in fused.most_common(top_k)]
    return [index["chunks"][i] for i in sorted(best)]


# ---- question answering -----------------------------------------------------

def answer_question(index: dict, question: str, history: list = None, filename: str = None):
    """Answers `question` about the indexed document.

    history: [{"role": "user"|"assistant", "content": str, ...}, ...]
    Returns (answer_text, excerpts_used) -- excerpts_used is [] when the whole
    document was sent.
    """
    history = (history or [])[-MAX_HISTORY_TURNS * 2:]

    if not index["chunks"]:
        context, excerpts = index["text"], []
    else:
        # include the previous user question so follow-ups like "explain that more" still retrieve well
        prev_user = next((m["content"] for m in reversed(history) if m["role"] == "user"), "")
        excerpts = retrieve(index, f"{prev_user} {question}")
        context = "\n\n".join(f"[Excerpt {i}]\n{c}" for i, c in enumerate(excerpts, start=1))

    name_note = f" ({filename})" if filename else ""
    messages = [{"role": "system", "content": QA_SYSTEM_PROMPT}]
    messages += [{"role": m["role"], "content": m["content"]} for m in history]
    messages.append({
        "role": "user",
        "content": f'DOCUMENT CONTEXT{name_note}:\n"""\n{context}\n"""\n\nQUESTION: {question}',
    })

    return _call_groq(_get_client(), messages).strip(), excerpts


# ---- map-reduce condensing --------------------------------------------------

def condense_document(text: str, target_chars: int = MAX_CONDENSED_CHARS, progress_cb=None) -> str:
    """Returns `text` unchanged if it already fits in `target_chars`;
    otherwise splits it into at most MAX_SECTIONS sections, summarizes each
    with Groq, and joins the summaries. The result covers the whole document
    and fits the study-pack / quiz input limits.

    progress_cb(done, total) is called after each section (for a progress bar).
    If a section's call fails, that section's opening text is used instead,
    so one bad call never kills the whole run.
    """
    text = (text or "").strip()
    if len(text) <= target_chars:
        return text

    n = min(MAX_SECTIONS, max(2, math.ceil(len(text) / SECTION_CHARS)))
    size = math.ceil(len(text) / n)
    sections = [text[i:i + size] for i in range(0, len(text), size)]
    n = len(sections)
    per_section_chars = target_chars // n
    max_words = max(80, per_section_chars // 6)

    client = _get_client()
    parts = []
    for i, section in enumerate(sections, start=1):
        messages = [
            {"role": "system", "content": SECTION_SUMMARY_SYSTEM},
            {"role": "user", "content": SECTION_SUMMARY_USER.format(
                i=i, n=n, max_words=max_words, section=section)},
        ]
        try:
            summary = _call_groq(client, messages).strip()
        except Exception as exc:  # noqa: BLE001
            print(f"⚠  Section {i}/{n} summary failed ({exc}); using its opening text instead.")
            summary = section[:per_section_chars]
        parts.append(f"[Part {i}/{n}]\n{summary[:per_section_chars * 2]}")
        if progress_cb:
            progress_cb(i, n)

    return "\n\n".join(parts)
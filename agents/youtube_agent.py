"""
agents/youtube_agent.py

Turns a YouTube URL into a study pack: summary, notes, flashcards, a
flowchart and a quiz.

Pipeline:
  URL -> video id -> transcript (youtube-transcript-api)
      -> (long videos) condensed chunk-by-chunk
      -> two LLM calls returning JSON:
           1. summary + key takeaways + notes + flowchart
           2. flashcards + quiz
      -> validated / normalized dict ready for the UI

Needs:  pip install youtube-transcript-api openai python-dotenv
Env:    GROQ_API_KEY     (used with Groq's OpenAI-compatible endpoint, where
                          the model id `openai/gpt-oss-120b` lives)
        OPENAI_API_KEY   (fallback, only if GROQ_API_KEY isn't set)
        LLM_MODEL        (optional, default openai/gpt-oss-120b)
        LLM_BASE_URL     (optional, override the API endpoint)
"""

import json
import os
import re
import textwrap
import time
import urllib.parse
import urllib.request

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

MODEL = os.environ.get("LLM_MODEL", "openai/gpt-oss-120b")
GROQ_BASE_URL = "https://api.groq.com/openai/v1"

DIRECT_LIMIT = 14000   # transcripts up to this many chars go to the LLM as-is
CHUNK_CHARS = 10000    # longer ones are condensed in chunks of this size

_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


# ---------------------------------------------------------------------------
# URL / transcript
# ---------------------------------------------------------------------------

def extract_video_id(url: str) -> str:
    """Accepts watch / youtu.be / shorts / embed / live URLs or a bare id."""
    url = (url or "").strip()
    if _VIDEO_ID_RE.match(url):
        return url

    parsed = urllib.parse.urlparse(url if "://" in url else f"https://{url}")
    host = re.sub(r"^(www\.|m\.|music\.)", "", parsed.netloc.lower())
    parts = [p for p in parsed.path.split("/") if p]
    vid = None

    if host == "youtu.be" and parts:
        vid = parts[0]
    elif host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        if parts and parts[0] == "watch":
            vid = urllib.parse.parse_qs(parsed.query).get("v", [None])[0]
        elif len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
            vid = parts[1]

    if not vid or not _VIDEO_ID_RE.match(vid):
        raise ValueError("That doesn't look like a valid YouTube video URL.")
    return vid


def fetch_title(video_id: str) -> str:
    """Video title via YouTube's public oEmbed endpoint (no API key)."""
    try:
        watch = f"https://www.youtube.com/watch?v={video_id}"
        oembed = "https://www.youtube.com/oembed?format=json&url=" + urllib.parse.quote(watch, safe="")
        with urllib.request.urlopen(oembed, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8")).get("title") or "YouTube video"
    except Exception:  # noqa: BLE001 - title is cosmetic only
        return "YouTube video"


def _clean_transcript(text: str) -> str:
    text = re.sub(r"\[(?:music|applause|laughter)\]", " ", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()


def fetch_transcript(video_id: str) -> str:
    """Fetches the video's captions as plain text (manual captions preferred,
    auto-generated otherwise; any language if English/Hindi aren't there).
    Raises RuntimeError with a friendly message on failure."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError as exc:
        raise RuntimeError("Needs the `youtube-transcript-api` package: pip install youtube-transcript-api") from exc

    prefer = ["en", "en-US", "en-GB", "hi"]
    try:
        if hasattr(YouTubeTranscriptApi, "list"):          # v1.x API
            transcript_list = YouTubeTranscriptApi().list(video_id)
        else:                                              # older API
            transcript_list = YouTubeTranscriptApi.list_transcripts(video_id)

        try:
            transcript = transcript_list.find_transcript(prefer)
        except Exception:  # noqa: BLE001 - fall back to whatever exists
            transcript = next(iter(transcript_list))

        fetched = transcript.fetch()
        pieces = []
        for s in fetched:
            pieces.append(s["text"] if isinstance(s, dict) else s.text)
        text = _clean_transcript(" ".join(pieces))
    except Exception as exc:  # noqa: BLE001
        name = type(exc).__name__
        if name == "TranscriptsDisabled":
            raise RuntimeError("This video has captions turned off, so there's no transcript to read.") from exc
        if name in ("NoTranscriptFound", "NoTranscriptAvailable"):
            raise RuntimeError("No usable transcript was found for this video.") from exc
        if name in ("VideoUnavailable", "VideoUnplayable"):
            raise RuntimeError("This video is unavailable (private, removed or region-locked).") from exc
        if name in ("RequestBlocked", "IpBlocked"):
            raise RuntimeError(
                "YouTube blocked the transcript request from this network (common on cloud hosts / VPNs). "
                "Try again from a home connection, or paste the transcript manually."
            ) from exc
        raise RuntimeError(f"Couldn't fetch the transcript ({name}): {exc}") from exc

    if not text:
        raise RuntimeError("The transcript came back empty.")
    return text


# ---------------------------------------------------------------------------
# LLM plumbing
# ---------------------------------------------------------------------------

def _client():
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError("Needs the `openai` package: pip install openai") from exc

    base_url = os.environ.get("LLM_BASE_URL")
    from agents.lesson_agent import get_active_api_key
    key = get_active_api_key()
    if key:
        base_url = base_url or GROQ_BASE_URL
    else:
        raise RuntimeError(
            "No Groq API key connected. Paste your own Groq API key in the sidebar and click Connect."
        )
    return OpenAI(api_key=key, base_url=base_url) if base_url else OpenAI(api_key=key)


def _chat(messages, *, json_mode=False, max_tokens=4096):
    """One chat completion with a small backoff on rate-limit errors."""
    client = _client()
    kwargs = dict(model=MODEL, messages=messages, max_completion_tokens=max_tokens)
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    if "gpt-oss" in MODEL:
        # reasoning model: keep thinking short so it doesn't eat the output budget
        kwargs["extra_body"] = {"reasoning_effort": "low"}

    for attempt in range(4):
        try:
            return client.chat.completions.create(**kwargs).choices[0].message.content
        except Exception as exc:  # noqa: BLE001
            msg = str(exc).lower()
            if attempt < 3 and ("rate" in msg or "429" in msg):
                time.sleep(6 * (attempt + 1))
                continue
            raise


def _chat_json(system: str, user: str, max_tokens=4096) -> dict:
    last_err = None
    for _ in range(2):
        raw = _chat(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            json_mode=True, max_tokens=max_tokens,
        )
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            last_err = exc
    raise RuntimeError(f"The model returned invalid JSON twice: {last_err}")


def _chunks(text: str, size: int = CHUNK_CHARS):
    chunks, cur, n = [], [], 0
    for word in text.split(" "):
        cur.append(word)
        n += len(word) + 1
        if n >= size:
            chunks.append(" ".join(cur))
            cur, n = [], 0
    if cur:
        chunks.append(" ".join(cur))
    return chunks


def _condense(text: str, progress=None) -> str:
    """Long transcripts are summarized chunk-by-chunk into dense notes so the
    final calls fit the model's context / rate limits."""
    for _ in range(3):
        if len(text) <= DIRECT_LIMIT:
            break
        parts = _chunks(text)
        condensed = []
        for i, part in enumerate(parts, start=1):
            if progress:
                progress(f"Condensing long transcript… part {i}/{len(parts)}")
            condensed.append(_chat(
                [
                    {"role": "system", "content": (
                        "You compress video transcript sections into dense, factual bullet notes. "
                        "Keep every key concept, definition, example, number, and the order in which "
                        "ideas were presented. No filler, no commentary.")},
                    {"role": "user", "content": part},
                ],
                max_tokens=1500,
            ))
        text = "\n".join(condensed)
    return text


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def _clean_flashcards(items, n):
    out = []
    for c in items or []:
        try:
            front, back = str(c["front"]).strip(), str(c["back"]).strip()
        except (KeyError, TypeError):
            continue
        if front and back:
            out.append({"front": front, "back": back})
    return out[:n]


def _clean_quiz(items, n):
    out = []
    for q in items or []:
        try:
            opts = [str(o).strip() for o in q["options"]]
            idx = int(q["correct_index"])
            if len(opts) < 2 or len(set(opts)) != len(opts) or not 0 <= idx < len(opts):
                continue
            out.append({
                "id": len(out) + 1,
                "question": str(q["question"]).strip(),
                "options": opts,
                "correct_index": idx,
                "explanation": str(q.get("explanation", "")).strip(),
            })
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
    return out[:n]


def _clean_flowchart(fc):
    fc = fc if isinstance(fc, dict) else {}
    nodes, idmap = [], {}
    for n in fc.get("nodes") or []:
        try:
            oid, label = str(n["id"]), str(n["label"]).strip()
        except (KeyError, TypeError):
            continue
        if not label or oid in idmap:
            continue
        idmap[oid] = f"n{len(idmap) + 1}"
        nodes.append({"id": idmap[oid], "label": label})

    edges = []
    for e in fc.get("edges") or []:
        try:
            a, b = idmap[str(e["from"])], idmap[str(e["to"])]
            label = str(e.get("label") or "").strip()
        except (KeyError, TypeError, AttributeError):
            continue
        edges.append({"from": a, "to": b, "label": label})

    if nodes and not edges:  # model gave nodes only -> chain them in order
        edges = [{"from": nodes[i]["id"], "to": nodes[i + 1]["id"], "label": ""} for i in range(len(nodes) - 1)]

    return {"title": str(fc.get("title") or "").strip(), "nodes": nodes, "edges": edges}


def flowchart_to_dot(fc: dict) -> str:
    """Graphviz DOT source for st.graphviz_chart."""
    def esc(s):
        return str(s).replace("\\", "\\\\").replace('"', '\\"')

    def wrap(label):
        return "\\n".join(esc(line) for line in textwrap.wrap(label, 22) or [""])

    lines = [
        "digraph G {",
        "rankdir=TB;",
        'node [shape=box, style="rounded,filled", fillcolor="#E8F0FE", color="#4A6FA5", '
        'fontcolor="#1a1a1a", fontname="Helvetica"];',
        'edge [color="#4A6FA5", fontcolor="#4A6FA5", fontname="Helvetica", fontsize=10];',
    ]
    for n in fc["nodes"]:
        lines.append(f'{n["id"]} [label="{wrap(n["label"])}"];')
    for e in fc["edges"]:
        lab = f' [label="{esc(e["label"])}"]' if e["label"] else ""
        lines.append(f'{e["from"]} -> {e["to"]}{lab};')
    lines.append("}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def generate_study_pack(transcript: str, title: str = "", num_flashcards: int = 10,
                        num_questions: int = 5, progress=None, language: str = "English") -> dict:
    """Returns:
        {"summary": str, "key_takeaways": [str],
         "notes": [{"heading": str, "points": [str]}],
         "flowchart": {"title", "nodes": [...], "edges": [...]},
         "flashcards": [{"front", "back"}],
         "quiz": [{"id", "question", "options", "correct_index", "explanation"}]}
    """
    source = _condense(transcript, progress=progress)
    header = f"Write all output in {language}.\nVideo title: {title}\n\nTranscript:\n{source}"

    if progress:
        progress("Writing summary, notes and flowchart…")
    part1 = _chat_json(
        "You are an expert teacher turning a video transcript into study material. "
        "Use ONLY information from the transcript. Reply with a single JSON object:\n"
        '{"summary": "a clear 1-2 paragraph summary",\n'
        ' "key_takeaways": ["5-8 short bullet strings"],\n'
        ' "notes": [{"heading": "section title", "points": ["concise note", "..."]}],\n'
        ' "flowchart": {"title": "short title",\n'
        '   "nodes": [{"id": "n1", "label": "max 6 words"}],\n'
        '   "edges": [{"from": "n1", "to": "n2", "label": "optional short label"}]}}\n'
        "Rules: 4-8 note sections following the video's order; the flowchart shows the main process, "
        "sequence or concept hierarchy in 6-12 nodes; every edge must reference existing node ids.",
        header,
    )

    if progress:
        progress("Writing flashcards and quiz…")
    part2 = _chat_json(
        "You are an expert teacher turning a video transcript into revision material. "
        "Use ONLY information from the transcript. Reply with a single JSON object:\n"
        '{"flashcards": [{"front": "question or term", "back": "concise answer"}],\n'
        ' "quiz": [{"id": 1, "question": "...", "options": ["A","B","C","D"], '
        '"correct_index": 0, "explanation": "why the answer is right"}]}\n'
        f"Rules: exactly {num_flashcards} flashcards and "
        + (f"{num_questions} multiple-choice questions; " if num_questions
           else "an empty quiz list (\"quiz\": []); ")
        + "4 distinct plausible options per question; vary the position of the correct answer; "
        "test understanding of what the video actually taught.",
        header,
    )

    return {
        "summary": str(part1.get("summary", "")).strip(),
        "key_takeaways": [str(t).strip() for t in part1.get("key_takeaways") or [] if str(t).strip()],
        "notes": [
            {"heading": str(s.get("heading", "")).strip(),
             "points": [str(p).strip() for p in s.get("points") or [] if str(p).strip()]}
            for s in part1.get("notes") or [] if isinstance(s, dict)
        ],
        "flowchart": _clean_flowchart(part1.get("flowchart")),
        "flashcards": _clean_flashcards(part2.get("flashcards"), num_flashcards),
        "quiz": _clean_quiz(part2.get("quiz"), num_questions),
    }


def notes_to_markdown(pack: dict, title: str, url: str) -> str:
    """Downloadable Markdown version of the summary + notes + flashcards."""
    out = [f"# {title}", f"Source: {url}", "", "## Summary", pack["summary"], ""]
    if pack["key_takeaways"]:
        out += ["## Key takeaways"] + [f"- {t}" for t in pack["key_takeaways"]] + [""]
    out.append("## Notes")
    for sec in pack["notes"]:
        out.append(f"### {sec['heading']}")
        out += [f"- {p}" for p in sec["points"]]
        out.append("")
    if pack["flashcards"]:
        out.append("## Flashcards")
        for i, c in enumerate(pack["flashcards"], start=1):
            out += [f"**{i}. {c['front']}**", f"{c['back']}", ""]
    return "\n".join(out)
"""
agents/lesson_agent.py

Turns an arbitrary technical/educational topic into a structured lesson
JSON (topic, subject, level, learning_objectives, scenes[], summary) using
Groq's `openai/gpt-oss-120b` model. The model is instructed to act as an
expert technical teacher and educational video director, choosing the most
appropriate visual scene type for each part of the lesson (title,
handwriting, equation, diagram, graph, code, example, animation, table,
comparison, summary).

Also exposes `generate_subtopics(topic)`, which breaks a BROAD topic (e.g.
"Python for Beginners") down into an ordered list of focused subtopics/
chapters (e.g. Variables, Data Types, Operators, Conditionals, Loops,
Functions, Lists, ...) -- similar to a course table of contents. The caller
(frontend) can then generate a separate short video per chapter instead of
one giant video for the whole broad topic.

Also exposes `generate_quiz(lesson)`, which writes a short multiple-choice
quiz grounded in a SPECIFIC lesson's actual scenes (titles + narration) so
a learner can check their understanding of what that particular video
covered, not generic trivia about the topic.

All Groq calls are sized to fit inside a tokens-per-minute limit
(TPM_LIMIT). Long documents are processed in chunks.

This module intentionally has NO knowledge of any specific topic (e.g.
Gradient Descent) baked in -- the architecture must work for any subject.
"""

import json
import os
import re

from groq import Groq
from dotenv import load_dotenv

load_dotenv()

GROQ_MODEL = "openai/gpt-oss-120b"  # required model -- do not change to an env var or a smaller model

# ---------------------------------------------------------------------------
# TOKEN BUDGET
# ---------------------------------------------------------------------------
# Groq counts the prompt PLUS the reserved output tokens against the
# tokens-per-minute limit, so both have to fit inside it together.
TPM_LIMIT = 8000           # raise this if you upgrade your Groq tier
TOKEN_MARGIN = 300         # safety margin for estimation error
DEFAULT_MAX_OUTPUT = 2500
LESSON_MAX_OUTPUT = 5500
MIN_OUTPUT = 1000

ALLOWED_SCENE_TYPES = [
    "title", "handwriting", "equation", "diagram", "graph", "code",
    "example", "animation", "table", "comparison", "summary",
]

SYSTEM_PROMPT = f"""You are an expert technical teacher and educational video director.

Given a technical or academic topic, design a short classroom-style educational
video lesson as STRUCTURED JSON. You must:
- Determine the subject/domain the topic belongs to (e.g. "Machine Learning",
  "Computer Networks", "Mathematics", "Embedded Systems", etc).
- Determine an appropriate teaching level (e.g. "Beginner", "Intermediate").
- Write a technically accurate but beginner-friendly explanation.
- Break the lesson into 7-11 scenes that together teach the concept well.
- For EACH scene choose the single best visual format from this exact list
  of allowed scene types (use ONLY these, nothing else):
  {", ".join(ALLOWED_SCENE_TYPES)}
- Do not force every topic to use every scene type. Choose only what the
  concept actually calls for (e.g. skip "code" for a topic with no code,
  skip "equation" for a topic with no math).
- ALWAYS start with a "title" scene and end with a "summary" scene.
- Include mathematical explanation via "equation" scenes wherever formulas
  are genuinely relevant to the topic.
- Include "code" scenes with real, runnable, correct code when the topic is
  programming-related, with a "language" field.
- Include "example" scenes with concrete step-by-step numerical or logical
  walkthroughs where that clarifies the concept.
- Include "diagram" scenes for processes/flows/architectures using a
  "steps" list of short strings.
- Include "graph" scenes for numerical relationships, with either explicit
  "x"/"y" data arrays or a clear enough description that a reasonable graph
  can be generated (x_label/y_label/chart_type).
- Include "animation" scenes for physical/conceptual movement, with an
  "animation_type" of exactly one of:
    hill_descent -- a ball rolling down into a U-shaped curve toward a
                    minimum. Use ONLY for optimization/convergence topics.
    network      -- a signal pulsing through a multi-layer node graph.
                    Use ONLY for neural networks / layered systems.
    flow         -- two labeled boxes exchanging messages back and forth.
                    Use ONLY for an actual two-party exchange (client/
                    server, request-response, a protocol handshake). Also
                    provide "nodes": ["LEFT_LABEL", "RIGHT_LABEL"] in
                    content with labels specific to THIS topic (e.g.
                    ["APP", "HEAP"] for memory allocation) -- never assume
                    "CLIENT"/"SERVER" unless the topic is actually about
                    networking.
    pipeline     -- left-to-right staged boxes with a token moving through
                    them, using "stages": [str, ...] in content. Use for
                    any staged process (CPU stages, ETL, build steps,
                    multi-step allocation, etc).
    generic      -- a pulsing icon with the scene's key points revealed one
                    at a time. Use this whenever the concept does not
                    concretely match one of the above -- do NOT pick a
                    specific type just because a keyword in the title
                    happens to overlap (e.g. a title merely containing the
                    word "flow" is not automatically a client/server
                    exchange -- pick "pipeline" or "generic" instead if
                    that's not really what's happening).
- Include "comparison" scenes for comparing 2-4 approaches using a
  "columns" list of {{"title": ..., "points": [...]}}.
- Include "table" scenes for structured reference data using "headers" and
  "rows".
- Write real, natural spoken narration text for EVERY scene (this narration
  will be converted to speech, so it must read naturally aloud, not like
  bullet points).
- EVERY scene, regardless of its "type", MUST have a non-empty "title"
  field: a short (a few words) on-screen heading describing what that
  specific scene covers. This is NOT the same thing as the scene type --
  a "code" scene needs its own descriptive title (e.g. "Writing Your First
  Function"), a "diagram" scene needs its own title (e.g. "Request/Response
  Flow"), and so on. Never leave "title" blank or reuse the lesson's overall
  topic name for every scene -- only the very first "title"-type scene
  should use the lesson's main topic as its heading.
- Each scene needs a rough "duration" estimate in seconds (narration length
  will actually determine final timing, but provide a sane estimate, 6-20s).

Return ONLY valid JSON matching EXACTLY this schema, with no markdown code
fences, no commentary, and no text before or after the JSON:

{{
  "topic": "string",
  "subject": "string",
  "level": "string",
  "learning_objectives": ["string", ...],
  "scenes": [
    {{
      "id": 1,
      "type": "title",
      "title": "string",
      "duration": 8,
      "narration": "string",
      "visual": "short description of what the scene shows",
      "content": {{}},
      "transition": "fade"
    }}
  ],
  "summary": "string"
}}

The "content" object's shape depends on "type":
  title:      {{"topic": str, "subject": str, "subtitle": str}}
  handwriting:{{"lines": [str, ...]}}
  equation:   {{"equation": str, "steps": [str, ...]}}
  diagram:    {{"steps": [str, ...]}}
  graph:      {{"x": [num,...], "y": [num,...], "x_label": str, "y_label": str, "chart_type": "line"|"bar"}}
  code:       {{"code": str, "language": str}}
  example:    {{"steps": [{{"label": str, "value": str}}, ...]}}
  animation:  {{"animation_type": str, "nodes": [str, str] (only for flow), "stages": [str,...] (only for pipeline)}}
  table:      {{"headers": [str,...], "rows": [[str,...], ...]}}
  comparison: {{"columns": [{{"title": str, "points": [str,...]}}, ...]}}
  summary:    {{"takeaways": [str, ...]}}
"""

USER_PROMPT_TEMPLATE = """Design a classroom video lesson for this topic:

TOPIC: {topic}

Remember: return ONLY the JSON object, nothing else.
"""

# ---------------------------------------------------------------------------
# DOCUMENT-BASED GENERATION
# ---------------------------------------------------------------------------
# Lets a caller ground subtopic breakdown AND lesson content in the actual
# text of a document the user uploaded, instead of only a bare topic
# string. The character caps keep each request inside the token budget:
# subtopic breakdown reads the whole document chunk by chunk, and lesson
# generation picks the parts most relevant to the chapter.
MAX_SUBTOPIC_DOCUMENT_CHARS = 12000   # per chunk
MAX_LESSON_DOCUMENT_CHARS = 4000
MAX_QUIZ_NARRATION_CHARS = 400        # per scene
EXCERPT_CHUNK_CHARS = 800


def _estimate_tokens(text: str) -> int:
    """Rough token estimate. Non-ASCII characters cost far more tokens."""
    non_ascii = sum(1 for ch in text if ord(ch) > 127)
    return int((len(text) - non_ascii) / 3.5) + non_ascii


def _char_limit(text: str, max_chars: int, token_budget: int) -> int:
    """Shrinks a character cap for text that uses many tokens per character."""
    tokens_per_char = max(_estimate_tokens(text), 1) / max(len(text), 1)
    return min(max_chars, int(token_budget / tokens_per_char))


def _truncate_document(text: str, max_chars: int) -> str:
    text = (text or "").strip()
    if len(text) <= max_chars:
        return text
    head = text[: int(max_chars * 0.7)]
    tail = text[-int(max_chars * 0.25):]
    return head + "\n\n[... middle of document truncated for length ...]\n\n" + tail


def _split_text(text: str, size: int) -> list:
    """Splits text into chunks of at most `size` characters, preferring
    to cut at line breaks."""
    chunks = []
    text = text.strip()
    while len(text) > size:
        cut = text.rfind("\n", size // 2, size)
        if cut == -1:
            cut = size
        chunks.append(text[:cut])
        text = text[cut:].strip()
    if text:
        chunks.append(text)
    return chunks


def _relevant_excerpt(text: str, topic: str, max_chars: int) -> str:
    """Picks the parts of a long document that best match the chapter topic,
    kept in their original order."""
    text = text.strip()
    if len(text) <= max_chars:
        return text
    chunk_size = min(EXCERPT_CHUNK_CHARS, max_chars)
    chunks = _split_text(text, chunk_size)
    words = set(re.findall(r"\w{4,}", topic.lower()))
    scores = [sum(chunk.lower().count(w) for w in words) for chunk in chunks]
    if not any(scores):
        return _truncate_document(text, max_chars)
    best = sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)
    picked = sorted(best[: max_chars // chunk_size])
    return "\n\n".join(chunks[i] for i in picked)


DOCUMENT_GROUNDING_TEMPLATE = """

SOURCE MATERIAL:
This lesson is for a chapter of an uploaded document. Base the lesson's
factual content -- explanations, terminology, examples, code, equations,
data -- strictly on the source excerpt below wherever it's relevant to
THIS chapter's topic. You may simplify and add classroom-friendly framing,
but do not contradict or invent facts the source doesn't support. If the
excerpt doesn't cover some part of the topic, you may fill the gap with
standard, accurate knowledge of the subject.

SOURCE DOCUMENT EXCERPT:
\"\"\"
{document_excerpt}
\"\"\"
"""

# Appended to the user prompt whenever a non-English narration language is
# requested. Narration is pure text-to-speech (no font rendering involved),
# so it can safely be written in any language/script. On-screen fields
# (title, labels, code, equation text, table/diagram/comparison content,
# learning_objectives, summary takeaways) stay in English because the video
# renderer only has fonts that reliably draw Latin/Cyrillic glyphs.
LANGUAGE_INSTRUCTION_TEMPLATE = """

LANGUAGE REQUIREMENT:
Write the "narration" field of every scene in natural, spoken {language_name}
(this text is only ever converted to speech, never shown on screen, so it
must read naturally aloud in {language_name}).
Keep every OTHER field in English exactly as the schema describes -- "title",
"visual", "content" (including code, equations, table/diagram/comparison
text), "learning_objectives", and "summary" -- because those are drawn on
screen with a renderer that only supports Latin/Cyrillic text. Do not
translate code syntax, keywords, or mathematical notation.
"""

# ---------------------------------------------------------------------------
# ON-SCREEN LANGUAGE ENFORCEMENT
# ---------------------------------------------------------------------------
# The LANGUAGE_INSTRUCTION_TEMPLATE above tells the model to keep every
# on-screen field in English and only write "narration" in the target
# language -- but LLMs don't always follow that perfectly, especially for
# nested fields inside "content" (diagram steps, comparison columns, table
# rows, etc). When that happens, the renderer draws text using fonts that
# only cover Latin/Cyrillic/Greek/math glyphs, so any other script (e.g.
# Devanagari, Bengali, Arabic, CJK) shows up as blank "tofu" boxes instead
# of readable text. Rather than trust the prompt alone, we verify the
# actual output and correct it.
#
# IMPORTANT DESIGN NOTE: the correction pass deliberately does NOT send the
# whole lesson JSON back to the model and ask it to "return the same thing,
# just translate the bad parts." That round-trip approach is unreliable in
# practice for two reasons: (1) a 7-11 scene lesson can be large enough
# that a naive text slice truncates it mid-object before it ever reaches
# the model, and (2) even without truncation, asking an LLM to faithfully
# reproduce a large JSON document verbatim except for a few scattered
# nested fields is an error-prone task -- it reliably fixes some fields
# and silently leaves others untouched. Instead, we extract ONLY the
# violating field values (a handful of short strings, however long the
# lesson is), translate just those in small batches, and patch them back
# into the original lesson object by direct reference so nothing else can
# possibly change. A hard, non-LLM scrub step guarantees the end result is
# always render-safe even in the worst case.

TRANSLATE_BATCH_SIZE = 20

# Unicode ranges the bundled DejaVu Sans fonts can actually draw, plus the
# punctuation/math/arrow/symbol ranges legitimately used in on-screen
# content (bullets, arrows in diagrams, checkmarks in recaps, etc).
_ONSCREEN_SAFE_RANGES = [
    (0x0000, 0x024F),  # Basic Latin + Latin-1 Supplement + Latin Extended A/B
    (0x0370, 0x03FF),  # Greek
    (0x0400, 0x04FF),  # Cyrillic
    (0x2000, 0x206F),  # general punctuation (dashes, quotes, ellipsis...)
    (0x2070, 0x209F),  # super/subscripts
    (0x20A0, 0x20CF),  # currency symbols
    (0x2100, 0x214F),  # letterlike symbols (e.g. °, ℃)
    (0x2190, 0x21FF),  # arrows
    (0x2200, 0x22FF),  # mathematical operators
    (0x2300, 0x23FF),  # misc technical (brackets, etc.)
    (0x25A0, 0x25FF),  # geometric shapes (used as bullets)
    (0x2600, 0x27BF),  # misc symbols / dingbats (checkmarks, etc.)
]


def _is_onscreen_safe(text: str) -> bool:
    return all(any(lo <= ord(ch) <= hi for lo, hi in _ONSCREEN_SAFE_RANGES) for ch in text)


def _get_onscreen_refs(lesson: dict) -> list:
    """Walks every on-screen field in the lesson (title, visual, content,
    learning_objectives, summary -- never narration, and never equation
    scenes, which legitimately use non-Latin math symbols) and returns a
    list of (path, text, container, key) for every string that is NOT
    render-safe. `container`/`key` let the caller patch the value back in
    place with `container[key] = new_value`, so a fix never has to
    reconstruct or re-parse the lesson structure."""
    refs = []

    def check(path, container, key):
        value = container[key]
        if isinstance(value, str):
            if value.strip() and not _is_onscreen_safe(value):
                refs.append((path, value, container, key))
        elif isinstance(value, list):
            for i in range(len(value)):
                check(f"{path}[{i}]", value, i)
        elif isinstance(value, dict):
            for k in list(value.keys()):
                check(f"{path}.{k}", value, k)

    for scene in lesson.get("scenes", []):
        if scene.get("type") == "equation":
            continue
        if "title" in scene:
            check(f"scene{scene.get('id')}.title", scene, "title")
        if "visual" in scene:
            check(f"scene{scene.get('id')}.visual", scene, "visual")
        if "content" in scene:
            check(f"scene{scene.get('id')}.content", scene, "content")

    if "learning_objectives" in lesson:
        check("learning_objectives", lesson, "learning_objectives")
    if "summary" in lesson:
        check("summary", lesson, "summary")

    return refs


def _collect_onscreen_violations(lesson: dict) -> list:
    """Thin wrapper over `_get_onscreen_refs` for callers that only need
    the field paths (e.g. for a log line), not the patchable references."""
    return [path for path, _text, _container, _key in _get_onscreen_refs(lesson)]


ONSCREEN_FIELD_TRANSLATE_TEMPLATE = """The values below are on-screen UI text from an educational video that
should be in English but were accidentally written in {language_name}.
Translate each one into natural, technically accurate English. Keep the
same meaning and tone (these are titles, labels, diagram steps, table
cells, etc). Do not add commentary or extra items.

Return ONLY a valid JSON object with the exact same keys, where each value
is the English translation as a plain string. No markdown fences, no
commentary, no text before or after the JSON.

Input:
{items}
"""


def _translate_onscreen_fields(client: Groq, refs: list, language_name: str) -> dict:
    """Sends ONLY the violating field values (not the whole lesson) to Groq
    for translation, keyed by an opaque id and split into small batches so
    each request stays inside the token budget."""
    items = [(f"f{i}", text) for i, (_path, text, _container, _key) in enumerate(refs)]
    translated = {}

    for start in range(0, len(items), TRANSLATE_BATCH_SIZE):
        batch = dict(items[start:start + TRANSLATE_BATCH_SIZE])
        messages = [
            {"role": "system", "content": "You translate short UI text fragments to English. You always return valid JSON only."},
            {"role": "user", "content": ONSCREEN_FIELD_TRANSLATE_TEMPLATE.format(
                language_name=language_name,
                items=json.dumps(batch, ensure_ascii=False, indent=2),
            )},
        ]
        raw = _call_groq(client, messages)
        translated.update(json.loads(_extract_json(raw)))

    return translated


def _fix_onscreen_language(client: Groq, lesson: dict, language_name: str, topic: str) -> dict:
    """Finds every on-screen field still written in a non-English script
    and corrects ONLY those fields, in place, via small targeted
    translation calls -- never a full-lesson round trip. Retries once on
    failure, then applies a hard, non-LLM scrub to anything still bad so a
    Devanagari/CJK/Arabic/etc. glyph can never reach the renderer as a
    blank "tofu" box, even in the worst case."""
    for attempt in range(2):
        refs = _get_onscreen_refs(lesson)
        if not refs:
            return lesson
        try:
            translated = _translate_onscreen_fields(client, refs, language_name)
        except Exception as exc:  # noqa: BLE001 - best-effort, retry once below
            print(f"⚠  On-screen translation attempt {attempt + 1} failed ({exc}).")
            continue

        for i, (_path, _original, container, key) in enumerate(refs):
            new_text = translated.get(f"f{i}")
            if isinstance(new_text, str) and new_text.strip():
                container[key] = new_text

    # Hard gate: anything STILL not render-safe after two translation
    # attempts gets forcibly scrubbed down to only safe characters. This
    # should rarely trigger, but it's the guarantee that the video never
    # ships with blank boxes on screen, no matter what the LLM does.
    remaining = _get_onscreen_refs(lesson)
    for path, text, container, key in remaining:
        scrubbed = "".join(ch for ch in text if _is_onscreen_safe(ch)).strip()
        container[key] = scrubbed or "(untitled)"
        print(f"⚠  Force-scrubbed non-English on-screen text at {path} (translation fix-up did not fully succeed).")

    return lesson

# ---------------------------------------------------------------------------
# SUBTOPIC BREAKDOWN
# ---------------------------------------------------------------------------
# Used when the user gives a BROAD topic (e.g. "Python for Beginners",
# "Machine Learning") and wants it split into a chapter list -- like a
# course table of contents -- so a separate short video can be generated
# per chapter instead of one huge video for everything.

SUBTOPIC_SYSTEM_PROMPT = """You are an expert curriculum designer for technical/educational video courses.

Given a topic, break it down into an ordered list of focused subtopics
(chapters), each narrow enough to be taught well in a single short
classroom video (roughly 7-11 scenes / 5-10 minutes of content).

Rules:
- Order subtopics in the natural learning sequence (fundamentals first,
  building up to more advanced material).
- Each subtopic must be a distinct, self-contained, teachable chapter --
  not vague, not overlapping with another subtopic.
- If the topic is BROAD (e.g. "Python for Beginners", "Machine Learning",
  "Computer Networks"), return between 4 and 12 subtopics depending on how
  much ground it covers.
- If the topic is already NARROW / specific (e.g. "Binary Search",
  "Ohm's Law"), it does not need to be split -- return exactly ONE
  subtopic whose title is the topic itself.
- Give each subtopic a short, clear title (a few words, e.g. "Variables",
  "Data Types", "Loops", "Functions") and a one-sentence description of
  what that chapter covers.

Return ONLY valid JSON matching EXACTLY this schema, with no markdown code
fences, no commentary, and no text before or after the JSON:

{
  "topic": "string",
  "subtopics": [
    {"id": 1, "title": "string", "description": "string"}
  ]
}
"""

SUBTOPIC_USER_PROMPT_TEMPLATE = """Break this topic down into subtopics/chapters for a video course:

TOPIC: {topic}

Remember: return ONLY the JSON object, nothing else.
"""

# Used for the "upload a document" flow: instead of breaking down a bare
# topic string, we break down the ACTUAL CONTENT of an uploaded document
# (PDF/DOCX/TXT) into chapters, so the resulting subtopics reflect what
# the document really covers rather than a generic course outline.
DOCUMENT_SUBTOPIC_SYSTEM_PROMPT = """You are an expert curriculum designer for technical/educational video courses.

You will be given the extracted text of a document (a paper, article,
report, chapter, or notes). Break the ACTUAL CONTENT of this document down
into an ordered list of focused subtopics/chapters, each narrow enough to
be taught well in a single short classroom video (roughly 7-11 scenes /
5-10 minutes of content).

Rules:
- Base every subtopic strictly on what the document actually discusses --
  do not invent chapters the document doesn't cover, and do not skip major
  sections/ideas the document clearly covers.
- Order subtopics to follow the document's own structure/flow unless a
  different learning order is clearly better pedagogically.
- Each subtopic must be a distinct, self-contained, teachable chapter --
  not vague, not overlapping with another subtopic.
- Give each subtopic a short, clear title (a few words) and a one-sentence
  description of what that chapter covers. A separate video will later be
  generated for each chapter using ONLY its title and description (the
  full document will also be available then, but make titles specific and
  descriptive on their own, not generic like "Part 2").
- Also produce a short "topic" string: an overall title summarizing the
  whole document.
- If the document is short/narrow enough to be one single chapter, return
  exactly ONE subtopic.

Return ONLY valid JSON matching EXACTLY this schema, with no markdown code
fences, no commentary, and no text before or after the JSON:

{
  "topic": "string",
  "subtopics": [
    {"id": 1, "title": "string", "description": "string"}
  ]
}
"""

DOCUMENT_SUBTOPIC_USER_PROMPT_TEMPLATE = """Break the following document down into subtopics/chapters for a video course.

DOCUMENT{filename_note}:
\"\"\"
{document_text}
\"\"\"

Remember: return ONLY the JSON object, nothing else.
"""

# ---------------------------------------------------------------------------
# QUIZ GENERATION
# ---------------------------------------------------------------------------
# Writes a short multiple-choice quiz grounded in a SPECIFIC generated
# lesson's actual content (its scene titles + narration), not generic
# trivia about the topic -- so the quiz genuinely checks whether the
# learner absorbed what THIS video taught.

QUIZ_SYSTEM_PROMPT = """You are an expert teacher writing a short multiple-choice quiz to check a
student's understanding right after they watched a lesson video.

You will be given the lesson's topic, its learning objectives, and a
scene-by-scene summary of what was actually taught (each scene's title and
narration). Write questions that test THAT SPECIFIC content -- not generic
trivia someone could answer without having watched the video.

Rules:
- Write exactly the requested number of questions.
- Each question has EXACTLY 4 answer options, with exactly ONE correct.
- Wrong options (distractors) must be plausible and topic-relevant, not
  obviously silly -- they should require actually knowing the material to
  rule out.
- Spread the questions across different scenes/parts of the lesson rather
  than clustering on just the first scene.
- Keep each question and each option concise -- one sentence or a short
  phrase, easy to read in a UI.
- Give a one-sentence explanation of why the correct answer is correct.

Return ONLY valid JSON matching EXACTLY this schema, with no markdown code
fences, no commentary, no text before or after the JSON:

{
  "quiz": [
    {
      "id": 1,
      "question": "string",
      "options": ["string", "string", "string", "string"],
      "correct_index": 0,
      "explanation": "string"
    }
  ]
}
"""

QUIZ_USER_PROMPT_TEMPLATE = """Write a {num_questions}-question multiple-choice quiz for this lesson:

TOPIC: {topic}

LEARNING OBJECTIVES:
{objectives}

SCENES TAUGHT (title: narration):
{scene_summary}

Remember: return ONLY the JSON object, nothing else.
"""


def _post_process_quiz(data: dict) -> dict:
    """Fills in any missing fields, guarantees a valid correct_index for
    every question, and drops any question that came back too malformed
    to use (e.g. fewer than 2 options) rather than letting it crash the
    whole quiz."""
    raw_questions = data.get("quiz") or []
    cleaned = []

    for i, q in enumerate(raw_questions, start=1):
        options = [str(o).strip() for o in (q.get("options") or []) if str(o).strip()]
        if len(options) < 2:
            continue  # unusable question -- skip it rather than crash the whole quiz

        try:
            correct_index = int(q.get("correct_index"))
        except (TypeError, ValueError):
            correct_index = 0
        correct_index = max(0, min(correct_index, len(options) - 1))

        cleaned.append({
            "id": i,
            "question": str(q.get("question") or f"Question {i}").strip(),
            "options": options,
            "correct_index": correct_index,
            "explanation": str(q.get("explanation") or "").strip(),
        })

    if not cleaned:
        raise RuntimeError("The model returned zero usable quiz questions.")

    return {"quiz": cleaned}


def generate_quiz(lesson: dict, num_questions: int = 5) -> dict:
    """Generates a multiple-choice quiz grounded in one specific lesson's
    actual scenes. Retries once on invalid JSON (same pattern as lesson/
    subtopic generation).

    Returns: {"quiz": [{"id": int, "question": str, "options": [4 strings],
    "correct_index": int, "explanation": str}, ...]}
    """
    client = _get_client()

    topic = lesson.get("topic", "this lesson")
    objectives = "\n".join(f"- {o}" for o in lesson.get("learning_objectives", [])) or "(none listed)"

    scene_lines = []
    for scene in lesson.get("scenes", []):
        title = scene.get("title", "")
        narration = (scene.get("narration") or "").strip()[:MAX_QUIZ_NARRATION_CHARS]
        if title or narration:
            scene_lines.append(f"- {title}: {narration}")
    scene_summary = "\n".join(scene_lines) or "(no scene content available)"

    user_prompt = QUIZ_USER_PROMPT_TEMPLATE.format(
        num_questions=num_questions, topic=topic, objectives=objectives, scene_summary=scene_summary,
    )
    messages = [
        {"role": "system", "content": QUIZ_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    return _call_with_json_retry(client, messages, _post_process_quiz)


def _get_client() -> Groq:
    api_key = get_active_api_key()
    if not api_key:
        raise RuntimeError(
            "No Groq API key connected. Paste your own Groq API key in the sidebar "
            "and click Connect."
        )
    return Groq(api_key=api_key, max_retries=5)  # waits and retries on 429


# ---------------------------------------------------------------------------
# RUNTIME API KEY (strictly per-user session in Streamlit)
# ---------------------------------------------------------------------------
# Inside Streamlit, each user's pasted Groq API key is stored ONLY in their
# own `st.session_state["groq_api_key"]` — never in a shared global variable
# and never falling back to a server-wide GROQ_API_KEY env var / secret.
# Outside Streamlit (CLI scripts), `_cli_runtime_api_key` or GROQ_API_KEY is
# used as usual.
_cli_runtime_api_key = None


def _in_streamlit_session() -> bool:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx() is not None
    except Exception:  # noqa: BLE001
        return False


def set_api_key(api_key: str) -> None:
    """Sets (or clears, if given a falsy value) the active user's Groq API key."""
    cleaned = (api_key or "").strip() or None
    if _in_streamlit_session():
        import streamlit as st
        if cleaned:
            st.session_state["groq_api_key"] = cleaned
        else:
            st.session_state.pop("groq_api_key", None)
        return
    global _cli_runtime_api_key
    _cli_runtime_api_key = cleaned


def get_active_api_key():
    """Returns the current user's Groq API key (from their own Streamlit
    session state when running the web app), or None if they haven't
    connected one."""
    if _in_streamlit_session():
        import streamlit as st
        return st.session_state.get("groq_api_key") or None
    return _cli_runtime_api_key or os.environ.get("GROQ_API_KEY")


def test_api_key(api_key: str) -> None:
    """Verifies a key actually works via a free metadata call (listing
    available models) rather than spending tokens on a real completion.
    Raises a RuntimeError with Groq's own message on any failure
    (invalid/expired/revoked key, network issue, etc.); returns None on
    success. Does NOT call set_api_key() itself -- the caller decides
    whether to activate the key only after this succeeds."""
    key = (api_key or "").strip()
    if not key:
        raise RuntimeError("Please paste a Groq API key first.")
    try:
        Groq(api_key=key).models.list()
    except Exception as exc:  # noqa: BLE001 - surface Groq's own error message to the UI
        raise RuntimeError(f"Could not connect with this API key: {exc}") from exc


def _extract_json(text: str) -> str:
    """Best-effort extraction of a JSON object from a possibly messy LLM
    response (e.g. wrapped in ```json fences or with stray text)."""
    text = text.strip()
    # A response that already starts with "{" is used as-is, so code fences
    # inside a JSON string are not mistaken for a wrapper.
    if not text.startswith("{"):
        # strip markdown code fences if present
        fence_match = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
        if fence_match:
            return fence_match.group(1).strip()

    # otherwise, find the first '{' and the matching last '}'
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start:end + 1]

    return text


def _call_groq(client: Groq, messages: list, max_tokens: int = DEFAULT_MAX_OUTPUT) -> str:
    """Calls Groq, sizing the output so prompt + output fits the TPM limit."""
    input_tokens = sum(_estimate_tokens(m["content"]) + 10 for m in messages)
    available = TPM_LIMIT - TOKEN_MARGIN - input_tokens
    if available < MIN_OUTPUT:
        raise RuntimeError(f"Prompt too large for Groq's limit (~{input_tokens} tokens).")

    response = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=messages,
        temperature=0.6,
        max_completion_tokens=min(max_tokens, available),
        reasoning_effort="low",  # leaves more of the budget for the JSON
    )
    return response.choices[0].message.content or ""


def _call_with_json_retry(client: Groq, messages: list, post_process,
                          max_tokens: int = DEFAULT_MAX_OUTPUT):
    """Shared call-then-parse-then-retry-once flow used by generate_lesson,
    generate_subtopics, and generate_quiz. `post_process(dict) -> dict` is
    applied to whichever parse succeeds."""
    attempt_messages = messages

    for attempt in range(2):
        raw = _call_groq(client, attempt_messages, max_tokens)
        try:
            return post_process(json.loads(_extract_json(raw)))
        except json.JSONDecodeError as error:
            if attempt == 1:
                raise RuntimeError(
                    f"Groq did not return valid JSON after one retry: {error}\n"
                    f"Last raw response:\n{raw[:2000]}"
                ) from error
            print(f"⚠  JSON parse failed, retrying... ({error})")
            # The bad reply is not sent back: it would exceed the token limit.
            attempt_messages = messages[:-1] + [{
                "role": "user",
                "content": messages[-1]["content"]
                + "\nKeep it concise and return only complete, valid JSON.",
            }]


def generate_lesson(topic: str, language: str = "english", language_name: str = None,
                     source_document: str = None) -> dict:
    """Generates a full lesson JSON for `topic`. Retries once if the first
    response isn't valid JSON. Raises a clear RuntimeError if it still
    fails after the retry.

    `language` / `language_name`: when set to anything other than English,
    the spoken "narration" of every scene is generated directly in that
    language (real translation, not just a different accent reading English
    text). On-screen text stays in English -- see LANGUAGE_INSTRUCTION_TEMPLATE
    for why, and `_fix_onscreen_language` for how that's enforced.

    `source_document`, if given, is the extracted text of an uploaded
    document (see generate_subtopics_from_document). The parts most relevant
    to `topic` are appended to the prompt so this specific chapter's content
    stays grounded in what the document actually says, instead of the model
    inventing content purely from the chapter title. Safe to omit for the
    plain typed-topic flow.
    """
    client = _get_client()
    is_non_english = bool(language) and language.strip().lower() not in ("english", "en", "en-us", "en_us")

    user_prompt = USER_PROMPT_TEMPLATE.format(topic=topic)
    if source_document and source_document.strip():
        excerpt_limit = _char_limit(source_document, MAX_LESSON_DOCUMENT_CHARS, 1200)
        user_prompt += DOCUMENT_GROUNDING_TEMPLATE.format(
            document_excerpt=_relevant_excerpt(source_document, topic, excerpt_limit)
        )
    if is_non_english:
        user_prompt += LANGUAGE_INSTRUCTION_TEMPLATE.format(
            language_name=language_name or language
        )

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    lesson = _call_with_json_retry(
        client, messages, lambda data: _post_process(data, topic), max_tokens=LESSON_MAX_OUTPUT
    )

    if is_non_english:
        violations = _collect_onscreen_violations(lesson)
        if violations:
            preview = ", ".join(violations[:5]) + ("..." if len(violations) > 5 else "")
            print(f"⚠  On-screen text found in a non-English script ({preview}) -- running an English fix-up pass.")
            lesson = _fix_onscreen_language(client, lesson, language_name or language, topic)

            # _fix_onscreen_language's hard scrub guarantees this is empty;
            # kept as a visibility check in case that contract ever changes.
            remaining = _collect_onscreen_violations(lesson)
            if remaining:
                print(f"⚠  {len(remaining)} on-screen field(s) still non-English after the fix-up pass (unexpected).")

    return lesson


def generate_subtopics(topic: str) -> dict:
    """Breaks `topic` down into an ordered list of subtopics/chapters.

    Returns: {"topic": str, "subtopics": [{"id": int, "title": str,
    "description": str}, ...]}

    For a topic that's already narrow, this returns a single subtopic
    (itself) -- callers should still work fine treating that as "1 chapter".
    """
    client = _get_client()

    user_prompt = SUBTOPIC_USER_PROMPT_TEMPLATE.format(topic=topic)
    messages = [
        {"role": "system", "content": SUBTOPIC_SYSTEM_PROMPT},
        {"role": "user", "content": user_prompt},
    ]

    return _call_with_json_retry(client, messages, lambda data: _post_process_subtopics(data, topic))


def generate_subtopics_from_document(document_text: str, filename: str = None) -> dict:
    """Like generate_subtopics(), but derives the chapter breakdown from
    the actual CONTENT of an uploaded document instead of a bare topic
    string. Long documents are processed chunk by chunk and the results
    are merged.

    Returns the exact same shape as generate_subtopics(): {"topic": str,
    "subtopics": [{"id": int, "title": str, "description": str}, ...]} --
    so the frontend's existing chapter picker / batch-generate flow needs
    no changes at all to consume it, whether the breakdown came from a
    typed topic or an uploaded document.
    """
    if not document_text or not document_text.strip():
        raise RuntimeError("The uploaded document had no extractable text.")

    client = _get_client()
    filename_note = f" (from file: {filename})" if filename else ""
    # Fallback "topic" label only used if no response includes one.
    fallback_topic = filename or "Uploaded document"
    chunk_size = _char_limit(document_text, MAX_SUBTOPIC_DOCUMENT_CHARS, 3400)
    chunks = _split_text(document_text, chunk_size)

    topic, subtopics, seen = None, [], set()
    for i, chunk in enumerate(chunks, start=1):
        user_prompt = DOCUMENT_SUBTOPIC_USER_PROMPT_TEMPLATE.format(
            filename_note=filename_note, document_text=chunk,
        )
        if len(chunks) > 1:
            user_prompt += f"\nThis is part {i} of {len(chunks)}. Return at most 4 subtopics."
        messages = [
            {"role": "system", "content": DOCUMENT_SUBTOPIC_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ]

        print(f"Analysing document part {i} of {len(chunks)}...")
        result = _call_with_json_retry(client, messages, lambda data: data)

        topic = topic or result.get("topic")
        for sub in result.get("subtopics") or []:
            key = str(sub.get("title", "")).strip().lower()
            if key and key not in seen:
                seen.add(key)
                subtopics.append(sub)

    return _post_process_subtopics(
        {"topic": topic or fallback_topic, "subtopics": subtopics}, fallback_topic
    )


def _post_process(lesson: dict, topic: str) -> dict:
    """Fills in any missing top-level fields and guarantees every scene has
    a sequential integer id, so downstream code never has to guess."""
    lesson.setdefault("topic", topic)
    lesson.setdefault("subject", "General")
    lesson.setdefault("level", "Beginner")
    lesson.setdefault("learning_objectives", [])
    lesson.setdefault("summary", f"A quick recap of {topic}.")
    scenes = lesson.get("scenes") or []

    for i, scene in enumerate(scenes, start=1):
        scene["id"] = i
        scene.setdefault("transition", "fade")
        scene.setdefault("content", {})
        # setdefault() only fills a MISSING key -- if Groq returned
        # "title": "" (present but blank), that slips through setdefault,
        # so check for blank/whitespace-only titles explicitly too.
        if not str(scene.get("title", "")).strip():
            scene["title"] = topic if scene.get("type") == "title" else f"Scene {i}"

    if not scenes:
        raise RuntimeError("Groq returned a lesson with zero scenes.")

    lesson["scenes"] = scenes
    return lesson


def _post_process_subtopics(data: dict, topic: str) -> dict:
    """Fills in any missing fields and guarantees every subtopic has a
    sequential integer id, so downstream (frontend) code never has to
    guess."""
    data.setdefault("topic", topic)
    subtopics = data.get("subtopics") or []

    for i, sub in enumerate(subtopics, start=1):
        sub["id"] = i
        sub.setdefault("description", "")
        sub.setdefault("title", f"Part {i}")

    if not subtopics:
        raise RuntimeError("Groq returned zero subtopics.")

    data["subtopics"] = subtopics
    return data
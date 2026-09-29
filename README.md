# Nexora-AI (AI Technical Classroom Tutor)

Turns any technical/academic topic into a narrated, animated classroom-style
educational video (`output/final_lesson.mp4`).

```
TOPIC → Groq (openai/gpt-oss-120b) → lesson JSON → scene renderers
      → Edge TTS narration → audio/video merge → final_lesson.mp4
```

## 1. Setup

```bash
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env          # then edit .env and add your GROQ_API_KEY
```

FFmpeg must be installed and on your PATH (it already is on most systems;
on Windows, install it and make sure `ffmpeg -version` works in PowerShell).

## 2. Run

```bash
python app.py
# or
python app.py --topic "Gradient Descent"
python app.py --topic "Binary Search"
python app.py --topic "Neural Networks" --voice en-US-JennyNeural
```

The finished video is written to `output/final_lesson.mp4`, along with the
generated lesson plan (`output/lesson.json`) and each scene's intermediate
audio/video files (`output/scene_N.mp3`, `scene_N.mp4`).

## 3. How it works

- **`agents/lesson_agent.py`** asks Groq's `openai/gpt-oss-120b` model to
  turn the topic into structured JSON: subject, level, learning objectives,
  a list of scenes (each with a `type`, `title`, `narration`, `content`),
  and a summary. If the model's response isn't valid JSON, it's retried
  once with a correction prompt.
- **`video/renderer.py`** validates every scene and dispatches it to the
  matching renderer module by `scene["type"]` — all eleven allowed scene
  types (`title`, `handwriting`, `equation`, `diagram`, `graph`, `code`,
  `example`, `animation`, `table`, `comparison`, `summary`) map to a
  renderer that exposes exactly one function: `render(scene, output_file)`.
  If a renderer throws, a generic classroom-slide fallback is used instead
  so one bad scene never breaks the whole video.
- **`voice.py`** wraps Edge TTS, always creating output directories first
  and using `pathlib` so paths are Windows-safe.
- **`composer.py`** ties it together per scene: generate narration →
  measure its real duration → render the visual to match that duration →
  merge audio + video → and finally concatenate every scene into
  `final_lesson.mp4`.

## 4. Extending

- Add a new scene type: create `video/<name>.py` with a `render(scene,
  output_file)` function, add it to `ALLOWED_SCENE_TYPES` and
  `_MODULE_FOR_TYPE` in `video/renderer.py`, and mention it in the
  lesson-agent's system prompt.
- Visual style (colors, fonts, sizes) all lives in one place:
  `video/theme.py`.

## 5. Notes

- Voice generation requires internet access (Edge TTS calls a Microsoft
  endpoint) even though lesson generation happens via Groq.
- Default voice is `en-US-GuyNeural`; override with `--voice`.
- Tested against: Gradient Descent, Binary Search, Neural Networks,
  TCP/IP, SQL JOIN, Operating System Process Scheduling, Ohm's Law — the
  architecture is topic-agnostic, not hard-coded to any one subject.

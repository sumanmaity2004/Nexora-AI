"""
video/renderer.py

The common renderer architecture.

Every visual renderer module (title, handwriting, equation, diagram, graph,
code, example, animation, summary) exposes exactly ONE public function:

    def render(scene: dict, output_file: str | Path) -> str

Nothing else calls renderers directly -- everything goes through
`render_scene()` below, which validates the scene, dispatches to the right
module by `scene["type"]`, and falls back to a generic classroom slide if
the specific renderer raises an exception. This guarantees a single failing
scene never takes down the whole video.
"""

from pathlib import Path
import importlib
import traceback

from . import theme
from . import classroom

# ---------------------------------------------------------------------------
# Base interface
# ---------------------------------------------------------------------------


class BaseRenderer:
    """Optional base class. Renderer modules are plain modules with a
    `render(scene, output_file)` function, but this class documents /
    enforces the same contract for anyone who prefers a class-based
    implementation."""

    def render(self, scene: dict, output_file: str):
        raise NotImplementedError


# ---------------------------------------------------------------------------
# Scene type -> renderer module registry
# ---------------------------------------------------------------------------

ALLOWED_SCENE_TYPES = {
    "title",
    "handwriting",
    "equation",
    "diagram",
    "graph",
    "code",
    "example",
    "animation",
    "table",
    "comparison",
    "summary",
}

# module names inside the `video` package. Note: "table" and "comparison"
# are both handled by diagram.py, since both are fundamentally structured
# box/column layouts rather than a distinct visual language.
_MODULE_FOR_TYPE = {
    "title": "video.title",
    "handwriting": "video.handwriting",
    "equation": "video.equation",
    "diagram": "video.diagram",
    "graph": "video.graph",
    "code": "video.code",
    "example": "video.example",
    "animation": "video.animation",
    "table": "video.diagram",
    "comparison": "video.diagram",
    "summary": "video.summary",
}

REQUIRED_SCENE_FIELDS = ["id", "type", "title", "narration", "duration"]


def validate_scene(scene: dict) -> dict:
    """Validates and normalizes a single scene dict. Never raises -- always
    returns a usable scene, converting unknown types to 'handwriting' and
    filling in any missing fields with safe defaults."""
    scene = dict(scene or {})

    scene.setdefault("id", 0)
    scene.setdefault("title", "Untitled Scene")
    scene.setdefault("narration", scene.get("title", ""))
    scene.setdefault("duration", theme.DEFAULT_SCENE_DURATION)
    scene.setdefault("content", {})
    scene.setdefault("visual", "")
    scene.setdefault("transition", "fade")

    scene_type = scene.get("type")
    if scene_type not in ALLOWED_SCENE_TYPES:
        print(f"⚠  Invalid scene type: {scene_type!r} (scene {scene.get('id')}) -> falling back to 'handwriting'")
        scene["type"] = "handwriting"

    try:
        scene["duration"] = float(scene["duration"])
    except (TypeError, ValueError):
        scene["duration"] = theme.DEFAULT_SCENE_DURATION

    scene["duration"] = max(theme.MIN_SCENE_DURATION, min(scene["duration"], theme.MAX_SCENE_DURATION))

    return scene


def render_scene(scene: dict, output_file: str) -> str:
    """Dispatches a validated scene to the correct renderer module. Any
    exception raised by the specific renderer is caught here and a generic
    classroom fallback slide is produced instead, so a single bad scene
    never crashes the whole pipeline."""
    scene = validate_scene(scene)
    output_file = str(output_file)
    Path(output_file).parent.mkdir(parents=True, exist_ok=True)

    module_name = _MODULE_FOR_TYPE.get(scene["type"], "video.handwriting")
    try:
        module = importlib.import_module(module_name)
        module.render(scene, output_file)
        if not Path(output_file).exists():
            raise RuntimeError(f"{module_name}.render() did not produce {output_file}")
        return output_file
    except Exception as exc:  # noqa: BLE001 - intentionally broad, this is the safety net
        print(f"❌ Scene {scene.get('id')} ({scene['type']}) failed: {exc}")
        traceback.print_exc()
        try:
            fallback_render(scene, output_file)
            print(f"↳  Rendered fallback slide for scene {scene.get('id')} instead.")
            return output_file
        except Exception as fallback_exc:  # noqa: BLE001
            print(f"❌ Fallback renderer also failed for scene {scene.get('id')}: {fallback_exc}")
            raise


# ---------------------------------------------------------------------------
# Fallback renderer
# ---------------------------------------------------------------------------


def fallback_render(scene: dict, output_file: str) -> str:
    """A guaranteed-to-work generic classroom slide: title, narration text
    as bullet-ish body copy, and a subtle breathing animation. Used whenever
    a specific renderer fails."""
    # local import to avoid any chance of a circular import at module load time
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    title_text = scene.get("title", "")
    body_text = scene.get("narration", "")

    def make_frame(t):
        img = classroom.base_frame()
        draw = __import__("PIL.ImageDraw", fromlist=["ImageDraw"]).Draw(img, "RGBA")
        w, h = img.size

        # subtle breathing scale on the accent bar
        pulse = 1.0 + 0.02 * abs((t % 2.0) - 1.0)

        classroom.eyebrow_label(draw, "Classroom Note", theme.MARGIN + 48, theme.MARGIN + 48)

        title_font = classroom.get_font(theme.TITLE_SIZE - 8, bold=True)
        lines = classroom.wrap_text(draw, title_text, title_font, w - 2 * (theme.MARGIN + 48))
        y = theme.MARGIN + 100
        for line in lines[:2]:
            draw.text((theme.MARGIN + 48, y), line, font=title_font, fill=theme.PRIMARY_TEXT)
            y += theme.TITLE_SIZE + 4

        bar_w = int(120 * pulse)
        draw.rounded_rectangle(
            [theme.MARGIN + 48, y + 10, theme.MARGIN + 48 + bar_w, y + 18],
            radius=4, fill=theme.ACCENT,
        )
        y += 50

        body_font = classroom.get_font(theme.BODY_SIZE - 2)
        body_lines = classroom.wrap_text(draw, body_text, body_font, w - 2 * (theme.MARGIN + 48))
        for line in body_lines[:8]:
            draw.text((theme.MARGIN + 48, y), line, font=body_font, fill=theme.SECONDARY_TEXT)
            y += theme.BODY_SIZE + 12

        return classroom.frame_to_array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(
        output_file, fps=theme.FPS, codec="libx264", audio=False,
        logger=None, preset="ultrafast",
    )
    return output_file 
"""video/equation.py - mathematical equation scenes.

Renders the equation once (or once per reveal step) using Matplotlib
mathtext onto a transparent RGBA canvas, then composites that image onto
the classroom board and animates a simple fade/scale-in plus an optional
step-by-step reveal when `content.steps` is provided.
"""

import io
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image, ImageDraw

from . import theme, classroom


def _looks_like_mathtext(s: str) -> bool:
    return bool(re.search(r"[\\^_{}]", s)) or "$" in s


def _to_mathtext(expr: str) -> str:
    expr = expr.strip()
    if not expr:
        return r"$?$"
    if expr.startswith("$") and expr.endswith("$"):
        return expr
    if not _looks_like_mathtext(expr):
        # This isn't actually a math expression -- e.g. the lesson agent put
        # a plain descriptive sentence in content.equation, or _extract_equation()
        # fell back to the scene's title/visual text. Wrapping prose in $...$
        # forces matplotlib mathtext mode, which silently drops literal spaces
        # (and forces italics) -- "The sizeof operator is evaluated at compile
        # time" collapses into "Thesizeofoperatorisevaluatedatcompiletime".
        # Render it as plain text instead so spaces and normal styling survive.
        return expr
    # best-effort: wrap real math expressions in mathtext delimiters; if the
    # string contains characters mathtext can't parse, matplotlib will still
    # render it as best it can, and any failure is caught by the caller and
    # handled by the fallback renderer.
    return f"${expr}$"


def _render_equation_image(expr: str, color_hex: str, size: int = 46) -> Image.Image:
    fig = plt.figure(figsize=(10, 2.4), dpi=130)
    fig.patch.set_alpha(0.0)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.axis("off")
    ax.set_facecolor("none")
    try:
        ax.text(
            0.5, 0.5, _to_mathtext(expr), fontsize=size, ha="center", va="center",
            color=color_hex, transform=ax.transAxes,
        )
    except Exception:
        # invalid mathtext -- fall back to plain monospace rendering of the
        # raw string so the scene still shows *something* useful.
        ax.clear()
        ax.axis("off")
        ax.text(0.5, 0.5, expr, fontsize=size * 0.6, ha="center", va="center",
                 color=color_hex, family="monospace", transform=ax.transAxes)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", transparent=True, bbox_inches="tight", pad_inches=0.2)
    plt.close(fig)
    buf.seek(0)
    return Image.open(buf).convert("RGBA")


def _extract_equation(scene: dict):
    content = scene.get("content", {}) or {}
    if content.get("equation"):
        return content["equation"], content.get("steps") or content.get("derivation") or []
    if content.get("steps"):
        steps = content["steps"]
        return steps[-1], steps
    # heuristic fallback: look for something equation-ish in visual/title
    candidate = scene.get("visual") or scene.get("title") or "f(x)"
    return candidate, []


def render(scene: dict, output_file: str) -> str:
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    equation, steps = _extract_equation(scene)
    title_text = scene.get("title", "Equation")

    steps = steps or [equation]
    eq_images = [_render_equation_image(s, theme.FORMULA) for s in steps]

    step_window = duration / len(eq_images)

    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        x0 = theme.MARGIN + 56

        classroom.eyebrow_label(draw, "Equation", x0, theme.MARGIN + 44)

        title_font = classroom.get_font(theme.SUBTITLE_SIZE + 4, bold=True)
        draw.text((x0, theme.MARGIN + 84), title_text, font=title_font, fill=theme.PRIMARY_TEXT)

        step_idx = min(int(t / step_window), len(eq_images) - 1)
        local_t = t - step_idx * step_window
        prog = min(local_t / 0.5, 1.0)  # quick fade/scale-in per step

        eq_img = eq_images[step_idx]
        scale = 0.85 + 0.15 * prog
        new_size = (max(int(eq_img.width * scale), 1), max(int(eq_img.height * scale), 1))
        scaled = eq_img.resize(new_size, Image.LANCZOS)

        # clamp to fit inside the board
        max_w = w - 2 * (x0 + 20)
        if scaled.width > max_w:
            ratio = max_w / scaled.width
            scaled = scaled.resize((int(scaled.width * ratio), int(scaled.height * ratio)), Image.LANCZOS)

        alpha = scaled.split()[-1].point(lambda a: int(a * prog))
        scaled.putalpha(alpha)

        px = (w - scaled.width) // 2
        py = int(h * 0.52 - scaled.height / 2)
        img.paste(scaled, (px, py), scaled)

        # step indicator dots if there are multiple steps
        if len(eq_images) > 1:
            dot_y = h - theme.MARGIN - 70
            total_w = len(eq_images) * 22
            dx = w // 2 - total_w // 2
            for i in range(len(eq_images)):
                color = theme.ACCENT if i <= step_idx else theme.GRID_LINE
                draw.ellipse([dx, dot_y, dx + 12, dot_y + 12], fill=color)
                dx += 22

        return classroom.frame_to_array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(output_file, fps=theme.FPS, codec="libx264", audio=False, logger=None, preset="ultrafast")
    return output_file
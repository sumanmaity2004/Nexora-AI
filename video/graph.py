"""video/graph.py - matplotlib-based graphs that draw progressively.

Supports line and bar graphs described by content.x / content.y (or
content.series for multiple lines). If no data is supplied, a sensible
generic curve is generated based on keywords in the scene (e.g. a
decreasing loss curve for "loss"/"gradient" topics, a probability
distribution for "probability"/"distribution" topics, etc.) so the
renderer works for arbitrary topics, not just one hard-coded example.
"""

import io

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageDraw

from . import theme, classroom


def _rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def _generic_series(scene: dict):
    """Builds a plausible x/y series when the LLM didn't supply explicit
    data, based on keywords in the scene title/visual/narration."""
    text = " ".join([
        scene.get("title", ""), scene.get("visual", ""), scene.get("narration", "")
    ]).lower()

    x = np.linspace(0, 50, 50)
    if any(k in text for k in ["loss", "gradient", "error", "cost", "converge"]):
        y = 8 * np.exp(-x / 14) + 0.3 + np.random.default_rng(1).normal(0, 0.05, size=x.size)
        return x, y, "Iteration", "Loss"
    if any(k in text for k in ["accuracy", "training", "validation", "epoch"]):
        y = 1 - 0.85 * np.exp(-x / 16)
        return x, y, "Epoch", "Accuracy"
    if any(k in text for k in ["probability", "distribution", "gaussian", "normal"]):
        x = np.linspace(-4, 4, 200)
        y = (1 / np.sqrt(2 * np.pi)) * np.exp(-x ** 2 / 2)
        return x, y, "x", "Probability density"
    if any(k in text for k in ["complexity", "time complexity", "big o", "runtime"]):
        x = np.linspace(1, 30, 30)
        y = x * np.log2(np.maximum(x, 2))
        return x, y, "Input size (n)", "Operations"
    if any(k in text for k in ["latency", "throughput", "bandwidth", "network"]):
        y = 20 + 10 * np.sin(x / 5) + x * 0.3
        return x, y, "Time", "Throughput"
    # default: a generic smooth trend line
    y = np.cumsum(np.random.default_rng(0).normal(0.4, 1.0, size=x.size))
    return x, y, "X", "Y"


def _extract_series(scene: dict):
    content = scene.get("content", {}) or {}
    if content.get("x") and content.get("y"):
        return (
            np.array(content["x"], dtype=float),
            np.array(content["y"], dtype=float),
            content.get("x_label", "X"),
            content.get("y_label", "Y"),
        )
    if content.get("series"):
        # multiple named series: [{name, x, y}], we plot each
        return None  # handled separately by caller
    return _generic_series(scene)


def _render_static_chart(scene: dict, x, y, x_label, y_label, frac: float, chart_type: str) -> Image.Image:
    fig, ax = plt.subplots(figsize=(theme.WIDTH / 200, 3.4), dpi=200)
    fig.patch.set_alpha(0.0)
    ax.set_facecolor("none")

    n_visible = max(int(len(x) * frac), 2)

    if chart_type == "bar":
        ax.bar(x[:n_visible], y[:n_visible], color=theme.ACCENT, width=(x[1] - x[0]) * 0.8 if len(x) > 1 else 0.8)
    else:
        ax.plot(x[:n_visible], y[:n_visible], color=theme.ACCENT, linewidth=3)
        ax.fill_between(x[:n_visible], y[:n_visible], min(y), color=theme.ACCENT, alpha=0.15)
        if n_visible > 0:
            ax.scatter([x[n_visible - 1]], [y[n_visible - 1]], color=theme.CHALK_YELLOW, s=60, zorder=5)

    ax.set_xlabel(x_label, color=theme.SECONDARY_TEXT, fontsize=11)
    ax.set_ylabel(y_label, color=theme.SECONDARY_TEXT, fontsize=11)
    ax.tick_params(colors=theme.SECONDARY_TEXT, labelsize=9)
    for spine in ax.spines.values():
        spine.set_color(theme.GRID_LINE)
    ax.grid(True, color=theme.GRID_LINE, alpha=0.4, linewidth=0.6)
    ax.set_xlim(min(x), max(x))
    y_pad = (max(y) - min(y)) * 0.15 or 1
    ax.set_ylim(min(y) - y_pad, max(y) + y_pad)

    buf = io.BytesIO()
    fig.savefig(buf, format="png", transparent=True, bbox_inches="tight", pad_inches=0.25)
    plt.close(fig)
    buf.seek(0)
    return Image.open(buf).convert("RGBA")


def render(scene: dict, output_file: str) -> str:
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    title_text = scene.get("title", "Graph")
    content = scene.get("content", {}) or {}
    chart_type = content.get("chart_type", "line")

    x, y, x_label, y_label = _extract_series(scene)

    # Pre-render a handful of frames across the reveal window and reuse
    # them, rather than calling matplotlib for every single video frame
    # (which would be extremely slow). This gives a smooth-enough
    # progressive "draw-on" effect while staying fast to render.
    n_prerender = 24
    reveal_window = max(duration - 1.0, 0.5)
    fracs = np.linspace(0.08, 1.0, n_prerender)
    prerendered = [_render_static_chart(scene, x, y, x_label, y_label, f, chart_type) for f in fracs]

    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        x0 = theme.MARGIN + 56

        classroom.eyebrow_label(draw, "Data & Graphs", x0, theme.MARGIN + 44)
        title_font = classroom.get_font(theme.SUBTITLE_SIZE + 4, bold=True)
        draw.text((x0, theme.MARGIN + 84), title_text, font=title_font, fill=theme.PRIMARY_TEXT)

        frac_t = min(t / reveal_window, 1.0)
        idx = min(int(frac_t * (n_prerender - 1)), n_prerender - 1)
        chart_img = prerendered[idx]

        max_w = w - 2 * (x0 + 10)
        max_h = h - theme.MARGIN - 180
        ratio = min(max_w / chart_img.width, max_h / chart_img.height)
        new_size = (int(chart_img.width * ratio), int(chart_img.height * ratio))
        resized = chart_img.resize(new_size, Image.LANCZOS)

        px = (w - resized.width) // 2
        py = theme.MARGIN + 160
        img.paste(resized, (px, py), resized)

        return classroom.frame_to_array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(output_file, fps=theme.FPS, codec="libx264", audio=False, logger=None, preset="medium")
    return output_file

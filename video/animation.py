"""video/animation.py - actual animated concept illustrations.

Rather than generic text-only motion, this renders one of several concrete
animation styles chosen by keyword detection (or `content.animation_type`
if the lesson JSON specifies one explicitly):

  hill_descent  - a point rolling down a curve toward a minimum
  network       - nodes + connections with a signal pulsing through them
  flow          - packets/messages moving along a line between two nodes
  pipeline      - a left-to-right staged pipeline (CPU stages, ETL, etc.)
  generic       - a pulsing icon PLUS real key points pulled from the
                   scene's narration, revealed one at a time -- used as a
                   safe fallback for concepts that don't match any of the
                   specific animation styles above (e.g. "the alignment
                   problem", or any other topic with no obvious physical
                   motion to depict).
"""

import math
import os
import re

from PIL import ImageDraw
import numpy as np

from . import theme, classroom


def _rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def _detect_animation_type(scene: dict) -> str:
    content = scene.get("content", {}) or {}
    if content.get("animation_type"):
        return content["animation_type"]

    text = " ".join([scene.get("title", ""), scene.get("visual", ""), scene.get("narration", "")]).lower()
    if any(k in text for k in ["descent", "minimum", "slope", "hill", "converge", "downhill"]):
        return "hill_descent"
    if any(k in text for k in ["neural network", "neuron", "layer", "network diagram"]):
        return "network"
    if any(k in text for k in ["packet", "tcp", "client", "server", "request", "socket", "protocol"]):
        return "flow"
    if any(k in text for k in ["pipeline", "stage", "cpu", "fetch", "decode", "execute", "etl"]):
        return "pipeline"
    return "generic"


def _draw_header(draw, w, title_text, kicker="Concept Animation"):
    classroom.eyebrow_label(draw, kicker, theme.MARGIN + 56, theme.MARGIN + 44)
    title_font = classroom.get_font(theme.SUBTITLE_SIZE + 4, bold=True)
    draw.text((theme.MARGIN + 56, theme.MARGIN + 84), title_text, font=title_font, fill=theme.PRIMARY_TEXT)


# ---------------------------------------------------------------------------
def _anim_hill_descent(scene, duration):
    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        _draw_header(draw, w, scene.get("title", "Finding the Minimum"))

        top = theme.MARGIN + 160
        bottom = h - theme.MARGIN - 60
        left = theme.MARGIN + 100
        right = w - theme.MARGIN - 100
        curve_h = bottom - top
        curve_w = right - left

        # bowl-shaped curve: depth(x) is 1 at the center (deepest point,
        # drawn low on screen) and 0 at the edges (drawn high on screen),
        # so the curve reads as a valley/U-shape, not a hill.
        xs = np.linspace(0, 1, 200)
        depth = 1 - 4 * (xs - 0.5) ** 2
        ys = depth

        points = [(left + x * curve_w, top + y * curve_h) for x, y in zip(xs, ys)]
        draw.line(points, fill=theme.ACCENT, width=4, joint="curve")

        # ball position oscillates toward the center, damping over time
        progress = min(t / max(duration - 1.0, 0.5), 1.0)
        # start near one edge, converge to 0.5 with damped oscillation
        start_x = 0.08
        damp = math.exp(-3 * progress)
        osc = 0.5 + (start_x - 0.5) * damp * math.cos(progress * 10)
        bx = left + osc * curve_w
        by = top + (1 - 4 * (osc - 0.5) ** 2) * curve_h

        # trail
        for i in range(1, 6):
            trail_progress = max(progress - i * 0.02, 0)
            tdamp = math.exp(-3 * trail_progress)
            tosc = 0.5 + (start_x - 0.5) * tdamp * math.cos(trail_progress * 10)
            tx = left + tosc * curve_w
            ty = top + (1 - 4 * (tosc - 0.5) ** 2) * curve_h
            r = 8 - i
            if r > 0:
                draw.ellipse([tx - r, ty - r, tx + r, ty + r], fill=(*_rgb(theme.CHALK_YELLOW), 60))

        draw.ellipse([bx - 12, by - 12, bx + 12, by + 12], fill=theme.CHALK_YELLOW, outline=theme.PRIMARY_TEXT, width=2)

        # minimum marker
        draw.line([(left + 0.5 * curve_w, top + curve_h), (left + 0.5 * curve_w, top + curve_h + 14)],
                   fill=theme.SUCCESS, width=3)
        label_font = classroom.get_font(theme.SMALL_SIZE)
        draw.text((left + 0.5 * curve_w - 34, top + curve_h + 18), "minimum", font=label_font, fill=theme.SUCCESS)

        return classroom.frame_to_array(img)
    return make_frame


# ---------------------------------------------------------------------------
def _anim_network(scene, duration):
    layer_sizes = [3, 4, 4, 2]

    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        _draw_header(draw, w, scene.get("title", "Signal Flowing Through the Network"))

        top = theme.MARGIN + 170
        bottom = h - theme.MARGIN - 60
        left = theme.MARGIN + 120
        right = w - theme.MARGIN - 120
        layer_x = np.linspace(left, right, len(layer_sizes))

        positions = []
        for li, size in enumerate(layer_sizes):
            ys = np.linspace(top, bottom, size)
            positions.append([(layer_x[li], y) for y in ys])

        # draw connections
        for li in range(len(layer_sizes) - 1):
            for p1 in positions[li]:
                for p2 in positions[li + 1]:
                    draw.line([p1, p2], fill=(*_rgb(theme.GRID_LINE), 120), width=1)

        # signal progress sweeps left to right, looping
        cycle = 2.4
        progress = (t % cycle) / cycle
        active_layer = progress * (len(layer_sizes) - 1)

        for li in range(len(layer_sizes) - 1):
            layer_prog = min(max(active_layer - li, 0), 1)
            if 0 < layer_prog < 1:
                for p1 in positions[li]:
                    for p2 in positions[li + 1]:
                        ix = p1[0] + (p2[0] - p1[0]) * layer_prog
                        iy = p1[1] + (p2[1] - p1[1]) * layer_prog
                        draw.ellipse([ix - 3, iy - 3, ix + 3, iy + 3], fill=theme.CHALK_YELLOW)

        for li, layer in enumerate(positions):
            glow = 1.0 if abs(active_layer - li) < 0.5 else 0.0
            for (x, y) in layer:
                color = theme.CHALK_YELLOW if glow else theme.ACCENT
                r = 12 if glow else 10
                draw.ellipse([x - r, y - r, x + r, y + r], fill=color, outline=theme.PRIMARY_TEXT, width=1)

        return classroom.frame_to_array(img)
    return make_frame


# ---------------------------------------------------------------------------
def _anim_flow(scene, duration):
    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        _draw_header(draw, w, scene.get("title", "Messages in Transit"))

        mid_y = h * 0.55
        left_x = theme.MARGIN + 140
        right_x = w - theme.MARGIN - 140

        for x, label in [(left_x, "CLIENT"), (right_x, "SERVER")]:
            draw.rounded_rectangle([x - 60, mid_y - 40, x + 60, mid_y + 40], radius=12,
                                    fill=theme.BOARD_EDGE, outline=theme.ACCENT, width=2)
            font = classroom.get_font(theme.SMALL_SIZE, bold=True)
            bbox = draw.textbbox((0, 0), label, font=font)
            draw.text((x - (bbox[2] - bbox[0]) / 2, mid_y - 10), label, font=font, fill=theme.PRIMARY_TEXT)

        draw.line([(left_x + 65, mid_y), (right_x - 65, mid_y)], fill=(*_rgb(theme.GRID_LINE), 150), width=2)

        cycle = 1.6
        n_packets = 3
        for i in range(n_packets):
            phase = ((t / cycle) + i / n_packets) % 1.0
            direction = 1 if i % 2 == 0 else -1
            if direction == 1:
                px = left_x + 65 + phase * (right_x - 65 - (left_x + 65))
            else:
                px = right_x - 65 - phase * (right_x - 65 - (left_x + 65))
            color = theme.CHALK_YELLOW if direction == 1 else theme.SUCCESS
            draw.rounded_rectangle([px - 16, mid_y - 30 + (i * 4), px + 16, mid_y - 10 + (i * 4)],
                                    radius=5, fill=color)

        return classroom.frame_to_array(img)
    return make_frame


# ---------------------------------------------------------------------------
def _anim_pipeline(scene, duration):
    content = scene.get("content", {}) or {}
    stages = content.get("stages") or content.get("steps") or ["Fetch", "Decode", "Execute", "Writeback"]

    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        _draw_header(draw, w, scene.get("title", "Pipeline Stages"))

        n = len(stages)
        top = h * 0.5 - 40
        left = theme.MARGIN + 80
        right = w - theme.MARGIN - 80
        stage_w = (right - left) / n

        for i, stage in enumerate(stages):
            sx = left + i * stage_w
            draw.rounded_rectangle([sx + 10, top, sx + stage_w - 10, top + 80], radius=10,
                                    fill=theme.BOARD_EDGE, outline=theme.ACCENT, width=2)
            font = classroom.get_font(theme.SMALL_SIZE, bold=True)
            bbox = draw.textbbox((0, 0), str(stage), font=font)
            draw.text((sx + stage_w / 2 - (bbox[2] - bbox[0]) / 2, top + 32), str(stage),
                      font=font, fill=theme.PRIMARY_TEXT)
            if i < n - 1:
                ax = sx + stage_w - 4
                draw.polygon([(ax, top + 34), (ax, top + 46), (ax + 10, top + 40)], fill=theme.ACCENT)

        cycle = n * 0.6
        progress = (t % cycle) / cycle
        active = progress * n
        idx = min(int(active), n - 1)
        local = active - idx
        sx = left + idx * stage_w
        bx = sx + 10 + local * (stage_w - 20)
        draw.ellipse([bx - 10, top + 40 - 10, bx + 10, top + 40 + 10], fill=theme.CHALK_YELLOW)

        return classroom.frame_to_array(img)
    return make_frame


# ---------------------------------------------------------------------------
def _extract_key_points(scene: dict, max_points: int = 3):
    """Pulls a few short, concrete phrases out of the scene so the
    'generic' animation actually shows content about THIS topic, instead
    of just a pulsing circle repeating the title. Prefers any structured
    list the lesson JSON already provides (takeaways/steps/points); falls
    back to the scene's "visual" description.

    IMPORTANT: this deliberately never reads "narration". Narration is
    allowed to be written in a non-English language (see
    agents/lesson_agent.py's LANGUAGE_INSTRUCTION_TEMPLATE) since it's
    only ever spoken aloud -- but everything drawn on screen must stay in
    English (Latin/Cyrillic/Greek script the bundled fonts can render), or
    it shows up as unreadable blank boxes. "content" and "visual" are the
    only fields the lesson agent guarantees stay English; "title" is the
    final, always-safe fallback.
    """
    content = scene.get("content", {}) or {}
    for key in ("takeaways", "steps", "points"):
        items = content.get(key)
        if items:
            cleaned = [str(p).strip() for p in items if str(p).strip()]
            if cleaned:
                return cleaned[:max_points]

    visual = (scene.get("visual") or "").strip()
    if visual:
        parts = re.split(r"(?<=[.!?])\s+", visual)
        parts = [p.strip() for p in parts if p.strip()]
        if parts:
            trimmed = []
            for p in parts[:max_points]:
                if len(p) > 72:
                    p = p[:69].rstrip() + "..."
                trimmed.append(p)
            return trimmed

    return [scene.get("title", "Concept")]


def _anim_generic(scene, duration):
    keyword = scene.get("title", "Concept")
    points = _extract_key_points(scene)
    n = max(len(points), 1)
    per_point = duration / n

    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        _draw_header(draw, w, keyword)

        # pulsing icon, moved up to leave room for the key-point list below it
        cx, cy = w // 2, int(h * 0.4)
        pulse = 1.0 + 0.08 * math.sin(t * 3)
        r = int(56 * pulse)
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=theme.ACCENT, width=4)
        r2 = int(30 * pulse)
        draw.ellipse([cx - r2, cy - r2, cx + r2, cy + r2], fill=(*_rgb(theme.ACCENT), 60))

        # which point is "currently being narrated" right now, for the highlight
        active_idx = min(int(t / per_point), n - 1)

        list_font = classroom.get_font(theme.BODY_SIZE - 2)
        list_top = int(h * 0.6)
        line_gap = theme.BODY_SIZE + 24
        bullet_x = theme.MARGIN + 90
        text_x = theme.MARGIN + 116
        max_text_w = w - text_x - theme.MARGIN

        y = list_top
        for i, point in enumerate(points):
            if t < i * per_point:
                continue  # not revealed yet
            is_active = (i == active_idx)
            color = theme.CHALK_YELLOW if is_active else theme.SECONDARY_TEXT
            bullet_r = 6 if is_active else 5
            draw.ellipse([bullet_x - bullet_r, y + 10 - bullet_r, bullet_x + bullet_r, y + 10 + bullet_r],
                         fill=color)

            lines = classroom.wrap_text(draw, point, list_font, max_text_w)
            for line in lines[:2]:
                draw.text((text_x, y), line, font=list_font, fill=color)
                y += theme.BODY_SIZE
            y += 16

        return classroom.frame_to_array(img)
    return make_frame


_ANIMATIONS = {
    "hill_descent": _anim_hill_descent,
    "network": _anim_network,
    "flow": _anim_flow,
    "pipeline": _anim_pipeline,
    "generic": _anim_generic,
}


def render(scene: dict, output_file: str) -> str:
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    anim_type = _detect_animation_type(scene)
    make_frame = _ANIMATIONS.get(anim_type, _anim_generic)(scene, duration)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(
        output_file, fps=theme.FPS, codec="libx264", audio=False,
        logger=None, preset="ultrafast", threads=os.cpu_count() or 4,
    )
    return output_file
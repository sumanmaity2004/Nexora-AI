"""video/title.py - attractive animated title / classroom-intro scene."""

from PIL import ImageDraw
import numpy as np

from . import theme, classroom


def _ease_out(t):
    return 1 - (1 - t) ** 3


def render(scene: dict, output_file: str) -> str:
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    content = scene.get("content", {}) or {}

    topic = content.get("topic") or scene.get("title") or "Technical Topic"
    subject = content.get("subject") or scene.get("subject") or ""
    tagline = content.get("subtitle") or content.get("tagline") or scene.get("visual") or ""

    def make_frame(t):
        img = classroom.base_frame(board=False)
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size

        # soft grid texture for a "digital classroom" feel
        for gx in range(0, w, 64):
            draw.line([(gx, 0), (gx, h)], fill=(*_rgb(theme.GRID_LINE), 18), width=1)
        for gy in range(0, h, 64):
            draw.line([(0, gy), (w, gy)], fill=(*_rgb(theme.GRID_LINE), 18), width=1)

        # entrance timing
        in_time = 1.0
        prog_kicker = min(1.0, t / (in_time * 0.5))
        prog_title = max(0.0, min(1.0, (t - in_time * 0.3) / in_time))
        prog_tagline = max(0.0, min(1.0, (t - in_time * 0.9) / in_time))

        cx = w // 2

        # eyebrow / kicker
        kicker_font = classroom.get_font(theme.SMALL_SIZE + 2, bold=True)
        kicker = "AI TECHNICAL CLASSROOM"
        if subject:
            kicker = f"AI TECHNICAL CLASSROOM · {subject.upper()}"
        kbbox = draw.textbbox((0, 0), kicker, font=kicker_font)
        kw = kbbox[2] - kbbox[0]
        ky = int(h * 0.32 - 40 * (1 - _ease_out(prog_kicker)))
        alpha_k = int(255 * prog_kicker)
        draw.text((cx - kw // 2, ky), kicker, font=kicker_font, fill=(*_rgb(theme.ACCENT), alpha_k))

        # underline accent
        line_w = int((kw + 40) * _ease_out(prog_kicker))
        draw.line(
            [(cx - line_w // 2, ky + theme.SMALL_SIZE + 16), (cx + line_w // 2, ky + theme.SMALL_SIZE + 16)],
            fill=(*_rgb(theme.ACCENT_2), alpha_k), width=2,
        )

        # main title
        title_font = classroom.get_font(theme.TITLE_SIZE + 10, bold=True)
        title_lines = classroom.wrap_text(draw, topic, title_font, int(w * 0.8))
        ty = ky + 70 - int(30 * (1 - _ease_out(prog_title)))
        alpha_t = int(255 * _ease_out(prog_title))
        for line in title_lines[:2]:
            tb = draw.textbbox((0, 0), line, font=title_font)
            tw = tb[2] - tb[0]
            draw.text((cx - tw // 2, ty), line, font=title_font, fill=(*_rgb(theme.PRIMARY_TEXT), alpha_t))
            ty += theme.TITLE_SIZE + 14

        # tagline
        if tagline:
            tag_font = classroom.get_font(theme.SUBTITLE_SIZE - 2, oblique=True)
            tag_lines = classroom.wrap_text(draw, f"\u201c{tagline}\u201d", tag_font, int(w * 0.6))
            gy = ty + 24 - int(20 * (1 - _ease_out(prog_tagline)))
            alpha_g = int(255 * _ease_out(prog_tagline))
            for line in tag_lines[:2]:
                gb = draw.textbbox((0, 0), line, font=tag_font)
                gw = gb[2] - gb[0]
                draw.text((cx - gw // 2, gy), line, font=tag_font, fill=(*_rgb(theme.SECONDARY_TEXT), alpha_g))
                gy += theme.SUBTITLE_SIZE + 6

        return classroom.frame_to_array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(output_file, fps=theme.FPS, codec="libx264", audio=False, logger=None, preset="medium")
    return output_file


def _rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))

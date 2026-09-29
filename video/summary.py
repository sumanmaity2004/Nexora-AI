"""video/summary.py - attractive final key-takeaways classroom slide."""

from PIL import ImageDraw

from . import theme, classroom


def _rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def _extract_takeaways(scene: dict, lesson: dict | None = None):
    content = scene.get("content", {}) or {}
    takeaways = content.get("takeaways") or content.get("key_points")
    if takeaways:
        return [str(t) for t in takeaways]

    text = scene.get("narration") or (lesson or {}).get("summary") or scene.get("title") or ""
    sentences = [s.strip() for s in text.replace("\n", " ").split(".") if s.strip()]
    return sentences[:5] if sentences else ["Review the lesson and practice the concept."]


def render(scene: dict, output_file: str) -> str:
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    title_text = scene.get("title", "Key Takeaways")
    takeaways = _extract_takeaways(scene)
    n = len(takeaways)
    reveal_window = max(duration - 1.0, 0.5)

    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        x0 = theme.MARGIN + 56

        classroom.eyebrow_label(draw, "Lesson Recap", x0, theme.MARGIN + 44)
        title_font = classroom.get_font(theme.TITLE_SIZE - 8, bold=True)
        draw.text((x0, theme.MARGIN + 90), title_text, font=title_font, fill=theme.PRIMARY_TEXT)

        top = theme.MARGIN + 190
        row_h = 62
        visible_n = min(n, int((t / reveal_window) * n) + 1)

        item_font = classroom.get_font(theme.BODY_SIZE)
        y = top
        for i, item in enumerate(takeaways):
            if i >= visible_n:
                break
            is_new = i == visible_n - 1
            step_start = (i / n) * reveal_window
            local_prog = min(max((t - step_start) / 0.35, 0), 1) if is_new else 1.0
            offset = int((1 - local_prog) * 24)
            alpha = int(255 * local_prog)

            cx, cy = x0 + offset + 18, y + 18
            r = 16
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(*_rgb(theme.SUCCESS), alpha))
            check_font = classroom.get_font(theme.SMALL_SIZE, bold=True)
            draw.text((cx - 8, cy - 13), "✓", font=check_font, fill=(*_rgb(theme.BACKGROUND), alpha))

            wrapped = classroom.wrap_text(draw, item, item_font, w - 2 * x0 - 80)
            ty = y
            for wline in wrapped[:2]:
                draw.text((x0 + offset + 50, ty), wline, font=item_font, fill=(*_rgb(theme.PRIMARY_TEXT), alpha))
                ty += theme.BODY_SIZE + 8
            y += max(row_h, (len(wrapped[:2])) * (theme.BODY_SIZE + 8) + 20)

        # closing accent line + "keep going" note once fully revealed
        if visible_n >= n:
            end_prog = min(max((t - reveal_window) / 0.6, 0), 1)
            note_font = classroom.get_font(theme.SMALL_SIZE + 2, oblique=True)
            note = "Keep practicing — mastery comes from repetition."
            alpha = int(255 * end_prog)
            draw.text((x0, h - theme.MARGIN - 46), note, font=note_font, fill=(*_rgb(theme.ACCENT), alpha))

        return classroom.frame_to_array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(output_file, fps=theme.FPS, codec="libx264", audio=False, logger=None, preset="medium")
    return output_file

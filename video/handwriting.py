"""video/handwriting.py - progressive classroom-board handwriting reveal."""

from PIL import ImageDraw

from . import theme, classroom


def _rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def _extract_lines(scene: dict):
    content = scene.get("content", {}) or {}
    lines = content.get("lines")
    if lines:
        return [str(l) for l in lines]

    points = content.get("points") or content.get("key_points")
    if points:
        return [str(p) for p in points]

    # fall back to splitting the narration into short board-friendly lines
    text = scene.get("visual") or scene.get("narration") or scene.get("title") or ""
    sentences = [s.strip() for s in text.replace("\n", " ").split(".") if s.strip()]
    return sentences[:6] if sentences else [scene.get("title", "")]


def render(scene: dict, output_file: str) -> str:
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    title_text = scene.get("title", "")
    lines = _extract_lines(scene)

    # total characters across the heading + all lines, used to compute a
    # steady "handwriting speed" so text appears progressively rather than
    # all at once.
    full_text = title_text + " " + " ".join(lines)
    total_chars = max(len(full_text), 1)

    def chars_visible(t):
        write_window = max(duration - 0.8, 0.5)  # leave a moment to "settle" at the end
        frac = min(max(t / write_window, 0), 1)
        return int(total_chars * frac)

    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        x0 = theme.MARGIN + 56
        y = theme.MARGIN + 44

        classroom.eyebrow_label(draw, "On the Board", x0, y)
        y += theme.SMALL_SIZE + 26

        budget = chars_visible(t)

        title_font = classroom.get_font(theme.TITLE_SIZE - 10, bold=True)
        visible_title = title_text[:budget]
        budget -= len(title_text)
        for line in classroom.wrap_text(draw, visible_title, title_font, w - 2 * x0):
            draw.text((x0, y), line, font=title_font, fill=theme.PRIMARY_TEXT)
            y += theme.TITLE_SIZE - 4

        y += 18
        draw.line([(x0, y), (w - x0, y)], fill=(*_rgb(theme.GRID_LINE), 150), width=1)
        y += 26

        body_font = classroom.get_font(theme.BODY_SIZE)
        for i, line in enumerate(lines):
            if budget <= 0:
                break
            visible = line[: max(budget, 0)]
            budget -= len(line) + 1

            bullet_color = theme.ACCENT if i % 2 == 0 else theme.CHALK_YELLOW
            draw.ellipse([x0, y + 12, x0 + 10, y + 22], fill=bullet_color)
            wrapped = classroom.wrap_text(draw, visible, body_font, w - 2 * x0 - 40)
            for wline in wrapped:
                draw.text((x0 + 32, y), wline, font=body_font, fill=theme.PRIMARY_TEXT)
                y += theme.BODY_SIZE + 14
            y += 6

        # blinking chalk cursor while still writing
        if budget > -len(lines[-1]) - 5 if lines else False:
            pass  # cursor logic simplified below
        if t < duration - 0.8 and (int(t * 2) % 2 == 0):
            draw.rectangle([x0, y, x0 + 14, y + theme.BODY_SIZE], fill=theme.CHALK_YELLOW)

        return classroom.frame_to_array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(output_file, fps=theme.FPS, codec="libx264", audio=False, logger=None, preset="medium")
    return output_file

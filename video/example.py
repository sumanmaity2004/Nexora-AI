"""video/example.py - step-by-step numerical/worked example renderer."""

from PIL import ImageDraw

from . import theme, classroom


def _rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def _extract_steps(scene: dict):
    content = scene.get("content", {}) or {}
    steps = content.get("steps")
    if steps:
        normalized = []
        for s in steps:
            if isinstance(s, dict):
                normalized.append((s.get("label", "Step"), str(s.get("value", ""))))
            else:
                normalized.append(("", str(s)))
        return normalized
    # fallback: derive a couple of generic steps from the narration
    text = scene.get("narration") or scene.get("visual") or scene.get("title") or ""
    return [("", text)]


def render(scene: dict, output_file: str) -> str:
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    title_text = scene.get("title", "Worked Example")
    steps = _extract_steps(scene)
    n = len(steps)
    reveal_window = max(duration - 1.0, 0.5)

    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        x0 = theme.MARGIN + 56

        classroom.eyebrow_label(draw, "Worked Example", x0, theme.MARGIN + 44)
        title_font = classroom.get_font(theme.SUBTITLE_SIZE + 4, bold=True)
        draw.text((x0, theme.MARGIN + 84), title_text, font=title_font, fill=theme.PRIMARY_TEXT)

        top = theme.MARGIN + 150
        card_h = 66
        gap = 16
        visible_n = min(n, int((t / reveal_window) * n) + 1)

        y = top
        step_font = classroom.get_font(theme.BODY_SIZE - 2, mono=True)
        label_font = classroom.get_font(theme.SMALL_SIZE, bold=True)

        for i, (label, value) in enumerate(steps):
            if i >= visible_n:
                break
            is_new = i == visible_n - 1
            step_start = (i / n) * reveal_window
            local_prog = min(max((t - step_start) / 0.35, 0), 1) if is_new else 1.0
            offset = int((1 - local_prog) * 24)
            alpha = int(255 * local_prog)

            card_color = theme.SUCCESS if is_new and local_prog >= 1 else theme.ACCENT
            draw.rounded_rectangle(
                [x0 + offset, y, w - x0 - theme.MARGIN, y + card_h],
                radius=12, fill=(*_rgb(theme.BOARD_EDGE), int(220 * local_prog)),
                outline=card_color, width=2,
            )
            step_label = label or f"Step {i + 1}"
            draw.text((x0 + offset + 20, y + 10), f"STEP {i + 1} — {step_label.upper()}",
                      font=label_font, fill=(*_rgb(theme.ACCENT), alpha))
            draw.text((x0 + offset + 20, y + 34), value, font=step_font, fill=(*_rgb(theme.PRIMARY_TEXT), alpha))

            y += card_h + gap

        return classroom.frame_to_array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(output_file, fps=theme.FPS, codec="libx264", audio=False, logger=None, preset="medium")
    return output_file

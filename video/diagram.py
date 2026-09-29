"""video/diagram.py - actual boxes/arrows diagrams.

Handles three scene types that all boil down to structured, boxed layouts:
  * "diagram"    -> vertical flowchart of steps (content.steps)
  * "table"      -> header + rows grid (content.headers / content.rows)
  * "comparison" -> side-by-side cards (content.columns)
"""

from PIL import ImageDraw

from . import theme, classroom


def _rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


# ---------------------------------------------------------------------------
# Flowchart (default "diagram" scene type)
# ---------------------------------------------------------------------------


def _extract_steps(scene: dict):
    content = scene.get("content", {}) or {}
    steps = content.get("steps") or content.get("stages") or content.get("nodes")
    if steps:
        return [str(s) for s in steps]
    text = scene.get("visual") or scene.get("narration") or ""
    parts = [p.strip(" -") for p in re_split_arrows(text)]
    parts = [p for p in parts if p]
    return parts[:6] if parts else [scene.get("title", "Step")]


def re_split_arrows(text: str):
    import re
    return re.split(r"→|->|=>|\u2192", text)


def _render_flowchart(scene: dict, output_file: str):
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    steps = _extract_steps(scene)
    title_text = scene.get("title", "Process")

    n = len(steps)
    reveal_window = max(duration - 1.0, 0.5)

    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        x0 = theme.MARGIN + 56

        classroom.eyebrow_label(draw, "Process Flow", x0, theme.MARGIN + 44)
        title_font = classroom.get_font(theme.SUBTITLE_SIZE + 4, bold=True)
        draw.text((x0, theme.MARGIN + 84), title_text, font=title_font, fill=theme.PRIMARY_TEXT)

        top = theme.MARGIN + 150
        bottom = h - theme.MARGIN - 60
        box_h = min(70, (bottom - top) / max(n, 1) - 26)
        gap = (bottom - top - n * box_h) / max(n - 1, 1) if n > 1 else 0
        box_w = w - 2 * (x0 + 40)
        cx0 = x0 + 40

        visible_n = min(n, int((t / reveal_window) * n) + 1)

        y = top
        body_font = classroom.get_font(theme.BODY_SIZE - 2)
        num_font = classroom.get_font(theme.BODY_SIZE - 2, bold=True)

        for i, step in enumerate(steps):
            box_top = y
            box_bottom = y + box_h
            active = i < visible_n
            just_appeared = i == visible_n - 1
            local_prog = 1.0
            if just_appeared:
                step_start = (i / n) * reveal_window
                local_prog = min(max((t - step_start) / 0.4, 0), 1)

            if active:
                fill = _rgb(theme.BOARD_EDGE) + (int(255 * local_prog),)
                outline = theme.ACCENT if i == visible_n - 1 else theme.GRID_LINE
                offset = int((1 - local_prog) * 20)
                draw.rounded_rectangle(
                    [cx0 + offset, box_top, cx0 + box_w, box_bottom],
                    radius=14, fill=fill, outline=outline, width=2,
                )
                badge_d = 34
                draw.ellipse([cx0 + offset + 14, box_top + (box_h - badge_d) / 2,
                              cx0 + offset + 14 + badge_d, box_top + (box_h - badge_d) / 2 + badge_d],
                             fill=theme.ACCENT)
                draw.text((cx0 + offset + 14 + badge_d / 2 - 8, box_top + box_h / 2 - 12),
                          str(i + 1), font=num_font, fill=theme.BACKGROUND)

                text_x = cx0 + offset + 14 + badge_d + 20
                wrapped = classroom.wrap_text(draw, step, body_font, box_w - (badge_d + 60))
                ty = box_top + box_h / 2 - (len(wrapped) * (theme.BODY_SIZE - 2 + 6)) / 2
                alpha = int(255 * local_prog)
                for wline in wrapped[:2]:
                    draw.text((text_x, ty), wline, font=body_font, fill=(*_rgb(theme.PRIMARY_TEXT), alpha))
                    ty += theme.BODY_SIZE - 2 + 6

                # arrow to next box
                if i < n - 1 and i < visible_n - 1 or (i < n - 1 and local_prog >= 1):
                    ax = cx0 + box_w / 2
                    draw.line([(ax, box_bottom + 2), (ax, box_bottom + gap - 4)], fill=theme.ACCENT, width=3)
                    draw.polygon(
                        [(ax - 7, box_bottom + gap - 10), (ax + 7, box_bottom + gap - 10), (ax, box_bottom + gap - 2)],
                        fill=theme.ACCENT,
                    )
            y += box_h + gap

        return classroom.frame_to_array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(output_file, fps=theme.FPS, codec="libx264", audio=False, logger=None, preset="medium")
    return output_file


# ---------------------------------------------------------------------------
# Table
# ---------------------------------------------------------------------------


def _render_table(scene: dict, output_file: str):
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    content = scene.get("content", {}) or {}
    headers = content.get("headers") or ["Item", "Detail"]
    rows = content.get("rows") or [[scene.get("title", ""), scene.get("narration", "")[:60]]]
    title_text = scene.get("title", "Reference Table")

    reveal_window = max(duration - 1.0, 0.5)

    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        x0 = theme.MARGIN + 56

        classroom.eyebrow_label(draw, "Reference Table", x0, theme.MARGIN + 44)
        title_font = classroom.get_font(theme.SUBTITLE_SIZE + 4, bold=True)
        draw.text((x0, theme.MARGIN + 84), title_text, font=title_font, fill=theme.PRIMARY_TEXT)

        top = theme.MARGIN + 150
        table_w = w - 2 * (x0 + 20)
        col_w = table_w / len(headers)
        row_h = 54
        header_font = classroom.get_font(theme.SMALL_SIZE + 2, bold=True)
        cell_font = classroom.get_font(theme.SMALL_SIZE)

        draw.rounded_rectangle([x0 + 20, top, x0 + 20 + table_w, top + row_h], radius=10, fill=theme.ACCENT)
        for c, header in enumerate(headers):
            draw.text((x0 + 20 + c * col_w + 16, top + 14), str(header), font=header_font, fill=theme.BACKGROUND)

        visible_rows = min(len(rows), int((t / reveal_window) * len(rows)) + 1)
        y = top + row_h + 6
        for r, row in enumerate(rows):
            if r >= visible_rows:
                break
            row_alpha = 255
            bg = theme.BOARD if r % 2 == 0 else theme.BOARD_EDGE
            draw.rounded_rectangle([x0 + 20, y, x0 + 20 + table_w, y + row_h - 6], radius=8,
                                    fill=(*_rgb(bg), 220))
            for c, cell in enumerate(row):
                wrapped = classroom.wrap_text(draw, str(cell), cell_font, col_w - 32)
                draw.text((x0 + 20 + c * col_w + 16, y + 10), wrapped[0] if wrapped else "",
                          font=cell_font, fill=theme.PRIMARY_TEXT)
            y += row_h

        return classroom.frame_to_array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(output_file, fps=theme.FPS, codec="libx264", audio=False, logger=None, preset="medium")
    return output_file


# ---------------------------------------------------------------------------
# Comparison cards
# ---------------------------------------------------------------------------


def _render_comparison(scene: dict, output_file: str):
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    content = scene.get("content", {}) or {}
    columns = content.get("columns") or content.get("options")
    if not columns:
        columns = [
            {"title": "Option A", "points": [scene.get("narration", "")[:60]]},
            {"title": "Option B", "points": ["..."]},
        ]
    title_text = scene.get("title", "Comparison")

    reveal_window = max(duration - 1.0, 0.5)
    card_colors = [theme.ACCENT, theme.CHALK_YELLOW, theme.SUCCESS, theme.ACCENT_2]

    def make_frame(t):
        img = classroom.base_frame()
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        x0 = theme.MARGIN + 56

        classroom.eyebrow_label(draw, "Comparison", x0, theme.MARGIN + 44)
        title_font = classroom.get_font(theme.SUBTITLE_SIZE + 4, bold=True)
        draw.text((x0, theme.MARGIN + 84), title_text, font=title_font, fill=theme.PRIMARY_TEXT)

        top = theme.MARGIN + 150
        bottom = h - theme.MARGIN - 50
        gap = 24
        n = len(columns)
        card_w = (w - 2 * (x0 + 20) - gap * (n - 1)) / n

        card_prog = min(t / reveal_window, 1.0)

        cx = x0 + 20
        for i, col in enumerate(columns):
            appear_start = (i / n) * reveal_window * 0.6
            local_prog = min(max((t - appear_start) / 0.5, 0), 1)
            offset = int((1 - local_prog) * 30)
            color = card_colors[i % len(card_colors)]

            draw.rounded_rectangle(
                [cx, top + offset, cx + card_w, bottom],
                radius=16, fill=(*_rgb(theme.BOARD), int(235 * local_prog)),
                outline=color, width=2,
            )
            draw.rounded_rectangle([cx, top + offset, cx + card_w, top + offset + 8], radius=4, fill=color)

            head_font = classroom.get_font(theme.BODY_SIZE, bold=True)
            draw.text((cx + 20, top + offset + 24), str(col.get("title", f"Option {i+1}")),
                      font=head_font, fill=theme.PRIMARY_TEXT)

            pt_font = classroom.get_font(theme.SMALL_SIZE)
            py = top + offset + 24 + theme.BODY_SIZE + 20
            for point in (col.get("points") or [])[:6]:
                wrapped = classroom.wrap_text(draw, f"\u2022 {point}", pt_font, card_w - 40)
                for wline in wrapped:
                    if py > bottom - 20:
                        break
                    draw.text((cx + 20, py), wline, font=pt_font, fill=theme.SECONDARY_TEXT)
                    py += theme.SMALL_SIZE + 10

            cx += card_w + gap

        return classroom.frame_to_array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(output_file, fps=theme.FPS, codec="libx264", audio=False, logger=None, preset="medium")
    return output_file


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def render(scene: dict, output_file: str) -> str:
    scene_type = scene.get("type", "diagram")
    if scene_type == "table":
        return _render_table(scene, output_file)
    if scene_type == "comparison":
        return _render_comparison(scene, output_file)
    return _render_flowchart(scene, output_file)

"""video/code.py - dark IDE-style code panel with line-by-line reveal.

Supports Python, C, C++, Java, JavaScript, SQL and generic pseudocode via
a small keyword-based tokenizer (not a full lexer, but enough to give
useful color differentiation without extra dependencies).
"""

import re

from PIL import ImageDraw

from . import theme, classroom

KEYWORDS_BY_LANG = {
    "python": {"def", "return", "if", "else", "elif", "for", "while", "in", "import", "from",
               "class", "try", "except", "with", "as", "pass", "break", "continue", "lambda",
               "None", "True", "False", "and", "or", "not", "yield", "self"},
    "c": {"int", "float", "double", "char", "void", "if", "else", "for", "while", "return",
          "struct", "typedef", "include", "define", "const", "static"},
    "cpp": {"int", "float", "double", "char", "void", "if", "else", "for", "while", "return",
            "class", "public", "private", "protected", "const", "static", "using", "namespace",
            "std", "new", "delete", "template"},
    "java": {"public", "private", "protected", "class", "static", "void", "int", "double",
              "if", "else", "for", "while", "return", "new", "import", "package", "final"},
    "javascript": {"function", "const", "let", "var", "if", "else", "for", "while", "return",
                    "class", "import", "export", "async", "await", "new", "typeof"},
    "sql": {"select", "from", "where", "join", "on", "group", "by", "order", "insert", "into",
             "values", "update", "set", "delete", "create", "table", "as", "and", "or", "left",
             "right", "inner", "outer"},
}


def _detect_language(scene: dict, content: dict) -> str:
    lang = (content.get("language") or content.get("lang") or "").lower()
    if lang:
        return lang
    code = content.get("code", "")
    if "def " in code or "import " in code:
        return "python"
    if "SELECT" in code.upper() and "FROM" in code.upper():
        return "sql"
    if "public class" in code or "System.out" in code:
        return "java"
    if "#include" in code:
        return "cpp" if "std::" in code or "cout" in code else "c"
    if "function" in code or "=>" in code:
        return "javascript"
    return "python"


def _tokenize_line(line: str, lang: str):
    """Returns list of (text, color) tuples for a single line, using simple
    regex-based highlighting good enough for readability."""
    keywords = KEYWORDS_BY_LANG.get(lang, KEYWORDS_BY_LANG["python"])
    tokens = []
    pattern = re.compile(
        r"(#.*$|//.*$|\".*?\"|'.*?'|\b\d+(\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b|\s+|.)"
    )
    for m in pattern.finditer(line):
        piece = m.group(0)
        if not piece:
            continue
        if piece.startswith("#") or piece.startswith("//"):
            tokens.append((piece, theme.CODE_COMMENT))
        elif piece.startswith('"') or piece.startswith("'"):
            tokens.append((piece, theme.CODE_STRING))
        elif re.match(r"^\d+(\.\d+)?$", piece):
            tokens.append((piece, theme.CODE_NUMBER))
        elif piece in keywords:
            tokens.append((piece, theme.CODE_KEYWORD))
        else:
            tokens.append((piece, theme.CODE_TEXT))
    return tokens


def _extract_code(scene: dict):
    content = scene.get("content", {}) or {}
    code = content.get("code") or content.get("snippet") or scene.get("visual") or "# code example"
    lang = _detect_language(scene, content)
    return code.rstrip("\n").split("\n"), lang


def render(scene: dict, output_file: str) -> str:
    from moviepy import VideoClip

    duration = scene.get("duration", theme.DEFAULT_SCENE_DURATION)
    title_text = scene.get("title", "Code")
    lines, lang = _extract_code(scene)
    lines = lines[:22]  # keep the panel readable

    reveal_window = max(duration - 1.0, 0.5)
    line_font = classroom.get_font(theme.CODE_SIZE - 6, mono=True)

    def make_frame(t):
        img = classroom.base_frame(board=False)
        draw = ImageDraw.Draw(img, "RGBA")
        w, h = img.size
        x0 = theme.MARGIN

        classroom.eyebrow_label(draw, f"Code · {lang}", x0 + 8, theme.MARGIN - 12)

        panel_top = theme.MARGIN + 30
        panel = [x0, panel_top, w - x0, h - theme.MARGIN]
        draw.rounded_rectangle(panel, radius=18, fill=theme.CODE_BG, outline=theme.BOARD_EDGE, width=2)

        # traffic-light dots + filename bar
        draw.ellipse([x0 + 22, panel_top + 18, x0 + 34, panel_top + 30], fill=theme.WARNING)
        draw.ellipse([x0 + 44, panel_top + 18, x0 + 56, panel_top + 30], fill=theme.CHALK_YELLOW)
        draw.ellipse([x0 + 66, panel_top + 18, x0 + 78, panel_top + 30], fill=theme.SUCCESS)
        name_font = classroom.get_font(theme.SMALL_SIZE, mono=True)
        draw.text((x0 + 94, panel_top + 14), title_text, font=name_font, fill=theme.SECONDARY_TEXT)
        draw.line([(x0 + 16, panel_top + 50), (w - x0 - 16, panel_top + 50)], fill=theme.BOARD_EDGE, width=1)

        visible_lines = min(len(lines), int((t / reveal_window) * len(lines)) + 1)

        y = panel_top + 68
        line_h = theme.CODE_SIZE + 8
        gutter_w = 50
        for i in range(visible_lines):
            line = lines[i]
            is_new = i == visible_lines - 1
            step_start = (i / max(len(lines), 1)) * reveal_window
            local_prog = min(max((t - step_start) / 0.25, 0), 1) if is_new else 1.0

            # highlight the most recently revealed line
            if is_new and local_prog < 1.0:
                draw.rectangle([x0 + 16, y - 2, w - x0 - 16, y + line_h - 6],
                                fill=(*_rgb(theme.BOARD_EDGE), int(140 * local_prog)))

            num_font = classroom.get_font(theme.CODE_SIZE - 8, mono=True)
            draw.text((x0 + 20, y), str(i + 1).rjust(2), font=num_font, fill=theme.CODE_COMMENT)

            cx = x0 + gutter_w
            for text_piece, color in _tokenize_line(line, lang):
                alpha = int(255 * local_prog)
                draw.text((cx, y), text_piece, font=line_font, fill=(*_rgb(color), alpha))
                bbox = draw.textbbox((0, 0), text_piece, font=line_font)
                cx += bbox[2] - bbox[0]
            y += line_h
            if y > h - theme.MARGIN - 30:
                break

        return classroom.frame_to_array(img)

    clip = VideoClip(make_frame, duration=duration)
    clip.write_videofile(output_file, fps=theme.FPS, codec="libx264", audio=False, logger=None, preset="medium")
    return output_file


def _rgb(hex_color):
    hex_color = hex_color.lstrip("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))

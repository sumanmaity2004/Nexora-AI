"""
video/classroom.py

Shared visual building blocks used by every renderer so the whole video
feels like one consistent "digital classroom board" rather than a set of
mismatched slides.
"""

from PIL import Image, ImageDraw, ImageFont
import numpy as np

from . import theme

_FONT_CACHE = {}


def get_font(size: int, bold: bool = False, mono: bool = False, oblique: bool = False):
    """Cached font loader so we don't re-read the TTF from disk every frame."""
    key = (size, bold, mono, oblique)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]

    if mono:
        path = theme.FONT_MONO_BOLD if bold else theme.FONT_MONO
    elif oblique:
        path = theme.FONT_OBLIQUE
    else:
        path = theme.FONT_BOLD if bold else theme.FONT_REGULAR

    try:
        font = ImageFont.truetype(path, size)
    except Exception:
        font = ImageFont.load_default()

    _FONT_CACHE[key] = font
    return font


def create_background(width: int = theme.WIDTH, height: int = theme.HEIGHT) -> Image.Image:
    """A subtle vertical gradient backdrop (navy -> slightly lighter navy)."""
    top = theme.hex_to_rgb(theme.BACKGROUND)
    bottom = theme.hex_to_rgb(theme.BACKGROUND_2)
    top = tuple(int(c * 255) for c in top)
    bottom = tuple(int(c * 255) for c in bottom)

    gradient = np.zeros((height, width, 3), dtype=np.uint8)
    for y in range(height):
        t = y / max(height - 1, 1)
        row = tuple(int(top[c] + (bottom[c] - top[c]) * t) for c in range(3))
        gradient[y, :, :] = row

    img = Image.fromarray(gradient, "RGB")
    return img


def draw_board_panel(img: Image.Image, margin: int = theme.MARGIN) -> ImageDraw.ImageDraw:
    """Draws a rounded classroom-board panel onto the background and returns
    the ImageDraw handle so callers can keep drawing on top of it."""
    draw = ImageDraw.Draw(img, "RGBA")
    w, h = img.size
    box = [margin, margin, w - margin, h - margin]
    draw.rounded_rectangle(
        box, radius=28, fill=_with_alpha(theme.BOARD, 235),
        outline=theme.BOARD_EDGE, width=3,
    )
    # faint horizontal "chalkboard" ruling lines for texture
    x0, y0, x1, y1 = box
    for i in range(1, 6):
        y = y0 + (y1 - y0) * i / 6
        draw.line([(x0 + 20, y), (x1 - 20, y)], fill=_with_alpha(theme.GRID_LINE, 60), width=1)
    return draw


def _with_alpha(hex_color: str, alpha: int):
    r, g, b = tuple(int(hex_color.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return (r, g, b, alpha)


def base_frame(width: int = theme.WIDTH, height: int = theme.HEIGHT, board: bool = True) -> Image.Image:
    """Standard starting frame: gradient background + optional board panel."""
    img = create_background(width, height)
    if board:
        draw_board_panel(img)
    return img


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int):
    """Word-wrap plain text to fit max_width, returns list of lines."""
    words = text.split()
    lines = []
    current = ""
    for word in words:
        trial = (current + " " + word).strip()
        bbox = draw.textbbox((0, 0), trial, font=font)
        if bbox[2] - bbox[0] <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def eyebrow_label(draw: ImageDraw.ImageDraw, text: str, x: int, y: int):
    """Small accent-colored uppercase label used as a scene kicker."""
    font = get_font(theme.SMALL_SIZE, bold=True)
    draw.text((x, y), text.upper(), font=font, fill=theme.ACCENT)


def frame_to_array(img: Image.Image) -> np.ndarray:
    return np.array(img.convert("RGB"))

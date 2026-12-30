"""
document_tools.py

Plain-text extraction from uploaded files (PDF, DOCX, TXT/MD, images).
PDFs use embedded text first and fall back to OCR for scanned pages.

Needs: pip install pymupdf python-docx pytesseract pillow
  + the Tesseract OCR binary installed on the system.
"""

import io
import os
import shutil
from pathlib import Path

_OCR_DPI = 200

_TESSERACT_FALLBACK_PATHS = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    "/usr/local/bin/tesseract",       # Homebrew (Intel Mac)
    "/opt/homebrew/bin/tesseract",    # Homebrew (Apple Silicon)
    "/usr/bin/tesseract",             # apt on Linux
]

_tesseract_configured = False


def _configure_tesseract():
    """Points pytesseract at a real `tesseract` binary if it isn't already
    on PATH. Runs once."""
    global _tesseract_configured
    if _tesseract_configured:
        return
    _tesseract_configured = True

    import pytesseract

    env_override = os.environ.get("TESSERACT_CMD")
    if env_override and Path(env_override).exists():
        pytesseract.pytesseract.tesseract_cmd = env_override
        return

    if shutil.which("tesseract"):
        return

    for candidate in _TESSERACT_FALLBACK_PATHS:
        if Path(candidate).exists():
            pytesseract.pytesseract.tesseract_cmd = candidate
            return


def _ocr_image(image) -> str:
    """OCRs a single PIL Image to text, with a clear error if pytesseract
    or the Tesseract binary is missing."""
    try:
        import pytesseract
    except ImportError as exc:
        raise RuntimeError(
            "Image/scanned-document support needs the `pytesseract` package: "
            "pip install pytesseract"
        ) from exc
    _configure_tesseract()
    try:
        return pytesseract.image_to_string(image).strip()
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            "OCR failed -- Tesseract's binary couldn't be found or run. Add Tesseract's "
            "install folder to your PATH, or set the TESSERACT_CMD environment variable to "
            "the full path of the executable (e.g. on Windows: "
            r"set TESSERACT_CMD=C:\Program Files\Tesseract-OCR\tesseract.exe"
            ") before running `streamlit run Classroom_Tutor.py`."
        ) from exc


def extract_document_text(uploaded_file) -> str:
    """Pulls plain text out of an uploaded Streamlit file (PDF/DOCX/TXT/MD/
    PNG/JPG/...). Raises a clear, user-facing RuntimeError on anything it
    can't parse."""
    name = uploaded_file.name.lower()
    data = uploaded_file.getvalue()

    if name.endswith(".pdf"):
        try:
            import fitz  # PyMuPDF
        except ImportError as exc:
            raise RuntimeError("PDF support needs the `PyMuPDF` package: pip install pymupdf") from exc

        with fitz.open(stream=data, filetype="pdf") as pdf:
            text = "\n\n".join(page.get_text() for page in pdf).strip()
            if text:
                return text

            # No embedded text -> scanned PDF. Rasterize each page and OCR it.
            from PIL import Image
            ocr_pages = []
            for page in pdf:
                pix = page.get_pixmap(dpi=_OCR_DPI)
                page_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                ocr_pages.append(_ocr_image(page_img))
            text = "\n\n".join(p for p in ocr_pages if p).strip()

        if not text:
            raise RuntimeError(
                "No text could be extracted from this PDF, even with OCR -- the "
                "scan quality may be too low, or the pages may be blank."
            )
        return text

    if name.endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff")):
        from PIL import Image
        image = Image.open(io.BytesIO(data)).convert("RGB")
        text = _ocr_image(image)
        if not text:
            raise RuntimeError(
                "No text could be detected in this image (OCR found nothing). "
                "Make sure it's a clear photo/screenshot of text, not a diagram or photo."
            )
        return text

    if name.endswith(".docx"):
        try:
            import docx
        except ImportError as exc:
            raise RuntimeError("Word support needs the `python-docx` package: pip install python-docx") from exc
        document = docx.Document(io.BytesIO(data))
        return "\n".join(p.text for p in document.paragraphs).strip()

    if name.endswith(".txt") or name.endswith(".md"):
        return data.decode("utf-8", errors="ignore").strip()

    raise RuntimeError(
        f"Unsupported file type: {uploaded_file.name} "
        "(use PDF, DOCX, TXT, MD, PNG, JPG, WEBP, BMP, or TIFF)"
    )
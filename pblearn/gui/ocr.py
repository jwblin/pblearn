"""OCR, and the handwritten-similarity gate, for code_handwritten
submissions.

Isolated from bridge.py (the GUI) and session.py (the CLI) so this
logic stays testable -- and shared between both front ends, so "close
enough" means the same thing everywhere -- without either needing
Tesseract (or even ``pytesseract``/``Pillow``) installed just to run
those tests.
"""

import difflib
import os

from ..grading import bundled_bin

SUPPORTED_EXTENSIONS = (".jpg", ".jpeg", ".png")

# How similar (as a 0-100 percent) an edited code_handwritten
# submission must stay to the original OCR'd handwritten text before
# it's graded at all -- the compiled-in default when
# ``.pblearnrc``'s ``ocr.min_similarity`` isn't set (see
# :func:`pblearn.rc.rc_int`, :func:`pblearn.library.load_library`).
# 0, not some stricter default: the real OCR available (Tesseract)
# does a poor job on handwriting even when it's neat, confirmed
# directly, so requiring a minimum similarity to what it reads
# effectively requires the student's final code to resemble a bad
# transcription of their own work -- the project owner's own direct
# call was to stop enforcing this by default (while leaving the
# mechanism itself in place, home-wide-configurable, in case a better
# OCR backend later makes it worth turning back on).
DEFAULT_MIN_SIMILARITY = 0


class OcrError(Exception):
    """Raised when an uploaded file can't be turned into text: an
    unsupported file type, missing OCR dependencies, or an unreadable
    image.
    """

    pass


def ocr_image(path):
    """Extract text from a handwritten code photo via Tesseract OCR.

    Raises OcrError (surfaced to the frontend as a rejected API call)
    if ``path`` isn't a ``.jpg``/``.jpeg``/``.png``, if
    ``pytesseract``/``Pillow`` aren't installed, if the Tesseract
    binary itself isn't available, or if the file can't actually be
    opened as an image.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise OcrError("That file has to be a JPEG or PNG image, not %r." % ext)

    try:
        import pytesseract
        from PIL import Image, UnidentifiedImageError
    except ImportError as e:
        raise OcrError(
            "OCR requires the 'pytesseract' and 'Pillow' packages "
            "(pip install pytesseract pillow). %s" % e
        )

    # A packaged build bundles its own Tesseract binary (see
    # packaging/pblearn.spec) rather than requiring one on PATH --
    # bundled_bin() returns the bare name unchanged outside a frozen
    # build, so an unpackaged run keeps relying on PATH exactly as
    # before this existed.
    pytesseract.pytesseract.tesseract_cmd = bundled_bin(
        "tesseract", "tesseract"
    )

    try:
        image = Image.open(path)
    except (UnidentifiedImageError, OSError):
        raise OcrError(
            "That file has to be a JPEG or PNG image that can "
            "actually be opened as an image."
        )

    try:
        return pytesseract.image_to_string(image)
    except pytesseract.TesseractNotFoundError as e:
        raise OcrError(
            "OCR requires the Tesseract binary to be installed "
            "(e.g. apt install tesseract-ocr). %s" % e
        )


def _normalize_for_similarity(text):
    """Collapse whitespace so indentation/spacing differences (common
    OCR artifacts) don't affect the handwritten-similarity comparison
    -- only the code's actual content should count.
    """
    return " ".join(text.split())


def check_similarity(original, response, min_similarity=DEFAULT_MIN_SIMILARITY):
    """Return a rejection message if ``response`` has drifted too far
    from the handwritten ``original``; None if it's close enough to
    grade normally.

    ``min_similarity`` is a 0-100 percent (see
    :data:`DEFAULT_MIN_SIMILARITY`) -- callers pass the effective,
    already-resolved home-wide value (``lib.min_similarity``), not a
    module-level constant, so this stays a pure function of its
    arguments. Guards against handwriting a token amount and writing
    the real solution afterward, in the editor (GUI) or work file
    (CLI) -- moot entirely at the default of 0, which accepts
    anything; a teacher raises it back up via ``.pblearnrc``'s
    ``ocr.min_similarity`` (or the GUI's own Settings) to restore
    that guard.
    """
    ratio = difflib.SequenceMatcher(
        None,
        _normalize_for_similarity(original),
        _normalize_for_similarity(response),
    ).ratio()

    if ratio * 100 < min_similarity:
        return (
            "Your edited code is only %d%% similar to your "
            "handwritten upload (need at least %d%%). Make sure "
            "your final code stays close to what you handwrote, "
            "or re-upload." % (ratio * 100, min_similarity)
        )

    return None

"""OCR, and the handwritten-similarity gate, for code_handwritten
submissions.

Isolated from bridge.py (the GUI) and session.py (the CLI) so this
logic stays testable -- and shared between both front ends, so "close
enough" means the same thing everywhere -- without either needing
``paddleocr``/``paddlepaddle`` installed just to run those tests.
"""

import difflib
import os
import tempfile

SUPPORTED_EXTENSIONS = (".jpg", ".jpeg", ".png")

# PaddleOCR's own internal limit silently auto-resizes anything over
# 4000px on its long side before recognizing it -- confirmed directly
# that this measurably produces *worse* recognized text than
# deliberately downscaling to within this limit ourselves first, with
# PIL's own LANCZOS resampling, before ever calling predict() (see
# wiki/decisions/ocr-package-investigation.md's "Round 3" section for
# the real side-by-side results this number comes from). Picked
# comfortably under PaddleOCR's own 4000px trigger, not at the edge
# of it -- confirmed directly to give the same, best-observed result
# as a narrower 1400px target too, so there's a real margin here, not
# a hairline-tuned one. A real phone photo (the normal case for a
# code_handwritten upload) routinely exceeds 4000px on its long side,
# so this is the common case, not an edge case. Never upscales a
# smaller image -- there's no evidence that would help, and it risks
# introducing its own blur for no measured benefit.
_MAX_LONG_SIDE = 2000

# Pinned, not left to pick whatever's newest: confirmed directly that
# the default (PP-OCRv6) models fail outright against the only
# paddlepaddle CPU build currently installable anywhere (PyPI or
# PaddlePaddle's own package index both top out at 3.0.0) --
# `ValueError: (InvalidArgument) Type of attribute: strides is not
# right`, a real inference-engine/model-format version mismatch, not
# a transient fluke. PP-OCRv4's mobile models are the newest
# generation confirmed to actually run. Re-check this pin whenever
# paddlepaddle gets a newer public release -- don't carry it forward
# from memory (see wiki/decisions/ocr-package-investigation.md).
_OCR_VERSION = "PP-OCRv4"

# Which paddlepaddle release(s) need the ``enable_mkldnn=False``
# workaround in _get_ocr_engine() -- confirmed directly that 3.3.1
# (what packaging/conda_dist/installer/install.py's own
# pip_install_ocr_stack() now pins real installs to) needs it, and
# that the older 3.0.0 (this project's original development/test
# environment, which has no 3.3.1 wheel available at all for its
# Python 3.8) does NOT -- passing the flag there instead crashes the
# whole process outright, no exception to catch. A version-string
# prefix, not an exact-match set, so any future 3.3.x point release
# keeps getting the same treatment without needing this updated too;
# re-check this whenever paddlepaddle is upgraded, same as
# _OCR_VERSION.
_NEEDS_MKLDNN_WORKAROUND_PREFIX = "3.3"

# Lazily constructed, cached module-level singleton -- building a
# PaddleOCR instance loads its detection/recognition models from
# disk, confirmed directly to take several seconds even for the
# lightweight mobile models used here; rebuilding it on every
# ocr_image() call (e.g. a student uploading several photos across a
# practice session) would make each one pay that cost again for no
# reason, since the loaded models themselves hold no per-call state.
_ocr_engine = None

# How similar (as a 0-100 percent) an edited code_handwritten
# submission must stay to the original OCR'd handwritten text before
# it's graded at all -- the compiled-in default when
# ``.pblearnrc``'s ``ocr.min_similarity`` isn't set (see
# :func:`pblearn.rc.rc_int`, :func:`pblearn.library.load_library`).
# 0, not some stricter default: set this way originally because
# Tesseract (the OCR available at the time) did a poor job on
# handwriting even when it's neat, confirmed directly, so requiring
# a minimum similarity to what it read effectively required the
# student's final code to resemble a bad transcription of their own
# work. PaddleOCR (the engine now in use, see
# wiki/decisions/ocr-package-investigation.md) does noticeably
# better in direct testing, but the default is kept at 0 rather than
# re-raised speculatively -- it can still make real character-level
# mistakes (confirmed directly: a photographed `0` read as the
# letter `O`), and this mechanism stays fully home-wide-configurable
# for a teacher who wants to turn it back on.
DEFAULT_MIN_SIMILARITY = 0


class OcrError(Exception):
    """Raised when an uploaded file can't be turned into text: an
    unsupported file type, missing OCR dependencies, or an unreadable
    image.
    """

    pass


def _get_ocr_engine():
    """Return the cached :class:`paddleocr.PaddleOCR` instance,
    constructing it on first use.

    Raises ``ImportError`` (translated to ``OcrError`` by
    :func:`ocr_image`, the only caller) if ``paddleocr``/
    ``paddlepaddle`` aren't installed. No external binary is needed
    (unlike the Tesseract this replaced) -- everything PaddleOCR
    needs is pure Python plus downloaded model weights, so there's no
    equivalent of the old ``bundled_bin("tesseract", ...)``/``PATH``
    story at all.

    The three ``use_*`` preprocessing flags are explicitly disabled,
    not left at their own defaults -- confirmed directly that this
    combination downloads only the two small mobile models actually
    needed (detection + recognition) and reads test images
    correctly; enabling document-orientation/unwarping detection
    could plausibly help with photos taken at an angle (untested
    here, a reasonable future improvement, not something to guess at
    silently).

    ``enable_mkldnn=False`` is passed, but only for paddlepaddle
    3.3.x specifically (see ``_NEEDS_MKLDNN_WORKAROUND_PREFIX``) --
    confirmed directly as a real fix for a real crash on that series,
    not a defensive guess: left at its own default (enabled), a real
    handwritten-code photo's text *detection* step raised
    ``NotImplementedError: (Unimplemented)
    ConvertPirAttribute2RuntimeAttribute not support
    [pir::ArrayAttribute<pir::DoubleAttribute>]`` from inside
    paddlepaddle 3.3.1's own oneDNN-accelerated execution path -- a
    real gap in that release's PIR/oneDNN operator support, not
    anything pblearn's own code does (synthetic test images never
    hit this; only a genuine photo did). Confirmed directly, just as
    importantly, that this same flag is *not* safe to apply
    unconditionally: against the *older* paddlepaddle 3.0.0 (which
    never needed it -- this project's whole original OCR
    investigation ran against exactly that version with no issue),
    passing ``enable_mkldnn=False`` instead causes a hard process
    exit with no Python traceback at all ("Intel MKL function load
    error: cpu specific dynamic library is not loaded."), not merely
    a worse error -- something no ``try``/``except`` here could ever
    catch. ``packaging/conda_dist/installer/install.py``'s own
    ``pip_install_ocr_stack()`` pins real installs to exactly 3.3.1
    for this reason, but this version check stays anyway, as real
    defense-in-depth -- a dev environment (or any future deviation
    from that pin) can still end up with a different version, and
    this must never silently reintroduce whichever failure mode that
    version doesn't need. Re-check both this condition and the pin
    together whenever paddlepaddle is upgraded -- don't carry either
    forward from memory.
    """
    global _ocr_engine

    if _ocr_engine is None:
        from paddleocr import PaddleOCR

        kwargs = {
            "lang": "en",
            "ocr_version": _OCR_VERSION,
            "use_doc_orientation_classify": False,
            "use_doc_unwarping": False,
            "use_textline_orientation": False,
        }

        import paddle

        if paddle.__version__.startswith(_NEEDS_MKLDNN_WORKAROUND_PREFIX):
            kwargs["enable_mkldnn"] = False

        _ocr_engine = PaddleOCR(**kwargs)

    return _ocr_engine


def _downscaled_path(path):
    """Returns the path PaddleOCR should actually read: ``path``
    itself if its long side is already within ``_MAX_LONG_SIDE``, or
    a freshly-written, downscaled temp-file copy otherwise (the
    caller's responsibility to remove once done with it).

    Raises whatever ``PIL.Image.open``/``.resize``/``.save`` itself
    raises on a corrupt or unreadable file -- deliberately not caught
    here, since :func:`ocr_image`'s own broad ``except Exception``
    already turns any failure at this stage into the same ``OcrError``
    a failed ``predict()`` call would.
    """
    from PIL import Image

    with Image.open(path) as img:
        long_side = max(img.size)
        if long_side <= _MAX_LONG_SIDE:
            return path

        ratio = _MAX_LONG_SIDE / long_side
        new_size = (
            max(1, round(img.width * ratio)),
            max(1, round(img.height * ratio)),
        )
        resized = img.resize(new_size, Image.LANCZOS)

        fd, tmp_path = tempfile.mkstemp(suffix=os.path.splitext(path)[1])
        os.close(fd)
        resized.save(tmp_path)

    return tmp_path


def ocr_image(path):
    """Extract text from a handwritten code photo via PaddleOCR.

    Raises OcrError (surfaced to the frontend as a rejected API call)
    if ``path`` isn't a ``.jpg``/``.jpeg``/``.png``, if
    ``paddleocr``/``paddlepaddle`` aren't installed, or if the file
    can't actually be opened as an image. Returns an empty string
    (never raises) if OCR runs successfully but finds no text at all
    -- the same "doesn't raise, just returns nothing" behavior the
    previous Tesseract-based implementation had, which is why callers
    (``session._code_handwritten()``, ``Api.upload_code_handwritten``)
    already check ``.strip()`` themselves rather than catching an
    exception for this case.

    Downscales a too-large photo first via :func:`_downscaled_path`
    -- see that constant's own comment for why this isn't just
    defensive, but a measured, real accuracy fix.
    """
    ext = os.path.splitext(path)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        raise OcrError("That file has to be a JPEG or PNG image, not %r." % ext)

    try:
        engine = _get_ocr_engine()
    except ImportError as e:
        raise OcrError(
            "OCR requires the 'paddleocr' and 'paddlepaddle' packages "
            "(pip install paddlepaddle paddleocr). %s" % e
        )

    predict_path = path
    try:
        predict_path = _downscaled_path(path)
        result = engine.predict(predict_path)
    except Exception as e:
        # Covers both a corrupt/unreadable image (PIL raising while
        # opening/resizing it) and paddleocr/paddlex's own bare
        # Exception for one ("Image read Error: <path>", confirmed
        # directly -- no more specific class is exposed to catch
        # instead), so this is deliberately broad, scoped to just
        # this one call.
        raise OcrError(
            "That file has to be a JPEG or PNG image that can "
            "actually be opened as an image. %s" % e
        )
    finally:
        if predict_path != path:
            os.remove(predict_path)

    if not result:
        return ""

    return "\n".join(result[0].get("rec_texts", []))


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

"""Mastery-certificate ("badge") payloads: build, sign, encode, and
render as a QR-coded PNG.

Depends only on :mod:`pblearn.clone` for signing -- no ``library``/
``store``/``session`` imports -- so a badge's signature can be
checked (see :mod:`pblearn.verify`) without touching a student's
``--home`` at all. ``qrcode``/``Pillow`` are imported lazily, inside
only :func:`render_png`, the same precedent :mod:`pblearn.clone`
already sets for ``cryptography``: building/signing/verifying a
payload never needs them, only rendering the image does.
"""

import base64
import json
import time


def build_payload(
    clone_id,
    plan_id,
    mastered_qids,
    mastered_concepts=None,
    timestamp=None,
    settings=None,
    practice_mode=False,
):
    """A plain dict describing a mastery certificate's claim:
    ``clone_id``, ``plan_id``, the sorted list of mastered question
    ids, the fully-mastered concept tree (see
    :func:`pblearn.graph.mastered_concept_tree`, already a plain,
    JSON-serializable nested list -- empty if not given, for a caller
    that only has the flat question list), a timestamp (``time.time()``
    if not given), and the clone's own frozen mastery/struggle
    settings (see ``mint.py``'s ``frozen_settings`` -- the raw
    ``.pblearnrc``-style ``key: value`` strings the clone was minted
    with, or ``{}`` if not given, for a certificate generated from an
    older clone that never had any), so a teacher verifying the
    certificate can see exactly what rules it was earned under.
    ``practice_mode``, if true, is also called out explicitly in its
    own field -- ``settings`` already has the raw ``practice.mode:
    true`` string if it was frozen in, but a verifier (``verify.py``,
    ``render_png``'s caption) needing to always show a prominent
    warning shouldn't have to parse that string itself.

    Deliberately anonymous -- no student name or other PII, by
    design (see decision 9 in
    ``wiki/decisions/locked-clone-distribution.md``).
    """
    return {
        "clone_id": clone_id,
        "plan_id": plan_id,
        "mastered": sorted(mastered_qids),
        "mastered_concepts": mastered_concepts or [],
        "timestamp": time.time() if timestamp is None else timestamp,
        "settings": settings or {},
        "practice_mode": bool(practice_mode),
    }


def canonical_bytes(payload):
    """The exact bytes of ``payload`` that get signed, and that must
    be re-verified against later -- never reconstructed by
    re-serializing a decoded dict, which could drift in key order or
    whitespace and silently break verification.
    """
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def encode_envelope(payload_bytes, signature):
    """``base64(payload_bytes) + "." + base64(signature)`` -- compact
    enough for a QR code, trivial to split and decode again.
    """
    return "%s.%s" % (
        base64.urlsafe_b64encode(payload_bytes).decode("ascii"),
        base64.urlsafe_b64encode(signature).decode("ascii"),
    )


def decode_envelope(envelope):
    """Split an envelope back into ``(payload_bytes, signature)``.

    Raises ValueError if ``envelope`` isn't shaped like one.
    """
    try:
        payload_part, signature_part = envelope.strip().split(".")
    except ValueError:
        raise ValueError("malformed certificate envelope")

    return (
        base64.urlsafe_b64decode(payload_part),
        base64.urlsafe_b64decode(signature_part),
    )


def sign_envelope(payload_bytes, private_pem):
    """Sign ``payload_bytes`` with a clone's private key and return
    the encoded envelope string.
    """
    from . import clone

    signature = clone.sign(private_pem, payload_bytes)

    return encode_envelope(payload_bytes, signature)


def render_png(envelope, payload, out_path):
    """Render a certificate PNG at ``out_path``: a QR code encoding
    ``envelope``, with a human-readable caption below it, and
    ``envelope`` written verbatim into the PNG's own ``tEXt`` chunk
    so :mod:`pblearn.verify` can read it straight back out without
    ever decoding the QR's pixels.

    The caption is cosmetic/display only -- never itself trusted;
    only the embedded envelope (or a pasted copy of it, scanned from
    the QR by a phone, external to pblearn) is ever verified.
    """
    import qrcode
    from PIL import Image, ImageDraw, ImageFont, PngImagePlugin

    qr_img = qrcode.make(envelope).convert("RGB")

    caption_lines = [
        "pblearn mastery certificate",
    ]
    if payload.get("practice_mode"):
        caption_lines.append("⚠ PRACTICE MODE -- not a mastery claim")

    caption_lines += [
        "clone: %s" % payload["clone_id"],
        "plan: %s" % payload["plan_id"],
        "mastered: %d question(s)" % len(payload["mastered"]),
        time.strftime(
            "signed: %Y-%m-%d %H:%M:%S", time.localtime(payload["timestamp"])
        ),
    ]
    font = ImageFont.load_default()
    line_height = 16
    caption_height = line_height * len(caption_lines) + 16

    canvas = Image.new(
        "RGB", (qr_img.width, qr_img.height + caption_height), "white"
    )
    canvas.paste(qr_img, (0, 0))

    draw = ImageDraw.Draw(canvas)
    for i, line in enumerate(caption_lines):
        draw.text(
            (8, qr_img.height + 8 + i * line_height),
            line,
            fill="black",
            font=font,
        )

    info = PngImagePlugin.PngInfo()
    info.add_text("pblearn-envelope", envelope)
    canvas.save(out_path, pnginfo=info)


def read_envelope_from_png(path):
    """Read back the envelope embedded in a certificate PNG's own
    ``tEXt`` chunk.

    Raises ValueError if the file has no such chunk (not a pblearn
    certificate, or it was stripped).
    """
    from PIL import Image

    with Image.open(path) as img:
        envelope = (
            img.text.get("pblearn-envelope") if hasattr(img, "text") else None
        )

    if not envelope:
        raise ValueError(
            "%r has no embedded pblearn certificate envelope" % path
        )

    return envelope

"""Password-locked "clone" homes: KDF/encryption/signing primitives
and ``clone.json``/``clone.key`` metadata I/O.

A leaf module -- imports nothing else in ``pblearn``, mirroring
``rc.py`` and ``grading.py`` -- so ``store.py`` can depend on it
without creating an import cycle. ``cryptography`` is only imported
lazily, inside the few functions that actually need it, the same
precedent ``session.py``'s ``_code_handwritten`` already sets for
``pblearn.gui.ocr``/pytesseract: a plain ``import pblearn.clone``
never requires the dependency, only actually deriving a key,
encrypting/decrypting, or signing/verifying does.
"""

import base64
import hashlib
import json
import os
import uuid

CLONE_MARKER = "clone.json"
KEY_FILENAME = "clone.key"
KDF_ITERATIONS = 200_000


class CloneError(ValueError):
    """Raised for a malformed clone.json, a wrong password, or corrupt
    encrypted data.
    """


def is_locked_clone(home):
    """True if ``home`` is a password-locked clone (has a clone.json)."""
    return os.path.isfile(os.path.join(home, CLONE_MARKER))


def new_clone_id():
    """Return a fresh, globally unique clone id."""
    return str(uuid.uuid4())


def read_clone_meta(home):
    """Read and parse ``<home>/clone.json``.

    Raises CloneError if the file is missing or not valid JSON.
    """
    path = os.path.join(home, CLONE_MARKER)

    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise CloneError("bad clone.json at %r: %s" % (path, e))


def write_clone_meta(home, meta):
    """Atomically write ``meta`` as ``<home>/clone.json``."""
    path = os.path.join(home, CLONE_MARKER)
    tmp = path + ".tmp"

    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2)

    os.replace(tmp, path)


def derive_key(password, salt, iterations=KDF_ITERATIONS):
    """Derive a 32-byte, Fernet-compatible key from a password and salt.

    Uses the stdlib's PBKDF2-HMAC-SHA256; no third-party dependency is
    needed for key derivation itself, only for the encryption/signing
    that follows.
    """
    raw = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations
    )

    return base64.urlsafe_b64encode(raw)


def encrypt_bytes(key, data):
    """Encrypt ``data`` (bytes) under ``key`` (from derive_key); return
    the encrypted bytes.
    """
    from cryptography.fernet import Fernet

    return Fernet(key).encrypt(data)


def decrypt_bytes(key, token):
    """Decrypt ``token`` (from encrypt_bytes) under ``key``; return the
    original bytes.

    Raises CloneError, not a raw ``cryptography`` exception, on a
    wrong key or corrupt data, so callers only ever need to catch
    pblearn's own error type.
    """
    from cryptography.fernet import Fernet, InvalidToken

    try:
        return Fernet(key).decrypt(token)
    except InvalidToken:
        raise CloneError("wrong password, or corrupt encrypted data")


def encrypt_json(key, obj):
    """JSON-encode ``obj``, encrypt it under ``key``, and return an
    ascii string suitable for embedding directly in ``clone.json``
    (the same "encrypt, store as a string" convention
    :func:`make_verifier` already uses).
    """
    return encrypt_bytes(key, json.dumps(obj).encode("utf-8")).decode("ascii")


def decrypt_json(key, token):
    """Inverse of :func:`encrypt_json`: decrypt ``token`` (a string,
    as produced by it) under ``key`` and parse it back into the
    original object.

    Raises CloneError, via :func:`decrypt_bytes`, on a wrong key or
    corrupt data -- never a raw JSON-decode error, since a tampered
    token fails to decrypt (authenticated encryption) before JSON
    parsing is ever attempted.
    """
    return json.loads(decrypt_bytes(key, token.encode("ascii")))


def make_verifier(key, clone_id):
    """A value proving ``key`` is correct without exposing it: ``clone_id``
    encrypted under ``key``, as a string suitable for clone.json.
    """
    return encrypt_bytes(key, clone_id.encode("utf-8")).decode("ascii")


def check_password(meta, password):
    """True if ``password`` is this clone's correct password.

    Never raises -- a wrong password is just False, the same as a
    corrupt verifier would be.
    """
    try:
        salt = base64.b64decode(meta["kdf"]["salt"])
        key = derive_key(password, salt, meta["kdf"]["iterations"])
        plain = decrypt_bytes(key, meta["verifier"].encode("ascii"))
    except (CloneError, KeyError, ValueError):
        return False

    return plain.decode("utf-8") == meta["clone_id"]


def write_clone_key(home, key, private_pem):
    """Write the clone's own Ed25519 signing private key, encrypted
    under ``key``, to ``<home>/clone.key``.
    """
    path = os.path.join(home, KEY_FILENAME)
    tmp = path + ".tmp"

    with open(tmp, "wb") as f:
        f.write(encrypt_bytes(key, private_pem))

    os.replace(tmp, path)


def read_clone_key(home, key):
    """Read and decrypt the clone's own Ed25519 signing private key."""
    path = os.path.join(home, KEY_FILENAME)

    with open(path, "rb") as f:
        token = f.read()

    return decrypt_bytes(key, token)


def generate_signing_keypair():
    """Return ``(private_pem, public_pem)``, both bytes, for a fresh
    Ed25519 keypair.
    """
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    private_key = ed25519.Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    public_pem = private_key.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    )

    return private_pem, public_pem


def sign(private_pem, payload):
    """Sign ``payload`` (bytes) with an Ed25519 private key (PEM bytes);
    return the raw signature bytes.
    """
    from cryptography.hazmat.primitives.serialization import (
        load_pem_private_key,
    )

    private_key = load_pem_private_key(private_pem, password=None)

    return private_key.sign(payload)


def verify(public_pem, payload, signature):
    """True if ``signature`` is a valid Ed25519 signature of ``payload``
    under the given public key (PEM bytes).

    Never raises -- an invalid signature is just False.
    """
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.serialization import (
        load_pem_public_key,
    )

    try:
        public_key = load_pem_public_key(public_pem)
        public_key.verify(signature, payload)
    except InvalidSignature:
        return False

    return True

"""AES-256-GCM envelope encryption; an independent DEK for every object write."""
import base64
import json
import os
import re
import tempfile
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from .config import DATA, TENANTS

PURPOSES = ("index", "trace", "document", "pii")

def purpose(item):
    if item == "index": return "index"
    if re.fullmatch(r"tr_[0-9a-f]{32}", item): return "trace"
    if re.fullmatch(r"doc_[A-Za-z0-9_-]{1,100}", item): return "document"
    if re.fullmatch(r"pii_[A-Za-z0-9_-]{1,100}", item): return "pii"
    raise ValueError("Invalid encrypted object")

def key_name(tenant, kind):
    if tenant not in TENANTS or kind not in PURPOSES:
        raise ValueError("Invalid key scope")
    return f"rag-{tenant}-{kind}"

def b64(data):
    return base64.b64encode(data).decode("ascii")

def decode(data):
    return base64.b64decode(data, validate=True)

class EncryptedStore:
    def __init__(self, kms, root=DATA):
        self.kms = kms
        self.root = Path(root)

    def _target(self, tenant, item):
        key_name(tenant, purpose(item))
        return self.root / tenant / (item + ".enc")

    def _aad(self, tenant, item):
        return json.dumps(["rag-envelope-v2", tenant, purpose(item), item],
                          separators=(",", ":")).encode()

    def _save(self, target, envelope):
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, temp = tempfile.mkstemp(prefix=".encrypted-", dir=target.parent)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(envelope, f, separators=(",", ":"), allow_nan=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, target)
        finally:
            if os.path.exists(temp): os.unlink(temp)

    def _load(self, target):
        envelope = json.loads(target.read_bytes())
        if set(envelope) != {"format", "wrapped_dek", "nonce", "ciphertext"} or envelope["format"] != 2:
            raise ValueError("Unsupported envelope format")
        return envelope

    def write(self, tenant, item, data):
        target = self._target(tenant, item)
        dek, wrapped = self.kms.generate(tenant, purpose(item))
        if len(dek) != 32: raise ValueError("Invalid DEK")
        nonce = os.urandom(12)
        payload = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
        ciphertext = AESGCM(dek).encrypt(nonce, payload, self._aad(tenant, item))
        self._save(target, {"format": 2, "wrapped_dek": wrapped,
                            "nonce": b64(nonce), "ciphertext": b64(ciphertext)})

    def read(self, tenant, item):
        envelope = self._load(self._target(tenant, item))
        dek = self.kms.unwrap(tenant, purpose(item), envelope["wrapped_dek"])
        if len(dek) != 32: raise ValueError("Invalid DEK")
        return json.loads(AESGCM(dek).decrypt(decode(envelope["nonce"]),
                          decode(envelope["ciphertext"]), self._aad(tenant, item)))

    def rewrap(self, tenant, item):
        """Offline operator only. The original data ciphertext is not decrypted."""
        target = self._target(tenant, item)
        envelope = self._load(target)
        envelope["wrapped_dek"] = self.kms.rewrap(tenant, purpose(item), envelope["wrapped_dek"])
        self._save(target, envelope)

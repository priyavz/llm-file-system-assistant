"""TLS-verified local Vault KV client; no secrets in logs or API responses."""
import httpx
from .config import CA, MATERIAL, VAULT


class VaultUnavailable(RuntimeError):
    pass


class Vault:
    def __init__(self, token=None, url=VAULT, ca=CA):
        self.token = token if token is not None else (MATERIAL / "app.token").read_text().strip()
        self.http = httpx.Client(base_url=url, verify=str(ca), timeout=10,
                                headers={"X-Vault-Token": self.token}, trust_env=False)

    def get(self, path):
        try:
            r = self.http.get("/v1/rag/data/" + path)
            r.raise_for_status()
            data = r.json()["data"]["data"]
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            raise VaultUnavailable("Vault read unavailable") from None

    def close(self):
        self.http.close()

    def _transit(self, action, tenant, kind, payload):
        from .crypto_store import key_name
        try:
            r = self.http.post("/v1/transit/" + action + "/" + key_name(tenant, kind), json=payload)
            r.raise_for_status()
            return r.json()["data"] if r.content else {}
        except (httpx.HTTPError, KeyError, ValueError, TypeError):
            raise VaultUnavailable("Vault Transit unavailable") from None

    def generate(self, tenant, kind):
        from .crypto_store import decode
        data = self._transit("datakey/plaintext", tenant, kind, {"bits": 256})
        return decode(data["plaintext"]), data["ciphertext"]

    def unwrap(self, tenant, kind, wrapped):
        from .crypto_store import decode
        return decode(self._transit("decrypt", tenant, kind, {"ciphertext": wrapped})["plaintext"])

    def rewrap(self, tenant, kind, wrapped):
        return self._transit("rewrap", tenant, kind, {"ciphertext": wrapped})["ciphertext"]

    def rotate(self, tenant, kind):
        from .crypto_store import key_name
        r = self.http.post("/v1/transit/keys/" + key_name(tenant, kind) + "/rotate")
        if r.status_code != 204:
            r.raise_for_status()

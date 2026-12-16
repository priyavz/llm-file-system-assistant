"""Trusted LOCAL operator only, not an API. Trace may contain confidential text."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from secure_rag.config import TENANTS, MATERIAL
from secure_rag.vault import Vault
from secure_rag.crypto_store import EncryptedStore

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("tenant", choices=TENANTS)
    parser.add_argument("trace_id")
    args = parser.parse_args()
    vault = Vault(token=json.loads((MATERIAL / "vault-operator.json").read_text())["root"])
    store = EncryptedStore(vault)
    print(json.dumps(store.read(args.tenant, args.trace_id), indent=2))
    vault.close()

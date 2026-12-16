"""Local operator. Stop API/ingestion first. Retain old key versions for backups."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from secure_rag.config import MATERIAL, DATA, TENANTS
from secure_rag.crypto_store import EncryptedStore, PURPOSES, purpose
from secure_rag.vault import Vault

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("tenant", choices=TENANTS)
    p.add_argument("purpose", choices=PURPOSES)
    p.add_argument("--offline-confirmed", action="store_true", required=True)
    args = p.parse_args()
    vault = Vault(token=json.loads((MATERIAL / "vault-operator.json").read_text())["root"])
    try:
        vault.rotate(args.tenant, args.purpose)
        store = EncryptedStore(vault)
        count = 0
        for path in (DATA / args.tenant).glob("*.enc"):
            if purpose(path.stem) == args.purpose:
                store.rewrap(args.tenant, path.stem)
                count += 1
        print(f"Rotated KEK and rewrapped {count} object DEKs; payloads unchanged.")
    finally:
        vault.close()

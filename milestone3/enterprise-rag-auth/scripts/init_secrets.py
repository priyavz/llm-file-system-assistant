"""Generate local development secrets once; never overwrite or print them."""
from pathlib import Path
import os
import secrets

target = Path(__file__).resolve().parents[1] / ".env"
if target.exists():
    raise SystemExit(".env exists; not overwriting it.")
fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "w") as out:
    out.write("KC_ADMIN_USERNAME=admin\n")
    out.write("KC_ADMIN_PASSWORD=" + secrets.token_hex(24) + "\n")
    out.write("KC_DB_PASSWORD=" + secrets.token_hex(32) + "\n")
print("Created .env with local development secrets. Do not commit or share it.")

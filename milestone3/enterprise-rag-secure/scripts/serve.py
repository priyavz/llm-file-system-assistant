"""HTTPS only; bind loopback by default. One worker for prototype."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from secure_rag.config import MATERIAL
import uvicorn

if __name__ == "__main__":
    uvicorn.run("secure_rag.app:build_app", factory=True, host="127.0.0.1", port=8444,
                ssl_certfile=str(MATERIAL / "api.crt"), ssl_keyfile=str(MATERIAL / "api.key"),
                ssl_version=__import__("ssl").PROTOCOL_TLS_SERVER, access_log=False)

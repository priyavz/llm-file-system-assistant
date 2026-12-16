"""Create local CA, server certificates and bootstrap credentials. Never commit them."""
import datetime as dt
import os
import secrets
import sys
from pathlib import Path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from secure_rag.config import MATERIAL


def write(path, data, mode=0o600):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def private(key):
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def main():
    if MATERIAL.exists():
        raise SystemExit("material/ already exists. Keep it for existing volumes; do not regenerate blindly.")
    MATERIAL.mkdir(mode=0o700)
    now = dt.datetime.now(dt.timezone.utc)
    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Enterprise RAG Local Development CA")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name)
          .public_key(ca_key.public_key()).serial_number(x509.random_serial_number())
          .not_valid_before(now - dt.timedelta(minutes=5)).not_valid_after(now + dt.timedelta(days=365))
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
          .sign(ca_key, hashes.SHA256()))
    write(MATERIAL / "ca.key", private(ca_key))
    write(MATERIAL / "ca.crt", ca.public_bytes(serialization.Encoding.PEM), 0o644)
    for service in ("api", "keycloak", "vault", "postgres"):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, service)])
        cert = (x509.CertificateBuilder().subject_name(subject).issuer_name(ca_name)
                .public_key(key.public_key()).serial_number(x509.random_serial_number())
                .not_valid_before(now - dt.timedelta(minutes=5)).not_valid_after(now + dt.timedelta(days=90))
                .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.DNSName(service)]), critical=False)
                .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                .sign(ca_key, hashes.SHA256()))
        # Non-root Docker services need read access to individual mounts. Host parent is 0700.
        write(MATERIAL / (service + ".key"), private(key), 0o600 if service == "api" else 0o644)
        write(MATERIAL / (service + ".crt"), cert.public_bytes(serialization.Encoding.PEM), 0o644)
    credentials = {"POSTGRES_PASSWORD": secrets.token_urlsafe(32),
                   "KC_DB_PASSWORD": secrets.token_urlsafe(32),
                   "KC_ADMIN_USERNAME": "admin", "KC_ADMIN_PASSWORD": secrets.token_urlsafe(32)}
    write(MATERIAL / "bootstrap.env", "".join(f"{k}={v}\n" for k, v in credentials.items()).encode())
    write(MATERIAL / "kc-db-password", credentials["KC_DB_PASSWORD"].encode(), 0o644)
    print("Created local CA, certificates and bootstrap credentials in material/ (private directory).")


if __name__ == "__main__":
    main()

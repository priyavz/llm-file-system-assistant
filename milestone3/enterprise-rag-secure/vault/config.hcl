# Local single-node demonstration. Production requires HA storage, managed unseal,
# audit, backups, certificate renewal and hardened runtime.
ui = true
disable_mlock = true
api_addr = "https://localhost:8200"
storage "file" {
  path = "/vault/file"
}
listener "tcp" {
  address = "0.0.0.0:8200"
  tls_cert_file = "/run/security/vault.crt"
  tls_key_file = "/run/security/vault.key"
  tls_min_version = "tls12"
}

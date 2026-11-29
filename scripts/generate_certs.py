#!/usr/bin/env python3
"""Generate a local self-signed TLS certificate and key for the offline HTTPS & gRPC listeners."""

import argparse
import datetime
import ipaddress
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID


BASE_DIR = Path(__file__).resolve().parent.parent
CERT_DIR = BASE_DIR / "certs"
CERT_FILE = CERT_DIR / "server.crt"
KEY_FILE = CERT_DIR / "server.key"

DEFAULT_DNS_NAMES = [
    "*.mobage.world",
    "mobage.world",
    "lcx-prod-dot-score.mobage.world",
    "lcmx-ps.mobage.world",
    "lcmx-dstore.mobage.world",
    "score-ww-player-public-api-obt.mobage.world",
    "*.mobage.tw",
    "*.dgames.jp",
    "localhost",
]

DEFAULT_IPS = [
    "127.0.0.1",
    "10.0.2.2",
    "192.168.240.1",
]


def generate_certs(extra_ips=None, force=False):
    CERT_DIR.mkdir(parents=True, exist_ok=True)
    if (CERT_FILE.exists() or KEY_FILE.exists()) and not force:
        print(f"[*] Certificates already exist in {CERT_DIR}. Pass --force to regenerate.")
        return

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = issuer = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, "*.mobage.world"),
    ])

    ips = list(DEFAULT_IPS)
    for ip in extra_ips or []:
        if ip not in ips:
            ips.append(ip)

    san_entries = [x509.DNSName(name) for name in DEFAULT_DNS_NAMES]
    san_entries.extend(x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips)

    not_before = datetime.datetime(2023, 1, 1, 0, 0, 0, tzinfo=datetime.timezone.utc)
    not_after = datetime.datetime(2036, 10, 13, 0, 0, 0, tzinfo=datetime.timezone.utc)

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .sign(key, hashes.SHA256())
    )

    KEY_FILE.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    CERT_FILE.write_bytes(cert.public_bytes(serialization.Encoding.PEM))

    print(f"[+] Generated local TLS certificate: {CERT_FILE}")
    print(f"[+] Generated local TLS private key: {KEY_FILE}")
    print(f"[+] SAN IPs: {', '.join(ips)}")


def main():
    parser = argparse.ArgumentParser(description="Generate local self-signed TLS certificates.")
    parser.add_argument(
        "--host-ip",
        action="append",
        default=[],
        help="Additional LAN or emulator bridge IP to include in SAN (may be repeated).",
    )
    parser.add_argument("--force", action="store_true", help="Overwrite existing certs.")
    args = parser.parse_args()
    generate_certs(extra_ips=args.host_ip, force=args.force)


if __name__ == "__main__":
    main()

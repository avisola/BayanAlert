"""Create an uncommitted local CA and a hostname-verified Mosquitto certificate."""

import argparse
import ipaddress
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory


def alt_name(name):
    try:
        return f"IP:{ipaddress.ip_address(name)}"
    except ValueError:
        if not re.fullmatch(r"[a-zA-Z0-9][-a-zA-Z0-9.]{0,252}", name):
            raise argparse.ArgumentTypeError("Expected a DNS name or IP address") from None
        return f"DNS:{name}"


def generate(directory, hosts):
    files = ("ca.crt", "server.crt", "server.key")
    directory.mkdir(parents=True, exist_ok=True)
    if any((directory / name).exists() for name in files):
        raise FileExistsError(f"Certificate files already exist in {directory}")

    with TemporaryDirectory(dir=directory) as temp:
        cwd = Path(temp)
        (cwd / "server.ext").write_text(
            "basicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature,keyEncipherment\n"
            "extendedKeyUsage=serverAuth\n"
            f"subjectAltName={','.join(dict.fromkeys(hosts))}\n", encoding="ascii"
        )
        commands = [
            ["req", "-x509", "-newkey", "rsa:3072", "-nodes", "-sha256", "-days", "365",
             "-subj", "/CN=BayanAlert Local CA", "-addext", "basicConstraints=critical,CA:TRUE",
             "-addext", "keyUsage=critical,keyCertSign,cRLSign", "-keyout", "ca.key", "-out", "ca.crt"],
            ["req", "-new", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=localhost",
             "-keyout", "server.key", "-out", "server.csr"],
            ["x509", "-req", "-in", "server.csr", "-CA", "ca.crt", "-CAkey", "ca.key", "-CAcreateserial",
             "-days", "365", "-sha256", "-extfile", "server.ext", "-out", "server.crt"],
        ]
        for command in commands:
            subprocess.run(["openssl", *command], cwd=cwd, check=True, capture_output=True)
        os.chmod(cwd / "server.key", 0o600)
        for name in files:
            shutil.move(cwd / name, directory / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", type=alt_name, action="append", default=[],
                        help="Additional broker DNS name or LAN IP. May be repeated.")
    parser.add_argument("--output-dir", type=Path, default=Path(__file__).resolve().parent / "certs")
    args = parser.parse_args()
    try:
        generate(args.output_dir.resolve(), ["DNS:localhost", "IP:127.0.0.1", "IP:::1", *args.host])
    except (OSError, subprocess.CalledProcessError) as error:
        detail = error.stderr.decode(errors="replace").strip() if isinstance(error, subprocess.CalledProcessError) else str(error)
        parser.exit(1, detail + "\n")
    print(f"Generated ca.crt, server.crt and server.key in {args.output_dir}")


if __name__ == "__main__":
    main()

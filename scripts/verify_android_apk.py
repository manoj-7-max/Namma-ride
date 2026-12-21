"""Verify APK signature, application ID, version and release manifest settings."""

import argparse
import re
import subprocess
from pathlib import Path


def validate_output(certificates, badging, package, expected_cert, testing=False):
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.]+", package):
        raise ValueError("Invalid application ID")
    if not re.search(
        r"^package: name='"
        + re.escape(package)
        + r"' versionCode='8' versionName='0\.4\.3'",
        badging,
        re.M,
    ):
        raise ValueError("Unexpected package or version")
    if re.search(r"application-debuggable|ACCESS_BACKGROUND_LOCATION", badging):
        raise ValueError("Debuggable or background-location APK is not approved")
    digests = re.findall(
        r"^Signer #\d+ certificate SHA-256 digest: ([a-fA-F0-9]{64})$",
        certificates,
        re.M,
    )
    if len(digests) != 1:
        raise ValueError("Require exactly one signing certificate")
    if not testing:
        pinned = expected_cert.replace(":", "").strip().lower()
        if not re.fullmatch(r"[a-f0-9]{64}", pinned) or pinned != digests[0].lower():
            raise ValueError(
                "Signing certificate does not match the approved fingerprint"
            )
        if "CN=Android Debug" in certificates:
            raise ValueError("Android Debug certificates cannot sign production APKs")
    return digests[0].lower()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--apk", type=Path, required=True)
    parser.add_argument("--build-tools", type=Path, required=True)
    parser.add_argument("--package", required=True)
    parser.add_argument("--expected-cert", default="")
    parser.add_argument("--testing", action="store_true")
    args = parser.parse_args()
    certs = subprocess.run(
        [
            str(args.build_tools / "apksigner"),
            "verify",
            "--verbose",
            "--print-certs",
            str(args.apk),
        ],
        check=True,
        text=True,
        capture_output=True,
    ).stdout
    badging = subprocess.run(
        [str(args.build_tools / "aapt"), "dump", "badging", str(args.apk)],
        check=True,
        text=True,
        capture_output=True,
    ).stdout
    fingerprint = validate_output(
        certs, badging, args.package, args.expected_cert, args.testing
    )
    print("Verified", args.package, "version 0.4.3+8", "certificate", fingerprint)


if __name__ == "__main__":
    main()

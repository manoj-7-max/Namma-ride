import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "verify_apk", Path(__file__).parents[1] / "verify_android_apk.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class APKVerificationTests(unittest.TestCase):
    fingerprint = "a" * 64
    package = "in.nammaride.namma_ride_customer.pilot"
    badging = "package: name='in.nammaride.namma_ride_customer.pilot' versionCode='8' versionName='0.4.3'\n"
    certs = (
        "Signer #1 certificate DN: CN=Approved Signing\nSigner #1 certificate SHA-256 digest: "
        + fingerprint
        + "\n"
    )

    def verify(self, **changes):
        args = dict(
            certificates=self.certs,
            badging=self.badging,
            package=self.package,
            expected_cert=self.fingerprint,
        )
        args.update(changes)
        return module.validate_output(**args)

    def test_approved_certificate(self):
        self.assertEqual(self.verify(), self.fingerprint)
        self.assertEqual(
            self.verify(expected_cert=":".join(["aa"] * 32)), self.fingerprint
        )

    def test_missing_and_wrong_certificates(self):
        for value in ("", "b" * 64):
            with self.assertRaises(ValueError):
                self.verify(expected_cert=value)

    def test_debug_certificate_rejected_even_when_pinned(self):
        with self.assertRaises(ValueError):
            self.verify(
                certificates=self.certs.replace(
                    "CN=Approved Signing", "CN=Android Debug"
                )
            )
        self.verify(
            certificates=self.certs.replace("CN=Approved Signing", "CN=Android Debug"),
            testing=True,
        )

    def test_manifest_and_version(self):
        for badging in (
            self.badging + "application-debuggable\n",
            self.badging
            + "uses-permission: name='android.permission.ACCESS_BACKGROUND_LOCATION'\n",
            self.badging.replace("versionCode='8'", "versionCode='7'"),
            self.badging.replace("customer", "driver"),
        ):
            with self.assertRaises(ValueError):
                self.verify(badging=badging)

    def test_multiple_signers(self):
        with self.assertRaises(ValueError):
            self.verify(certificates=self.certs + self.certs.replace("#1", "#2"))


if __name__ == "__main__":
    unittest.main()

from typing import Any

from django.conf import settings
from django.test import SimpleTestCase


class BuildStoragesTests(SimpleTestCase):
    """Tests TDD para configuración determinista de STORAGES (S3/Bucket vs FileSystem)."""

    def test_s3_storage_enabled_when_credentials_present_and_not_testing(self):
        from storages.backends.s3 import S3Storage

        from config.settings import _build_storages

        cfg = _build_storages(
            bucket_name="simbionte-media",
            access_key_id="tid_test_access_key",
            secret_access_key="tsec_test_secret_key",
            endpoint_url="https://t3.storageapi.dev",
            region_name="auto",
            addressing_style="virtual",
            is_testing=False,
        )

        self.assertEqual(
            cfg["default"]["BACKEND"],
            "storages.backends.s3.S3Storage",
        )
        self.assertEqual(
            cfg["staticfiles"]["BACKEND"],
            "whitenoise.storage.CompressedManifestStaticFilesStorage",
        )

        options = cfg["default"]["OPTIONS"]
        self.assertEqual(options["bucket_name"], "simbionte-media")
        self.assertEqual(options["access_key"], "tid_test_access_key")
        self.assertEqual(options["secret_key"], "tsec_test_secret_key")
        self.assertEqual(options["endpoint_url"], "https://t3.storageapi.dev")
        self.assertEqual(options["region_name"], "auto")
        self.assertEqual(options["addressing_style"], "virtual")

        # Verifica compatibilidad real con la firma de S3Storage en django-storages
        storage_instance: Any = S3Storage(**options)
        self.assertEqual(storage_instance.bucket_name, "simbionte-media")
        self.assertEqual(storage_instance.endpoint_url, "https://t3.storageapi.dev")
        self.assertEqual(storage_instance.addressing_style, "virtual")

    def test_security_defaults_anti_hermes_and_gdpr(self):
        from storages.backends.s3 import S3Storage

        from config.settings import _build_storages

        cfg = _build_storages(
            bucket_name="  simbionte-media  ",
            access_key_id="  tid_key  ",
            secret_access_key="  tsec_secret  ",
            endpoint_url="   ",
            region_name="",
            addressing_style="",
            is_testing=False,
        )

        options = cfg["default"]["OPTIONS"]
        self.assertFalse(options["file_overwrite"])
        self.assertTrue(options["querystring_auth"])
        self.assertIsNone(options["default_acl"])
        self.assertEqual(options["signature_version"], "s3v4")
        self.assertEqual(options["addressing_style"], "virtual")
        self.assertNotIn("endpoint_url", options)
        self.assertNotIn("region_name", options)

        storage_instance: Any = S3Storage(**options)
        self.assertFalse(storage_instance.file_overwrite)
        self.assertTrue(storage_instance.querystring_auth)
        self.assertIsNone(storage_instance.default_acl)

    def test_fallback_to_filesystem_when_credentials_missing_or_blank(self):
        from config.settings import _build_storages

        invalid_cases = [
            ("", "key", "secret"),
            ("   ", "key", "secret"),
            ("bucket", "", "secret"),
            ("bucket", "   ", "secret"),
            ("bucket", "key", ""),
            ("bucket", "key", "   "),
            ("", "", ""),
        ]
        for bucket, key, secret in invalid_cases:
            with self.subTest(bucket=bucket, key=key, secret=secret):
                cfg = _build_storages(
                    bucket_name=bucket,
                    access_key_id=key,
                    secret_access_key=secret,
                    endpoint_url="https://t3.storageapi.dev",
                    region_name="auto",
                    is_testing=False,
                )
                self.assertEqual(
                    cfg["default"],
                    {"BACKEND": "django.core.files.storage.FileSystemStorage"},
                )
                self.assertEqual(
                    cfg["staticfiles"]["BACKEND"],
                    "whitenoise.storage.CompressedManifestStaticFilesStorage",
                )

    def test_fallback_to_filesystem_when_is_testing_true(self):
        from config.settings import _build_storages

        cfg = _build_storages(
            bucket_name="simbionte-media",
            access_key_id="tid_test_access_key",
            secret_access_key="tsec_test_secret_key",
            endpoint_url="https://t3.storageapi.dev",
            region_name="auto",
            addressing_style="virtual",
            is_testing=True,
        )
        self.assertEqual(
            cfg["default"],
            {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        )
        self.assertEqual(
            cfg["staticfiles"]["BACKEND"],
            "whitenoise.storage.CompressedManifestStaticFilesStorage",
        )

    def test_active_settings_uses_filesystem_during_test_run(self):
        self.assertEqual(
            settings.STORAGES["default"]["BACKEND"],
            "django.core.files.storage.FileSystemStorage",
        )
        self.assertEqual(
            settings.STORAGES["staticfiles"]["BACKEND"],
            "whitenoise.storage.CompressedManifestStaticFilesStorage",
        )

import tempfile
from types import SimpleNamespace
from pathlib import Path
from io import StringIO
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from skill_global.management.commands.cloudinary_media_dry_run import (
    public_id_from_relative_name,
    sha256_for_file,
)


class CloudinaryMediaDryRunHelperTests(SimpleTestCase):
    def test_lookup_uses_explicit_image_upload_parameters(self):
        from skill_global.management.commands.cloudinary_media_dry_run import Command

        command = Command()
        with patch(
            'skill_global.management.commands.cloudinary_media_dry_run.cloudinary.api.resource',
            return_value={'public_id': 'profiles/test'},
        ) as resource_lookup:
            self.assertEqual(command.check_cloudinary('profiles/test'), 'exists')

        resource_lookup.assert_called_once_with(
            'profiles/test',
            resource_type='image',
            type='upload',
        )

    @override_settings(
        CLOUDINARY_STORAGE={
            'CLOUD_NAME': 'safe-cloud-name',
            'API_KEY': 'test-api-key',
            'API_SECRET': 'test-api-secret',
        }
    )
    def test_sdk_configuration_is_verified_from_settings(self):
        from skill_global.management.commands.cloudinary_media_dry_run import Command

        command = Command()
        runtime_config = SimpleNamespace(
            cloud_name='safe-cloud-name',
            api_key='test-api-key',
            api_secret='test-api-secret',
        )
        with patch(
            'skill_global.management.commands.cloudinary_media_dry_run.cloudinary.config',
            side_effect=lambda **kwargs: runtime_config if kwargs else runtime_config,
        ) as cloudinary_config:
            self.assertTrue(command.verify_cloudinary_configuration())

        cloudinary_config.assert_any_call(
            cloud_name='safe-cloud-name',
            api_key='test-api-key',
            api_secret='test-api-secret',
            secure=True,
        )

    @override_settings(
        CLOUDINARY_STORAGE={
            'CLOUD_NAME': 'safe-cloud-name',
            'API_KEY': 'test-api-key',
            'API_SECRET': 'test-api-secret',
        }
    )
    def test_error_output_redacts_credentials_and_shows_exception_class(self):
        from skill_global.management.commands.cloudinary_media_dry_run import Command

        command = Command(stdout=StringIO())
        error = Exception(
            'api_key=test-api-key api_secret=test-api-secret '
            'cloudinary://test-api-key:test-api-secret@safe-cloud-name '
            'Authorization: Bearer test-token'
        )
        command.report_cloudinary_error(error)
        output = command.stdout.getvalue()

        self.assertIn('Exception:', output)
        self.assertIn('<redacted>', output)
        self.assertNotIn('test-api-key', output)
        self.assertNotIn('test-api-secret', output)
        self.assertNotIn('test-token', output)
        self.assertNotIn('safe-cloud-name', output)

    def test_public_id_preserves_relative_folders_and_removes_extension(self):
        self.assertEqual(
            public_id_from_relative_name(r'liveclasses\thumbnails\class-1.jpg'),
            'liveclasses/thumbnails/class-1',
        )
        self.assertEqual(
            public_id_from_relative_name('courses/course.png'),
            'courses/course',
        )

    def test_sha256_hashes_existing_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'sample.txt'
            path.write_bytes(b'cloudinary dry-run')

            from hashlib import sha256

            self.assertEqual(
                sha256_for_file(path),
                sha256(b'cloudinary dry-run').hexdigest(),
            )

    def test_not_found_lookup_is_reported_as_missing(self):
        class NotFound(Exception):
            status_code = 404

        from skill_global.management.commands.cloudinary_media_dry_run import Command

        command = Command()
        with patch(
            'skill_global.management.commands.cloudinary_media_dry_run.cloudinary.api.resource',
            side_effect=NotFound(),
        ):
            self.assertEqual(
                command.check_cloudinary('profiles/test'),
                'missing',
            )

    def test_permission_or_network_lookup_error_is_unverified(self):
        class NetworkError(Exception):
            pass

        from skill_global.management.commands.cloudinary_media_dry_run import Command

        command = Command()
        with patch(
            'skill_global.management.commands.cloudinary_media_dry_run.cloudinary.api.resource',
            side_effect=NetworkError(),
        ):
            self.assertEqual(
                command.check_cloudinary('profiles/test'),
                'unverified',
            )

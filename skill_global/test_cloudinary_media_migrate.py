from contextlib import ExitStack
from io import StringIO
import tempfile
from pathlib import Path
from unittest.mock import patch

from cloudinary.exceptions import NotFound
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings
from PIL import Image

from skill_global.management.commands.cloudinary_media_dry_run import (
    Command as DryRunCommand,
)
from skill_global.management.commands.cloudinary_media_migrate import Command
from skill_global.models import About, Article, Course, LiveClass, Profile


class CloudinaryMediaMigrateTests(SimpleTestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.media_root = Path(self.temp_dir.name)
        self.relative_name = 'courses/course-1.png'
        self.file_path = self.media_root / 'courses' / 'course-1.png'
        self.file_path.parent.mkdir(parents=True)
        Image.new('RGB', (4, 3), color='blue').save(self.file_path, format='PNG')
        self.local_metadata = {
            'format': 'png',
            'width': 4,
            'height': 3,
            'bytes': self.file_path.stat().st_size,
        }
        self.references = [{
            'key': ('skill_global.Course', 'image', self.relative_name),
        }]

    def run_command(self, dry_run=False, confirm=False):
        output = StringIO()
        command = Command(stdout=output)
        self.command_output = output
        with override_settings(
            MEDIA_ROOT=self.media_root,
            CLOUDINARY_STORAGE={
                'CLOUD_NAME': 'test-cloud',
                'API_KEY': 'test-key',
                'API_SECRET': 'test-secret',
            },
        ), patch.object(
            DryRunCommand,
            'verify_cloudinary_configuration',
            return_value=True,
        ), patch.object(
            DryRunCommand,
            'collect_references',
            return_value=self.references,
        ):
            return command.handle(dry_run=dry_run, confirm=confirm)

    def test_uploads_missing_file_with_exact_public_id_and_verifies_metadata(self):
        with patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.ping'
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.resource',
            side_effect=[
                NotFound('missing'),
                dict(self.local_metadata),
            ],
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.uploader.upload',
            return_value={},
        ) as upload:
            self.run_command(confirm=True)

        upload.assert_called_once_with(
            str(self.file_path),
            public_id='courses/course-1',
            resource_type='image',
            type='upload',
            overwrite=False,
            unique_filename=False,
        )

    def test_existing_verified_resource_is_skipped(self):
        with patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.ping'
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.resource',
            return_value=dict(self.local_metadata),
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.uploader.upload'
        ) as upload:
            self.run_command(confirm=True)

        upload.assert_not_called()

    def test_upload_failure_reports_relative_path_and_is_safe(self):
        with patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.ping'
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.resource',
            side_effect=[NotFound('missing'), NotFound('still missing')],
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.uploader.upload',
            side_effect=RuntimeError('request failed'),
        ):
            with self.assertRaisesRegex(CommandError, '1 media file'):
                self.run_command(confirm=True)
        self.assertIn('  courses/course-1.png', self.command_output.getvalue())

    def test_unverified_resource_stops_before_any_upload(self):
        with patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.ping'
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.resource',
            side_effect=RuntimeError('network unavailable'),
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.uploader.upload'
        ) as upload:
            with self.assertRaisesRegex(CommandError, 'Preflight failed'):
                self.run_command(confirm=True)

        upload.assert_not_called()
        self.assertIn('courses/course-1.png', self.command_output.getvalue())

    def test_dry_run_never_uploads(self):
        with patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.ping'
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.resource',
            side_effect=NotFound('missing'),
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.uploader.upload'
        ) as upload:
            self.run_command(dry_run=True)

        upload.assert_not_called()

    def test_rejects_upload_without_confirmation(self):
        command = Command()
        with self.assertRaisesRegex(CommandError, '--confirm'):
            command.handle(dry_run=False, confirm=False)

    def test_database_records_are_never_saved_or_deleted(self):
        model_classes = (Profile, About, Course, LiveClass, Article)
        with patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.ping'
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.api.resource',
            side_effect=NotFound('missing'),
        ), patch(
            'skill_global.management.commands.cloudinary_media_migrate.cloudinary.uploader.upload'
        ) as upload:
            with ExitStack() as stack:
                stack.enter_context(override_settings(
                    MEDIA_ROOT=self.media_root,
                    CLOUDINARY_STORAGE={
                        'CLOUD_NAME': 'test-cloud',
                        'API_KEY': 'test-key',
                        'API_SECRET': 'test-secret',
                    },
                ))
                stack.enter_context(patch.object(
                    DryRunCommand,
                    'verify_cloudinary_configuration',
                    return_value=True,
                ))
                stack.enter_context(patch.object(
                    DryRunCommand,
                    'collect_references',
                    return_value=self.references,
                ))
                model_write_methods = []
                for model in model_classes:
                    model_write_methods.extend((
                        stack.enter_context(patch.object(model, 'save')),
                        stack.enter_context(patch.object(model, 'delete')),
                    ))

                Command().handle(dry_run=True, confirm=False)

        upload.assert_not_called()
        for write_method in model_write_methods:
            write_method.assert_not_called()

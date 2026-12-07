from pathlib import Path, PurePosixPath

import cloudinary.api
import cloudinary.uploader
from cloudinary.exceptions import NotFound
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError
from PIL import Image

from skill_global.management.commands.cloudinary_media_dry_run import (
    Command as DryRunCommand,
    normalise_relative_name,
    public_id_from_relative_name,
)


class Command(BaseCommand):
    help = (
        'Safely migrate media references from the default database to '
        'Cloudinary without changing database records or local files.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Check migration readiness without uploading files.',
        )
        parser.add_argument(
            '--confirm',
            action='store_true',
            help='Confirm uploads for resources verified missing from Cloudinary.',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        if not dry_run and not options['confirm']:
            raise CommandError(
                'Uploads require --confirm. Use --dry-run to inspect without uploading.'
            )

        self._dry_run = DryRunCommand(stdout=self.stdout, stderr=self.stderr)
        if not self._dry_run.verify_cloudinary_configuration():
            raise CommandError('Cloudinary SDK configuration is incomplete.')

        try:
            cloudinary.api.ping()
        except Exception as error:
            self.report_error('Cloudinary API ping failed', error)
            raise CommandError('Cloudinary is unavailable; no files were uploaded.') from None

        try:
            references = self._dry_run.collect_references('default')
        except DatabaseError as error:
            raise CommandError(
                'Media reference collection failed: '
                f'{error.__class__.__name__}.'
            ) from None

        paths = set()
        invalid_references = []
        for reference in references:
            model_name, field_name, relative_name = reference['key']
            normalised_name = normalise_relative_name(relative_name)
            if normalised_name is None:
                invalid_references.append(
                    (model_name, field_name, relative_name or '<empty>')
                )
            else:
                paths.add(normalised_name)

        if invalid_references:
            self.stdout.write('Invalid media reference paths:')
            for model_name, field_name, relative_name in invalid_references:
                self.stdout.write(
                    f'  {model_name}.{field_name}: {relative_name}'
                )
            raise CommandError('Invalid paths found; no files were uploaded.')

        plan, preflight_failures = self.build_plan(paths)
        if preflight_failures:
            self.stdout.write('Preflight failures (no uploads were attempted):')
            for relative_name, reason in preflight_failures:
                self.stdout.write(f'  {relative_name}: {reason}')
            raise CommandError('Preflight failed; no files were uploaded.')

        existing = [item for item in plan if item['status'] == 'exists']
        missing = [item for item in plan if item['status'] == 'missing']
        self.stdout.write(f'Default database media references: {len(references)}')
        self.stdout.write(f'Unique local media files: {len(plan)}')
        self.stdout.write(f'Cloudinary resources already verified: {len(existing)}')
        self.stdout.write(f'Cloudinary resources missing: {len(missing)}')

        for item in existing:
            self.stdout.write(f'SKIP (already verified): {item["relative_name"]}')

        if dry_run:
            for item in missing:
                self.stdout.write(
                    f'DRY RUN (would upload): {item["relative_name"]} '
                    f'-> {item["public_id"]}'
                )
            self.stdout.write('Dry-run complete; no files were uploaded.')
            return

        failures = []
        for item in missing:
            relative_name = item['relative_name']
            try:
                cloudinary.uploader.upload(
                    str(item['path']),
                    public_id=item['public_id'],
                    resource_type='image',
                    type='upload',
                    overwrite=False,
                    unique_filename=False,
                )
            except Exception as error:
                recovered = self.verify_after_upload(item)
                if recovered:
                    self.stdout.write(
                        f'SKIP (resource verified after upload response error): '
                        f'{relative_name}'
                    )
                    continue
                self.report_error(f'Upload failed for {relative_name}', error)
                failures.append(relative_name)
                continue

            if not self.verify_after_upload(item):
                failures.append(relative_name)
                continue

            self.stdout.write(f'UPLOADED AND VERIFIED: {relative_name}')

        if failures:
            self.stdout.write('Failed relative paths:')
            for relative_name in failures:
                self.stdout.write(f'  {relative_name}')
            raise CommandError(
                f'{len(failures)} media file(s) failed; local files and '
                'database records were not modified.'
            )

        self.stdout.write('Cloudinary media migration completed successfully.')

    def build_plan(self, relative_names):
        media_root = Path(settings.MEDIA_ROOT)
        plan = []
        failures = []

        public_id_paths = {}
        conflicting_paths = set()
        for relative_name in relative_names:
            public_id = public_id_from_relative_name(relative_name)
            previous_path = public_id_paths.get(public_id)
            if previous_path is not None and previous_path != relative_name:
                conflicting_paths.update((previous_path, relative_name))
            else:
                public_id_paths[public_id] = relative_name

        for relative_name in sorted(conflicting_paths):
            failures.append(
                (relative_name, 'multiple local paths map to the same Cloudinary public ID')
            )

        for relative_name in sorted(relative_names):
            if relative_name in conflicting_paths:
                continue

            file_path = media_root.joinpath(
                *PurePosixPath(relative_name).parts
            )
            try:
                resolved_root = media_root.resolve()
                resolved_path = file_path.resolve()
                resolved_path.relative_to(resolved_root)
            except (OSError, ValueError):
                failures.append((relative_name, 'path is outside MEDIA_ROOT'))
                continue

            if not file_path.is_file():
                failures.append((relative_name, 'local file is missing'))
                continue

            try:
                local_metadata = self.read_local_metadata(file_path)
            except Exception as error:
                failures.append(
                    (relative_name, f'local file is unreadable ({error.__class__.__name__})')
                )
                continue

            public_id = public_id_from_relative_name(relative_name)
            status, resource = self.lookup_resource(public_id, relative_name)
            if status == 'unverified':
                failures.append((relative_name, 'Cloudinary status is unverified'))
                continue

            if status == 'exists':
                differences = self.metadata_differences(local_metadata, resource)
                if differences:
                    failures.append(
                        (
                            relative_name,
                            'existing Cloudinary resource metadata differs: '
                            + ', '.join(differences),
                        )
                    )
                    continue

            plan.append({
                'relative_name': relative_name,
                'path': file_path,
                'public_id': public_id,
                'local_metadata': local_metadata,
                'status': status,
            })

        return plan, failures

    @staticmethod
    def read_local_metadata(path):
        size = path.stat().st_size
        with Image.open(path) as image:
            file_format = image.format
            dimensions = image.size
            image.verify()
        return {
            'format': Command.normalise_format(file_format),
            'width': dimensions[0],
            'height': dimensions[1],
            'bytes': size,
        }

    def lookup_resource(self, public_id, relative_name):
        try:
            resource = cloudinary.api.resource(
                public_id,
                resource_type='image',
                type='upload',
            )
            return 'exists', resource
        except Exception as error:
            status_code = getattr(error, 'status_code', None)
            http_status = getattr(error, 'http_status', None)
            if (
                isinstance(error, NotFound)
                or status_code == 404
                or http_status == 404
                or error.__class__.__name__ == 'NotFound'
            ):
                return 'missing', None

            self.report_error(
                f'Cloudinary lookup failed for {relative_name}', error
            )
            return 'unverified', None

    def verify_after_upload(self, item):
        status, resource = self.lookup_resource(
            item['public_id'],
            item['relative_name'],
        )
        if status != 'exists':
            self.stdout.write(
                f'VERIFICATION FAILED: {item["relative_name"]} '
                '(resource was not found or could not be verified)'
            )
            return False

        differences = self.metadata_differences(item['local_metadata'], resource)
        if differences:
            self.stdout.write(
                f'VERIFICATION FAILED: {item["relative_name"]} '
                f'(metadata differs: {", ".join(differences)})'
            )
            return False
        return True

    @classmethod
    def metadata_differences(cls, local_metadata, cloudinary_resource):
        differences = []
        cloudinary_format = cls.normalise_format(
            cloudinary_resource.get('format')
        )
        if (
            local_metadata.get('format')
            and cloudinary_format
            and local_metadata['format'] != cloudinary_format
        ):
            differences.append('format')

        for dimension in ('width', 'height', 'bytes'):
            cloudinary_value = cloudinary_resource.get(dimension)
            if (
                local_metadata.get(dimension) is not None
                and cloudinary_value is not None
                and int(local_metadata[dimension]) != int(cloudinary_value)
            ):
                differences.append(dimension)
        return differences

    @staticmethod
    def normalise_format(file_format):
        if not file_format:
            return None
        file_format = str(file_format).lower()
        return 'jpg' if file_format == 'jpeg' else file_format

    def report_error(self, context, error):
        message = self._dry_run.sanitized_error_message(error)
        self.stdout.write(
            f'{context}: {error.__class__.__name__}: {message}'
        )

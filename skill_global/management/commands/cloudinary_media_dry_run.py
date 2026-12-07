import hashlib
import re
from pathlib import Path, PurePosixPath

import cloudinary
import cloudinary.api
from cloudinary.exceptions import NotFound
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError

from skill_global.models import About, Article, Course, LiveClass, Profile


MEDIA_FIELDS = (
    (Profile, 'image'),
    (About, 'image'),
    (Course, 'image'),
    (LiveClass, 'thumbnail'),
    (Article, 'image'),
)


def normalise_relative_name(name):
    if not name:
        return None

    relative_name = str(name).replace('\\', '/').strip()
    while relative_name.startswith('./'):
        relative_name = relative_name[2:]
    relative_name = relative_name.lstrip('/')

    pure_path = PurePosixPath(relative_name)
    if (
        not relative_name
        or '..' in pure_path.parts
        or pure_path.is_absolute()
    ):
        return None
    return pure_path.as_posix()


def public_id_from_relative_name(relative_name):
    relative_name = normalise_relative_name(relative_name)
    if relative_name is None:
        return None

    posix_path = PurePosixPath(relative_name)
    suffix = posix_path.suffix
    if not suffix:
        return relative_name
    return posix_path.as_posix()[:-len(suffix)]


def sha256_for_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as media_file:
        for chunk in iter(lambda: media_file.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


class Command(BaseCommand):
    help = (
        'Dry-run comparison of local and database media references with '
        'Cloudinary resource existence checks. No files or records are changed.'
    )

    def handle(self, *args, **options):
        media_root = Path(settings.MEDIA_ROOT)
        self.stdout.write(f'MEDIA_ROOT: {media_root}')
        self.stdout.write(f'Database aliases: sqlite_source -> default')

        cloudinary_ready = self.verify_cloudinary_configuration()
        if cloudinary_ready:
            try:
                cloudinary.api.ping()
                self.stdout.write('Cloudinary SDK configuration: verified')
                self.stdout.write('Cloudinary read API ping: successful')
            except Exception as error:
                cloudinary_ready = False
                self.stdout.write(
                    'Cloudinary SDK configuration: verified'
                )
                self.stdout.write(
                    'Cloudinary read API ping: failed'
                )
                self.report_cloudinary_error(error)
        else:
            self.stdout.write(
                'Cloudinary SDK configuration: missing or incomplete'
            )

        try:
            sqlite_references = self.collect_references('sqlite_source')
            neon_references = self.collect_references('default')
        except DatabaseError as error:
            raise CommandError(
                'Database reference collection failed: '
                f'{error.__class__.__name__}.'
            ) from None

        sqlite_names = {reference['key'] for reference in sqlite_references}
        neon_names = {reference['key'] for reference in neon_references}

        self.stdout.write('')
        self.stdout.write('Database comparison:')
        self.stdout.write(
            f'  sqlite_source media references: {len(sqlite_references)}'
        )
        self.stdout.write(
            f'  default media references: {len(neon_references)}'
        )
        self.stdout.write(
            f'  matching unique references: {len(sqlite_names & neon_names)}'
        )
        self.stdout.write(
            f'  missing from default: {len(sqlite_names - neon_names)}'
        )
        self.stdout.write(
            f'  missing from sqlite_source: {len(neon_names - sqlite_names)}'
        )

        for key in sorted(sqlite_names - neon_names):
            self.stdout.write(f'  - only in sqlite_source: {self.format_key(key)}')
        for key in sorted(neon_names - sqlite_names):
            self.stdout.write(f'  - only in default: {self.format_key(key)}')

        combined_references = sqlite_names | neon_names
        missing_files = []
        unverified_resources = []
        existing_resources = []
        missing_resources = []
        invalid_paths = []
        total_size = 0

        self.stdout.write('')
        self.stdout.write('Local files, hashes, and Cloudinary status:')
        for model_name, field_name, relative_name in sorted(combined_references):
            display_name = relative_name or '<empty>'
            normalised_name = normalise_relative_name(relative_name)
            if normalised_name is None:
                invalid_paths.append((model_name, field_name, relative_name))
                self.stdout.write(
                    f'  INVALID: {model_name}.{field_name}: {display_name}'
                )
                continue

            file_path = media_root.joinpath(*PurePosixPath(normalised_name).parts)
            public_id = public_id_from_relative_name(normalised_name)

            try:
                resolved_media_root = media_root.resolve()
                resolved_file_path = file_path.resolve()
                resolved_file_path.relative_to(resolved_media_root)
            except (OSError, ValueError):
                missing_files.append((model_name, field_name, display_name))
                self.stdout.write(
                    f'  MISSING (outside MEDIA_ROOT): '
                    f'{model_name}.{field_name}: {display_name}'
                )
                continue

            if not file_path.is_file():
                missing_files.append((model_name, field_name, display_name))
                self.stdout.write(
                    f'  MISSING: {model_name}.{field_name}: {display_name}'
                )
                continue

            try:
                size = file_path.stat().st_size
                file_hash = sha256_for_file(file_path)
            except OSError as error:
                missing_files.append((model_name, field_name, display_name))
                self.stdout.write(
                    f'  UNREADABLE: {model_name}.{field_name}: {display_name} '
                    f'({error.__class__.__name__})'
                )
                continue

            total_size += size
            if cloudinary_ready:
                cloudinary_status = self.check_cloudinary(public_id)
            else:
                cloudinary_status = 'unverified'
                status_output = 'UNVERIFIED'

            if cloudinary_status == 'exists':
                existing_resources.append(public_id)
                status_output = 'EXISTS'
            elif cloudinary_status == 'missing':
                missing_resources.append(public_id)
                status_output = 'MISSING'
            elif cloudinary_status == 'unverified':
                status_output = 'UNVERIFIED'
                if public_id not in unverified_resources:
                    unverified_resources.append(public_id)

            self.stdout.write(
                f'  {status_output}: {model_name}.{field_name}: {display_name}'
                f' | public_id={public_id}'
                f' | size={size} bytes'
                f' | sha256={file_hash}'
            )

        ready = (
            len(missing_files) == 0
            and len(invalid_paths) == 0
            and len(unverified_resources) == 0
            and sqlite_names == neon_names
            and len(sqlite_references) == len(neon_references)
        )

        self.stdout.write('')
        self.stdout.write('Summary:')
        self.stdout.write(f'  missing local files: {len(missing_files)}')
        self.stdout.write(f'  invalid relative paths: {len(invalid_paths)}')
        self.stdout.write(f'  total local size: {total_size} bytes')
        self.stdout.write(f'  Cloudinary existing: {len(existing_resources)}')
        self.stdout.write(f'  Cloudinary missing: {len(missing_resources)}')
        self.stdout.write(f'  Cloudinary unverified: {len(unverified_resources)}')
        self.stdout.write(
            f'  final migration readiness: '
            f'{"READY" if ready else "NOT READY"}'
        )

        if not ready:
            raise CommandError(
                'Cloudinary media migration is not ready. '
                'This dry-run made no changes.'
            )

    def collect_references(self, alias):
        references = []
        for model, field_name in MEDIA_FIELDS:
            model_name = model._meta.label
            values = (
                model.objects
                .using(alias)
                .exclude(**{field_name + '__isnull': True})
                .exclude(**{field_name: ''})
                .values_list(field_name, flat=True)
            )
            for name in values:
                normalised_name = normalise_relative_name(name)
                references.append({
                    'key': (model_name, field_name, normalised_name),
                })
        return references

    def check_cloudinary(self, public_id):
        try:
            cloudinary.api.resource(
                public_id,
                resource_type='image',
                type='upload',
            )
            return 'exists'
        except Exception as error:
            status_code = getattr(error, 'status_code', None)
            http_status = getattr(error, 'http_status', None)

            if (
                isinstance(error, NotFound)
                or status_code == 404
                or http_status == 404
                or error.__class__.__name__ == 'NotFound'
            ):
                return 'missing'

            self.report_cloudinary_error(error)
            return 'unverified'

    def verify_cloudinary_configuration(self):
        credentials = getattr(settings, 'CLOUDINARY_STORAGE', None)
        if not isinstance(credentials, dict):
            return False

        cloud_name = credentials.get('CLOUD_NAME')
        api_key = credentials.get('API_KEY')
        api_secret = credentials.get('API_SECRET')
        if not all((cloud_name, api_key, api_secret)):
            return False

        cloudinary.config(
            cloud_name=cloud_name,
            api_key=api_key,
            api_secret=api_secret,
            secure=True,
        )

        runtime_config = cloudinary.config()
        return bool(
            runtime_config.cloud_name
            and runtime_config.api_key
            and runtime_config.api_secret
        )

    def report_cloudinary_error(self, error):
        error_name = error.__class__.__name__
        message = self.sanitized_error_message(error)
        self.stdout.write(
            f'  CLOUDINARY LOOKUP ERROR: {error_name}: {message}; '
            'resource status unverified'
        )

    def sanitized_error_message(self, error):
        message = ' '.join(str(error).split())

        credentials = getattr(settings, 'CLOUDINARY_STORAGE', {})
        if isinstance(credentials, dict):
            for key in ('CLOUD_NAME', 'API_KEY', 'API_SECRET'):
                sensitive_value = credentials.get(key)
                if sensitive_value:
                    message = message.replace(str(sensitive_value), '<redacted>')

        message = re.sub(
            r'cloudinary://[^@\s]+@[^\s]+',
            '<redacted-cloudinary-url>',
            message,
            flags=re.I,
        )
        message = re.sub(
            r'(?i)\b(authorization|api[_-]?key|api[_-]?secret|'
            r'cloudinary[_-]?url|password|token)\b\s*[:=]\s*[^\s,;]+',
            r'\1=<redacted>',
            message,
        )
        message = re.sub(
            r'(?i)\bauthorization\b[^,;]*',
            'authorization=<redacted>',
            message,
        )
        message = re.sub(
            r'(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+',
            r'\1 <redacted>',
            message,
        )
        message = re.sub(r'\s+', ' ', message).strip()
        return (message or 'No error details provided')[:300]

    @staticmethod
    def format_key(key):
        model_name, field_name, relative_name = key
        return f'{model_name}.{field_name}: {relative_name}'

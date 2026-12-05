from urllib.parse import quote

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction

from skill_global.models import (
    ContactInformation,
    EnrollmentBranch,
    EnrollmentSettings,
)


DEFAULT_BRANCHES = (
    ('Computer Science', 1),
    ('Electronics', 2),
    ('Mechanical', 3),
    ('Civil', 4),
    ('Electrical', 5),
    ('Others', 6),
)


def contact_information_defaults():
    location = getattr(settings, 'CONTACT_LOCATION', 'Hyderabad, India')
    map_query = getattr(settings, 'CONTACT_MAP_QUERY', location)
    office_hours = getattr(
        settings,
        'CONTACT_WORKING_HOURS',
        'Please contact us for current hours',
    )
    return {
        'heading': 'Contact',
        'description': (
            'Get in touch with Skill Global for questions about courses, '
            'partnerships, and learning support.'
        ),
        'email': 'hello@skillglobal.com',
        'phone_number': '+91 98765 43210',
        'office_address': location,
        'office_hours': office_hours,
        'google_maps_embed_url': (
            'https://www.google.com/maps?q='
            f'{quote(map_query, safe="")}&output=embed'
        ),
    }


class Command(BaseCommand):
    help = 'Initialize Skill Global default records without overwriting existing data.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--database',
            required=True,
            help='Database alias to initialize.',
        )

    def handle(self, *args, **options):
        database = options['database']
        counts = {
            'created': 0,
            'already_existing': 0,
            'skipped': 0,
            'warnings': 0,
        }
        warnings = []

        with transaction.atomic(using=database):
            _, created = ContactInformation.objects.using(database).get_or_create(
                pk=1,
                defaults=contact_information_defaults(),
            )
            counts['created' if created else 'already_existing'] += 1

            _, created = EnrollmentSettings.objects.using(database).get_or_create(pk=1)
            counts['created' if created else 'already_existing'] += 1

            branches = EnrollmentBranch.objects.using(database)
            existing_names = set(
                branches.filter(
                    name__in=[name for name, _ in DEFAULT_BRANCHES],
                ).values_list('name', flat=True)
            )
            missing_branches = [
                (name, order)
                for name, order in DEFAULT_BRANCHES
                if name not in existing_names
            ]

            if not branches.exists():
                for name, order in DEFAULT_BRANCHES:
                    _, created = branches.get_or_create(
                        name=name,
                        defaults={'display_order': order, 'is_active': True},
                    )
                    counts['created' if created else 'already_existing'] += 1
            else:
                counts['already_existing'] += len(existing_names)
                if missing_branches:
                    counts['skipped'] += len(missing_branches)
                    missing_names = ', '.join(name for name, _ in missing_branches)
                    warnings.append(
                        'EnrollmentBranch is not empty and is missing default '
                        f'branches: {missing_names}. No missing defaults were '
                        'created; review the branch records manually.'
                    )

        for warning in warnings:
            self.stderr.write(self.style.WARNING(f'WARNING: {warning}'))
        counts['warnings'] = len(warnings)
        self.stdout.write(
            'Created: {created}; already-existing: {already_existing}; '
            'skipped: {skipped}; warnings: {warnings}.'.format(**counts)
        )

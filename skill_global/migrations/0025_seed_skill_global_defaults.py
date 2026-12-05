from urllib.parse import quote

from django.conf import settings
from django.db import migrations


DEFAULT_BRANCHES = (
    ('Computer Science', 1),
    ('Electronics', 2),
    ('Mechanical', 3),
    ('Civil', 4),
    ('Electrical', 5),
    ('Others', 6),
)


def seed_skill_global_defaults(apps, schema_editor):
    database = schema_editor.connection.alias
    ContactInformation = apps.get_model('skill_global', 'ContactInformation')
    EnrollmentBranch = apps.get_model('skill_global', 'EnrollmentBranch')
    EnrollmentSettings = apps.get_model('skill_global', 'EnrollmentSettings')

    location = getattr(settings, 'CONTACT_LOCATION', 'Hyderabad, India')
    map_query = getattr(settings, 'CONTACT_MAP_QUERY', location)
    office_hours = getattr(
        settings,
        'CONTACT_WORKING_HOURS',
        'Please contact us for current hours',
    )
    ContactInformation.objects.using(database).get_or_create(
        pk=1,
        defaults={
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
        },
    )
    EnrollmentSettings.objects.using(database).get_or_create(pk=1)

    branches = EnrollmentBranch.objects.using(database)
    if not branches.exists():
        for name, order in DEFAULT_BRANCHES:
            branches.get_or_create(
                name=name,
                defaults={'display_order': order, 'is_active': True},
            )


class Migration(migrations.Migration):
    dependencies = [
        ('skill_global', '0024_enrollmentsettings_payment_gateway_mode'),
    ]

    operations = [
        migrations.RunPython(
            seed_skill_global_defaults,
            reverse_code=migrations.RunPython.noop,
        ),
    ]

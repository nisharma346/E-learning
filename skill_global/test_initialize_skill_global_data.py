from io import StringIO
from urllib.parse import quote

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.utils import ConnectionDoesNotExist
from django.test import TestCase

from .models import ContactInformation, EnrollmentBranch, EnrollmentSettings


DEFAULT_BRANCHES = (
    ('Computer Science', 1),
    ('Electronics', 2),
    ('Mechanical', 3),
    ('Civil', 4),
    ('Electrical', 5),
    ('Others', 6),
)


class InitializeSkillGlobalDataCommandTests(TestCase):
    def setUp(self):
        ContactInformation.objects.all().delete()
        EnrollmentSettings.objects.all().delete()
        EnrollmentBranch.objects.all().delete()

    def run_command(self, database='default'):
        output = StringIO()
        errors = StringIO()
        call_command(
            'initialize_skill_global_data',
            database=database,
            stdout=output,
            stderr=errors,
        )
        return output.getvalue(), errors.getvalue()

    def test_first_execution_creates_historical_and_current_defaults(self):
        output, errors = self.run_command()

        contact = ContactInformation.objects.get(pk=1)
        self.assertEqual(contact.heading, 'Contact')
        self.assertEqual(
            contact.description,
            'Get in touch with Skill Global for questions about courses, '
            'partnerships, and learning support.',
        )
        self.assertEqual(contact.email, 'hello@skillglobal.com')
        self.assertEqual(contact.phone_number, '+91 98765 43210')
        self.assertEqual(contact.office_address, settings.CONTACT_LOCATION)
        self.assertEqual(contact.office_hours, settings.CONTACT_WORKING_HOURS)
        self.assertEqual(
            contact.google_maps_embed_url,
            'https://www.google.com/maps?q='
            f'{quote(settings.CONTACT_MAP_QUERY, safe="")}&output=embed',
        )

        enrollment_settings = EnrollmentSettings.objects.get(pk=1)
        self.assertEqual(
            enrollment_settings.payment_gateway_mode,
            'razorpay',
        )
        self.assertEqual(
            list(
                EnrollmentBranch.objects.order_by('display_order').values_list(
                    'name',
                    'display_order',
                    'is_active',
                )
            ),
            [(name, order, True) for name, order in DEFAULT_BRANCHES],
        )
        self.assertEqual(output.strip(), 'Created: 8; already-existing: 0; skipped: 0; warnings: 0.')
        self.assertEqual(errors, '')

    def test_second_execution_does_not_create_duplicates(self):
        self.run_command()
        output, errors = self.run_command()

        self.assertEqual(ContactInformation.objects.count(), 1)
        self.assertEqual(EnrollmentSettings.objects.count(), 1)
        self.assertEqual(EnrollmentBranch.objects.count(), 6)
        self.assertEqual(output.strip(), 'Created: 0; already-existing: 8; skipped: 0; warnings: 0.')
        self.assertEqual(errors, '')

    def test_existing_contact_and_settings_are_not_overwritten(self):
        ContactInformation.objects.create(
            pk=1,
            heading='Admin contact',
            email='admin@example.com',
        )
        EnrollmentSettings.objects.create(
            pk=1,
            payment_gateway_mode='test',
            summary_heading='Admin summary',
        )

        self.run_command()

        contact = ContactInformation.objects.get(pk=1)
        enrollment_settings = EnrollmentSettings.objects.get(pk=1)
        self.assertEqual(contact.heading, 'Admin contact')
        self.assertEqual(contact.email, 'admin@example.com')
        self.assertEqual(enrollment_settings.payment_gateway_mode, 'test')
        self.assertEqual(enrollment_settings.summary_heading, 'Admin summary')

    def test_existing_branch_values_are_not_overwritten(self):
        for name, order in DEFAULT_BRANCHES:
            EnrollmentBranch.objects.create(
                name=name,
                display_order=order + 10,
                is_active=False,
            )

        self.run_command()

        self.assertEqual(
            list(
                EnrollmentBranch.objects.order_by('name').values_list(
                    'name',
                    'display_order',
                    'is_active',
                )
            ),
            sorted((name, order + 10, False) for name, order in DEFAULT_BRANCHES),
        )

    def test_partially_populated_branch_table_skips_missing_defaults(self):
        EnrollmentBranch.objects.create(
            name='Computer Science',
            display_order=99,
            is_active=False,
        )

        output, errors = self.run_command()

        self.assertEqual(EnrollmentBranch.objects.count(), 1)
        existing = EnrollmentBranch.objects.get(name='Computer Science')
        self.assertEqual(existing.display_order, 99)
        self.assertFalse(existing.is_active)
        self.assertEqual(output.strip(), 'Created: 2; already-existing: 1; skipped: 5; warnings: 1.')
        self.assertIn('No missing defaults were created', errors)
        self.assertIn('review the branch records manually', errors)

    def test_database_alias_is_required_and_invalid_alias_is_not_defaulted(self):
        with self.assertRaises(CommandError):
            call_command(
                'initialize_skill_global_data',
                stdout=StringIO(),
                stderr=StringIO(),
            )

        with self.assertRaises(ConnectionDoesNotExist):
            call_command(
                'initialize_skill_global_data',
                database='missing_alias',
                stdout=StringIO(),
                stderr=StringIO(),
            )

        self.assertEqual(ContactInformation.objects.count(), 0)
        self.assertEqual(EnrollmentSettings.objects.count(), 0)
        self.assertEqual(EnrollmentBranch.objects.count(), 0)

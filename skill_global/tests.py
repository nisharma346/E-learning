import copy
from unittest.mock import patch

from django.conf import settings
from django.contrib.admin.models import ADDITION, LogEntry
from django.core.exceptions import ImproperlyConfigured
from django.db.models.signals import post_save
from django.test import Client, SimpleTestCase, TestCase
from django.urls import reverse

from e_study.settings import _postgres_database_from_url

from .models import (
    Article,
    ContactInformation,
    ContactMessage,
    Course,
    CourseEnrollment,
    Coupon,
    CustomUser,
    EnrollmentBranch,
    EnrollmentSettings,
    Profile,
)


class DatabaseURLParserTests(SimpleTestCase):
    def test_neon_pooled_url_parses_credentials_ssl_and_channel_binding(self):
        database = _postgres_database_from_url(
            'postgresql://learner%40team:p%40ss%3Aword%2B@'
            'ep-pooler.example.test:6432/skill%20global'
            '?sslmode=require&channel_binding=require'
        )

        self.assertEqual(database['ENGINE'], 'django.db.backends.postgresql')
        self.assertEqual(database['USER'], 'learner@team')
        self.assertEqual(database['PASSWORD'], 'p@ss:word+')
        self.assertEqual(database['NAME'], 'skill global')
        self.assertEqual(database['HOST'], 'ep-pooler.example.test')
        self.assertEqual(database['PORT'], '6432')
        self.assertEqual(
            database['OPTIONS'],
            {'sslmode': 'require', 'channel_binding': 'require'},
        )

    def test_unknown_database_url_query_parameter_is_rejected(self):
        with self.assertRaisesRegex(
            ImproperlyConfigured,
            'unsupported query parameters',
        ):
            _postgres_database_from_url(
                'postgresql://dummy-user:dummy-pass@db.example.test/db'
                '?application_name=skillglobal'
            )

    def test_invalid_channel_binding_mode_is_rejected(self):
        with self.assertRaisesRegex(
            ImproperlyConfigured,
            'invalid PostgreSQL channel_binding mode',
        ):
            _postgres_database_from_url(
                'postgresql://dummy-user:dummy-pass@db.example.test/db'
                '?channel_binding=unknown'
            )


class TestDatabaseURLConfigurationTests(SimpleTestCase):
    def test_test_database_url_overrides_only_the_default_test_connection(self):
        from e_study.test_runner import TestRunner

        original_databases = copy.deepcopy(settings.DATABASES)
        default_database = settings.DATABASES['default']
        sqlite_source = settings.DATABASES.get('sqlite_source')
        test_database_url = (
            'postgresql://test-user:test-password@direct.example.test:5432/skill_global'
        )

        try:
            with (
                patch('e_study.test_runner.config', return_value=test_database_url),
                patch('django.test.runner.DiscoverRunner.setup_databases'),
            ):
                TestRunner(verbosity=0).setup_databases()

            effective_database = settings.DATABASES['default']
            self.assertTrue(
                effective_database['HOST'] == 'direct.example.test',
                'TEST_DATABASE_URL host was not applied',
            )
            self.assertTrue(
                effective_database['USER'] == 'test-user',
                'TEST_DATABASE_URL user was not applied',
            )
            self.assertTrue(
                effective_database['PASSWORD'] == 'test-password',
                'TEST_DATABASE_URL password was not applied',
            )
            self.assertIs(settings.DATABASES['default'], default_database)
            if sqlite_source is not None:
                self.assertIs(settings.DATABASES['sqlite_source'], sqlite_source)
        finally:
            default_database.clear()
            default_database.update(original_databases['default'])

    def test_missing_test_database_url_keeps_database_settings_unchanged(self):
        from e_study.test_runner import TestRunner

        default_database = settings.DATABASES['default']
        with (
            patch('e_study.test_runner.config', return_value=None),
            patch('django.test.runner.DiscoverRunner.setup_databases'),
        ):
            TestRunner(verbosity=0).setup_databases()

        self.assertIs(settings.DATABASES['default'], default_database)


class ProfilePostSaveSignalTests(TestCase):
    def test_new_user_gets_profile_on_default_database_alias(self):
        with patch(
            'skill_global.models.Profile.objects.using',
            wraps=Profile.objects.using,
        ) as profile_using:
            user = CustomUser.objects.create_user(
                email='profile-signal@example.com',
                password='TestPass123',
            )

        profile_using.assert_called_once_with('default')
        self.assertTrue(Profile.objects.filter(user=user).exists())

    def test_raw_post_save_does_not_create_profile(self):
        user = CustomUser.objects.create_user(
            email='raw-profile-signal@example.com',
            password='TestPass123',
        )
        Profile.objects.filter(user=user).delete()

        post_save.send(
            sender=CustomUser,
            instance=user,
            created=True,
            raw=True,
            using='default',
        )

        self.assertFalse(Profile.objects.filter(user=user).exists())

    def test_existing_profile_is_not_duplicated(self):
        user = CustomUser.objects.create_user(
            email='existing-profile-signal@example.com',
            password='TestPass123',
        )
        original_profile = Profile.objects.get(user=user)

        post_save.send(
            sender=CustomUser,
            instance=user,
            created=True,
            raw=False,
            using='default',
        )

        self.assertEqual(Profile.objects.filter(user=user).count(), 1)
        self.assertEqual(Profile.objects.get(user=user).pk, original_profile.pk)


class LiveClassesViewTests(TestCase):
    def test_live_classes_page_returns_200(self):
        response = self.client.get(reverse('live_classes'))
        self.assertEqual(response.status_code, 200)


class ContactMessageTests(TestCase):
    def test_contact_page_shows_existing_details_and_configured_map(self):
        response = self.client.get(reverse('contact'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'hello@skillglobal.com')
        self.assertContains(response, '+91 98765 43210')
        self.assertContains(response, settings.CONTACT_LOCATION)
        self.assertContains(response, settings.CONTACT_WORKING_HOURS)
        self.assertContains(response, 'title="Map showing')
        self.assertContains(response, 'loading="lazy"')

    def test_contact_page_uses_admin_managed_information(self):
        admin_user = CustomUser.objects.create_superuser(
            email='contact-admin@example.com',
            password='TestPass123',
        )
        self.client.force_login(admin_user)
        map_url = (
            'https://maps.google.com/maps?q='
            + ('North+Learning+Centre+' * 15)
            + '&output=embed'
        )
        admin_response = self.client.post(
            reverse(
                'admin:skill_global_contactinformation_change',
                args=[ContactInformation.get_solo().pk],
            ),
            {
                'heading': 'Talk to our team',
                'description': 'We are here to help with your learning goals.',
                'email': 'team@example.com',
                'phone_number': '+1 555 0100',
                'whatsapp_number': '+1 555 0101',
                'office_address': 'North Learning Centre',
                'office_hours': 'Monday to Friday, 9 AM to 5 PM',
                'google_maps_embed_url': map_url,
                'facebook_url': 'https://facebook.com/skillglobal',
                'instagram_url': 'https://instagram.com/skillglobal',
                'linkedin_url': 'https://linkedin.com/company/skillglobal',
                '_save': 'Save',
            },
        )
        self.assertRedirects(
            admin_response,
            reverse('admin:skill_global_contactinformation_changelist'),
        )

        response = self.client.get(reverse('contact'))

        self.assertContains(response, 'Talk to our team')
        self.assertContains(response, 'We are here to help with your learning goals.')
        self.assertContains(response, 'mailto:team@example.com')
        self.assertContains(response, 'tel:+15550100')
        self.assertContains(response, 'https://wa.me/15550101')
        self.assertContains(response, 'North Learning Centre')
        self.assertContains(response, 'Monday to Friday, 9 AM to 5 PM')
        self.assertContains(response, map_url.replace('&', '&amp;'))
        self.assertContains(response, 'https://facebook.com/skillglobal')
        self.assertContains(response, 'https://instagram.com/skillglobal')
        self.assertContains(response, 'https://linkedin.com/company/skillglobal')
        self.assertNotContains(response, 'id="contact-connect-heading"')

    def test_contact_page_has_safe_fallbacks_for_empty_fields(self):
        contact_information = ContactInformation.get_solo()
        contact_information.heading = ''
        contact_information.description = ''
        contact_information.email = ''
        contact_information.phone_number = ''
        contact_information.whatsapp_number = ''
        contact_information.office_address = ''
        contact_information.office_hours = ''
        contact_information.google_maps_embed_url = ''
        contact_information.save()

        response = self.client.get(reverse('contact'))

        self.assertContains(response, 'Contact')
        self.assertContains(response, 'Email not provided.')
        self.assertContains(response, 'Phone number not provided.')
        self.assertContains(response, 'WhatsApp number not provided.')
        self.assertContains(response, 'Office address not provided.')
        self.assertContains(response, 'Office hours not provided.')
        self.assertContains(response, 'Map embed is not configured.')
        self.assertNotContains(response, '<iframe')
        self.assertNotContains(response, 'aria-label="Chat with Skill Global on WhatsApp"')
        self.assertNotContains(response, 'aria-label="Visit Skill Global on Instagram"')
        self.assertNotContains(response, 'aria-label="Send an email to Skill Global"')
        self.assertNotContains(response, 'id="contact-connect-heading"')

    def test_contact_information_save_keeps_a_single_record(self):
        original = ContactInformation.get_solo()
        second_instance = ContactInformation(heading='Updated contact')
        second_instance.save()

        self.assertEqual(second_instance.pk, original.pk)
        self.assertEqual(ContactInformation.objects.count(), 1)

    def test_valid_contact_submission_is_saved_and_redirected(self):
        response = self.client.post(
            reverse('contact'),
            {
                'name': 'Learner Name',
                'email': 'learner@example.com',
                'phone': '',
                'subject': 'Course inquiry',
                'message': 'I would like to know more about the courses.',
            },
        )

        self.assertRedirects(response, reverse('contact'))
        contact_message = ContactMessage.objects.get()
        self.assertEqual(contact_message.name, 'Learner Name')
        self.assertEqual(contact_message.email, 'learner@example.com')
        self.assertEqual(contact_message.phone, '')
        self.assertEqual(contact_message.subject, 'Course inquiry')

    def test_invalid_email_does_not_save_contact_submission(self):
        response = self.client.post(
            reverse('contact'),
            {
                'name': 'Learner Name',
                'email': 'not-an-email',
                'phone': '',
                'subject': 'Course inquiry',
                'message': 'I would like to know more about the courses.',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn('email', response.context['form'].errors)
        self.assertFalse(ContactMessage.objects.exists())


class ContactMessageAdminTests(TestCase):
    def test_admin_can_create_contact_message_and_log_the_action(self):
        admin_user = CustomUser.objects.create_superuser(
            email='admin@example.com',
            password='TestPass123',
        )
        self.client.force_login(admin_user)

        response = self.client.post(
            reverse('admin:skill_global_contactmessage_add'),
            {
                'name': 'Admin Learner',
                'email': 'admin-learner@example.com',
                'phone': '',
                'subject': 'Admin course inquiry',
                'message': 'Please share course details.',
                '_save': 'Save',
            },
        )

        self.assertRedirects(
            response,
            reverse('admin:skill_global_contactmessage_changelist'),
        )
        contact_message = ContactMessage.objects.get()
        log_entry = LogEntry.objects.get(
            object_id=str(contact_message.pk),
            action_flag=ADDITION,
        )
        self.assertEqual(log_entry.user, admin_user)


class CourseEnrollmentFlowTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            email='student@example.com',
            password='TestPass123',
            full_name='Student User',
            phone='9876543210',
        )
        self.course = Course.objects.create(
            title='Django Course',
            slug='django-course',
            category='Programming',
            instructor='Instructor A',
            duration='4 weeks',
            description='Learn Django',
            price=1999,
        )

    def _create_pending_razorpay_enrollment(self, coupon=None):
        return CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
            coupon=coupon,
            razorpay_order_id='order_test_123',
        )

    def _post_razorpay_callback(self):
        return self.client.post(
            reverse('razorpay_verify'),
            {
                'razorpay_payment_id': 'pay_test_123',
                'razorpay_order_id': 'order_test_123',
                'razorpay_signature': 'signature_test_123',
            },
        )

    def test_payment_status_owner_receives_existing_paid_response(self):
        enrollment = CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
            payment_status='Paid',
            order_status='Confirmed',
            razorpay_order_id='order_owner_status',
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse('check_payment_status', args=[enrollment.razorpay_order_id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                'paid': True,
                'redirect_url': reverse(
                    'enrollment_success',
                    kwargs={'enrollment_id': enrollment.enrollment_id},
                ),
            },
        )

    def test_payment_status_requires_authentication(self):
        enrollment = CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
            payment_status='Paid',
            order_status='Confirmed',
            razorpay_order_id='order_private_status',
        )

        response = self.client.get(
            reverse('check_payment_status', args=[enrollment.razorpay_order_id])
        )

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {'error': 'Authentication required.'})

    def test_payment_status_hides_another_users_order(self):
        other_user = CustomUser.objects.create_user(
            email='other-poller@example.com',
            password='TestPass123',
        )
        enrollment = CourseEnrollment.objects.create(
            user=other_user,
            course=self.course,
            amount=self.course.price,
            payment_status='Paid',
            order_status='Confirmed',
            razorpay_order_id='order_other_user_status',
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse('check_payment_status', args=[enrollment.razorpay_order_id])
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {'error': 'Payment status not found.'})

    def test_payment_status_unknown_order_returns_same_not_found_response(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse('check_payment_status', args=['unknown_order_status'])
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {'error': 'Payment status not found.'})

    def test_payment_status_polling_does_not_change_enrollment_status(self):
        enrollment = CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
            payment_status='Pending',
            order_status='Pending',
            razorpay_order_id='order_pending_status',
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse('check_payment_status', args=[enrollment.razorpay_order_id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'paid': False})
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Pending')
        self.assertEqual(enrollment.order_status, 'Pending')

    def test_enrollment_invoice_uses_admin_managed_contact_information(self):
        contact_information = ContactInformation.get_solo()
        contact_information.office_address = 'Managed billing address'
        contact_information.email = 'billing@example.com'
        contact_information.phone_number = '+1 555 0180'
        contact_information.save()
        enrollment = CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
            payment_status='Paid',
            order_status='Confirmed',
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse('enrollment_invoice', args=[enrollment.enrollment_id])
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Managed billing address')
        self.assertContains(response, 'billing@example.com')
        self.assertContains(response, '+1 555 0180')

    def test_get_enrollment_page_does_not_create_enrollment_record(self):
        self.client.login(email='student@example.com', password='TestPass123')

        response = self.client.get(reverse('course_enrollment', args=[self.course.slug]))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(CourseEnrollment.objects.filter(user=self.user, course=self.course).exists())
        self.assertNotIn('open_razorpay', response.context)

    @patch('skill_global.views.razorpay.Client')
    def test_paid_enrollment_post_creates_pending_order_and_opens_razorpay(self, mock_client):
        self.client.login(email='student@example.com', password='TestPass123')
        mock_client.return_value.order.create.return_value = {'id': 'order_test_123'}

        response = self.client.post(
            reverse('course_enrollment', args=[self.course.slug]),
            {
                'agree_terms': 'on',
                'detail_name': 'Student User',
                'detail_email': 'student@example.com',
                'detail_mobile': '9876543210',
                'detail_dob': '2000-01-15',
                'detail_branch': 'Computer Science',
                'detail_specialization': 'Web Development',
                'detail_address': '123 Main Street',
                'payment_method': 'UPI',
            },
        )

        self.assertEqual(response.status_code, 200)
        enrollment = CourseEnrollment.objects.get(user=self.user, course=self.course)
        self.assertEqual(enrollment.payment_status, 'Pending')
        self.assertEqual(enrollment.order_status, 'Pending')
        self.assertEqual(enrollment.razorpay_order_id, 'order_test_123')
        self.assertEqual(response.json()['payment_method'], 'UPI')

    def test_paid_enrollment_rejects_unsupported_payment_method(self):
        self.client.login(email='student@example.com', password='TestPass123')

        response = self.client.post(
            reverse('course_enrollment', args=[self.course.slug]),
            {
                'agree_terms': 'on',
                'detail_mobile': '9876543210',
                'payment_method': 'International Card',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()['success'])
        self.assertIn('supported payment method', response.json()['error'])

    @patch('skill_global.views.send_enrollment_confirmation_email')
    @patch('skill_global.views.razorpay.Client')
    def test_successful_razorpay_callback_confirms_existing_enrollment(self, mock_client, mock_email):
        mock_client.return_value.payment.fetch.return_value = {
            'order_id': 'order_test_123',
            'amount': int(self.course.price * 100),
            'status': 'captured',
        }
        self.client.login(email='student@example.com', password='TestPass123')
        enrollment = CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
            razorpay_order_id='order_test_123',
        )
        response = self.client.post(
            reverse('razorpay_verify'),
            {
                'razorpay_payment_id': 'pay_test_123',
                'razorpay_order_id': 'order_test_123',
                'razorpay_signature': 'signature_test_123',
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Paid')
        self.assertEqual(enrollment.order_status, 'Confirmed')
        self.assertEqual(enrollment.razorpay_payment_id, 'pay_test_123')
        self.assertEqual(enrollment.razorpay_signature, 'signature_test_123')
        self.assertIn(enrollment.enrollment_id, response.json()['redirect_url'])
        mock_client.return_value.utility.verify_payment_signature.assert_called_once_with({
            'razorpay_order_id': 'order_test_123',
            'razorpay_payment_id': 'pay_test_123',
            'razorpay_signature': 'signature_test_123',
        })
        mock_email.assert_called_once_with(enrollment)

    @patch('skill_global.views.send_enrollment_confirmation_email')
    @patch('skill_global.views.razorpay.Client')
    def test_authorized_razorpay_payment_remains_pending(self, mock_client, mock_email):
        mock_client.return_value.payment.fetch.return_value = {
            'order_id': 'order_test_123',
            'amount': int(self.course.price * 100),
            'status': 'authorized',
        }
        self.client.force_login(self.user)
        enrollment = self._create_pending_razorpay_enrollment()

        response = self._post_razorpay_callback()

        self.assertEqual(response.status_code, 202)
        self.assertTrue(response.json()['pending'])
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Pending')
        self.assertEqual(enrollment.order_status, 'Pending')
        mock_email.assert_not_called()

    @patch('skill_global.views.send_enrollment_confirmation_email')
    @patch('skill_global.views.razorpay.Client')
    def test_pending_razorpay_payment_remains_pending(self, mock_client, mock_email):
        mock_client.return_value.payment.fetch.return_value = {
            'order_id': 'order_test_123',
            'amount': int(self.course.price * 100),
            'status': 'pending',
        }
        self.client.force_login(self.user)
        enrollment = self._create_pending_razorpay_enrollment()

        response = self._post_razorpay_callback()

        self.assertEqual(response.status_code, 202)
        self.assertTrue(response.json()['pending'])
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Pending')
        self.assertEqual(enrollment.order_status, 'Pending')
        mock_email.assert_not_called()

    @patch('skill_global.views.send_enrollment_confirmation_email')
    @patch('skill_global.views.razorpay.Client')
    def test_failed_razorpay_payment_does_not_confirm_enrollment(self, mock_client, mock_email):
        mock_client.return_value.payment.fetch.return_value = {
            'order_id': 'order_test_123',
            'amount': int(self.course.price * 100),
            'status': 'failed',
        }
        self.client.force_login(self.user)
        enrollment = self._create_pending_razorpay_enrollment()

        response = self._post_razorpay_callback()

        self.assertEqual(response.status_code, 402)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Failed')
        self.assertEqual(enrollment.order_status, 'Cancelled')
        mock_email.assert_not_called()

    @patch('skill_global.views.send_enrollment_confirmation_email')
    @patch('skill_global.views.razorpay.Client')
    def test_unexpected_razorpay_payment_status_does_not_confirm_enrollment(
        self, mock_client, mock_email
    ):
        mock_client.return_value.payment.fetch.return_value = {
            'order_id': 'order_test_123',
            'amount': int(self.course.price * 100),
            'status': 'unexpected',
        }
        self.client.force_login(self.user)
        enrollment = self._create_pending_razorpay_enrollment()

        response = self._post_razorpay_callback()

        self.assertEqual(response.status_code, 400)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Pending')
        self.assertEqual(enrollment.order_status, 'Pending')
        mock_email.assert_not_called()

    @patch('skill_global.views.send_enrollment_confirmation_email')
    @patch('skill_global.views.razorpay.Client')
    def test_duplicate_captured_callback_only_uses_coupon_and_emails_once(
        self, mock_client, mock_email
    ):
        mock_client.return_value.payment.fetch.return_value = {
            'order_id': 'order_test_123',
            'amount': int(self.course.price * 100),
            'status': 'captured',
        }
        self.client.force_login(self.user)
        coupon = Coupon.objects.create(code='CAPTURED_ONCE', discount_value=10)
        enrollment = self._create_pending_razorpay_enrollment(coupon=coupon)

        first_response = self._post_razorpay_callback()
        second_response = self._post_razorpay_callback()

        self.assertEqual(first_response.status_code, 200)
        self.assertTrue(first_response.json()['success'])
        self.assertEqual(second_response.status_code, 200)
        self.assertTrue(second_response.json()['success'])
        coupon.refresh_from_db()
        self.assertEqual(coupon.used_count, 1)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Paid')
        self.assertEqual(enrollment.order_status, 'Confirmed')
        mock_email.assert_called_once_with(enrollment)

class EnrollmentAdminManagementTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            email='learner@example.com',
            password='TestPass123',
            full_name='Nisha Sharma',
        )
        self.admin_user = CustomUser.objects.create_superuser(
            email='enroll-admin@example.com',
            password='TestPass123',
        )
        self.course = Course.objects.create(
            title='Canva for Professionals',
            slug='canva-for-professionals',
            price=499,
            is_active=True,
            is_enrollment_open=True,
        )

    def test_enrollment_page_uses_admin_settings_and_branches(self):
        EnrollmentBranch.objects.create(name='AI & Robotics', display_order=0, is_active=True)
        EnrollmentBranch.objects.filter(name='Civil').update(is_active=False)

        self.client.force_login(self.admin_user)
        admin_response = self.client.post(
            reverse(
                'admin:skill_global_enrollmentsettings_change',
                args=[EnrollmentSettings.get_solo().pk],
            ),
            {
                'is_enrollment_enabled': 'on',
                'payment_gateway_mode': EnrollmentSettings.GATEWAY_RAZORPAY,
                'enrollment_closed_message': 'Closed temporarily.',
                'summary_heading': 'Program Summary',
                'primary_badge': 'Verified Seat',
                'secondary_badge': 'Instant Access',
                'heading_prefix': 'Join',
                'subtitle': 'Fill out your learner profile below.',
                'student_details_heading': 'Learner Profile',
                'show_branch_field': 'on',
                'show_specialization_field': 'on',
                'specialization_placeholder': 'e.g. Design',
                'show_dob_field': 'on',
                'show_address_field': '',
                'address_placeholder': 'Enter address',
                'enable_coupon_code': '',
                'coupon_label': 'Promo Code',
                'coupon_placeholder': 'CODE',
                'enable_upi': 'on',
                'enable_card': '',
                'enable_net_banking': 'on',
                'terms_url': '#',
                'refund_policy_url': '#',
                'terms_text': 'Custom terms managed from admin.',
                'paid_button_text': 'Pay Now',
                'free_button_text': 'Join Free',
                'show_razorpay_test_instructions': 'on',
                '_save': 'Save',
            },
        )
        self.assertRedirects(
            admin_response,
            reverse('admin:skill_global_enrollmentsettings_changelist'),
        )

        self.client.force_login(self.user)
        response = self.client.get(reverse('course_enrollment', args=[self.course.slug]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Program Summary')
        self.assertContains(response, 'Verified Seat')
        self.assertContains(response, 'Instant Access')
        self.assertContains(response, 'Join Canva for Professionals')
        self.assertContains(response, 'Learner Profile')
        self.assertContains(response, 'Nisha Sharma')
        self.assertContains(response, 'AI &amp; Robotics')
        self.assertNotContains(response, '<option value="Civil"')
        self.assertNotContains(response, 'name="detail_address"')
        self.assertNotContains(response, 'id="couponCode"')
        self.assertContains(response, 'value="UPI"')
        self.assertNotContains(response, 'value="Card"')
        self.assertContains(response, 'Pay Now (₹499.00)')

    def test_closed_course_enrollment_blocks_form_and_post(self):
        self.course.is_enrollment_open = False
        self.course.save()

        self.client.force_login(self.user)
        get_response = self.client.get(reverse('course_enrollment', args=[self.course.slug]))
        self.assertEqual(get_response.status_code, 200)
        self.assertContains(get_response, 'Enrollment Unavailable')
        self.assertNotContains(get_response, 'id="enrollmentForm"')

        post_response = self.client.post(
            reverse('course_enrollment', args=[self.course.slug]),
            {'agree_terms': 'on', 'detail_mobile': '9876543210'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(post_response.status_code, 403)
        self.assertFalse(post_response.json()['success'])

    def test_disabled_payment_method_is_rejected_on_post(self):
        settings_obj = EnrollmentSettings.get_solo()
        settings_obj.enable_card = False
        settings_obj.save()

        self.client.force_login(self.user)
        response = self.client.post(
            reverse('course_enrollment', args=[self.course.slug]),
            {
                'agree_terms': 'on',
                'detail_mobile': '9876543210',
                'payment_method': 'Card',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()['success'])

    def test_local_test_gateway_mode_confirms_enrollment_in_debug(self):
        settings_obj = EnrollmentSettings.get_solo()
        settings_obj.payment_gateway_mode = EnrollmentSettings.GATEWAY_TEST
        settings_obj.save()

        self.client.force_login(self.user)
        with self.settings(DEBUG=True):
            response = self.client.post(
                reverse('course_enrollment', args=[self.course.slug]),
                {
                    'agree_terms': 'on',
                    'detail_mobile': '9876543210',
                    'payment_method': 'UPI',
                },
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload['success'])
        self.assertTrue(payload['is_free'])
        enrollment = CourseEnrollment.objects.get(user=self.user, course=self.course)
        self.assertEqual(enrollment.payment_status, 'Paid')
        self.assertEqual(enrollment.order_status, 'Confirmed')
        self.assertIn(enrollment.enrollment_id, payload['redirect_url'])

    def test_test_confirm_requires_post_and_get_does_not_confirm_enrollment(self):
        settings_obj = EnrollmentSettings.get_solo()
        settings_obj.payment_gateway_mode = EnrollmentSettings.GATEWAY_TEST
        settings_obj.save()
        enrollment = CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
        )
        self.client.force_login(self.user)

        with self.settings(DEBUG=True):
            response = self.client.get(
                reverse('test_confirm_payment', args=[enrollment.enrollment_id])
            )

        self.assertEqual(response.status_code, 405)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Pending')
        self.assertEqual(enrollment.order_status, 'Pending')

    def test_test_confirm_requires_csrf_token(self):
        settings_obj = EnrollmentSettings.get_solo()
        settings_obj.payment_gateway_mode = EnrollmentSettings.GATEWAY_TEST
        settings_obj.save()
        enrollment = CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
        )
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)

        with self.settings(DEBUG=True):
            response = csrf_client.post(
                reverse('test_confirm_payment', args=[enrollment.enrollment_id])
            )

        self.assertEqual(response.status_code, 403)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Pending')
        self.assertEqual(enrollment.order_status, 'Pending')

    def test_test_confirm_requires_test_gateway_mode(self):
        settings_obj = EnrollmentSettings.get_solo()
        settings_obj.payment_gateway_mode = EnrollmentSettings.GATEWAY_RAZORPAY
        settings_obj.save()
        enrollment = CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
        )
        self.client.force_login(self.user)

        with self.settings(DEBUG=True):
            response = self.client.post(
                reverse('test_confirm_payment', args=[enrollment.enrollment_id])
            )

        self.assertEqual(response.status_code, 403)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Pending')
        self.assertEqual(enrollment.order_status, 'Pending')

    @patch('skill_global.views.send_enrollment_confirmation_email')
    def test_test_confirm_confirms_own_pending_enrollment_in_local_test_mode(self, mock_send_email):
        settings_obj = EnrollmentSettings.get_solo()
        settings_obj.payment_gateway_mode = EnrollmentSettings.GATEWAY_TEST
        settings_obj.save()
        enrollment = CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
        )
        self.client.force_login(self.user)

        with self.settings(DEBUG=True):
            response = self.client.post(
                reverse('test_confirm_payment', args=[enrollment.enrollment_id]),
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Paid')
        self.assertEqual(enrollment.order_status, 'Confirmed')
        self.assertTrue(enrollment.razorpay_payment_id.startswith('pay_test_'))
        mock_send_email.assert_called_once_with(enrollment)

    @patch('skill_global.views.razorpay.Client')
    def test_quick_test_flag_does_not_bypass_razorpay_gateway(self, mock_client):
        settings_obj = EnrollmentSettings.get_solo()
        settings_obj.payment_gateway_mode = EnrollmentSettings.GATEWAY_RAZORPAY
        settings_obj.save()
        mock_client.return_value.order.create.return_value = {'id': 'order_test_no_bypass'}
        self.client.force_login(self.user)

        with self.settings(DEBUG=True):
            response = self.client.post(
                reverse('course_enrollment', args=[self.course.slug]),
                {
                    'agree_terms': 'on',
                    'detail_mobile': '9876543210',
                    'payment_method': 'UPI',
                    'quick_test_confirm': '1',
                },
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 200)
        enrollment = CourseEnrollment.objects.get(user=self.user, course=self.course)
        self.assertEqual(enrollment.payment_status, 'Pending')
        self.assertEqual(enrollment.order_status, 'Pending')
        self.assertEqual(enrollment.razorpay_order_id, 'order_test_no_bypass')

    def test_test_confirm_cannot_confirm_another_users_enrollment(self):
        settings_obj = EnrollmentSettings.get_solo()
        settings_obj.payment_gateway_mode = EnrollmentSettings.GATEWAY_TEST
        settings_obj.save()
        other_user = CustomUser.objects.create_user(
            email='other-student@example.com',
            password='TestPass123',
        )
        enrollment = CourseEnrollment.objects.create(
            user=other_user,
            course=self.course,
            amount=self.course.price,
        )
        self.client.force_login(self.user)

        with self.settings(DEBUG=True):
            response = self.client.post(
                reverse('test_confirm_payment', args=[enrollment.enrollment_id])
            )

        self.assertEqual(response.status_code, 404)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Pending')
        self.assertEqual(enrollment.order_status, 'Pending')

    def test_test_confirm_requires_authenticated_user(self):
        settings_obj = EnrollmentSettings.get_solo()
        settings_obj.payment_gateway_mode = EnrollmentSettings.GATEWAY_TEST
        settings_obj.save()
        enrollment = CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
        )

        with self.settings(DEBUG=True):
            response = self.client.post(
                reverse('test_confirm_payment', args=[enrollment.enrollment_id])
            )

        self.assertEqual(response.status_code, 302)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Pending')
        self.assertEqual(enrollment.order_status, 'Pending')

    def test_test_confirm_rejects_non_pending_enrollment(self):
        settings_obj = EnrollmentSettings.get_solo()
        settings_obj.payment_gateway_mode = EnrollmentSettings.GATEWAY_TEST
        settings_obj.save()
        enrollment = CourseEnrollment.objects.create(
            user=self.user,
            course=self.course,
            amount=self.course.price,
            payment_status='Failed',
            order_status='Cancelled',
        )
        self.client.force_login(self.user)

        with self.settings(DEBUG=True):
            response = self.client.post(
                reverse('test_confirm_payment', args=[enrollment.enrollment_id])
            )

        self.assertEqual(response.status_code, 409)
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.payment_status, 'Failed')
        self.assertEqual(enrollment.order_status, 'Cancelled')

    @patch('skill_global.views.razorpay.Client')
    def test_razorpay_auth_failure_in_debug_does_not_return_test_fallback_url(self, mock_client):
        mock_client.return_value.order.create.side_effect = Exception('Authentication failed')

        self.client.force_login(self.user)
        with self.settings(DEBUG=True):
            response = self.client.post(
                reverse('course_enrollment', args=[self.course.slug]),
                {
                    'agree_terms': 'on',
                    'detail_mobile': '9876543210',
                    'payment_method': 'UPI',
                },
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )

        self.assertEqual(response.status_code, 500)
        payload = response.json()
        self.assertFalse(payload['success'])
        self.assertIn('Razorpay Authentication Failed', payload['error'])
        self.assertNotIn('test_confirm_url', payload)


class WebsiteBugRegressionTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(
            email='bugfix@example.com',
            password='OldPassword123',
            full_name='Nisha Sharma',
        )
        self.article = Article.objects.create(
            title='Continuous Learning Guide',
            slug='continuous-learning-guide',
            category='Career Development',
            summary='Short summary for testing.',
            content='Word ' * 400,
            read_time=2,
            is_published=True,
        )

    def test_unauthenticated_enrollment_and_verify_endpoints_do_not_crash(self):
        for name in ('enrollment_success', 'enrollment_invoice', 'course_certificate'):
            response = self.client.get(reverse(name, args=['SAMPLE123']))
            self.assertEqual(response.status_code, 302)
            self.assertIn(reverse('login'), response['Location'])

        verify_resp = self.client.post(reverse('razorpay_verify'), {})
        self.assertEqual(verify_resp.status_code, 401)
        self.assertFalse(verify_resp.json()['success'])

    def test_articles_and_detail_have_no_markdown_fences_or_duplicate_header(self):
        list_resp = self.client.get(reverse('articles'))
        self.assertEqual(list_resp.status_code, 200)
        self.assertNotContains(list_resp, '```html')
        self.assertNotContains(list_resp, '```')

        detail_resp = self.client.get(reverse('article_detail', args=[self.article.slug]))
        self.assertEqual(detail_resp.status_code, 200)
        self.assertNotContains(detail_resp, '```html')
        self.assertNotContains(detail_resp, '```')
        self.assertNotContains(detail_resp, 'global-header-banner')

    def test_homepage_and_navbar_search_and_register_fixes(self):
        home_resp = self.client.get(reverse('home'))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, 'action="/courses/"')
        self.assertContains(home_resp, 'name="q"')
        self.assertContains(home_resp, reverse('article_detail', args=[self.article.slug]))
        self.assertContains(home_resp, '2 min')
        self.assertContains(home_resp, 'item.classList.toggle(\'d-none\'')

        reg_resp = self.client.get(reverse('register'))
        self.assertEqual(reg_resp.status_code, 200)
        self.assertContains(reg_resp, '<title>Register | Skill Global</title>')
        self.assertContains(reg_resp, 'site-footer')
        self.assertContains(reg_resp, reverse('login'))

    def test_edit_profile_password_change_preserves_session_and_syncs_phone(self):
        self.client.login(email='bugfix@example.com', password='OldPassword123')
        resp = self.client.post(
            reverse('edit_profile'),
            {
                'full_name': 'Nisha Updated',
                'email': 'bugfix@example.com',
                'phone': '9876501234',
                'bio': 'Updated bio',
                'new_password': 'NewPassword123',
                'confirm_password': 'NewPassword123',
            },
        )
        self.assertRedirects(resp, reverse('profile'))

        # Session must remain authenticated after password change
        profile_resp = self.client.get(reverse('profile'))
        self.assertEqual(profile_resp.status_code, 200)
        self.assertContains(profile_resp, 'Nisha Updated')
        self.assertContains(profile_resp, '9876501234')

        self.user.refresh_from_db()
        self.assertEqual(self.user.phone, '9876501234')
        self.assertTrue(self.user.check_password('NewPassword123'))


class FloatingWidgetsAndEnquiryTests(TestCase):
    def test_floating_buttons_render_with_phone_fallback_for_whatsapp(self):
        info = ContactInformation.get_solo()
        info.email = 'support@skillglobal.com'
        info.phone_number = '+91 7667034946'
        info.whatsapp_number = ''
        info.save()

        resp = self.client.get(reverse('home'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Enquire Now')
        self.assertContains(resp, 'id="enquiryModal"')
        self.assertContains(resp, 'href="mailto:support@skillglobal.com"')
        self.assertContains(resp, 'href="tel:+917667034946"')
        self.assertContains(resp, 'href="https://wa.me/917667034946"')
        self.assertNotContains(resp, 'id="footerNewsletterForm"')
        self.assertNotContains(resp, '<h4>Newsletter</h4>')

    def test_floating_whatsapp_uses_dedicated_whatsapp_number_when_configured(self):
        info = ContactInformation.get_solo()
        info.phone_number = '+91 7667034946'
        info.whatsapp_number = '+91 98765 00000'
        info.save()

        resp = self.client.get(reverse('courses'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'href="tel:+917667034946"')
        self.assertContains(resp, 'href="https://wa.me/919876500000"')

    def test_ajax_enquiry_submission_saves_contact_message(self):
        resp = self.client.post(
            reverse('submit_enquiry'),
            {
                'name': 'Aman Verma',
                'email': 'aman@example.com',
                'phone': '9876543210',
                'subject': 'Python Bootcamp',
                'message': 'Please share batch timings and fee details.',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data['success'])
        saved = ContactMessage.objects.get(email='aman@example.com')
        self.assertEqual(saved.subject, 'Python Bootcamp')
        self.assertEqual(saved.phone, '9876543210')

    def test_ajax_enquiry_submission_returns_errors_on_invalid_input(self):
        resp = self.client.post(
            reverse('submit_enquiry'),
            {
                'name': '',
                'email': 'invalid-email',
                'subject': '',
                'message': '',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(resp.status_code, 400)
        data = resp.json()
        self.assertFalse(data['success'])
        self.assertIn('name', data['errors'])
        self.assertIn('email', data['errors'])
        self.assertFalse(ContactMessage.objects.exists())

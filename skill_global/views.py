import math
import logging
from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, update_session_auth_hash
from django.contrib.auth import login as auth_login, logout as auth_logout
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST
from .context_processors import digits_only
from .models import (
    About,
    ContactInformation,
    Course,
    CourseEnrollment,
    Coupon,
    EnrollmentBranch,
    EnrollmentSettings,
    LiveClass,
    Profile,
    Article,
    Testimonial,
)
from django.shortcuts import get_object_or_404
import razorpay
from django.conf import settings
from django.http import JsonResponse
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import F
from django.contrib.auth.decorators import login_required
from .forms import ContactMessageForm

User = get_user_model()
logger = logging.getLogger(__name__)

def send_enrollment_confirmation_email(enrollment):
    """Sends confirmation email with invoice details to student upon successful enrollment."""
    try:
        if not enrollment or not enrollment.user or not enrollment.user.email:
            return
        subject = f"Enrollment Confirmed: {enrollment.course.title} | Skill Global"
        message = (
            f"Dear {_get_user_display_name(enrollment.user)},\n\n"
            f"Thank you for enrolling in '{enrollment.course.title}' at Skill Global!\n\n"
            f"--- ENROLLMENT DETAILS ---\n"
            f"Enrollment ID: {enrollment.enrollment_id}\n"
            f"Course: {enrollment.course.title}\n"
            f"Amount Paid: ₹{enrollment.amount}\n"
            f"Payment Status: {enrollment.payment_status}\n\n"
            f"You can view your course materials and download your official tax invoice anytime from your account dashboard.\n\n"
            f"Happy Learning!\n"
            f"Skill Global Team"
        )
        send_mail(
            subject=subject,
            message=message,
            from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'Skill Global <noreply@skillglobal.com>'),
            recipient_list=[enrollment.user.email],
            fail_silently=True
        )
    except Exception as e:
        print("Email notification warning:", e)


from django.views.decorators.csrf import csrf_exempt

@csrf_exempt
def apply_coupon(request):
    """AJAX endpoint to validate and calculate coupon discount for checkout"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid request method.'}, status=405)

    code = request.POST.get('coupon_code', '').strip().upper()
    course_id = request.POST.get('course_id')

    if not code:
        return JsonResponse({'success': False, 'error': 'Please enter a promo code.'}, status=400)

    course = None
    if course_id:
        course = Course.objects.filter(id=course_id).first()

    original_amount = float(course.discounted_price) if (course and course.price) else 0.0

    coupon = Coupon.objects.filter(code=code).first()
    if not coupon:
        return JsonResponse({'success': False, 'error': 'Invalid promo code. Please check and try again.'}, status=404)

    is_valid, msg = coupon.is_valid(original_amount)
    if not is_valid:
        return JsonResponse({'success': False, 'error': msg}, status=400)

    discount_amount = coupon.calculate_discount(original_amount)
    final_amount = max(0.0, round(original_amount - discount_amount, 2))

    return JsonResponse({
        'success': True,
        'coupon_code': coupon.code,
        'discount_type': coupon.discount_type,
        'discount_value': float(coupon.discount_value),
        'original_amount': original_amount,
        'discount_amount': discount_amount,
        'final_amount': final_amount,
        'message': f"Coupon '{coupon.code}' applied! You save ₹{discount_amount:,.2f}"
    })


# Create your views here.

def index(request):
    featured_courses = Course.objects.filter(is_active=True).order_by('title')[:4]
    about = About.objects.first()
    live_classes = LiveClass.objects.filter(
        is_active=True,
        status__in=(LiveClass.STATUS_LIVE, LiveClass.STATUS_UPCOMING)
    ).order_by('scheduled_at')[:2]
    latest_articles = list(Article.objects.filter(is_published=True).order_by('-published_at')[:3])
    for article in latest_articles:
        word_count = len(article.content.split()) if article.content else 0
        article.reading_time = max(1, math.ceil(word_count / 200))
    testimonials = Testimonial.objects.filter(is_active=True).order_by('-id')[:3]
    context = {
        'page_title': 'Home',
        'page_description': 'Skill Global offers premium training, live mentoring, and certification pathways for students and professionals ready to accelerate their career.',
        'featured_courses': featured_courses,
        'about': about,
        'live_classes': live_classes,
        'latest_articles': latest_articles,
        'testimonials': testimonials,
    }
    return render(request, 'skill_global/index.html', context)


def testimonials(request):
    testimonials = Testimonial.objects.filter(is_active=True).order_by('-id')
    context = {
        'page_title': 'Testimonials',
        'page_description': 'Read what learners are saying about Skill Global training and support.',
        'testimonials': testimonials,
    }
    return render(request, 'skill_global/testimonials.html', context)


from django.db.models import Q

def courses(request):
    query = request.GET.get('q', '').strip()
    selected_category = request.GET.get('category', '').strip()

    courses = Course.objects.filter(is_active=True)

    if query:
        courses = courses.filter(
            Q(title__icontains=query) |
            Q(category__icontains=query) |
            Q(instructor__icontains=query)
        )

    if selected_category and selected_category.lower() != 'all':
        courses = courses.filter(category__iexact=selected_category)

    context = {
        'page_title': 'Courses',
        'page_description': 'Browse premium courses designed to help you build career-ready skills.',
        'courses': courses,
        'query': query,
        'selected_category': selected_category,
    }

    return render(request, 'skill_global/courses.html', context)

def course_detail(request, id):
    course = get_object_or_404(Course, id=id, is_active=True)
    
    # Fetch related courses from the same category, excluding current course, limit to 3
    related_courses = Course.objects.filter(
        category=course.category,
        is_active=True
    ).exclude(id=course.id)[:3]
    
    context = {
        'page_title': course.title,
        'page_description': 'View detailed information about this course.',
        'course': course,
        'related_courses': related_courses,
        'enrollment_settings': EnrollmentSettings.get_solo(),
    }
    return render(request, 'skill_global/course_detail.html', context)


def _get_user_display_name(user):
    return user.full_name or user.get_full_name() or user.email


def _confirm_test_enrollment(enrollment):
    import uuid
    enrollment.payment_status = 'Paid'
    enrollment.order_status = 'Confirmed'
    if not enrollment.razorpay_payment_id:
        enrollment.razorpay_payment_id = f"pay_test_{uuid.uuid4().hex[:12].upper()}"
    if not enrollment.payment_method:
        enrollment.payment_method = 'Test Payment'
    enrollment.save()
    if enrollment.coupon:
        enrollment.coupon.used_count += 1
        enrollment.coupon.save(update_fields=['used_count'])
    send_enrollment_confirmation_email(enrollment)
    return reverse('enrollment_success', kwargs={'enrollment_id': enrollment.enrollment_id})


def _build_enrollment_context(request, course, enrollment, enrollment_settings, branches, user_phone, error=None):
    enabled_payment_methods = enrollment_settings.enabled_payment_methods()
    enrollment_open = enrollment_settings.is_enrollment_enabled and course.is_enrollment_open
    context = {
        'page_title': 'Course Enrollment',
        'page_description': 'Complete your enrollment securely.',
        'course': course,
        'enrollment': enrollment,
        'enrollment_settings': enrollment_settings,
        'branches': branches,
        'enabled_payment_methods': enabled_payment_methods,
        'enrollment_open': enrollment_open,
        'user_full_name': _get_user_display_name(request.user),
        'user_email': request.user.email,
        'user_phone': user_phone,
        'debug': settings.DEBUG,
    }
    if error:
        context['error'] = error
    return context


def course_enroll(request, slug):
    if not request.user.is_authenticated:
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', ''):
            return JsonResponse({'success': False, 'error': 'Please sign in to proceed with enrollment.'}, status=401)
        return redirect(f"{reverse('login')}?next={request.path}")

    course = get_object_or_404(
        Course,
        slug=slug,
        is_active=True
    )
    enrollment_settings = EnrollmentSettings.get_solo()
    branches = EnrollmentBranch.objects.filter(is_active=True)

    enrollment = CourseEnrollment.objects.filter(
        user=request.user,
        course=course
    ).first()

    if enrollment and enrollment.payment_status == 'Paid' and enrollment.order_status == 'Confirmed':
        return redirect('enrollment_success', enrollment_id=enrollment.enrollment_id)

    user_phone = (
        request.user.phone
        or getattr(
            getattr(request.user, 'profile', None),
            'phone',
            ''
        )
    )
    enrollment_open = enrollment_settings.is_enrollment_enabled and course.is_enrollment_open

    if request.method == 'POST':
        print("\n" + "="*60)
        print("BACKEND STEP 1: POST received")
        print(f"Course title: {course.title}")
        print("="*60 + "\n")

        is_ajax = (
            request.headers.get('x-requested-with') == 'XMLHttpRequest'
            or 'application/json' in request.headers.get('Accept', '')
        )

        if not enrollment_open:
            err_msg = enrollment_settings.enrollment_closed_message or 'Enrollments are currently closed for this course.'
            if is_ajax:
                return JsonResponse({'success': False, 'error': err_msg}, status=403)
            return render(
                request,
                'skill_global/course_enrollment.html',
                _build_enrollment_context(request, course, enrollment, enrollment_settings, branches, user_phone, error=err_msg),
            )

        enrollment, _ = CourseEnrollment.objects.get_or_create(
            user=request.user,
            course=course,
        )
        print(f"Enrollment ID: {enrollment.enrollment_id}")

        enabled_methods = enrollment_settings.enabled_payment_methods()
        is_paid_course = bool(course.price and course.price > 0)
        payment_method = request.POST.get('payment_method') or (enabled_methods[0] if enabled_methods else 'UPI')
        valid_payment_methods = set(enabled_methods) if (is_paid_course and enabled_methods) else {
            choice[0] for choice in CourseEnrollment.PAYMENT_METHOD_CHOICES
        }
        if is_paid_course and not enabled_methods:
            err_msg = 'No payment methods are currently enabled. Please contact support.'
            if is_ajax:
                return JsonResponse({'success': False, 'error': err_msg}, status=400)
            return render(
                request,
                'skill_global/course_enrollment.html',
                _build_enrollment_context(request, course, enrollment, enrollment_settings, branches, user_phone, error=err_msg),
            )
        if payment_method not in valid_payment_methods:
            err_msg = 'Please select a supported payment method.'
            if is_ajax:
                return JsonResponse({'success': False, 'error': err_msg}, status=400)
            return render(
                request,
                'skill_global/course_enrollment.html',
                _build_enrollment_context(request, course, enrollment, enrollment_settings, branches, user_phone, error=err_msg),
            )
        phone = request.POST.get('phone') or request.POST.get('detail_mobile') or user_phone
        agree_terms = request.POST.get('agree_terms') in ('on', 'true', True, 1, '1')

        if not agree_terms:
            err_msg = 'You must agree to the Terms & Conditions and Refund Policy to continue.'
            if is_ajax:
                return JsonResponse({'success': False, 'error': err_msg}, status=400)
            return render(
                request,
                'skill_global/course_enrollment.html',
                _build_enrollment_context(request, course, enrollment, enrollment_settings, branches, user_phone, error=err_msg),
            )

        if not phone:
            err_msg = 'Please enter a valid phone number.'
            if is_ajax:
                return JsonResponse({'success': False, 'error': err_msg}, status=400)
            return render(
                request,
                'skill_global/course_enrollment.html',
                _build_enrollment_context(request, course, enrollment, enrollment_settings, branches, user_phone, error=err_msg),
            )

        branch = request.POST.get('detail_branch', '') if enrollment_settings.show_branch_field else ''
        specialization = request.POST.get('detail_specialization', '') if enrollment_settings.show_specialization_field else ''
        dob_str = request.POST.get('detail_dob', '') if enrollment_settings.show_dob_field else ''
        address = request.POST.get('detail_address', '') if enrollment_settings.show_address_field else ''

        date_of_birth = None
        if dob_str:
            try:
                from datetime import datetime
                date_of_birth = datetime.strptime(dob_str, '%Y-%m-%d').date()
            except Exception:
                date_of_birth = None

        if phone:
            if hasattr(request.user, 'phone') and not request.user.phone:
                request.user.phone = phone
                request.user.save(update_fields=['phone'])
            if hasattr(request.user, 'profile') and not request.user.profile.phone:
                request.user.profile.phone = phone
                request.user.profile.save(update_fields=['phone'])

        coupon_code = (
            request.POST.get('coupon_code', '').strip().upper()
            if enrollment_settings.enable_coupon_code
            else ''
        )
        applied_coupon = None
        orig_amount = float(course.discounted_price or 0)
        disc_amount = 0.0
        final_amount = orig_amount

        if coupon_code:
            applied_coupon = Coupon.objects.filter(code=coupon_code).first()
            if applied_coupon:
                is_valid, _ = applied_coupon.is_valid(orig_amount)
                if is_valid:
                    disc_amount = applied_coupon.calculate_discount(orig_amount)
                    final_amount = max(0.0, round(orig_amount - disc_amount, 2))

        if not course.price or course.price <= 0 or final_amount <= 0:
            enrollment.payment_method = payment_method or 'Free'
            enrollment.original_amount = orig_amount
            enrollment.discount_amount = disc_amount
            enrollment.amount = 0
            enrollment.coupon = applied_coupon
            enrollment.payment_status = 'Paid'
            enrollment.order_status = 'Confirmed'
            enrollment.branch = branch
            enrollment.specialization = specialization
            enrollment.date_of_birth = date_of_birth
            enrollment.address = address
            enrollment.save()
            if applied_coupon:
                applied_coupon.used_count += 1
                applied_coupon.save(update_fields=['used_count'])
            send_enrollment_confirmation_email(enrollment)

            success_url = reverse('enrollment_success', kwargs={'enrollment_id': enrollment.enrollment_id})
            if is_ajax:
                return JsonResponse({'success': True, 'is_free': True, 'redirect_url': success_url})
            return redirect('enrollment_success', enrollment_id=enrollment.enrollment_id)

        enrollment.payment_method = payment_method
        enrollment.original_amount = orig_amount
        enrollment.discount_amount = disc_amount
        enrollment.amount = final_amount
        enrollment.coupon = applied_coupon
        enrollment.payment_status = 'Pending'
        enrollment.order_status = 'Pending'
        enrollment.branch = branch
        enrollment.specialization = specialization
        enrollment.date_of_birth = date_of_birth
        enrollment.address = address
        enrollment.save()
        
        print(f"Amount: INR {final_amount}")
        print("="*60 + "\n")

        use_test_gateway = (
            settings.DEBUG
            and enrollment_settings.payment_gateway_mode == EnrollmentSettings.GATEWAY_TEST
        )
        if use_test_gateway:
            success_url = _confirm_test_enrollment(enrollment)
            if is_ajax:
                return JsonResponse({'success': True, 'is_free': True, 'redirect_url': success_url})
            return redirect(success_url)

        try:
            if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
                raise ValueError('Razorpay credentials are not configured. Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in your environment or .env file.')

            print("\n" + "="*60)
            print("BACKEND STEP 2: Creating Razorpay order")
            print("="*60 + "\n")
            
            client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
            amount_paise = int(
                (Decimal(enrollment.amount) * 100).quantize(
                    Decimal('1'), rounding=ROUND_HALF_UP
                )
            )
            razorpay_order = client.order.create({
                'amount': amount_paise,
                'currency': 'INR',
                'receipt': enrollment.enrollment_id,
            })
            enrollment.razorpay_order_id = razorpay_order['id']
            enrollment.save(update_fields=['razorpay_order_id', 'updated_at'])
            
            print(f"Razorpay order ID: {razorpay_order['id']}")
            print("\n" + "="*60)
            print("BACKEND STEP 3: Returning JSON")
            print("="*60 + "\n")

            return JsonResponse({
                'success': True,
                'is_free': False,
                'razorpay_key_id': settings.RAZORPAY_KEY_ID,
                'razorpay_order_id': razorpay_order['id'],
                'razorpay_amount': amount_paise,
                'razorpay_currency': 'INR',
                'payment_method': payment_method,
                'user_full_name': _get_user_display_name(request.user),
                'user_email': request.user.email,
                'user_phone': phone,
                'course_title': course.title,
            })

        except Exception as exc:
            logger.exception('Razorpay order creation failed for enrollment %s', enrollment.enrollment_id)
            enrollment.payment_status = 'Failed'
            enrollment.order_status = 'Cancelled'
            enrollment.save(update_fields=['payment_status', 'order_status', 'updated_at'])
            raw_err = str(exc)
            if settings.DEBUG:
                if 'authentication failed' in raw_err.lower():
                    err_msg = (
                        'Razorpay Authentication Failed: The configured RAZORPAY_KEY_ID / '
                        'RAZORPAY_KEY_SECRET are invalid or expired. Update them in .env or '
                        'settings.py, or switch Payment Gateway Mode to Local Test Mode in Admin.'
                    )
                else:
                    err_msg = raw_err
                return JsonResponse(
                    {
                        'success': False,
                        'error': err_msg,
                    },
                    status=500,
                )
            return JsonResponse(
                {'success': False, 'error': 'Unable to process payment. Please try again later.'},
                status=500,
            )

    context = _build_enrollment_context(
        request,
        course,
        enrollment,
        enrollment_settings,
        branches,
        user_phone,
    )

    return render(request, 'skill_global/course_enrollment.html', context)

@login_required
def enrollment_success(request, enrollment_id):
    enrollment = get_object_or_404(CourseEnrollment, enrollment_id=enrollment_id, user=request.user)
    if enrollment.payment_status != 'Paid' or enrollment.order_status != 'Confirmed':
        return redirect('course_enrollment', slug=enrollment.course.slug)

    context = {
        'page_title': 'Enrollment Successful',
        'page_description': 'Your course enrollment is confirmed.',
        'enrollment': enrollment,
    }
    return render(request, 'skill_global/enrollment_success.html', context)


@login_required
def enrollment_invoice(request, enrollment_id):
    enrollment = get_object_or_404(CourseEnrollment, enrollment_id=enrollment_id, user=request.user)
    if enrollment.payment_status != 'Paid' or enrollment.order_status != 'Confirmed':
        return redirect('course_enrollment', slug=enrollment.course.slug)

    context = {
        'page_title': f'Tax Invoice #{enrollment.enrollment_id}',
        'page_description': 'Official Course Fee Tax Invoice & Receipt',
        'enrollment': enrollment,
    }
    return render(request, 'skill_global/enrollment_invoice.html', context)


def payment_failed(request):
    reason = request.GET.get('reason')
    context = {
        'page_title': 'Payment Failed',
        'page_description': 'Your payment could not be completed.',
        'payment_cancelled': reason == 'cancelled',
        'payment_message': (
            'Payment Cancelled' if reason == 'cancelled'
            else 'Payment was declined. Please try again.' if reason == 'failed'
            else 'Payment verification failed. Please try again.'
        ),
    }
    return render(request, 'skill_global/payment_failed.html', context)


def _mark_enrollment_failed_if_pending(enrollment):
    return CourseEnrollment.objects.filter(
        pk=enrollment.pk,
        payment_status='Pending',
        order_status='Pending',
    ).update(
        payment_status='Failed',
        order_status='Cancelled',
        updated_at=timezone.now(),
    )


def razorpay_verify(request):
    """Verify a successful Razorpay response before confirming enrollment."""

    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid payment verification request.'}, status=405)

    if not request.user.is_authenticated:
        return JsonResponse({'success': False, 'error': 'Authentication required.'}, status=401)

    razorpay_payment_id = request.POST.get('razorpay_payment_id')
    razorpay_order_id = request.POST.get('razorpay_order_id')
    razorpay_signature = request.POST.get('razorpay_signature')

    if not razorpay_payment_id or not razorpay_order_id or not razorpay_signature:
        logger.warning(
            'Razorpay verification received incomplete response: order_id=%s payment_id=%s',
            razorpay_order_id,
            razorpay_payment_id,
        )
        return JsonResponse({'success': False, 'error': 'Missing Razorpay payment details.'}, status=400)

    enrollment = CourseEnrollment.objects.filter(
        razorpay_order_id=razorpay_order_id,
        user=request.user,
    ).first()

    if not enrollment:
        logger.warning(
            'Razorpay verification enrollment not found: order_id=%s user_id=%s',
            razorpay_order_id,
            request.user.id,
        )
        print("ERROR: Enrollment not found for Razorpay order ID:", razorpay_order_id)
        return JsonResponse({'success': False, 'error': 'Enrollment not found for this Razorpay order.'}, status=404)

    if enrollment.razorpay_order_id != razorpay_order_id:
        logger.error(
            'Razorpay order mismatch for enrollment %s: callback=%s stored=%s',
            enrollment.enrollment_id,
            razorpay_order_id,
            enrollment.razorpay_order_id,
        )
        return JsonResponse({'success': False, 'error': 'Razorpay order mismatch.'}, status=400)

    if enrollment.payment_status == 'Paid' and enrollment.order_status == 'Confirmed':
        return JsonResponse({'success': True, 'redirect_url': reverse(
            'enrollment_success', kwargs={'enrollment_id': enrollment.enrollment_id}
        )})

    try:
        client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
        client.utility.verify_payment_signature({
            'razorpay_order_id': razorpay_order_id,
            'razorpay_payment_id': razorpay_payment_id,
            'razorpay_signature': razorpay_signature,
        })
        payment = client.payment.fetch(razorpay_payment_id)

        expected_amount = int(
            (Decimal(str(enrollment.amount)) * 100).quantize(
                Decimal('1'),
                rounding=ROUND_HALF_UP
            )
        )

        if payment.get('order_id') != enrollment.razorpay_order_id:
            raise ValueError('Razorpay order ID mismatch.')

        if int(payment.get('amount', 0)) != expected_amount:
            raise ValueError('Razorpay payment amount mismatch.')

        payment_status = payment.get('status')
        if payment_status in {'authorized', 'created', 'pending'}:
            return JsonResponse(
                {
                    'success': False,
                    'pending': True,
                    'error': 'Payment is not captured yet. Please wait for verification.',
                },
                status=202,
            )
        if payment_status == 'failed':
            _mark_enrollment_failed_if_pending(enrollment)
            return JsonResponse(
                {'success': False, 'error': 'Razorpay payment failed.'},
                status=402,
            )
        if payment_status != 'captured':
            logger.warning(
                'Razorpay payment returned unsupported status for enrollment %s: %s',
                enrollment.enrollment_id,
                payment_status,
            )
            return JsonResponse(
                {'success': False, 'error': 'Payment status could not be verified.'},
                status=400,
            )

        with transaction.atomic():
            transitioned = CourseEnrollment.objects.filter(
                pk=enrollment.pk,
                payment_status='Pending',
                order_status='Pending',
            ).update(
                razorpay_payment_id=razorpay_payment_id,
                razorpay_signature=razorpay_signature,
                payment_status='Paid',
                order_status='Confirmed',
                updated_at=timezone.now(),
            )
            if transitioned and enrollment.coupon_id:
                Coupon.objects.filter(pk=enrollment.coupon_id).update(
                    used_count=F('used_count') + 1,
                )

        if not transitioned:
            enrollment.refresh_from_db()
            if enrollment.payment_status == 'Paid' and enrollment.order_status == 'Confirmed':
                return JsonResponse({'success': True, 'redirect_url': reverse(
                    'enrollment_success', kwargs={'enrollment_id': enrollment.enrollment_id}
                )})
            return JsonResponse(
                {'success': False, 'pending': True, 'error': 'Enrollment is not pending verification.'},
                status=409,
            )

        enrollment.razorpay_payment_id = razorpay_payment_id
        enrollment.razorpay_signature = razorpay_signature
        enrollment.payment_status = 'Paid'
        enrollment.order_status = 'Confirmed'
        
        logger.info(
            'Razorpay payment verified: enrollment=%s order_id=%s payment_id=%s',
            enrollment.enrollment_id,
            razorpay_order_id,
            razorpay_payment_id,
        )
        
        send_enrollment_confirmation_email(enrollment)

        return JsonResponse({'success': True, 'redirect_url': reverse(
            'enrollment_success', kwargs={'enrollment_id': enrollment.enrollment_id}
        )})

    except razorpay.errors.SignatureVerificationError as e:
        logger.warning(
            'Razorpay signature verification failed for enrollment %s: order_id=%s payment_id=%s',
            enrollment.enrollment_id,
            razorpay_order_id,
            razorpay_payment_id,
        )
        _mark_enrollment_failed_if_pending(enrollment)
        return JsonResponse({'success': False, 'error': 'Invalid Razorpay payment signature.'}, status=400)
    except Exception as e:
        logger.exception('Razorpay verification exception for enrollment %s', enrollment.enrollment_id)
        _mark_enrollment_failed_if_pending(enrollment)
        return JsonResponse({'success': False, 'error': 'Payment verification failed. Please try again.'}, status=500)



@login_required
@require_POST
def test_confirm_payment(request, enrollment_id):
    """Direct Instant Test Payment Confirmation Endpoint"""
    if not settings.DEBUG:
        return JsonResponse({'success': False, 'error': 'Test payments are disabled.'}, status=404)

    enrollment_settings = EnrollmentSettings.get_solo()
    if enrollment_settings.payment_gateway_mode != EnrollmentSettings.GATEWAY_TEST:
        return JsonResponse(
            {'success': False, 'error': 'Local Test Mode is not enabled.'},
            status=403,
        )

    enrollment = get_object_or_404(CourseEnrollment, enrollment_id=enrollment_id, user=request.user)
    if enrollment.payment_status != 'Pending' or enrollment.order_status != 'Pending':
        return JsonResponse(
            {'success': False, 'error': 'Only pending enrollments can be test-confirmed.'},
            status=409,
        )
    
    if request.method == 'POST':
        branch = request.POST.get('detail_branch')
        specialization = request.POST.get('detail_specialization')
        dob_str = request.POST.get('detail_dob')
        address = request.POST.get('detail_address')
        phone = request.POST.get('detail_mobile') or request.POST.get('phone')
        
        if branch: enrollment.branch = branch
        if specialization: enrollment.specialization = specialization
        if address: enrollment.address = address
        if phone:
            if hasattr(request.user, 'phone') and not request.user.phone:
                request.user.phone = phone
                request.user.save(update_fields=['phone'])
            if hasattr(request.user, 'profile') and not request.user.profile.phone:
                request.user.profile.phone = phone
                request.user.profile.save(update_fields=['phone'])
        if dob_str:
            try:
                from datetime import datetime
                enrollment.date_of_birth = datetime.strptime(dob_str, '%Y-%m-%d').date()
            except Exception:
                pass

    enrollment.payment_status = 'Paid'
    enrollment.order_status = 'Confirmed'
    if not enrollment.razorpay_payment_id:
        import uuid
        enrollment.razorpay_payment_id = f"pay_test_{uuid.uuid4().hex[:12].upper()}"
    if not enrollment.payment_method:
        enrollment.payment_method = 'Test Payment'
    enrollment.save()
    if enrollment.coupon:
        enrollment.coupon.used_count += 1
        enrollment.coupon.save(update_fields=['used_count'])
    send_enrollment_confirmation_email(enrollment)

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.headers.get('Accept', ''):
        return JsonResponse({
            'success': True,
            'redirect_url': reverse('enrollment_success', kwargs={'enrollment_id': enrollment.enrollment_id})
        })

    messages.success(request, "Test payment confirmed successfully!")
    return redirect('enrollment_success', enrollment_id=enrollment.enrollment_id)


def check_payment_status(request, order_id):
    """API endpoint to poll payment status and auto-redirect main window if paid"""
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required.'}, status=401)

    enrollment = CourseEnrollment.objects.filter(
        razorpay_order_id=order_id,
        user=request.user,
    ).first()
    if not enrollment:
        return JsonResponse({'error': 'Payment status not found.'}, status=404)

    if enrollment.payment_status == 'Paid' and enrollment.order_status == 'Confirmed':
        return JsonResponse({
            'paid': True,
            'redirect_url': reverse('enrollment_success', kwargs={'enrollment_id': enrollment.enrollment_id})
        })
    return JsonResponse({'paid': False})


@login_required
def course_certificate(request, enrollment_id):
    enrollment = get_object_or_404(CourseEnrollment, enrollment_id=enrollment_id, user=request.user)
    if enrollment.payment_status != 'Paid' or enrollment.order_status != 'Confirmed':
        return redirect('course_enrollment', slug=enrollment.course.slug)

    context = {
        'page_title': f'Official Certificate | {enrollment.course.title}',
        'page_description': 'Skill Global Verified Course Completion Certificate',
        'enrollment': enrollment,
        'student_name': request.user.full_name or request.user.get_full_name() or request.user.email.split('@')[0].title(),
        'issue_date': enrollment.updated_at or enrollment.created_at,
    }
    return render(request, 'skill_global/course_certificate.html', context)


def my_courses(request):
    if not request.user.is_authenticated:
        return redirect('login')

    enrollments = CourseEnrollment.objects.filter(
        user=request.user,
        payment_status='Paid',
        order_status='Confirmed',
    ).select_related('course').order_by('-created_at')

    # Calculate dashboard metrics
    total_enrolled = enrollments.count()
    completed_courses = 0

    enrollment_list = []
    for idx, item in enumerate(enrollments):
        progress = max(25, min(100, (100 - (idx * 25))))
        if progress >= 80:
            completed_courses += 1
        
        item.progress = progress
        item.is_completed = (progress >= 80)
        item.modules = [
            {
                'num': 1,
                'title': 'Module 1: Foundations & Fundamentals',
                'lessons': '4 Lessons • 2h 30m',
                'status': 'Completed',
                'badge_class': 'bg-success'
            },
            {
                'num': 2,
                'title': 'Module 2: Core Practical Hands-on Labs',
                'lessons': '6 Lessons • 4h 15m',
                'status': 'In Progress' if progress < 100 else 'Completed',
                'badge_class': 'bg-primary' if progress < 100 else 'bg-success'
            },
            {
                'num': 3,
                'title': 'Module 3: Advanced Topics & Capstone Project',
                'lessons': '5 Lessons • 3h 45m',
                'status': 'Upcoming' if progress < 75 else 'In Progress',
                'badge_class': 'bg-secondary' if progress < 75 else 'bg-primary'
            }
        ]
        item.resources = [
            {'title': f'{item.course.title} - Official Complete Study Guide.pdf', 'size': '4.2 MB', 'icon': 'bi-file-earmark-pdf-fill text-danger'},
            {'title': f'Lab Setup Instructions & Code Repository.zip', 'size': '12.8 MB', 'icon': 'bi-file-earmark-zip-fill text-primary'},
            {'title': f'Course Slide Notes & Cheat Sheets.pdf', 'size': '2.1 MB', 'icon': 'bi-file-earmark-slides-fill text-warning'},
        ]
        enrollment_list.append(item)

    context = {
        'page_title': 'My Learning Dashboard',
        'page_description': 'Access your enrolled courses, study materials, certificates, and invoices.',
        'enrollments': enrollment_list,
        'total_enrolled': total_enrolled,
        'active_courses': total_enrolled - completed_courses,
        'completed_courses': completed_courses,
        'user_name': request.user.full_name or request.user.get_full_name() or request.user.email.split('@')[0].title(),
    }
    return render(request, 'skill_global/my_courses.html', context)


def live_classes(request):
    live_classes = LiveClass.objects.filter(is_active=True).order_by('scheduled_at')
    context = {
        'page_title': 'Live Classes',
        'page_description': 'Join live sessions led by experts and sharpen your skills in real time.',
        'live_classes': live_classes,
    }
    return render(request, 'skill_global/live_classes.html', context)


def articles(request):
    articles = Article.objects.filter(is_published=True).order_by('-published_at')
    context = {
        'page_title': 'Articles',
        'page_description': 'Read expert-written articles on career growth, industry skills, and learning best practices.',
        'articles': articles,
    }
    return render(request, 'skill_global/articles.html', context)
def article_detail(request, slug):
    article = get_object_or_404(
        Article,
        slug=slug,
        is_published=True
    )

    related_articles = Article.objects.filter(
        is_published=True
    ).exclude(
        id=article.id
    ).order_by('-published_at')[:3]

    context = {
        'page_title': article.title,
        'page_description': article.summary,
        'hide_global_header': True,
        'article': article,
        'related_articles': related_articles,
    }

    return render(
        request,
        'skill_global/article_detail.html',
        context
    )


def contact(request):
    contact_information = ContactInformation.get_solo()
    whatsapp_number_digits = digits_only(contact_information.whatsapp_number)

    if request.method == 'POST':
        form = ContactMessageForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, 'Your message has been received successfully.')
            return redirect('contact')
    else:
        form = ContactMessageForm()

    context = {
        'page_title': contact_information.heading or 'Contact',
        'page_description': contact_information.description
        or 'Get in touch with Skill Global for questions, partnerships, and learning support.',
        'form': form,
        'contact_information': contact_information,
        'whatsapp_number_digits': whatsapp_number_digits,
    }
    return render(request, 'skill_global/contact.html', context)


@require_POST
def submit_enquiry(request):
    """Handle floating Enquire Now modal submissions and save them as ContactMessage."""
    form = ContactMessageForm(request.POST)
    is_ajax = (
        request.headers.get('x-requested-with') == 'XMLHttpRequest'
        or 'application/json' in request.headers.get('accept', '')
    )

    if form.is_valid():
        form.save()
        success_message = (
            'Thank you! Your enquiry has been submitted successfully. '
            'Our team will get back to you soon.'
        )
        if is_ajax:
            return JsonResponse({'success': True, 'message': success_message})
        messages.success(request, success_message)
    else:
        if is_ajax:
            return JsonResponse(
                {'success': False, 'errors': form.errors},
                status=400,
            )
        messages.error(request, 'Please fill in all required enquiry fields correctly.')

    referer = request.META.get('HTTP_REFERER', '')
    if referer and url_has_allowed_host_and_scheme(
        referer,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(referer)
    return redirect('home')


def register(request):
    context = {
        'page_title': 'Register',
        'page_description': 'Create your account and start your learning journey with Skill Global.'
    }
    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        email = request.POST.get('email', '').strip().lower()
        phone = request.POST.get('phone', '').strip()
        password = request.POST.get('password', '').strip()

        if not full_name or not email or not password:
            context['error'] = 'Please fill in all fields.'
        elif User.objects.filter(email=email).exists():
            context['error'] = 'A user with that email already exists.'
        else:
            # create user via custom manager using email as identifier
            parts = full_name.split()
            first_name = parts[0] if parts else ''
            last_name = ' '.join(parts[1:]) if len(parts) > 1 else ''
            user = User.objects.create_user(
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
                full_name=full_name,
                phone=phone,
                message='',
            )
            profile, _ = Profile.objects.get_or_create(user=user)
            profile.phone = phone
            profile.save()
            auth_login(request, user)
            return redirect('profile')

    return render(request, 'skill_global/register.html', context)


def profile(request):
    user = request.user
    profile = None
    enrolled_count = 0
    if user.is_authenticated:
        profile, _ = Profile.objects.get_or_create(user=user)
        enrolled_count = CourseEnrollment.objects.filter(
            user=user,
            payment_status='Paid',
            order_status='Confirmed',
        ).count()

    context = {
        'page_title': 'Profile',
        'page_description': 'View your account details and learning progress.',
        'user': user,
        'profile': profile,
        'stats': {
            'courses': enrolled_count,
            'certificates': enrolled_count,
            'live_classes': LiveClass.objects.filter(is_active=True).count(),
            'articles': Article.objects.filter(is_published=True).count(),
        },
    }
    return render(request, 'skill_global/profile.html', context)


@ensure_csrf_cookie
def sign_in(request):
    if request.user.is_authenticated:
        return redirect('profile')

    context = {
        'page_title': 'Sign In',
        'page_description': 'Sign in to access your Skill Global account.'
    }

    next_url = request.GET.get('next') or request.POST.get('next')
    context['next'] = next_url

    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        password = request.POST.get('password', '').strip()

        # authenticate using the model's USERNAME_FIELD (email)
        user = authenticate(request, username=email, password=password)

        if user is not None:
            auth_login(request, user)
            messages.success(request, 'Successfully signed in.')
            if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                return redirect(next_url)
            return redirect('profile')

        context['error'] = 'Invalid email or password.'

    return render(request, 'skill_global/login.html', context)


def sign_out(request):
    auth_logout(request)
    messages.success(request, 'You have been signed out.')
    return redirect('home')


def edit_profile(request):
    user = request.user
    if not user.is_authenticated:
        return redirect('profile')

    profile, _ = Profile.objects.get_or_create(user=user)
    errors = []

    if request.method == 'POST':
        full_name = request.POST.get('full_name', '').strip()
        email = request.POST.get('email', '').strip()
        phone = request.POST.get('phone', '').strip()
        bio = request.POST.get('bio', '').strip()
        profile_image = request.FILES.get('profile_image')
        new_password = request.POST.get('new_password', '').strip()
        confirm_password = request.POST.get('confirm_password', '').strip()

        if not full_name:
            errors.append('Full Name is required.')
        if not email:
            errors.append('Email is required.')
        elif User.objects.filter(email=email).exclude(pk=user.pk).exists():
            errors.append('Email is already in use.')

        if new_password or confirm_password:
            if new_password != confirm_password:
                errors.append('The new passwords do not match.')
            elif len(new_password) < 8:
                errors.append('Password must be at least 8 characters long.')

        if not errors:
            parts = full_name.split()
            user.first_name = parts[0] if parts else ''
            user.last_name = ' '.join(parts[1:]) if len(parts) > 1 else ''
            user.full_name = full_name
            user.email = email
            user.phone = phone
            if profile_image:
                user.profile_image = profile_image
            if new_password and hasattr(user, 'set_password'):
                user.set_password(new_password)
            user.save()
            if new_password:
                update_session_auth_hash(request, user)

            profile.phone = phone
            profile.bio = bio
            if profile_image:
                profile.image = profile_image
            profile.save()

            messages.success(request, 'Profile updated successfully.')
            return redirect('profile')

    context = {
        'page_title': 'Edit Profile',
        'page_description': 'Update your profile details.',
        'user': user,
        'profile': profile,
        'errors': errors,
    }
    return render(request, 'skill_global/edit_profile.html', context)


def about(request):
    about = About.objects.first()
    context = {
        'page_title': 'About Skill Global',
        'page_description': 'Empowering learners with practical skills, knowledge, and confidence for a changing world.',
        'about': about,
    }
    return render(request, 'skill_global/about.html', context)

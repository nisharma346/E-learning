import uuid

from decimal import Decimal
from django.conf import settings
from django.core.validators import MinValueValidator, MaxValueValidator
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth.models import AbstractUser
from django.contrib.auth.base_user import BaseUserManager
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _
from django.utils import timezone

# Create your models here.


class CustomUserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError('The given email must be set')
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', False)
        extra_fields.setdefault('is_superuser', False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)

        if extra_fields.get('is_staff') is not True:
            raise ValueError('Superuser must have is_staff=True.')
        if extra_fields.get('is_superuser') is not True:
            raise ValueError('Superuser must have is_superuser=True.')

        return self._create_user(email, password, **extra_fields)


class CustomUser(AbstractUser):
    username = models.CharField(max_length=150, unique=True, blank=True, null=True)
    email = models.EmailField(_('email address'), unique=True)
    full_name = models.CharField(max_length=255, blank=True)
    phone = models.CharField(max_length=20, blank=True, null=True)
    bio = models.TextField(blank=True)
    profile_image = models.ImageField(upload_to='profiles/', blank=True, null=True)
    message = models.TextField(blank=True, default='')

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []

    objects = CustomUserManager()

    def __str__(self):
        return self.email or (self.username or '')


class Profile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    phone = models.CharField(max_length=20, blank=True)
    bio = models.TextField(blank=True)
    image = models.ImageField(upload_to='profiles/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return getattr(self.user, 'get_full_name', lambda: str(self.user))() or str(self.user)


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def create_user_profile(sender, instance, created, raw=False, using=None, **kwargs):
    if raw:
        return
    if created:
        # create a profile if one doesn't exist; keep safe for migrating users
        Profile.objects.using(using).get_or_create(user=instance)


class About(models.Model):
    title = models.CharField(max_length=200)
    subtitle = models.CharField(max_length=255, blank=True)
    description = models.TextField()
    mission = models.TextField(blank=True)
    vision = models.TextField(blank=True)
    image = models.ImageField(upload_to='about/', blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'About'
        verbose_name_plural = 'About Entries'

    def __str__(self):
        return self.title


class ContactInformation(models.Model):
    heading = models.CharField(max_length=200, default='Contact')
    description = models.TextField(blank=True)
    email = models.EmailField(blank=True)
    phone_number = models.CharField(max_length=30, blank=True)
    whatsapp_number = models.CharField(max_length=30, blank=True)
    office_address = models.TextField(blank=True)
    office_hours = models.TextField(blank=True)
    google_maps_embed_url = models.URLField(
        blank=True,
        max_length=1000,
        help_text='Paste the Google Maps embed URL from the map iframe code.',
    )
    facebook_url = models.URLField(blank=True)
    instagram_url = models.URLField(blank=True)
    linkedin_url = models.URLField(blank=True)

    class Meta:
        verbose_name = 'Contact Information'
        verbose_name_plural = 'Contact Information'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        return cls.objects.filter(pk=1).first() or cls()

    def __str__(self):
        return self.heading or 'Contact Information'


class Course(models.Model):
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=255, unique=True, blank=True, null=True)
    category = models.CharField(max_length=100, blank=True)
    short_description = models.CharField(max_length=255, blank=True)
    description = models.TextField(blank=True)
    instructor = models.CharField(max_length=150, blank=True)
    duration = models.CharField(max_length=80, blank=True)
    level = models.CharField(max_length=80, blank=True)
    price = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    discount_percentage = models.PositiveIntegerField(
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)]
    )
    image = models.ImageField(upload_to='courses/', blank=True, null=True)
    is_active = models.BooleanField(default=True)
    is_enrollment_open = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Course'
        verbose_name_plural = 'Courses'
        ordering = ['title']

    def save(self, *args, **kwargs):
        if not self.slug and self.title:
            base_slug = slugify(self.title)
            slug = base_slug
            counter = 1
            while Course.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug
        super().save(*args, **kwargs)

    @property
    def discount_amount(self):
        if not self.price or not self.discount_percentage:
            return Decimal('0.00')
        amount = (self.price * Decimal(self.discount_percentage)) / Decimal('100')
        return amount.quantize(Decimal('0.01'))

    @property
    def discounted_price(self):
        if not self.price:
            return Decimal('0.00')
        if not self.discount_percentage:
            return self.price
        discount = self.discount_amount
        return max(Decimal('0.00'), self.price - discount)

    def __str__(self):
        return self.title


class Coupon(models.Model):
    DISCOUNT_PERCENTAGE = 'Percentage'
    DISCOUNT_FIXED = 'Fixed'

    DISCOUNT_TYPE_CHOICES = [
        (DISCOUNT_PERCENTAGE, 'Percentage Off (%)'),
        (DISCOUNT_FIXED, 'Fixed Amount Off (₹)'),
    ]

    code = models.CharField(max_length=50, unique=True)
    discount_type = models.CharField(max_length=20, choices=DISCOUNT_TYPE_CHOICES, default=DISCOUNT_PERCENTAGE)
    discount_value = models.DecimalField(max_digits=10, decimal_places=2)
    min_purchase_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    valid_from = models.DateTimeField(blank=True, null=True)
    valid_to = models.DateTimeField(blank=True, null=True)
    active = models.BooleanField(default=True)
    max_uses = models.PositiveIntegerField(default=100)
    used_count = models.PositiveIntegerField(default=0, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Coupon'
        verbose_name_plural = 'Coupons'
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.code:
            self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

    def is_valid(self, amount=0):
        now = timezone.now()
        if not self.active:
            return False, "This coupon code is inactive."
        if self.valid_from and now < self.valid_from:
            return False, "This coupon is not active yet."
        if self.valid_to and now > self.valid_to:
            return False, "This coupon code has expired."
        if self.max_uses and self.used_count >= self.max_uses:
            return False, "This coupon usage limit has been reached."
        if amount > 0 and amount < self.min_purchase_amount:
            return False, f"Minimum purchase amount of ₹{self.min_purchase_amount} required to apply this coupon."
        return True, "Coupon is valid."

    def calculate_discount(self, original_amount):
        original = float(original_amount or 0)
        if self.discount_type == self.DISCOUNT_PERCENTAGE:
            discount = (original * float(self.discount_value)) / 100.0
        else:
            discount = float(self.discount_value)
        discount = min(discount, original)
        return round(discount, 2)

    def __str__(self):
        return f"{self.code} ({self.get_discount_type_display()}: {self.discount_value})"


class CourseEnrollment(models.Model):
    PAYMENT_METHOD_CHOICES = [
        ('UPI', 'UPI'),
        ('Card', 'Card'),
        ('Net Banking', 'Net Banking'),
    ]

    PAYMENT_STATUS_CHOICES = [
        ('Pending', 'Pending'),
        ('Paid', 'Paid'),
        ('Failed', 'Failed'),
    ]

    ORDER_STATUS_CHOICES = [
        ('Pending', 'Pending'),
        ('Confirmed', 'Confirmed'),
        ('Cancelled', 'Cancelled'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='course_enrollments')
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='enrollments')
    enrollment_id = models.CharField(max_length=36, unique=True, editable=False)
    original_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    amount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    coupon = models.ForeignKey(Coupon, on_delete=models.SET_NULL, blank=True, null=True, related_name='enrollments')
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, blank=True)
    payment_status = models.CharField(max_length=20, choices=PAYMENT_STATUS_CHOICES, default='Pending')
    order_status = models.CharField(max_length=20, choices=ORDER_STATUS_CHOICES, default='Pending')
    razorpay_order_id = models.CharField(max_length=100, blank=True, null=True)
    razorpay_payment_id = models.CharField(max_length=100, blank=True, null=True)
    razorpay_signature = models.CharField(max_length=255, blank=True, null=True)
    
    # Additional user details
    branch = models.CharField(max_length=100, blank=True, null=True)
    specialization = models.CharField(max_length=200, blank=True, null=True)
    date_of_birth = models.DateField(blank=True, null=True)
    address = models.TextField(blank=True, null=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Course Enrollment'
        verbose_name_plural = 'Course Enrollments'
        unique_together = ('user', 'course')
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.enrollment_id:
            self.enrollment_id = str(uuid.uuid4()).replace('-', '').upper()[:20]
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.enrollment_id} - {self.user.email} - {self.course.title}"


class EnrollmentBranch(models.Model):
    name = models.CharField(max_length=120, unique=True)
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Enrollment Branch'
        verbose_name_plural = 'Enrollment Branches'
        ordering = ['display_order', 'name']

    def __str__(self):
        return self.name


class EnrollmentSettings(models.Model):
    GATEWAY_RAZORPAY = 'razorpay'
    GATEWAY_TEST = 'test'
    PAYMENT_GATEWAY_MODE_CHOICES = [
        (GATEWAY_RAZORPAY, 'Razorpay Checkout (Requires Valid Keys)'),
        (GATEWAY_TEST, 'Local Test Mode (Instant Confirm when DEBUG=True)'),
    ]

    is_enrollment_enabled = models.BooleanField(
        default=True,
        help_text='Uncheck to temporarily pause all course enrollments across the site.',
    )
    payment_gateway_mode = models.CharField(
        max_length=20,
        choices=PAYMENT_GATEWAY_MODE_CHOICES,
        default=GATEWAY_RAZORPAY,
        help_text='Use "Local Test Mode" during local development if Razorpay API keys are not configured yet.',
    )
    enrollment_closed_message = models.TextField(
        default='Course enrollments are currently paused. Please check back soon or contact our support team.',
    )
    summary_heading = models.CharField(max_length=120, default='Course Summary')
    primary_badge = models.CharField(max_length=80, default='Secure Enrollment')
    secondary_badge = models.CharField(max_length=80, default='Razorpay Verified')
    heading_prefix = models.CharField(
        max_length=80,
        default='Enroll in',
        help_text='Text displayed before the course title (e.g. "Enroll in").',
    )
    subtitle = models.TextField(
        default='Complete your student details below and proceed to secure payment.',
    )
    student_details_heading = models.CharField(max_length=120, default='Student Details')

    show_branch_field = models.BooleanField(default=True)
    show_specialization_field = models.BooleanField(default=True)
    specialization_placeholder = models.CharField(
        max_length=150,
        default='e.g. AI / Web Dev / Data Science',
    )
    show_dob_field = models.BooleanField(default=True)
    show_address_field = models.BooleanField(default=True)
    address_placeholder = models.CharField(
        max_length=200,
        default='Enter house no, street, city, state and pincode',
    )

    enable_coupon_code = models.BooleanField(default=True)
    coupon_label = models.CharField(max_length=120, default='Apply Promo / Coupon Code')
    coupon_placeholder = models.CharField(max_length=120, default='e.g. WELCOME10, SAVE500')

    enable_upi = models.BooleanField(default=True, verbose_name='Enable UPI Payment')
    enable_card = models.BooleanField(default=True, verbose_name='Enable Card Payment')
    enable_net_banking = models.BooleanField(default=True, verbose_name='Enable Net Banking')

    terms_url = models.CharField(
        max_length=255,
        blank=True,
        default='#',
        help_text='URL for Terms & Conditions page (leave "#" to show the Terms text popup below).',
    )
    refund_policy_url = models.CharField(
        max_length=255,
        blank=True,
        default='#',
        help_text='URL for Refund Policy page (leave "#" to show the Terms text popup below).',
    )
    terms_text = models.TextField(
        blank=True,
        default='By enrolling in a Skill Global course, you agree to abide by our learning code of conduct. Course fees are subject to our 7-day refund policy where applicable.',
        help_text='Shown in a popup modal when Terms & Conditions or Refund Policy link is set to "#".',
    )

    paid_button_text = models.CharField(max_length=100, default='Proceed to Payment')
    free_button_text = models.CharField(max_length=100, default='Enroll Now (Free)')
    show_razorpay_test_instructions = models.BooleanField(
        default=True,
        help_text='Show Razorpay test card instructions when Django DEBUG mode is active.',
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Enrollment Settings'
        verbose_name_plural = 'Enrollment Settings'

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        return cls.objects.filter(pk=1).first() or cls()

    def enabled_payment_methods(self):
        methods = []
        if self.enable_upi:
            methods.append('UPI')
        if self.enable_card:
            methods.append('Card')
        if self.enable_net_banking:
            methods.append('Net Banking')
        return methods

    def __str__(self):
        return 'Course Enrollment Page Settings'


class LiveClass(models.Model):
    PROGRAMMING = 'Programming'
    DATA_SCIENCE = 'Data Science'
    AI = 'Artificial Intelligence'
    DIGITAL_MARKETING = 'Digital Marketing'
    LEADERSHIP = 'Leadership'
    UI_UX = 'UI/UX Design'

    MEETING_GOOGLE = 'Google Meet'
    MEETING_ZOOM = 'Zoom'
    MEETING_TEAMS = 'Microsoft Teams'

    SESSION_LIVE = 'Live Session'
    SESSION_WEBINAR = 'Webinar'
    SESSION_WORKSHOP = 'Workshop'
    SESSION_MASTERCLASS = 'Masterclass'

    LEVEL_BEGINNER = 'Beginner'
    LEVEL_INTERMEDIATE = 'Intermediate'
    LEVEL_ADVANCED = 'Advanced'

    STATUS_UPCOMING = 'Upcoming'
    STATUS_LIVE = 'Live Now'
    STATUS_COMPLETED = 'Completed'
    STATUS_CANCELLED = 'Cancelled'

    CATEGORY_CHOICES = [
        (PROGRAMMING, PROGRAMMING),
        (DATA_SCIENCE, DATA_SCIENCE),
        (AI, AI),
        (DIGITAL_MARKETING, DIGITAL_MARKETING),
        (LEADERSHIP, LEADERSHIP),
        (UI_UX, UI_UX),
    ]

    MEETING_PLATFORM_CHOICES = [
        (MEETING_GOOGLE, MEETING_GOOGLE),
        (MEETING_ZOOM, MEETING_ZOOM),
        (MEETING_TEAMS, MEETING_TEAMS),
    ]

    CLASS_TYPE_CHOICES = [
        (SESSION_LIVE, SESSION_LIVE),
        (SESSION_WEBINAR, SESSION_WEBINAR),
        (SESSION_WORKSHOP, SESSION_WORKSHOP),
        (SESSION_MASTERCLASS, SESSION_MASTERCLASS),
    ]

    LEVEL_CHOICES = [
        (LEVEL_BEGINNER, LEVEL_BEGINNER),
        (LEVEL_INTERMEDIATE, LEVEL_INTERMEDIATE),
        (LEVEL_ADVANCED, LEVEL_ADVANCED),
    ]

    STATUS_CHOICES = [
        (STATUS_UPCOMING, STATUS_UPCOMING),
        (STATUS_LIVE, STATUS_LIVE),
        (STATUS_COMPLETED, STATUS_COMPLETED),
        (STATUS_CANCELLED, STATUS_CANCELLED),
    ]

    title = models.CharField(max_length=200)
    instructor = models.CharField(max_length=150, blank=True)
    topic = models.CharField(max_length=200, blank=True)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=120, choices=CATEGORY_CHOICES, blank=True)
    thumbnail = models.ImageField(upload_to='liveclasses/thumbnails/', blank=True, null=True)
    meeting_platform = models.CharField(max_length=50, choices=MEETING_PLATFORM_CHOICES, blank=True)
    meeting_link = models.URLField(blank=True)
    meeting_id = models.CharField(max_length=100, blank=True)
    meeting_password = models.CharField(max_length=100, blank=True)
    class_type = models.CharField(max_length=50, choices=CLASS_TYPE_CHOICES, blank=True)
    level = models.CharField(max_length=50, choices=LEVEL_CHOICES, blank=True)
    language = models.CharField(max_length=80, blank=True)
    max_students = models.PositiveIntegerField(default=0)
    enrolled_students = models.PositiveIntegerField(default=0)
    price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    discount_price = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    certificate_available = models.BooleanField(default=False)
    recording_available = models.BooleanField(default=False)
    featured = models.BooleanField(default=False)
    scheduled_at = models.DateTimeField(blank=True, null=True)
    registration_deadline = models.DateTimeField(blank=True, null=True)
    duration = models.CharField(max_length=80, blank=True)
    prerequisites = models.TextField(blank=True)
    learning_outcomes = models.TextField(blank=True)
    tags = models.CharField(max_length=255, blank=True)
    slug = models.SlugField(max_length=255, unique=True, blank=True, null=True)
    display_order = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=50, choices=STATUS_CHOICES, default=STATUS_UPCOMING)
    banner_color = models.CharField(max_length=20, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Live Class'
        verbose_name_plural = 'Live Classes'
        ordering = ['display_order', 'scheduled_at']

    def __str__(self):
        return self.title


class Testimonial(models.Model):
    student_name = models.CharField(max_length=150)
    designation = models.CharField(max_length=150, blank=True)
    review = models.TextField()
    rating = models.PositiveSmallIntegerField(default=5)
    photo = models.ImageField(upload_to='testimonials/', blank=True, null=True)
    verified = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Testimonial'
        verbose_name_plural = 'Testimonials'
        ordering = ['-id']

    def __str__(self):
        return self.student_name


class Article(models.Model):
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True, blank=True)

    category = models.CharField(max_length=100, blank=True)
    author = models.CharField(max_length=150, blank=True)

    summary = models.CharField(max_length=255, blank=True)
    content = models.TextField()

    image = models.ImageField(upload_to='articles/', blank=True, null=True)

    read_time = models.PositiveIntegerField(default=5)
    tags = models.CharField(max_length=255, blank=True)

    featured = models.BooleanField(default=False)
    is_published = models.BooleanField(default=True)

    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'Article'
        verbose_name_plural = 'Articles'
        ordering = ['-published_at']

    def __str__(self):
        return self.title


class ContactMessage(models.Model):
    name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=20, blank=True)
    subject = models.CharField(max_length=200)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Contact Message'
        verbose_name_plural = 'Contact Messages'

    def __str__(self):
        return f'{self.subject} - {self.name}'
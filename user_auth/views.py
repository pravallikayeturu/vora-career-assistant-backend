import logging
import secrets

from datetime import timedelta

from django.contrib.auth import authenticate
from django.contrib.auth.models import User
from django.contrib.auth.hashers import make_password, check_password
from django.core.mail import send_mail
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.utils import timezone
from django.conf import settings

from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from .models import EmailOTP


logger = logging.getLogger(__name__)


# --------------------------------------------------
# OTP CONFIGURATION
# --------------------------------------------------

OTP_EXPIRY_MINUTES = 5
MAX_OTP_ATTEMPTS = 5


# --------------------------------------------------
# SEND OTP EMAIL
# --------------------------------------------------

def send_otp_email(email, otp):

    subject = "VORA AI - Email Verification"

    message = f"""
Hello,

Welcome to VORA AI Career Assistant!

Your email verification OTP is: {otp}

This OTP is valid for 5 minutes.

Please do not share this OTP with anyone.

Regards,
VORA AI Team
"""

    sent = send_mail(
        subject=subject,
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[email],
        fail_silently=False,
    )

    if sent != 1:
        raise Exception("OTP email could not be sent.")


# --------------------------------------------------
# REFRESH TOKEN VIEW
# --------------------------------------------------

class RefreshTokenView(APIView):

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):

        refresh_token = request.data.get("refresh")

        if not refresh_token:
            return Response(
                {"error": "Refresh token is required."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            refresh = RefreshToken(refresh_token)

            return Response(
                {
                    "access": str(refresh.access_token)
                },
                status=status.HTTP_200_OK
            )

        except TokenError:

            return Response(
                {"error": "Refresh token is invalid or expired."},
                status=status.HTTP_401_UNAUTHORIZED
            )


# --------------------------------------------------
# SIGNUP VIEW - GENERATE AND SEND OTP
# --------------------------------------------------

class SignupView(APIView):

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):

        email = request.data.get("email", "").strip().lower()
        password = request.data.get("password", "")

        if not email or not password:
            return Response(
                {"error": "Email and password are required."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Validate email
        try:
            validate_email(email)

        except ValidationError:
            return Response(
                {"error": "Please enter a valid email address."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Check existing account
        if User.objects.filter(username__iexact=email).exists() or \
           User.objects.filter(email__iexact=email).exists():

            return Response(
                {"error": "An account with this email already exists."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Generate six-digit OTP
        otp = f"{secrets.randbelow(1000000):06d}"

        try:

            # Store OTP and password securely
            EmailOTP.objects.update_or_create(
                email=email,
                defaults={
                    "otp_hash": make_password(otp),
                    "password_hash": make_password(password),
                    "expires_at": timezone.now() + timedelta(
                        minutes=OTP_EXPIRY_MINUTES
                    ),
                    "attempts": 0,
                }
            )

            # Send OTP through Brevo
            send_otp_email(email, otp)

            return Response(
                {
                    "message": "OTP sent successfully. Please verify your email.",
                    "email": email
                },
                status=status.HTTP_200_OK
            )

        except Exception:

            EmailOTP.objects.filter(email=email).delete()

            logger.exception("VORA OTP SIGNUP ERROR")

            return Response(
                {
                    "error": "Unable to send verification email. Please try again later."
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )


# --------------------------------------------------
# VERIFY OTP VIEW - CREATE USER ACCOUNT
# --------------------------------------------------

class VerifyOTPView(APIView):

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):

        email = request.data.get("email", "").strip().lower()
        otp = str(request.data.get("otp", "")).strip()

        if not email or not otp:
            return Response(
                {"error": "Email and OTP are required."},
                status=status.HTTP_400_BAD_REQUEST
            )

        if len(otp) != 6 or not otp.isdigit():
            return Response(
                {"error": "Please enter a valid six-digit OTP."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            otp_record = EmailOTP.objects.get(email=email)

        except EmailOTP.DoesNotExist:
            return Response(
                {"error": "No pending verification found. Please sign up again."},
                status=status.HTTP_404_NOT_FOUND
            )

        # Check OTP expiry
        if timezone.now() >= otp_record.expires_at:

            otp_record.delete()

            return Response(
                {"error": "OTP has expired. Please sign up again."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Check maximum attempts
        if otp_record.attempts >= MAX_OTP_ATTEMPTS:

            otp_record.delete()

            return Response(
                {
                    "error": "Maximum OTP attempts exceeded. Please sign up again."
                },
                status=status.HTTP_400_BAD_REQUEST
            )

        # Increment attempts
        otp_record.attempts += 1
        otp_record.save(update_fields=["attempts"])

        # Verify OTP
        if not check_password(otp, otp_record.otp_hash):

            return Response(
                {"error": "Incorrect OTP. Please try again."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Check whether account already exists
        if User.objects.filter(username__iexact=email).exists() or \
           User.objects.filter(email__iexact=email).exists():

            otp_record.delete()

            return Response(
                {"error": "An account with this email already exists."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:

            # Create user using the previously hashed password
            user = User.objects.create(
                username=email,
                email=email,
                password=otp_record.password_hash
            )

            # Delete OTP after successful verification
            otp_record.delete()

            # Generate JWT tokens
            refresh = RefreshToken.for_user(user)

            return Response(
                {
                    "message": "Email verified and signup successful.",
                    "access": str(refresh.access_token),
                    "refresh": str(refresh),
                    "user": {
                        "id": user.id,
                        "email": user.email
                    }
                },
                status=status.HTTP_201_CREATED
            )

        except Exception:

            logger.exception("VORA OTP VERIFICATION ERROR")

            return Response(
                {"error": "Unable to complete signup. Please try again."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


# --------------------------------------------------
# RESEND OTP VIEW
# --------------------------------------------------

class ResendOTPView(APIView):

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):

        email = request.data.get("email", "").strip().lower()

        if not email:
            return Response(
                {"error": "Email is required."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            otp_record = EmailOTP.objects.get(email=email)

        except EmailOTP.DoesNotExist:
            return Response(
                {"error": "No pending verification found. Please sign up again."},
                status=status.HTTP_404_NOT_FOUND
            )

        # Check whether account already exists
        if User.objects.filter(username__iexact=email).exists() or \
           User.objects.filter(email__iexact=email).exists():

            otp_record.delete()

            return Response(
                {"error": "An account with this email already exists."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Generate new OTP
        otp = f"{secrets.randbelow(1000000):06d}"

        otp_record.otp_hash = make_password(otp)
        otp_record.expires_at = timezone.now() + timedelta(
            minutes=OTP_EXPIRY_MINUTES
        )
        otp_record.attempts = 0

        otp_record.save()

        try:

            send_otp_email(email, otp)

            return Response(
                {"message": "A new OTP has been sent successfully."},
                status=status.HTTP_200_OK
            )

        except Exception:

            logger.exception("VORA RESEND OTP ERROR")

            return Response(
                {"error": "Unable to resend OTP. Please try again later."},
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )


# --------------------------------------------------
# LOGIN VIEW
# --------------------------------------------------

class LoginView(APIView):

    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):

        email = request.data.get("email", "").strip().lower()
        password = request.data.get("password", "")

        if not email or not password:
            return Response(
                {"error": "Email and password are required."},
                status=status.HTTP_400_BAD_REQUEST
            )

        user = authenticate(
            request,
            username=email,
            password=password
        )

        if user is None:

            return Response(
                {"error": "Invalid email or password."},
                status=status.HTTP_401_UNAUTHORIZED
            )

        refresh = RefreshToken.for_user(user)

        return Response(
            {
                "message": "Login successful.",
                "access": str(refresh.access_token),
                "refresh": str(refresh),
                "user": {
                    "id": user.id,
                    "email": user.email
                }
            },
            status=status.HTTP_200_OK
        )


# --------------------------------------------------
# CURRENT USER VIEW
# --------------------------------------------------

class MeView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request):

        return Response(
            {
                "id": request.user.id,
                "email": request.user.email
            },
            status=status.HTTP_200_OK
        )
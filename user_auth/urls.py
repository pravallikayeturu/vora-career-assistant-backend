from django.urls import path

from .views import (
    SignupView,
    VerifyOTPView,
    ResendOTPView,
    LoginView,
    MeView,
    RefreshTokenView,
)

urlpatterns = [
    # Signup and Email Verification
    path("signup/", SignupView.as_view(), name="signup"),
    path("verify-otp/", VerifyOTPView.as_view(), name="verify-otp"),
    path("resend-otp/", ResendOTPView.as_view(), name="resend-otp"),

    # Authentication
    path("login/", LoginView.as_view(), name="login"),
    path("me/", MeView.as_view(), name="me"),
    path("refresh/", RefreshTokenView.as_view(), name="refresh"),
]

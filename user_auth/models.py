from django.db import models


class EmailOTP(models.Model):

    email = models.EmailField(unique=True)

    otp_hash = models.CharField(max_length=255)

    password_hash = models.CharField(max_length=128, default="")

    expires_at = models.DateTimeField()

    attempts = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.email
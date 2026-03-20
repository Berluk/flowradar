"""
serializers.py — DRF serializers for the accounts application.

Serializers:
  RegisterSerializer  — validates and creates a new User
  LoginSerializer     — validates credentials, returns authenticated User
  UserSerializer      — read-only profile data returned on login / /me
"""

from django.contrib.auth import authenticate, get_user_model
from rest_framework import serializers

User = get_user_model()


class RegisterSerializer(serializers.Serializer):
    """Validate registration payload and create a new User.

    Args:
        email: Unique email address (used as login identifier).
        username: Unique display name.
        password: Min 8 characters.
        password_confirm: Must match password.

    Returns:
        Created User instance on save().
    """

    email = serializers.EmailField()
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(write_only=True, min_length=8)
    password_confirm = serializers.CharField(write_only=True)

    def validate_email(self, value: str) -> str:
        """Ensure email is unique (case-insensitive)."""
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("A user with this email already exists.")
        return value.lower()

    def validate_username(self, value: str) -> str:
        """Ensure username is unique (case-insensitive)."""
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("This username is already taken.")
        return value

    def validate(self, attrs: dict) -> dict:
        """Cross-field validation: passwords must match."""
        if attrs["password"] != attrs.pop("password_confirm"):
            raise serializers.ValidationError({"password_confirm": "Passwords do not match."})
        return attrs

    def create(self, validated_data: dict) -> User:
        """Create and return a new User with hashed password."""
        return User.objects.create_user(
            email=validated_data["email"],
            username=validated_data["username"],
            password=validated_data["password"],
        )


class LoginSerializer(serializers.Serializer):
    """Validate login credentials and return the authenticated User.

    Args:
        email: Registered email address.
        password: Account password.

    Returns:
        Validated data with "user" key on success.

    Raises:
        ValidationError: On invalid credentials or inactive account.
    """

    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, attrs: dict) -> dict:
        """Authenticate using email → username lookup."""
        email = attrs["email"].lower()
        password = attrs["password"]

        # Lookup user by email to get the username for Django's authenticate()
        try:
            user_obj = User.objects.get(email__iexact=email)
        except User.DoesNotExist:
            raise serializers.ValidationError("Invalid email or password.") from None

        user = authenticate(username=user_obj.username, password=password)
        if not user:
            raise serializers.ValidationError("Invalid email or password.")
        if not user.is_active:
            raise serializers.ValidationError("This account is disabled.")

        attrs["user"] = user
        return attrs


class UserSerializer(serializers.ModelSerializer):
    """Read-only serializer for the current user's public profile."""

    class Meta:
        model = User
        fields = (
            "id",
            "email",
            "username",
            "plan_tier",
            "is_beta_tester",
            "date_joined",
            "last_login",
        )
        read_only_fields = fields

from django.contrib.auth import authenticate, login, logout
from django.middleware.csrf import get_token
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .authentication import ExplicitCSRFAuthentication, SessionAuthentication401
from .models import normalize_email
from .permissions import granted_permissions, effective_role, module_permissions
from .throttling import LoginThrottle


def session_payload(user):
    role = effective_role(user)
    roles = [role] if role else []
    return {
        "id": str(user.pk),
        "email": user.email,
        "roles": roles,
        "permissions": sorted(granted_permissions(user)),
        "access": {module: list(actions) for module, actions in module_permissions(user).items()},
    }


class PrivateAuthView(APIView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    password = serializers.CharField(trim_whitespace=False, write_only=True, max_length=1024)


class CsrfView(PrivateAuthView):
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        # get_token marks the cookie to be set by CsrfViewMiddleware.
        return Response({"token": get_token(request._request)})


class LoginView(PrivateAuthView):
    permission_classes = [AllowAny]
    authentication_classes = [ExplicitCSRFAuthentication]
    throttle_classes = [LoginThrottle]

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        if not serializer.is_valid():
            raise ValidationError({"detail": "Invalid fields.", "fields": serializer.errors})
        if set(request.data) - {"email", "password"}:
            raise ValidationError({"detail": "Invalid fields.", "fields": {"body": ["Unsupported login properties."]}})
        user = authenticate(
            request._request,
            email=normalize_email(serializer.validated_data["email"]),
            password=serializer.validated_data["password"],
        )
        if user is None:
            # Do not distinguish a disabled account, missing account, or bad
            # password. ModelBackend includes a dummy hash for missing users.
            raise PermissionDenied("Invalid email or password.")
        login(request._request, user)
        # login rotates CSRF; the cookie is refreshed on this response.
        get_token(request._request)
        return Response(session_payload(user))


class SessionView(PrivateAuthView):
    authentication_classes = [SessionAuthentication401]
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(session_payload(request.user))


class LogoutView(PrivateAuthView):
    authentication_classes = [ExplicitCSRFAuthentication]
    permission_classes = [IsAuthenticated]

    def post(self, request):
        logout(request._request)
        return Response(status=204)

import uuid

from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .models import UserRole
from .permissions import CanManageUserRoles, MethodPermissionsMixin
from .serializers import (
    CurrentUserSerializer,
    LoginSerializer,
    RefreshTokenSerializer,
    RegisterSerializer,
    TokenSerializer,
    UserSerializer,
)

NO_STORE_HEADERS = {'Cache-Control': 'no-store', 'Pragma': 'no-cache'}


class RegisterView(APIView):
    authentication_classes = []

    @extend_schema(
        summary="Зареєструвати користувача",
        description="Створює обліковий запис із роллю Attendee. Токен не видається.",
        request=RegisterSerializer,
        responses={201: UserSerializer, 400: dict, 409: dict}
    )
    def post(self, request):
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.register_user(**serializer.validated_data)
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class LoginView(APIView):
    authentication_classes = []

    @extend_schema(
        summary="Отримати пару токенів",
        description="Перевіряє email і пароль та видає короткочасний JWT access token (з ролями й дозволами) і одноразовий refresh token.",
        request=LoginSerializer,
        responses={200: TokenSerializer, 400: dict, 401: dict}
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.authenticate_user(**serializer.validated_data)
        return Response(
            services.issue_token_pair(user),
            status=status.HTTP_200_OK,
            headers=NO_STORE_HEADERS,
        )


class RefreshView(APIView):
    authentication_classes = []

    @extend_schema(
        summary="Оновити пару токенів",
        description="Обмінює чинний refresh token на нову пару з актуальними ролями й дозволами. Старий refresh token відкликається. Access token не потрібен.",
        request=RefreshTokenSerializer,
        responses={200: TokenSerializer, 400: dict, 401: dict}
    )
    def post(self, request):
        serializer = RefreshTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        pair = services.refresh_token_pair(serializer.validated_data['refresh_token'])
        return Response(pair, status=status.HTTP_200_OK, headers=NO_STORE_HEADERS)


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Завершити поточний сеанс",
        description="Відкликає переданий refresh token поточного користувача. Уже виданий access token працює до завершення строку дії.",
        request=RefreshTokenSerializer,
        responses={204: None, 400: dict, 401: dict}
    )
    def post(self, request):
        serializer = RefreshTokenSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            user_id = uuid.UUID(request.user.id)
        except ValueError:
            raise exceptions.AuthenticationFailed('Invalid token.')
        services.revoke_refresh_token(user_id, serializer.validated_data['refresh_token'])
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Поточний користувач",
        description="Повертає ролі й дозволи з перевіреного JWT без звернення до БД.",
        responses={200: CurrentUserSerializer, 401: dict}
    )
    def get(self, request):
        user = request.user
        return Response({
            'id': user.id,
            'email': user.email,
            'roles': list(user.roles),
            'authorities': list(user.authorities),
        })


class UserRoleView(MethodPermissionsMixin, APIView):
    method_permissions = {'PUT': [CanManageUserRoles], 'DELETE': [CanManageUserRoles]}

    @extend_schema(
        summary="Надати роль Organizer",
        description="Лише адміністратор. Операція ідемпотентна. Керувати можна лише роллю Organizer.",
        request=None,
        responses={204: None, 400: dict, 401: dict, 403: dict, 404: dict}
    )
    def put(self, request, user_id, role):
        return self._set(request, user_id, role, True)

    @extend_schema(
        summary="Відкликати роль Organizer",
        description="Лише адміністратор. Видаляє тільки призначення Organizer. Уже видані JWT діють до завершення строку.",
        request=None,
        responses={204: None, 400: dict, 401: dict, 403: dict, 404: dict}
    )
    def delete(self, request, user_id, role):
        return self._set(request, user_id, role, False)

    def _set(self, request, user_id, role, granted):
        if role != UserRole.ORGANIZER.value:
            return Response(
                {'detail': 'Only Organizer membership can be managed through this API.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        services.set_organizer(request.user, user_id, granted)
        return Response(status=status.HTTP_204_NO_CONTENT)
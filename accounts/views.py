from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .serializers import (
    CurrentUserSerializer,
    LoginSerializer,
    RegisterSerializer,
    TokenSerializer,
    UserSerializer,
)
from .tokens import generate_access_token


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
        summary="Отримати токен доступу",
        description="Перевіряє email і пароль та видає короткочасний JWT access token.",
        request=LoginSerializer,
        responses={200: TokenSerializer, 400: dict, 401: dict}
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.authenticate_user(**serializer.validated_data)
        return Response(
            generate_access_token(user),
            status=status.HTTP_200_OK,
            headers={'Cache-Control': 'no-store', 'Pragma': 'no-cache'},
        )


class MeView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Поточний користувач",
        description="Повертає дані з перевіреного JWT без звернення до БД.",
        responses={200: CurrentUserSerializer, 401: dict}
    )
    def get(self, request):
        user = request.user
        return Response({'id': user.id, 'email': user.email, 'roles': list(user.roles)})
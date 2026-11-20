from dataclasses import dataclass

import jwt
from django.conf import settings
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework import authentication, exceptions


@dataclass(frozen=True)
class AuthenticatedUser:
    id: str
    email: str
    roles: tuple
    is_authenticated: bool = True
    is_anonymous: bool = False


class JWTAuthentication(authentication.BaseAuthentication):
    keyword = 'Bearer'

    def authenticate(self, request):
        parts = authentication.get_authorization_header(request).split()
        if not parts or parts[0].lower() != self.keyword.lower().encode():
            return None
        if len(parts) != 2:
            raise exceptions.AuthenticationFailed('Invalid token.')

        try:
            token = parts[1].decode('ascii')
        except UnicodeError:
            raise exceptions.AuthenticationFailed('Invalid token.')

        config = settings.JWT
        try:
            claims = jwt.decode(
                token,
                config['SECRET'],
                algorithms=[config['ALGORITHM']],
                issuer=config['ISSUER'],
                leeway=0,
                options={'require': ['exp', 'iss', 'sub', 'email'], 'verify_aud': False},
            )
        except jwt.PyJWTError:
            raise exceptions.AuthenticationFailed('Invalid or expired token.')

        roles = claims.get('role', [])
        if isinstance(roles, str):
            roles = [roles]
        user = AuthenticatedUser(id=str(claims['sub']), email=str(claims['email']), roles=tuple(roles))
        return user, token

    def authenticate_header(self, request):
        return self.keyword


class JWTAuthenticationScheme(OpenApiAuthenticationExtension):
    target_class = 'accounts.authentication.JWTAuthentication'
    name = 'Bearer'

    def get_security_definition(self, auto_schema):
        return {
            'type': 'http',
            'scheme': 'bearer',
            'bearerFormat': 'JWT',
            'description': 'Paste the access_token returned by POST /api/auth/login/.',
        }
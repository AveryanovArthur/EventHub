import uuid
from dataclasses import dataclass

import jwt
from django.conf import settings
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from rest_framework import authentication, exceptions


def as_list(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [str(item) for item in value]
    return []


@dataclass(frozen=True)
class AuthenticatedUser:
    id: str
    email: str
    roles: tuple
    authorities: tuple = ()
    is_authenticated: bool = True
    is_anonymous: bool = False

    @property
    def user_id(self):
        return uuid.UUID(self.id)

    def has(self, authority):
        return str(authority) in self.authorities

    def owns(self, owner_id):
        return owner_id is not None and owner_id == self.user_id

    def require(self, authority):
        if not self.has(authority):
            raise exceptions.PermissionDenied('The required authority is missing.')

    def require_owner_or_any(self, owner_id, own, any_authority):
        if not self.has(any_authority) and not (self.has(own) and self.owns(owner_id)):
            raise exceptions.PermissionDenied('You do not have permission for this resource.')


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

        try:
            subject = uuid.UUID(str(claims['sub']))
        except ValueError:
            raise exceptions.AuthenticationFailed('Invalid or expired token.')
        if subject.int == 0:
            raise exceptions.AuthenticationFailed('Invalid or expired token.')

        user = AuthenticatedUser(
            id=str(subject),
            email=str(claims['email']),
            roles=tuple(as_list(claims.get('role', []))),
            authorities=tuple(as_list(claims.get('authority', []))),
        )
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
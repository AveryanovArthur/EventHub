import base64
import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from .exceptions import EmailAlreadyRegistered, InvalidCredentials, InvalidRefreshToken
from .models import RefreshToken, User, UserRole, UserRoleAssignment
from .passwords import dummy_password_hash, hash_password, verify_password
from .tokens import generate_access_token

from rest_framework.exceptions import NotFound

from .authorities import Authority


def normalize_email(email):
    return email.strip().lower()


def email_exists(email):
    return User.objects.filter(email=email).exists()


def register_user(email, password, first_name, last_name, display_name=''):
    normalized_email = normalize_email(email)
    if email_exists(normalized_email):
        raise EmailAlreadyRegistered()

    password_hash = hash_password(password)
    try:
        with transaction.atomic():
            user = User.objects.create(
                email=normalized_email,
                first_name=first_name.strip(),
                last_name=last_name.strip(),
                display_name=display_name.strip(),
                password_hash=password_hash,
            )
            UserRoleAssignment.objects.create(user=user, role=UserRole.ATTENDEE)
    except IntegrityError:
        if email_exists(normalized_email):
            raise EmailAlreadyRegistered()
        raise
    return user


def authenticate_user(email, password):
    user = User.objects.prefetch_related('roles').filter(email=normalize_email(email)).first()
    stored_hash = user.password_hash if user else dummy_password_hash()
    password_matches = verify_password(password, stored_hash)
    if user is None or not password_matches:
        raise InvalidCredentials()
    return user


def hash_refresh_token(raw_token):
    return hashlib.sha256(raw_token.encode('utf-8', errors='replace')).hexdigest()


def build_refresh_token(user):
    raw_token = base64.b64encode(secrets.token_bytes(32)).decode('ascii')
    stored_token = RefreshToken(
        token_hash=hash_refresh_token(raw_token),
        user=user,
        expires_at=timezone.now() + timedelta(days=settings.REFRESH_TOKEN_LIFETIME_DAYS),
    )
    return raw_token, stored_token


def token_pair(access, raw_refresh_token):
    return {
        'access_token': access['access_token'],
        'refresh_token': raw_refresh_token,
        'expires_in': access['expires_in'],
    }


def issue_token_pair(user):
    raw_token, stored_token = build_refresh_token(user)
    access = generate_access_token(user)
    stored_token.save()
    return token_pair(access, raw_token)


def find_refresh_token(raw_token):
    return (
        RefreshToken.objects.select_related('user')
        .prefetch_related('user__roles')
        .filter(token_hash=hash_refresh_token(raw_token))
        .first()
    )


def refresh_token_pair(raw_token):
    stored_token = find_refresh_token(raw_token)
    if stored_token is None or stored_token.is_revoked or stored_token.expires_at <= timezone.now():
        raise InvalidRefreshToken()

    new_raw_token, replacement = build_refresh_token(stored_token.user)
    access = generate_access_token(stored_token.user)
    with transaction.atomic():
        revoked = RefreshToken.objects.filter(pk=stored_token.pk, is_revoked=False).update(is_revoked=True)
        if revoked != 1:
            raise InvalidRefreshToken()
        replacement.save()
    return token_pair(access, new_raw_token)


def revoke_refresh_token(user_id, raw_token):
    RefreshToken.objects.filter(
        token_hash=hash_refresh_token(raw_token),
        user_id=user_id,
        is_revoked=False,
    ).update(is_revoked=True)


def get_account(user_id):
    return User.objects.prefetch_related('roles').filter(pk=user_id).first()


def set_organizer(actor, user_id, granted):
    actor.require(Authority.USERS_ROLES_MANAGE)
    user = get_account(user_id)
    if user is None:
        raise NotFound('The user does not exist.')
    if granted:
        UserRoleAssignment.objects.get_or_create(user=user, role=UserRole.ORGANIZER)
    else:
        UserRoleAssignment.objects.filter(user=user, role=UserRole.ORGANIZER).delete()
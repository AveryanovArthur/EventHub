import base64
import hashlib
import time
from datetime import timedelta

import jwt
import pytest
from django.conf import settings
from django.test import Client
from django.utils import timezone

from accounts import services
from accounts.models import RefreshToken, User, UserRole, UserRoleAssignment

REGISTER_URL = '/api/auth/register/'
LOGIN_URL = '/api/auth/login/'
REFRESH_URL = '/api/auth/refresh/'
LOGOUT_URL = '/api/auth/logout/'
ME_URL = '/api/auth/me/'
PASSWORD = 'DemoPassword16'
EMAIL = 'student16@example.com'


def post_json(client, url, data, **extra):
    return client.post(url, data, content_type='application/json', **extra)


def bearer(token):
    return {'HTTP_AUTHORIZATION': f'Bearer {token}'}


def register(client, email=EMAIL):
    return post_json(client, REGISTER_URL, {
        'email': email,
        'password': PASSWORD,
        'first_name': 'Olena',
        'last_name': 'Koval',
    })


def login(client, email=EMAIL):
    return post_json(client, LOGIN_URL, {'email': email, 'password': PASSWORD})


def new_session(client, email=EMAIL):
    register(client, email)
    return login(client, email).json()


def refresh(client, refresh_token):
    return post_json(client, REFRESH_URL, {'refresh_token': refresh_token})


def logout(client, access_token, refresh_token):
    return post_json(client, LOGOUT_URL, {'refresh_token': refresh_token}, **bearer(access_token))


def token_claims(token):
    return jwt.decode(token, settings.JWT['SECRET'], algorithms=['HS256'])


def test_login_issues_pair_and_stores_only_the_hash(client, db):
    register(client)

    response = login(client)

    assert response.status_code == 200
    assert response['Cache-Control'] == 'no-store'
    body = response.json()
    assert set(body) == {'access_token', 'refresh_token', 'expires_in'}
    assert body['expires_in'] == 900
    raw = body['refresh_token']
    assert len(raw) == 44
    assert len(base64.b64decode(raw)) == 32
    stored = RefreshToken.objects.get()
    assert stored.token_hash == hashlib.sha256(raw.encode()).hexdigest()
    assert len(stored.token_hash) == 64
    assert stored.token_hash != raw
    assert not RefreshToken.objects.filter(token_hash=raw).exists()
    assert stored.is_revoked is False
    expected_expiry = timezone.now() + timedelta(days=30)
    assert abs((stored.expires_at - expected_expiry).total_seconds()) < 60


def test_failed_login_creates_no_refresh_token(client, db):
    register(client)

    response = post_json(client, LOGIN_URL, {'email': EMAIL, 'password': 'WrongPassword16'})

    assert response.status_code == 401
    assert 'refresh_token' not in response.json()
    assert RefreshToken.objects.count() == 0


def test_refresh_issues_new_pair_and_revokes_the_old_token(client, db):
    session = new_session(client)

    response = refresh(client, session['refresh_token'])

    assert response.status_code == 200
    assert response['Cache-Control'] == 'no-store'
    renewed = response.json()
    assert renewed['refresh_token'] != session['refresh_token']
    assert renewed['access_token'] != session['access_token']
    assert RefreshToken.objects.count() == 2
    old = RefreshToken.objects.get(token_hash=services.hash_refresh_token(session['refresh_token']))
    new = RefreshToken.objects.get(token_hash=services.hash_refresh_token(renewed['refresh_token']))
    assert old.is_revoked is True
    assert new.is_revoked is False
    assert client.get(ME_URL, **bearer(renewed['access_token'])).status_code == 200


def test_refresh_token_is_single_use(client, db):
    session = new_session(client)
    refresh(client, session['refresh_token'])

    response = refresh(client, session['refresh_token'])

    assert response.status_code == 401
    assert response.json()['detail'] == 'Invalid or expired refresh token.'
    assert RefreshToken.objects.count() == 2


def test_refresh_does_not_revoke_issued_access_tokens(client, db):
    session = new_session(client)
    refresh(client, session['refresh_token'])

    assert client.get(ME_URL, **bearer(session['access_token'])).status_code == 200


def test_refresh_works_after_access_token_expired(client, db):
    session = new_session(client)
    claims = token_claims(session['access_token'])
    claims['exp'] = int(time.time()) - 10
    claims['iat'] = claims['nbf'] = int(time.time()) - 900
    expired = jwt.encode(claims, settings.JWT['SECRET'], algorithm='HS256')
    assert client.get(ME_URL, **bearer(expired)).status_code == 401

    response = refresh(client, session['refresh_token'])

    assert response.status_code == 200
    assert client.get(ME_URL, **bearer(response.json()['access_token'])).status_code == 200


def test_unknown_token_and_its_hash_are_rejected(client, db):
    session = new_session(client)
    stored_hash = RefreshToken.objects.get().token_hash

    assert refresh(client, 'unknown-token').status_code == 401
    assert refresh(client, stored_hash).status_code == 401
    assert refresh(client, session['refresh_token'].lower()).status_code == 401


def test_expired_refresh_token_is_rejected(client, db):
    session = new_session(client)
    RefreshToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))

    assert refresh(client, session['refresh_token']).status_code == 401


@pytest.mark.parametrize('payload', [{}, {'refresh_token': ''}, {'refresh_token': 'a' * 257}, {'refresh_token': None}])
def test_refresh_validation_returns_400(client, db, payload):
    response = post_json(client, REFRESH_URL, payload)

    assert response.status_code == 400
    assert 'refresh_token' in response.json()


def test_refresh_token_is_not_accepted_as_bearer(client, db):
    session = new_session(client)

    response = client.get(ME_URL, **bearer(session['refresh_token']))

    assert response.status_code == 401


def test_new_access_token_has_roles_read_from_database(client, db):
    session = new_session(client)
    user = User.objects.get(email=EMAIL)
    UserRoleAssignment.objects.create(user=user, role=UserRole.ORGANIZER)

    renewed = refresh(client, session['refresh_token']).json()

    assert token_claims(session['access_token'])['role'] == ['Attendee']
    assert token_claims(renewed['access_token'])['role'] == ['Attendee', 'Organizer']
    assert token_claims(renewed['access_token'])['jti'] != token_claims(session['access_token'])['jti']


def test_concurrent_refresh_loser_gets_401_and_saves_nothing(client, db, monkeypatch):
    session = new_session(client)
    stale = services.find_refresh_token(session['refresh_token'])
    user = stale.user
    RefreshToken.objects.filter(pk=stale.pk).update(is_revoked=True)
    services.build_refresh_token(user)[1].save()
    monkeypatch.setattr(services, 'find_refresh_token', lambda raw: stale)

    response = refresh(client, session['refresh_token'])

    assert response.status_code == 401
    assert RefreshToken.objects.count() == 2
    assert RefreshToken.objects.filter(is_revoked=False).count() == 1


def test_logout_revokes_the_token_and_is_idempotent(client, db):
    session = new_session(client)

    first = logout(client, session['access_token'], session['refresh_token'])
    second = logout(client, session['access_token'], session['refresh_token'])

    assert first.status_code == 204
    assert first.content == b''
    assert second.status_code == 204
    assert refresh(client, session['refresh_token']).status_code == 401


def test_access_token_keeps_working_after_logout_until_it_expires(client, db):
    session = new_session(client)
    logout(client, session['access_token'], session['refresh_token'])

    assert client.get(ME_URL, **bearer(session['access_token'])).status_code == 200


def test_logout_without_bearer_returns_401_and_revokes_nothing(client, db):
    session = new_session(client)

    response = post_json(client, LOGOUT_URL, {'refresh_token': session['refresh_token']})

    assert response.status_code == 401
    assert response['WWW-Authenticate'] == 'Bearer'
    assert RefreshToken.objects.get().is_revoked is False


def test_logout_with_expired_access_token_revokes_nothing(client, db):
    session = new_session(client)
    claims = token_claims(session['access_token'])
    claims['exp'] = int(time.time()) - 10
    claims['iat'] = claims['nbf'] = int(time.time()) - 900
    expired = jwt.encode(claims, settings.JWT['SECRET'], algorithm='HS256')

    response = logout(client, expired, session['refresh_token'])

    assert response.status_code == 401
    assert RefreshToken.objects.get().is_revoked is False


def test_logout_validation_returns_400(client, db):
    session = new_session(client)

    response = post_json(client, LOGOUT_URL, {'refresh_token': ''}, **bearer(session['access_token']))

    assert response.status_code == 400


def test_logout_does_not_touch_foreign_or_unknown_tokens(client, db):
    alice = new_session(client, 'alice16@example.com')
    bob = new_session(client, 'bob16@example.com')

    foreign = logout(client, bob['access_token'], alice['refresh_token'])
    unknown = logout(client, bob['access_token'], 'unknown-token')

    assert foreign.status_code == 204
    assert unknown.status_code == 204
    assert refresh(client, alice['refresh_token']).status_code == 200


def test_sessions_are_independent(client, db):
    register(client)
    laptop = login(client).json()
    phone = login(client).json()

    logout(client, laptop['access_token'], laptop['refresh_token'])

    assert refresh(client, laptop['refresh_token']).status_code == 401
    assert refresh(client, phone['refresh_token']).status_code == 200


def test_logout_with_rotated_out_token_does_not_revoke_its_replacement(client, db):
    session = new_session(client)
    renewed = refresh(client, session['refresh_token']).json()

    response = logout(client, renewed['access_token'], session['refresh_token'])

    assert response.status_code == 204
    assert refresh(client, renewed['refresh_token']).status_code == 200


def test_deleting_user_removes_refresh_tokens(client, db):
    new_session(client)
    assert RefreshToken.objects.count() == 1

    User.objects.get(email=EMAIL).delete()

    assert RefreshToken.objects.count() == 0


def test_openapi_describes_refresh_and_logout(db):
    from drf_spectacular.generators import SchemaGenerator

    paths = SchemaGenerator().get_schema(request=None, public=True)['paths']

    assert not paths['/api/auth/refresh/']['post'].get('security')
    assert paths['/api/auth/logout/']['post']['security'] == [{'Bearer': []}]
    assert '401' in paths['/api/auth/refresh/']['post']['responses']
    assert '204' in paths['/api/auth/logout/']['post']['responses']
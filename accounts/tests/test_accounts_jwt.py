import base64
import json
import time
import uuid

import jwt
import pytest
from django.conf import settings
from django.test import Client

from accounts.models import User, UserRole, UserRoleAssignment
from events.models import Resource, ResourceType

REGISTER_URL = '/api/auth/register/'
LOGIN_URL = '/api/auth/login/'
ME_URL = '/api/auth/me/'
RESOURCES_URL = '/api/resources/'
PASSWORD = 'DemoPassword15'
EMAIL = 'student15@example.com'


def post_json(client, url, data, **extra):
    return client.post(url, data, content_type='application/json', **extra)


def register(client, email=EMAIL):
    return post_json(client, REGISTER_URL, {
        'email': email,
        'password': PASSWORD,
        'first_name': 'Oksana',
        'last_name': 'Koval',
    })


def login(client, email=EMAIL, password=PASSWORD):
    return post_json(client, LOGIN_URL, {'email': email, 'password': password})


def issue_token(client):
    register(client)
    return login(client).json()['access_token']


def bearer(token):
    return {'HTTP_AUTHORIZATION': f'Bearer {token}'}


def make_claims(**overrides):
    now = int(time.time())
    claims = {
        'sub': str(uuid.uuid4()),
        'email': 'someone@example.com',
        'role': ['Attendee'],
        'iss': settings.JWT['ISSUER'],
        'iat': now,
        'nbf': now,
        'exp': now + 900,
        'jti': str(uuid.uuid4()),
    }
    claims.update(overrides)
    return claims


def sign(claims, key=None, algorithm='HS256'):
    return jwt.encode(claims, key or settings.JWT['SECRET'], algorithm=algorithm)


def tamper_role(token):
    header, payload, signature = token.split('.')
    padded = payload + '=' * (-len(payload) % 4)
    claims = json.loads(base64.urlsafe_b64decode(padded))
    claims['role'] = ['Admin']
    forged = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b'=').decode()
    return '.'.join([header, forged, signature])


def invalid_tokens():
    past = int(time.time()) - 10
    future = int(time.time()) + 3600
    no_exp = make_claims()
    del no_exp['exp']
    return {
        'expired': sign(make_claims(exp=past)),
        'not_yet_valid': sign(make_claims(nbf=future)),
        'wrong_key': sign(make_claims(), key='another-secret-key-which-is-long-enough-0123456789'),
        'wrong_issuer': sign(make_claims(iss='someone-else')),
        'no_exp': sign(no_exp),
        'alg_none': jwt.encode(make_claims(), None, algorithm='none'),
        'alg_hs512': sign(make_claims(), algorithm='HS512'),
        'garbage': 'not-a-token',
    }


def assert_unauthorized(response):
    assert response.status_code == 401
    assert response['WWW-Authenticate'] == 'Bearer'
    assert 'detail' in response.json()


def test_login_returns_token_with_expected_claims(client, db):
    register(client)

    response = login(client)

    assert response.status_code == 200
    body = response.json()
    assert body['expires_in'] == 900
    claims = jwt.decode(body['access_token'], settings.JWT['SECRET'], algorithms=['HS256'])
    user = User.objects.get(email=EMAIL)
    assert claims['iss'] == 'eventhub'
    assert claims['sub'] == str(user.id)
    assert claims['email'] == EMAIL
    assert claims['role'] == ['Attendee']
    assert claims['exp'] - claims['iat'] == 900
    assert claims['nbf'] == claims['iat']
    assert claims['jti']
    for forbidden in ('aud', 'password', 'password_hash', 'secret'):
        assert forbidden not in claims


def test_each_login_issues_a_token_with_a_new_jti(client, db):
    register(client)

    first = jwt.decode(login(client).json()['access_token'], settings.JWT['SECRET'], algorithms=['HS256'])
    second = jwt.decode(login(client).json()['access_token'], settings.JWT['SECRET'], algorithms=['HS256'])

    assert first['jti'] != second['jti']


def test_login_response_is_not_cacheable(client, db):
    register(client)

    response = login(client)

    assert response['Cache-Control'] == 'no-store'
    assert response['Pragma'] == 'no-cache'


def test_failed_login_issues_no_token(client, db):
    register(client)

    wrong_password = login(client, password='WrongPassword15')
    unknown_email = login(client, email='nobody15@example.com')

    assert wrong_password.status_code == 401
    assert unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()
    assert 'access_token' not in wrong_password.json()
    assert 'access_token' not in unknown_email.json()


def test_register_does_not_issue_token(client, db):
    response = register(client)

    assert response.status_code == 201
    assert 'access_token' not in response.json()


def test_me_returns_identity_from_valid_token(client, db):
    token = issue_token(client)

    response = client.get(ME_URL, **bearer(token))

    assert response.status_code == 200
    assert response.json() == {
        'id': str(User.objects.get(email=EMAIL).id),
        'email': EMAIL,
        'roles': ['Attendee'],
        'authorities': ['BookingsCreateOwn', 'BookingsReadOwn'],
    }


def test_me_without_token_returns_401_with_bearer_challenge(client, db):
    assert_unauthorized(client.get(ME_URL))


@pytest.mark.parametrize('header', ['Bearer not-a-token', 'Bearer', 'Bearer a b', 'Basic dXNlcjpwYXNz'])
def test_me_with_malformed_authorization_returns_401(client, db, header):
    assert_unauthorized(client.get(ME_URL, HTTP_AUTHORIZATION=header))


@pytest.mark.parametrize('name', list(invalid_tokens()))
def test_invalid_tokens_are_rejected(client, db, name):
    assert_unauthorized(client.get(ME_URL, **bearer(invalid_tokens()[name])))


@pytest.mark.parametrize('name', ['expired', 'not_yet_valid', 'wrong_key'])
@pytest.mark.parametrize(
    'method, url',
    [('get', ME_URL), ('post', RESOURCES_URL), ('post', '/api/resources/1/bookings/')],
)
def test_invalid_tokens_are_rejected_on_every_protected_route(client, db, name, method, url):
    response = getattr(client, method)(url, {}, content_type='application/json', **bearer(invalid_tokens()[name]))

    assert_unauthorized(response)


def test_tampered_payload_with_old_signature_is_rejected(client, db):
    token = issue_token(client)

    forged = tamper_role(token)

    assert forged != token
    assert_unauthorized(client.get(ME_URL, **bearer(forged)))
    response = post_json(client, RESOURCES_URL, {}, **bearer(forged))
    assert_unauthorized(response)
    assert Resource.objects.count() == 0


def test_old_token_keeps_old_roles_but_new_login_gets_current_ones(client, db):
    old_token = issue_token(client)
    user = User.objects.get(email=EMAIL)
    UserRoleAssignment.objects.create(user=user, role=UserRole.ORGANIZER)

    old_roles = client.get(ME_URL, **bearer(old_token)).json()['roles']
    new_token = login(client).json()['access_token']
    new_roles = client.get(ME_URL, **bearer(new_token)).json()['roles']

    assert old_roles == ['Attendee']
    assert new_roles == ['Attendee', 'Organizer']


def test_public_routes_stay_available_without_token(client, db):
    assert client.get(RESOURCES_URL).status_code == 200
    assert register(Client(), 'public15@example.com').status_code == 201


def test_openapi_marks_only_protected_operations(db):
    from drf_spectacular.generators import SchemaGenerator

    schema = SchemaGenerator().get_schema(request=None, public=True)
    paths = schema['paths']
    detail_path = next(
        path for path in paths
        if path.startswith('/api/resources/{') and path.endswith('}/') and path.count('/') == 4
    )
    cover_path = next(path for path in paths if path.endswith('/cover/'))
    bookings_path = '/api/resources/{resource_id}/bookings/'
    secured = [{'Bearer': []}]

    assert schema['components']['securitySchemes']['Bearer']['scheme'] == 'bearer'
    assert paths[RESOURCES_URL]['post']['security'] == secured
    assert not paths[RESOURCES_URL]['get'].get('security')
    assert not paths[detail_path]['get'].get('security')
    assert paths[detail_path]['put']['security'] == secured
    assert paths[detail_path]['delete']['security'] == secured
    assert paths[cover_path]['post']['security'] == secured
    assert paths[cover_path]['delete']['security'] == secured
    assert paths[bookings_path]['get']['security'] == secured
    assert paths[bookings_path]['post']['security'] == secured
    assert paths[ME_URL]['get']['security'] == secured
    assert not paths[LOGIN_URL]['post'].get('security')
    assert not paths[REGISTER_URL]['post'].get('security')
    assert '401' in paths[RESOURCES_URL]['post']['responses']
    assert '403' in paths[RESOURCES_URL]['post']['responses']
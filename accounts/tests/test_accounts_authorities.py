from io import StringIO

import jwt
import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError

from accounts.authorities import Authority, authorities_for_role, effective_authorities
from accounts.models import User, UserRole, UserRoleAssignment
from events.models import Resource, ResourceType

REGISTER_URL = '/api/auth/register/'
LOGIN_URL = '/api/auth/login/'
REFRESH_URL = '/api/auth/refresh/'
ME_URL = '/api/auth/me/'
RESOURCES_URL = '/api/resources/'
PASSWORD = 'DemoPassword17'
EMAIL = 'student17@example.com'


def post_json(client, url, data, **extra):
    return client.post(url, data, content_type='application/json', **extra)


def bearer(token):
    return {'HTTP_AUTHORIZATION': f'Bearer {token}'}


def register(client, email=EMAIL, **extra):
    body = {'email': email, 'password': PASSWORD, 'first_name': 'Olena', 'last_name': 'Koval'}
    body.update(extra)
    return post_json(client, REGISTER_URL, body)


def login(client, email=EMAIL):
    return post_json(client, LOGIN_URL, {'email': email, 'password': PASSWORD}).json()


def make_admin_token(client, email='admin17@example.com'):
    register(client, email)
    UserRoleAssignment.objects.create(user=User.objects.get(email=email), role=UserRole.ADMIN)
    return login(client, email)['access_token']


def roles_url(user_id, role='Organizer'):
    return f'/api/users/{user_id}/roles/{role}/'


def grant(client, token, user_id, role='Organizer'):
    return client.put(roles_url(user_id, role), {}, content_type='application/json', **bearer(token))


def revoke(client, token, user_id, role='Organizer'):
    return client.delete(roles_url(user_id, role), **bearer(token))


def roles_of(email):
    return sorted(UserRoleAssignment.objects.filter(user__email=email).values_list('role', flat=True))


def claims_of(token):
    return jwt.decode(token, settings.JWT['SECRET'], algorithms=['HS256'])


def test_role_catalog_sizes():
    assert len(authorities_for_role('Attendee')) == 2
    assert len(authorities_for_role('Organizer')) == 4
    assert len(authorities_for_role('Admin')) == 11
    assert authorities_for_role('Unknown') == ()
    assert authorities_for_role(UserRole.ORGANIZER) == authorities_for_role('Organizer')
    assert set(authorities_for_role('Admin')) == set(Authority)


def test_effective_authorities_have_no_duplicates():
    result = effective_authorities(['Attendee', 'Admin'])

    assert len(result) == 11
    assert len(set(result)) == 11


def test_attendee_and_organizer_keep_both_groups():
    result = effective_authorities(['Attendee', 'Organizer'])

    assert len(result) == 6
    assert 'BookingsCreateOwn' in result
    assert 'ResourcesCreate' in result


def test_removing_a_role_keeps_authorities_granted_by_another_role():
    assert 'BookingsCreateOwn' in effective_authorities(['Admin'])
    assert 'ResourcesCreate' not in effective_authorities(['Attendee'])


def test_attendee_token_carries_two_authorities(client, db):
    register(client)

    claims = claims_of(login(client)['access_token'])

    assert claims['authority'] == ['BookingsCreateOwn', 'BookingsReadOwn']


def test_token_carries_one_claim_per_effective_authority(client, db):
    register(client)
    UserRoleAssignment.objects.create(user=User.objects.get(email=EMAIL), role=UserRole.ADMIN)

    tokens = login(client)
    claims = claims_of(tokens['access_token'])

    assert claims['role'] == ['Admin', 'Attendee']
    assert len(claims['authority']) == 11
    assert len(set(claims['authority'])) == 11
    me = client.get(ME_URL, **bearer(tokens['access_token'])).json()
    assert me['authorities'] == claims['authority']


def test_authorities_in_request_body_do_not_grant_anything(client, db):
    register(client, roles=['Admin'], authority=['UsersRolesManage'], authorities=['UsersRolesManage'])

    claims = claims_of(login(client)['access_token'])

    assert roles_of(EMAIL) == ['Attendee']
    assert claims['authority'] == ['BookingsCreateOwn', 'BookingsReadOwn']


def test_admin_grants_organizer_idempotently(client, db):
    admin_token = make_admin_token(client)
    register(client)
    user = User.objects.get(email=EMAIL)

    first = grant(client, admin_token, user.id)
    second = grant(client, admin_token, user.id)

    assert first.status_code == 204
    assert second.status_code == 204
    assert roles_of(EMAIL) == ['Attendee', 'Organizer']


def test_admin_revokes_organizer_and_keeps_attendee(client, db):
    admin_token = make_admin_token(client)
    register(client)
    user = User.objects.get(email=EMAIL)
    grant(client, admin_token, user.id)

    first = revoke(client, admin_token, user.id)
    second = revoke(client, admin_token, user.id)

    assert first.status_code == 204
    assert second.status_code == 204
    assert roles_of(EMAIL) == ['Attendee']


@pytest.mark.parametrize('role', ['Admin', 'Attendee', 'organizer', 'Unknown'])
def test_only_exact_organizer_role_can_be_managed(client, db, role):
    admin_token = make_admin_token(client)
    register(client)
    user = User.objects.get(email=EMAIL)

    granted = grant(client, admin_token, user.id, role)
    revoked = revoke(client, admin_token, user.id, role)

    assert granted.status_code == 400
    assert revoked.status_code == 400
    assert roles_of(EMAIL) == ['Attendee']


def test_role_management_for_unknown_user_returns_404(client, db):
    admin_token = make_admin_token(client)

    assert grant(client, admin_token, '00000000-0000-0000-0000-000000000001').status_code == 404


def test_role_management_is_forbidden_for_non_admin_and_anonymous(client, db):
    register(client)
    token = login(client)['access_token']
    user = User.objects.get(email=EMAIL)

    assert grant(client, token, user.id).status_code == 403
    assert client.put(roles_url(user.id), {}, content_type='application/json').status_code == 401
    assert roles_of(EMAIL) == ['Attendee']


def test_role_change_reaches_clients_only_through_new_tokens(client, db):
    admin_token = make_admin_token(client)
    register(client)
    tokens = login(client)
    user = User.objects.get(email=EMAIL)
    kind = ResourceType.objects.create(name='Hall')
    body = {'name': 'Hall', 'description': '', 'price_per_hour': '10.00', 'resource_type': kind.id, 'address': ''}

    def create(token):
        return post_json(client, RESOURCES_URL, body, **bearer(token))

    assert grant(client, admin_token, user.id).status_code == 204
    assert create(tokens['access_token']).status_code == 403
    renewed = post_json(client, REFRESH_URL, {'refresh_token': tokens['refresh_token']}).json()
    assert create(renewed['access_token']).status_code == 201

    assert revoke(client, admin_token, user.id).status_code == 204
    assert create(renewed['access_token']).status_code == 201
    fresh = post_json(client, REFRESH_URL, {'refresh_token': renewed['refresh_token']}).json()
    assert create(fresh['access_token']).status_code == 403
    assert client.get(ME_URL, **bearer(fresh['access_token'])).json()['roles'] == ['Attendee']
    assert Resource.objects.count() == 1


def test_grant_admin_command_is_idempotent_and_normalizes_email(client, db):
    register(client, 'ops17@example.com')

    call_command('grant_admin', '  OPS17@Example.com ', stdout=StringIO())
    call_command('grant_admin', 'ops17@example.com', stdout=StringIO())

    assert roles_of('ops17@example.com') == ['Admin', 'Attendee']


def test_grant_admin_command_fails_for_unknown_email(db):
    with pytest.raises(CommandError):
        call_command('grant_admin', 'nobody@example.com', stdout=StringIO())
import pytest
from django.test import Client

from accounts.models import User, UserRole, UserRoleAssignment
from accounts.services import register_user
from accounts.tokens import generate_access_token


@pytest.fixture(scope='session')
def httpserver_listen_address():
    return ('127.0.0.1', 0)


@pytest.fixture
def anonymous_client(db):
    return Client()


@pytest.fixture
def make_client(db):
    def factory(email, roles=(UserRole.ATTENDEE,), first_name='Test'):
        user = register_user(email, 'DemoPassword17', first_name, 'User')
        UserRoleAssignment.objects.filter(user=user).delete()
        for role in roles:
            UserRoleAssignment.objects.create(user=user, role=role)
        user = User.objects.prefetch_related('roles').get(pk=user.pk)
        api_client = Client()
        token = generate_access_token(user)['access_token']
        api_client.defaults['HTTP_AUTHORIZATION'] = f'Bearer {token}'
        api_client.account = user
        return api_client

    return factory


@pytest.fixture
def client(make_client):
    return make_client('fixture-admin@example.com', [UserRole.ADMIN], first_name='Fixture')
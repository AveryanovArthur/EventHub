import pytest
from django.test import Client

from accounts.services import register_user
from accounts.tokens import generate_access_token


@pytest.fixture(scope='session')
def httpserver_listen_address():
    return ('127.0.0.1', 0)


@pytest.fixture
def anonymous_client(db):
    return Client()


@pytest.fixture
def client(db):
    user = register_user('fixture-user@example.com', 'DemoPassword15', 'Fixture', 'User')
    api_client = Client()
    token = generate_access_token(user)['access_token']
    api_client.defaults['HTTP_AUTHORIZATION'] = f'Bearer {token}'
    return api_client
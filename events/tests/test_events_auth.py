from datetime import timedelta

import pytest
from django.utils import timezone

from events.models import Booking, Resource, ResourceType


@pytest.fixture
def resource_type(db):
    return ResourceType.objects.create(name='Hall')


@pytest.fixture
def resource(resource_type):
    return Resource.objects.create(name='Room', price_per_hour=10, resource_type=resource_type)


def resource_payload(kind, **overrides):
    data = {
        'name': 'Hall A',
        'description': 'Test',
        'price_per_hour': '25.00',
        'resource_type': kind.id,
        'address': '',
    }
    data.update(overrides)
    return data


def booking_payload():
    start = timezone.now() + timedelta(days=1)
    return {
        'client_name': 'Alex',
        'client_email': 'alex@example.com',
        'start_time': start.isoformat(),
        'end_time': (start + timedelta(hours=2)).isoformat(),
    }


def post(client, url, data):
    return client.post(url, data, content_type='application/json')


def assert_unauthorized(response):
    assert response.status_code == 401
    assert response['WWW-Authenticate'] == 'Bearer'


def test_create_resource_without_token_returns_401_and_saves_nothing(anonymous_client, resource_type):
    response = post(anonymous_client, '/api/resources/', resource_payload(resource_type))

    assert_unauthorized(response)
    assert Resource.objects.count() == 0


def test_create_booking_without_token_returns_401_and_saves_nothing(anonymous_client, resource):
    response = post(anonymous_client, f'/api/resources/{resource.id}/bookings/', booking_payload())

    assert_unauthorized(response)
    assert Booking.objects.count() == 0


def test_garbage_token_is_rejected_on_create(anonymous_client, resource_type):
    response = anonymous_client.post(
        '/api/resources/',
        resource_payload(resource_type),
        content_type='application/json',
        HTTP_AUTHORIZATION='Bearer not-a-token',
    )

    assert_unauthorized(response)


def test_authentication_is_checked_before_validation(anonymous_client, resource_type):
    response = post(anonymous_client, '/api/resources/', resource_payload(resource_type, name=''))

    assert response.status_code == 401


def test_create_resource_and_booking_with_valid_token(client, resource_type):
    created = post(client, '/api/resources/', resource_payload(resource_type))

    assert created.status_code == 201
    resource_id = created.json()['id']
    booked = post(client, f'/api/resources/{resource_id}/bookings/', booking_payload())
    assert booked.status_code == 201
    assert Resource.objects.count() == 1
    assert Booking.objects.count() == 1


def test_token_does_not_replace_validation(client, resource_type):
    response = post(client, '/api/resources/', resource_payload(resource_type, name=''))

    assert response.status_code == 400
    assert Resource.objects.count() == 0


def test_unknown_resource_type_with_token_is_rejected(client, resource_type):
    response = post(client, '/api/resources/', resource_payload(resource_type, resource_type=9999))

    assert response.status_code == 400


def test_unknown_resource_for_booking_with_token_returns_404(client, db):
    assert post(client, '/api/resources/99999/bookings/', booking_payload()).status_code == 404


def test_reading_resources_stays_public_but_bookings_need_authentication(anonymous_client, resource):
    assert anonymous_client.get('/api/resources/').status_code == 200
    assert anonymous_client.get(f'/api/resources/{resource.id}/').status_code == 200
    assert anonymous_client.get(f'/api/resources/{resource.id}/bookings/').status_code == 401
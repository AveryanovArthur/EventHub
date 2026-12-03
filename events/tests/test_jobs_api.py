import time
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.models import UserRole
from events.models import Booking, Resource, ResourceType


@pytest.fixture
def resource(db):
    kind = ResourceType.objects.create(name='Meeting Room')
    return Resource.objects.create(name='Room', description='Room', price_per_hour=10, resource_type=kind)


def booking_payload(shift=0):
    start = timezone.now() + timedelta(days=1, hours=shift)
    return {
        'start_time': start.isoformat(),
        'end_time': (start + timedelta(hours=1)).isoformat(),
    }


def create_booking(client, resource, shift=0):
    return client.post(
        f'/api/resources/{resource.id}/bookings/',
        booking_payload(shift),
        content_type='application/json',
    )


def wait_for_job_status(client, job_id, expected, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        response = client.get(f'/api/jobs/{job_id}/')
        if response.json()['status'] == expected:
            return True
        time.sleep(0.02)
    return False


def test_create_booking_returns_job_id_and_job_becomes_done(make_client, resource):
    guest = make_client('ok@example.com', [UserRole.ATTENDEE])

    response = create_booking(guest, resource)

    assert response.status_code == 201
    body = response.json()
    assert body['booking']['client_email'] == 'ok@example.com'
    assert body['job_id']
    assert wait_for_job_status(guest, body['job_id'], 'done')


def test_unknown_job_returns_404(client, db):
    response = client.get(f'/api/jobs/{uuid.uuid4()}/')

    assert response.status_code == 404


def test_failed_job_does_not_break_http_or_next_job(make_client, resource):
    failing = make_client('fail@example.com', [UserRole.ATTENDEE])
    healthy = make_client('next@example.com', [UserRole.ATTENDEE])

    failed = create_booking(failing, resource)

    assert failed.status_code == 201
    assert wait_for_job_status(failing, failed.json()['job_id'], 'failed')
    ok = create_booking(healthy, resource, shift=3)
    assert ok.status_code == 201
    assert wait_for_job_status(healthy, ok.json()['job_id'], 'done')


def test_invalid_booking_does_not_create_job(make_client, resource):
    guest = make_client('guest@example.com', [UserRole.ATTENDEE])
    payload = booking_payload()
    payload['end_time'] = payload['start_time']

    response = guest.post(
        f'/api/resources/{resource.id}/bookings/',
        payload,
        content_type='application/json',
    )

    assert response.status_code == 400
    assert 'job_id' not in response.json()
    assert Booking.objects.count() == 0
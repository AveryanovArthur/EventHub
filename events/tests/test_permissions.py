import json
import os
import uuid
from datetime import timedelta
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import ProtectedError
from django.utils import timezone
from PIL import Image

from accounts.models import UserRole
from events import geocoding
from events.geocoding import Coordinates
from events.models import Booking, Resource, ResourceType

BOOKINGS_LIST = '/api/resources/{id}/bookings/'


class FakeGeocoder:
    def __init__(self):
        self.calls = []

    def geocode(self, address):
        self.calls.append(address)
        return Coordinates(50.45, 30.52)


@pytest.fixture
def geocoder(monkeypatch):
    fake = FakeGeocoder()
    monkeypatch.setattr(geocoding, 'get_geocoding_service', lambda: fake)
    return fake


@pytest.fixture(autouse=True)
def media_root(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path


@pytest.fixture
def resource_type(db):
    return ResourceType.objects.create(name='Hall')


@pytest.fixture
def resource(resource_type):
    return Resource.objects.create(name='Room', price_per_hour=10, resource_type=resource_type)


def resource_body(kind, **overrides):
    data = {
        'name': 'Hall A',
        'description': 'Test',
        'price_per_hour': '25.00',
        'resource_type': kind.id,
        'address': '',
    }
    data.update(overrides)
    return data


def owned_resource(owner_client, kind, **fields):
    return Resource.objects.create(
        name='Owned',
        price_per_hour=10,
        resource_type=kind,
        organizer=owner_client.account,
        **fields,
    )


def post(client, url, data):
    return client.post(url, data, content_type='application/json')


def put(client, resource_id, data):
    return client.put(f'/api/resources/{resource_id}/', data, content_type='application/json')


def image_file(name='cover.png'):
    buffer = BytesIO()
    Image.new('RGB', (2, 2), 'red').save(buffer, format='PNG')
    return SimpleUploadedFile(name, buffer.getvalue(), content_type='image/png')


def cover_url(resource_id):
    return f'/api/resources/{resource_id}/cover/'


def upload(client, resource_id):
    return client.post(cover_url(resource_id), {'cover_image': image_file()})


def stored_files(settings):
    covers = os.path.join(str(settings.MEDIA_ROOT), 'covers')
    return os.listdir(covers) if os.path.isdir(covers) else []


def booking_body(shift=0):
    start = timezone.now().replace(microsecond=0) + timedelta(days=1, hours=shift)
    return {'start_time': start.isoformat(), 'end_time': (start + timedelta(hours=1)).isoformat()}


def test_attendee_cannot_create_resource(make_client, resource_type):
    attendee = make_client('att@example.com', [UserRole.ATTENDEE])

    response = post(attendee, '/api/resources/', resource_body(resource_type))

    assert response.status_code == 403
    assert Resource.objects.count() == 0


def test_anonymous_cannot_create_resource(anonymous_client, resource_type):
    assert post(anonymous_client, '/api/resources/', resource_body(resource_type)).status_code == 401


def test_organizer_creates_resource_and_owner_comes_from_token(make_client, resource_type):
    organizer = make_client('org@example.com', [UserRole.ORGANIZER])
    other = make_client('other@example.com', [UserRole.ORGANIZER])

    response = post(
        organizer,
        '/api/resources/',
        resource_body(resource_type, organizer=str(other.account.id)),
    )

    assert response.status_code == 201
    assert Resource.objects.get().organizer_id == organizer.account.id


def test_admin_can_create_resource(make_client, resource_type):
    admin = make_client('admin@example.com', [UserRole.ADMIN])

    assert post(admin, '/api/resources/', resource_body(resource_type)).status_code == 201


def test_create_with_deleted_account_returns_404(make_client, resource_type):
    organizer = make_client('gone@example.com', [UserRole.ORGANIZER])
    organizer.account.delete()

    response = post(organizer, '/api/resources/', resource_body(resource_type))

    assert response.status_code == 404
    assert response.json()['detail'] == 'The authenticated account no longer exists.'
    assert Resource.objects.count() == 0


def test_owner_updates_own_resource(make_client, resource_type, geocoder):
    owner = make_client('owner@example.com', [UserRole.ORGANIZER])
    resource = owned_resource(owner, resource_type)

    response = put(owner, resource.id, resource_body(resource_type, name='Renamed', address='Kyiv'))

    assert response.status_code == 200
    resource.refresh_from_db()
    assert resource.name == 'Renamed'


def test_foreign_organizer_cannot_update_and_nothing_changes(make_client, resource_type, geocoder):
    owner = make_client('owner@example.com', [UserRole.ORGANIZER])
    intruder = make_client('intruder@example.com', [UserRole.ORGANIZER])
    resource = owned_resource(owner, resource_type, address='Old address')

    response = put(intruder, resource.id, resource_body(resource_type, name='Hacked', address='Kharkiv'))

    assert response.status_code == 403
    resource.refresh_from_db()
    assert resource.name == 'Owned'
    assert resource.address == 'Old address'
    assert geocoder.calls == []


def test_attendee_cannot_update_resource(make_client, resource_type, resource):
    attendee = make_client('att@example.com', [UserRole.ATTENDEE])

    assert put(attendee, resource.id, resource_body(resource_type, name='X')).status_code == 403


def test_admin_updates_any_resource(make_client, resource_type):
    owner = make_client('owner@example.com', [UserRole.ORGANIZER])
    admin = make_client('admin@example.com', [UserRole.ADMIN])
    resource = owned_resource(owner, resource_type)

    response = put(admin, resource.id, resource_body(resource_type, name='By admin'))

    assert response.status_code == 200
    resource.refresh_from_db()
    assert resource.name == 'By admin'


def test_update_of_missing_resource_returns_404_after_policy(make_client, resource_type):
    owner = make_client('owner@example.com', [UserRole.ORGANIZER])

    assert put(owner, 99999, resource_body(resource_type)).status_code == 404


def test_resource_without_owner_needs_any_authority(make_client, resource_type, resource):
    organizer = make_client('org@example.com', [UserRole.ORGANIZER])
    admin = make_client('admin@example.com', [UserRole.ADMIN])

    assert put(organizer, resource.id, resource_body(resource_type, name='X')).status_code == 403
    assert put(admin, resource.id, resource_body(resource_type, name='X')).status_code == 200


def test_owner_uploads_cover(make_client, resource_type, settings):
    owner = make_client('owner@example.com', [UserRole.ORGANIZER])
    resource = owned_resource(owner, resource_type)

    response = upload(owner, resource.id)

    assert response.status_code == 200
    assert len(stored_files(settings)) == 1


def test_foreign_organizer_cannot_upload_cover_and_no_file_is_written(make_client, resource_type, settings):
    owner = make_client('owner@example.com', [UserRole.ORGANIZER])
    intruder = make_client('intruder@example.com', [UserRole.ORGANIZER])
    resource = owned_resource(owner, resource_type)

    response = upload(intruder, resource.id)

    assert response.status_code == 403
    assert stored_files(settings) == []
    resource.refresh_from_db()
    assert not resource.cover_image


def test_attendee_cannot_upload_cover(make_client, resource, settings):
    attendee = make_client('att@example.com', [UserRole.ATTENDEE])

    assert upload(attendee, resource.id).status_code == 403
    assert stored_files(settings) == []


def test_admin_uploads_cover_to_any_resource(make_client, resource_type, settings):
    owner = make_client('owner@example.com', [UserRole.ORGANIZER])
    admin = make_client('admin@example.com', [UserRole.ADMIN])
    resource = owned_resource(owner, resource_type)

    assert upload(admin, resource.id).status_code == 200
    assert len(stored_files(settings)) == 1


def test_foreign_organizer_cannot_delete_cover(make_client, resource_type, settings):
    owner = make_client('owner@example.com', [UserRole.ORGANIZER])
    intruder = make_client('intruder@example.com', [UserRole.ORGANIZER])
    resource = owned_resource(owner, resource_type)
    upload(owner, resource.id)

    response = intruder.delete(cover_url(resource.id))

    assert response.status_code == 403
    assert len(stored_files(settings)) == 1
    resource.refresh_from_db()
    assert resource.cover_image


def test_owner_deletes_own_cover(make_client, resource_type, settings):
    owner = make_client('owner@example.com', [UserRole.ORGANIZER])
    resource = owned_resource(owner, resource_type)
    upload(owner, resource.id)

    assert owner.delete(cover_url(resource.id)).status_code == 204
    resource.refresh_from_db()
    assert not resource.cover_image


def test_cover_routes_reject_anonymous(anonymous_client, resource):
    assert anonymous_client.post(cover_url(resource.id), {'cover_image': image_file()}).status_code == 401
    assert anonymous_client.delete(cover_url(resource.id)).status_code == 401


def test_only_admin_can_delete_resource(make_client, resource_type):
    owner = make_client('owner@example.com', [UserRole.ORGANIZER])
    admin = make_client('admin@example.com', [UserRole.ADMIN])
    resource = owned_resource(owner, resource_type)

    assert owner.delete(f'/api/resources/{resource.id}/').status_code == 403
    assert Resource.objects.count() == 1
    assert admin.delete(f'/api/resources/{resource.id}/').status_code == 204
    assert Resource.objects.count() == 0


def test_delete_resource_rejects_anonymous_and_missing(anonymous_client, make_client, resource):
    admin = make_client('admin@example.com', [UserRole.ADMIN])

    assert anonymous_client.delete(f'/api/resources/{resource.id}/').status_code == 401
    assert admin.delete('/api/resources/99999/').status_code == 404
    assert Resource.objects.count() == 1


def test_attendee_books_with_identity_from_profile(make_client, resource):
    attendee = make_client('guest@example.com', [UserRole.ATTENDEE], first_name='Olena')
    body = booking_body()
    body.update({'client_name': 'Fake', 'client_email': 'fake@example.com', 'user': str(uuid.uuid4())})

    response = post(attendee, BOOKINGS_LIST.format(id=resource.id), body)

    assert response.status_code == 201
    booking = Booking.objects.get()
    assert booking.user_id == attendee.account.id
    assert booking.client_name == 'Olena'
    assert booking.client_email == 'guest@example.com'
    assert response.json()['booking']['user'] == str(attendee.account.id)


def test_repeated_booking_of_same_interval_returns_409(make_client, resource):
    attendee = make_client('guest@example.com', [UserRole.ATTENDEE])
    body = booking_body()

    first = post(attendee, BOOKINGS_LIST.format(id=resource.id), body)
    second = post(attendee, BOOKINGS_LIST.format(id=resource.id), body)

    assert first.status_code == 201
    assert second.status_code == 409
    assert Booking.objects.count() == 1


def test_different_users_can_book_the_same_interval(make_client, resource):
    first = make_client('a@example.com', [UserRole.ATTENDEE])
    second = make_client('b@example.com', [UserRole.ATTENDEE])
    body = booking_body()

    assert post(first, BOOKINGS_LIST.format(id=resource.id), body).status_code == 201
    assert post(second, BOOKINGS_LIST.format(id=resource.id), body).status_code == 201


def test_organizer_without_attendee_role_cannot_book(make_client, resource):
    organizer = make_client('org@example.com', [UserRole.ORGANIZER])

    assert post(organizer, BOOKINGS_LIST.format(id=resource.id), booking_body()).status_code == 403
    assert Booking.objects.count() == 0


def test_booking_requires_token_and_existing_resource_and_account(make_client, anonymous_client, resource):
    attendee = make_client('guest@example.com', [UserRole.ATTENDEE])
    ghost = make_client('ghost@example.com', [UserRole.ATTENDEE])
    ghost.account.delete()

    assert post(anonymous_client, BOOKINGS_LIST.format(id=resource.id), booking_body()).status_code == 401
    assert post(attendee, BOOKINGS_LIST.format(id=99999), booking_body()).status_code == 404
    assert post(ghost, BOOKINGS_LIST.format(id=resource.id), booking_body()).status_code == 404
    assert Booking.objects.count() == 0


@pytest.fixture
def booked(make_client, resource_type):
    owner = make_client('owner@example.com', [UserRole.ORGANIZER])
    resource = owned_resource(owner, resource_type)
    guest_a = make_client('a@example.com', [UserRole.ATTENDEE])
    guest_b = make_client('b@example.com', [UserRole.ATTENDEE])
    for index, guest in enumerate((guest_a, guest_a, guest_b)):
        start = timezone.now() + timedelta(days=1, hours=index * 2)
        Booking.objects.create(
            resource=resource,
            user=guest.account,
            client_name='Test',
            client_email=guest.account.email,
            start_time=start,
            end_time=start + timedelta(hours=1),
        )
    return {'owner': owner, 'resource': resource, 'guest_a': guest_a, 'guest_b': guest_b}


def read_bookings(client, resource):
    return client.get(BOOKINGS_LIST.format(id=resource.id))


def emails(response):
    return sorted(item['client_email'] for item in response.json())


def test_attendee_reads_only_own_bookings(booked):
    response = read_bookings(booked['guest_a'], booked['resource'])

    assert response.status_code == 200
    assert emails(response) == ['a@example.com', 'a@example.com']


def test_attendee_without_bookings_gets_empty_list(make_client, booked):
    newcomer = make_client('new@example.com', [UserRole.ATTENDEE])

    response = read_bookings(newcomer, booked['resource'])

    assert response.status_code == 200
    assert response.json() == []


def test_owner_reads_all_bookings_of_own_resource(booked):
    response = read_bookings(booked['owner'], booked['resource'])

    assert response.status_code == 200
    assert emails(response) == ['a@example.com', 'a@example.com', 'b@example.com']


def test_organizer_of_another_resource_gets_403(make_client, booked):
    stranger = make_client('stranger@example.com', [UserRole.ORGANIZER])

    assert read_bookings(stranger, booked['resource']).status_code == 403


def test_organizer_with_attendee_role_sees_only_own_rows_elsewhere(make_client, booked):
    both = make_client('both@example.com', [UserRole.ATTENDEE, UserRole.ORGANIZER])

    response = read_bookings(both, booked['resource'])

    assert response.status_code == 200
    assert response.json() == []


def test_admin_reads_all_bookings(make_client, booked):
    admin = make_client('admin@example.com', [UserRole.ADMIN])

    assert len(read_bookings(admin, booked['resource']).json()) == 3


def test_anonymous_cannot_read_bookings_and_missing_resource_is_404(anonymous_client, make_client, booked):
    admin = make_client('admin@example.com', [UserRole.ADMIN])

    assert read_bookings(anonymous_client, booked['resource']).status_code == 401
    assert admin.get(BOOKINGS_LIST.format(id=99999)).status_code == 404


def test_public_detail_has_booking_count_without_personal_data(anonymous_client, booked):
    response = anonymous_client.get(f"/api/resources/{booked['resource'].id}/")

    body = response.json()
    assert response.status_code == 200
    assert body['booking_count'] == 3
    assert 'bookings' not in body
    assert 'a@example.com' not in json.dumps(body)


def test_users_with_resources_or_bookings_cannot_be_deleted(booked):
    with pytest.raises(ProtectedError):
        booked['owner'].account.delete()
    with pytest.raises(ProtectedError):
        booked['guest_a'].account.delete()
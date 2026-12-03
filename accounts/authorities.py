import enum


class Authority(enum.StrEnum):
    BOOKINGS_CREATE_OWN = 'BookingsCreateOwn'
    BOOKINGS_READ_OWN = 'BookingsReadOwn'
    RESOURCES_CREATE = 'ResourcesCreate'
    RESOURCES_UPDATE_OWN = 'ResourcesUpdateOwn'
    RESOURCES_COVER_OWN = 'ResourcesCoverOwn'
    BOOKINGS_READ_RESOURCE = 'BookingsReadResource'
    RESOURCES_UPDATE_ANY = 'ResourcesUpdateAny'
    RESOURCES_COVER_ANY = 'ResourcesCoverAny'
    RESOURCES_DELETE_ANY = 'ResourcesDeleteAny'
    BOOKINGS_READ_ANY = 'BookingsReadAny'
    USERS_ROLES_MANAGE = 'UsersRolesManage'


ROLE_AUTHORITIES = {
    'Attendee': (
        Authority.BOOKINGS_CREATE_OWN,
        Authority.BOOKINGS_READ_OWN,
    ),
    'Organizer': (
        Authority.RESOURCES_CREATE,
        Authority.RESOURCES_UPDATE_OWN,
        Authority.RESOURCES_COVER_OWN,
        Authority.BOOKINGS_READ_RESOURCE,
    ),
    'Admin': (
        Authority.BOOKINGS_CREATE_OWN,
        Authority.BOOKINGS_READ_OWN,
        Authority.RESOURCES_CREATE,
        Authority.RESOURCES_UPDATE_OWN,
        Authority.RESOURCES_COVER_OWN,
        Authority.BOOKINGS_READ_RESOURCE,
        Authority.RESOURCES_UPDATE_ANY,
        Authority.RESOURCES_COVER_ANY,
        Authority.RESOURCES_DELETE_ANY,
        Authority.BOOKINGS_READ_ANY,
        Authority.USERS_ROLES_MANAGE,
    ),
}


def authorities_for_role(role):
    return ROLE_AUTHORITIES.get(str(role), ())


def effective_authorities(roles):
    return sorted({str(authority) for role in roles for authority in authorities_for_role(role)})
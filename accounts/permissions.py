from rest_framework.permissions import BasePermission

from .authorities import Authority


def authority_permission(name, *authorities):
    required = tuple(str(authority) for authority in authorities)

    class AuthorityPermission(BasePermission):
        def has_permission(self, request, view):
            user = request.user
            return bool(
                user
                and getattr(user, 'is_authenticated', False)
                and any(authority in user.authorities for authority in required)
            )

    AuthorityPermission.__name__ = name
    return AuthorityPermission


CanCreateResources = authority_permission('CanCreateResources', Authority.RESOURCES_CREATE)
CanUpdateResources = authority_permission(
    'CanUpdateResources', Authority.RESOURCES_UPDATE_OWN, Authority.RESOURCES_UPDATE_ANY
)
CanManageCovers = authority_permission(
    'CanManageCovers', Authority.RESOURCES_COVER_OWN, Authority.RESOURCES_COVER_ANY
)
CanDeleteResources = authority_permission('CanDeleteResources', Authority.RESOURCES_DELETE_ANY)
CanCreateBookings = authority_permission('CanCreateBookings', Authority.BOOKINGS_CREATE_OWN)
CanReadBookings = authority_permission(
    'CanReadBookings',
    Authority.BOOKINGS_READ_OWN,
    Authority.BOOKINGS_READ_RESOURCE,
    Authority.BOOKINGS_READ_ANY,
)
CanManageUserRoles = authority_permission('CanManageUserRoles', Authority.USERS_ROLES_MANAGE)


class MethodPermissionsMixin:
    method_permissions = {}

    def get_permissions(self):
        request = getattr(self, 'request', None)
        permission_classes = self.method_permissions.get(getattr(request, 'method', None))
        if permission_classes is None:
            return super().get_permissions()
        return [permission() for permission in permission_classes]
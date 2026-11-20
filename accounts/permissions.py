from rest_framework.permissions import IsAuthenticated


class AuthenticatedOnPostMixin:
    def get_permissions(self):
        if getattr(self.request, 'method', None) == 'POST':
            return [IsAuthenticated()]
        return super().get_permissions()
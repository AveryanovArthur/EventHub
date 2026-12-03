from django.urls import path

from .views import LoginView, LogoutView, MeView, RefreshView, RegisterView, UserRoleView

urlpatterns = [
    path('auth/register/', RegisterView.as_view(), name='auth-register'),
    path('auth/login/', LoginView.as_view(), name='auth-login'),
    path('auth/refresh/', RefreshView.as_view(), name='auth-refresh'),
    path('auth/logout/', LogoutView.as_view(), name='auth-logout'),
    path('auth/me/', MeView.as_view(), name='auth-me'),
    path('users/<uuid:user_id>/roles/<str:role>/', UserRoleView.as_view(), name='user-role'),
]
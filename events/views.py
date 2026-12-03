from drf_spectacular.utils import extend_schema, OpenApiParameter
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.parsers import MultiPartParser, FormParser
from django.shortcuts import get_object_or_404
from accounts import services as account_services
from accounts.authorities import Authority
from accounts.permissions import (
    CanCreateBookings,
    CanCreateResources,
    CanDeleteResources,
    CanManageCovers,
    CanReadBookings,
    CanUpdateResources,
    MethodPermissionsMixin,
)
from . import background
from . import geocoding
from . import queries
from .api_errors import DuplicateBooking
from .models import Booking, Resource
from .serializers import (
    ResourceListSerializer,
    ResourceDetailSerializer,
    ResourceWriteSerializer,
    BookingSerializer,
    CreateBookingSerializer,
    CreateBookingResponseSerializer,
    JobStatusSerializer,
    ResourceCoverUploadSerializer
)

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


def get_resource_with_details(pk):
    return get_object_or_404(Resource.objects.select_related('resource_type'), pk=pk)


def resource_detail_data(resource, request):
    return ResourceDetailSerializer(resource, context={'request': request}).data


def get_account_or_404(actor):
    account = account_services.get_account(actor.user_id)
    if account is None:
        raise NotFound('The authenticated account no longer exists.')
    return account


def read_pagination(query_params):
    page = int(query_params.get('page', 1))
    page_size = min(int(query_params.get('pageSize', DEFAULT_PAGE_SIZE)), MAX_PAGE_SIZE)
    return page, page_size


class ResourceListView(MethodPermissionsMixin, APIView):
    method_permissions = {'POST': [CanCreateResources]}

    @extend_schema(
        summary="Отримати список ресурсів",
        description="Повертає відфільтрований список ресурсів із підтримкою пагінації, сортування та пошуку.",
        parameters=[
            OpenApiParameter('page', int, description='Номер сторінки', required=False),
            OpenApiParameter('pageSize', int, description='Кількість елементів на сторінці', required=False),
            OpenApiParameter('resourceTypeId', int, description='Фільтр за ID типу ресурсу', required=False),
            OpenApiParameter('search', str, description='Пошук за назвою або описом', required=False),
            OpenApiParameter('sortBy', str, description='Поле для сортування (name або created_at)', required=False),
            OpenApiParameter('order', str, description='Напрям сортування (asc або desc)', required=False),
        ],
        responses={200: ResourceListSerializer(many=True)}
    )
    def get(self, request):
        page, page_size = read_pagination(request.query_params)

        resource_type_id = request.query_params.get('resourceTypeId')
        search = request.query_params.get('search')
        sort_by = request.query_params.get('sortBy', 'name').lower()
        order = request.query_params.get('order', 'asc').lower()

        filtered = queries.filter_resources(resource_type_id, search)
        total_count = filtered.count()

        ordered = queries.order_resources(filtered, sort_by, order).select_related('resource_type')
        start = (page - 1) * page_size
        items = queries.with_booking_count(ordered)[start:start + page_size]

        serializer = ResourceListSerializer(items, many=True, context={'request': request})
        return Response({
            'items': serializer.data,
            'total_count': total_count,
            'page': page,
            'page_size': page_size
        })

    @extend_schema(
        summary="Створити ресурс",
        description="Потрібен дозвіл ResourcesCreate. Організатором стає користувач із токена. Координати адреси визначаються зовнішнім сервісом; якщо він недоступний, ресурс зберігається без координат.",
        request=ResourceWriteSerializer,
        responses={201: ResourceDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict}
    )
    def post(self, request):
        serializer = ResourceWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        account = get_account_or_404(request.user)
        coordinates = geocoding.geocode_address(serializer.validated_data.get('address', ''))
        resource = serializer.save(
            organizer=account,
            latitude=coordinates.latitude if coordinates else None,
            longitude=coordinates.longitude if coordinates else None,
        )
        return Response(resource_detail_data(resource, request), status=status.HTTP_201_CREATED)

class ResourceDetailView(MethodPermissionsMixin, APIView):
    method_permissions = {'PUT': [CanUpdateResources], 'DELETE': [CanDeleteResources]}

    @extend_schema(
        summary="Отримати деталі ресурсу",
        description="Публічна інформація про ресурс. Містить лише кількість бронювань, без персональних даних.",
        responses={200: ResourceDetailSerializer, 404: dict}
    )
    def get(self, request, pk):
        resource = get_resource_with_details(pk)
        return Response(resource_detail_data(resource, request))

    @extend_schema(
        summary="Оновити ресурс",
        description="Потрібен дозвіл ResourcesUpdateOwn (і власник ресурсу) або ResourcesUpdateAny. Координати перераховуються лише якщо адреса змінилася.",
        request=ResourceWriteSerializer,
        responses={200: ResourceDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict}
    )
    def put(self, request, pk):
        resource = get_object_or_404(Resource, pk=pk)
        request.user.require_owner_or_any(
            resource.organizer_id,
            Authority.RESOURCES_UPDATE_OWN,
            Authority.RESOURCES_UPDATE_ANY,
        )
        serializer = ResourceWriteSerializer(resource, data=request.data)
        serializer.is_valid(raise_exception=True)
        new_address = serializer.validated_data.get('address', '')
        extra = {}
        if not geocoding.addresses_match(resource.address, new_address):
            coordinates = geocoding.geocode_address(new_address)
            extra = {
                'latitude': coordinates.latitude if coordinates else None,
                'longitude': coordinates.longitude if coordinates else None,
            }
        resource = serializer.save(**extra)
        return Response(resource_detail_data(resource, request), status=status.HTTP_200_OK)

    @extend_schema(
        summary="Видалити ресурс",
        description="Лише дозвіл ResourcesDeleteAny (Admin). Видаляє ресурс разом із бронюваннями та файлом обкладинки.",
        responses={204: None, 401: dict, 403: dict, 404: dict}
    )
    def delete(self, request, pk):
        resource = get_object_or_404(Resource, pk=pk)
        request.user.require(Authority.RESOURCES_DELETE_ANY)
        cover = resource.cover_image
        resource.delete()
        if cover:
            cover.delete(save=False)
        return Response(status=status.HTTP_204_NO_CONTENT)

class ResourceCoverView(MethodPermissionsMixin, APIView):
    parser_classes = [MultiPartParser, FormParser]
    method_permissions = {'POST': [CanManageCovers], 'DELETE': [CanManageCovers]}

    @extend_schema(
        summary="Завантажити або оновити обкладинку",
        description="Потрібен дозвіл ResourcesCoverOwn (і власник ресурсу) або ResourcesCoverAny. Без доступу файл не записується.",
        request={
            'multipart/form-data': {
                'type': 'object',
                'properties': {
                    'cover_image': {
                        'type': 'string',
                        'format': 'binary',
                        'description': 'Зображення обкладинки (JPEG або PNG)'
                    }
                },
                'required': ['cover_image']
            }
        },
        responses={200: ResourceDetailSerializer, 400: dict, 401: dict, 403: dict, 404: dict}
    )
    def post(self, request, pk):
        resource = get_resource_with_details(pk)
        request.user.require_owner_or_any(
            resource.organizer_id,
            Authority.RESOURCES_COVER_OWN,
            Authority.RESOURCES_COVER_ANY,
        )
        serializer = ResourceCoverUploadSerializer(resource, data=request.data, partial=True)
        if serializer.is_valid():
            if resource.cover_image:
                resource.cover_image.delete(save=False)
            serializer.save()
            return Response(resource_detail_data(resource, request), status=status.HTTP_200_OK)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    @extend_schema(
        summary="Видалити обкладинку",
        description="Потрібен той самий дозвіл і перевірка власника, що й для завантаження.",
        responses={204: None, 401: dict, 403: dict, 404: dict}
    )
    def delete(self, request, pk):
        resource = get_object_or_404(Resource, pk=pk)
        request.user.require_owner_or_any(
            resource.organizer_id,
            Authority.RESOURCES_COVER_OWN,
            Authority.RESOURCES_COVER_ANY,
        )
        if resource.cover_image:
            resource.cover_image.delete(save=True)
            resource.cover_image = None
            resource.save()
        return Response(status=status.HTTP_204_NO_CONTENT)

class ResourceBookingListCreateView(MethodPermissionsMixin, APIView):
    method_permissions = {'GET': [CanReadBookings], 'POST': [CanCreateBookings]}

    @extend_schema(
        summary="Отримати список броней ресурсу",
        description="Учасник бачить лише свої бронювання, власник ресурсу (ResourcesReadResource) і Admin (BookingsReadAny) бачать усі бронювання цього ресурсу.",
        responses={200: BookingSerializer(many=True), 401: dict, 403: dict, 404: dict}
    )
    def get(self, request, resource_id):
        resource = get_object_or_404(Resource, pk=resource_id)
        actor = request.user
        can_read_all = actor.has(Authority.BOOKINGS_READ_ANY) or (
            actor.has(Authority.BOOKINGS_READ_RESOURCE) and actor.owns(resource.organizer_id)
        )
        if not can_read_all and not actor.has(Authority.BOOKINGS_READ_OWN):
            raise PermissionDenied('You cannot read bookings for this resource.')
        bookings = resource.bookings.all()
        if not can_read_all:
            bookings = bookings.filter(user_id=actor.user_id)
        serializer = BookingSerializer(bookings.order_by('-created_at'), many=True, context={'request': request})
        return Response(serializer.data)

    @extend_schema(
        summary="Створити бронювання",
        description="Потрібен дозвіл BookingsCreateOwn. Ім'я та email беруться з профілю користувача з токена. Повертає job_id для перевірки стану підтвердження.",
        request=CreateBookingSerializer,
        responses={201: CreateBookingResponseSerializer, 400: dict, 401: dict, 403: dict, 404: dict, 409: dict}
    )
    def post(self, request, resource_id):
        resource = get_object_or_404(Resource, pk=resource_id)
        account = get_account_or_404(request.user)
        serializer = CreateBookingSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        duplicate = Booking.objects.filter(
            resource=resource,
            user=account,
            start_time=serializer.validated_data['start_time'],
            end_time=serializer.validated_data['end_time'],
        ).exists()
        if duplicate:
            raise DuplicateBooking()
        booking = serializer.save(
            resource=resource,
            user=account,
            client_name=account.first_name,
            client_email=account.email,
        )
        job_id = background.enqueue_confirmation(booking.client_email)
        return Response(
            {
                'booking': BookingSerializer(booking, context={'request': request}).data,
                'job_id': job_id,
            },
            status=status.HTTP_201_CREATED,
        )

class JobStatusView(APIView):
    @extend_schema(
        summary="Отримати стан фонової задачі",
        description="Повертає поточний стан фонової задачі за її ідентифікатором.",
        responses={200: JobStatusSerializer, 404: dict}
    )
    def get(self, request, job_id):
        job_status = background.job_status_store.get_status(job_id)
        if job_status is None:
            raise NotFound(f"Background job with id '{job_id}' does not exist.")
        return Response({'job_id': job_id, 'status': job_status.value})
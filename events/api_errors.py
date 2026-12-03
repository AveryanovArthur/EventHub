from rest_framework import status
from rest_framework.exceptions import APIException


class DuplicateBooking(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'You already have a booking for this resource and time.'
    default_code = 'duplicate_booking'
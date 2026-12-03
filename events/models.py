from django.db import models

class ResourceType(models.Model):
    name = models.CharField(max_length=100, unique=True)

    def __str__(self):
        return self.name

class Resource(models.Model):
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True, null=True)
    price_per_hour = models.DecimalField(max_digits=10, decimal_places=2)
    resource_type = models.ForeignKey(ResourceType, on_delete=models.RESTRICT, related_name='resources')
    organizer = models.ForeignKey(
        'accounts.User',
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='organized_resources',
    )
    address = models.CharField(max_length=300, blank=True, default='')
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    cover_image = models.ImageField(upload_to='covers/', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=['resource_type', 'name', 'id'], name='ix_resource_type_name_id'),
        ]

    def __str__(self):
        return self.name

class BookingStatus(models.TextChoices):
    PENDING = 'Pending', 'Pending'
    CONFIRMED = 'Confirmed', 'Confirmed'
    CANCELLED = 'Cancelled', 'Cancelled'

class Booking(models.Model):
    resource = models.ForeignKey(Resource, on_delete=models.CASCADE, related_name='bookings')
    user = models.ForeignKey(
        'accounts.User',
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name='bookings',
    )
    client_name = models.CharField(max_length=100)
    client_email = models.EmailField(max_length=320)
    start_time = models.DateTimeField()
    end_time = models.DateTimeField()
    status = models.CharField(max_length=20, choices=BookingStatus.choices, default=BookingStatus.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"Booking for {self.resource.name} by {self.client_name}"
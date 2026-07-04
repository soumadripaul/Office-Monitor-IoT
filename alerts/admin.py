from django.contrib import admin
from .models import Alert

@admin.register(Alert)
class AlertAdmin(admin.ModelAdmin):
    list_display = ('room', 'message', 'timestamp', 'resolved')
    list_filter = ('room', 'resolved', 'timestamp')
    search_fields = ('message',)
    ordering = ('-timestamp',)

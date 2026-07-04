from django.contrib import admin
from .models import Device, EnergyUsage

@admin.register(Device)
class DeviceAdmin(admin.ModelAdmin):
    list_display = ('name', 'room', 'type', 'status', 'power', 'last_changed')
    list_filter = ('room', 'type', 'status')
    search_fields = ('name',)
    ordering = ('room', 'name')

@admin.register(EnergyUsage)
class EnergyUsageAdmin(admin.ModelAdmin):
    list_display = ('date', 'energy_kwh')
    ordering = ('-date',)

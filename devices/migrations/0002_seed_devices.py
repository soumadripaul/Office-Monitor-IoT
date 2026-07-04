from django.db import migrations

def seed_devices(apps, schema_editor):
    Device = apps.get_model('devices', 'Device')
    
    rooms = ['Drawing Room', 'Work Room 1', 'Work Room 2']
    
    devices_to_create = []
    for room in rooms:
        # 2 Fans
        for i in range(1, 3):
            devices_to_create.append(Device(
                name=f"{room} Fan {i}",
                room=room,
                type='Fan',
                status='OFF',
                power=0.00
            ))
        # 3 Lights
        for i in range(1, 4):
            devices_to_create.append(Device(
                name=f"{room} Light {i}",
                room=room,
                type='Light',
                status='OFF',
                power=0.00
            ))
            
    Device.objects.bulk_create(devices_to_create)

def remove_devices(apps, schema_editor):
    Device = apps.get_model('devices', 'Device')
    rooms = ['Drawing Room', 'Work Room 1', 'Work Room 2']
    names = []
    for room in rooms:
        for i in range(1, 3):
            names.append(f"{room} Fan {i}")
        for i in range(1, 4):
            names.append(f"{room} Light {i}")
    Device.objects.filter(name__in=names).delete()

class Migration(migrations.Migration):

    dependencies = [
        ('devices', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(seed_devices, reverse_code=remove_devices),
    ]

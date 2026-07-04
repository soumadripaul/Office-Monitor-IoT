from django.core.exceptions import ValidationError

def validate_non_negative(value):
    if value < 0:
        raise ValidationError("This value must be greater than or equal to 0.")

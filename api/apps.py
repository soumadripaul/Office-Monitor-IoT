from django.apps import AppConfig


class ApiConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "api"

    def ready(self) -> None:  # pragma: no cover - import side effect
        """Wire up the post-save / post-delete signals that drive broadcasts.

        Importing :mod:`api.signals` registers every receiver against the
        appropriate sender (``Device``, ``EnergyUsage``, ``Alert``); the
        receivers then call into :mod:`api.broadcasters` which talks to
        the channel layer configured in ``settings.CHANNEL_LAYERS``.
        """
        # Importing the module is enough — receivers are connected via decorators.
        from . import signals  # noqa: F401

from django.apps import AppConfig


class ReviewsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'reviews'
    verbose_name = 'ADB 심의 (ADB-Doc)'

    def ready(self):
        from . import signals  # noqa: F401  기준정보 이름 바뀜 → 구매 사양 글자 따라 바꿈

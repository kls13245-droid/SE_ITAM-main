from django.apps import AppConfig


class ReviewsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'reviews'
    verbose_name = 'ADB 심의 (ADB-Doc)'

    def ready(self):
        from . import signals  # noqa: F401  기준정보 이름 바뀜 → 구매 사양 글자 따라 바꿈
        from . import xlstyle
        xlstyle.install()   # 병합 칸 서식을 빠른 판으로 (결과 같음, 2026-12-21 최적화)
        from . import pptfast
        pptfast.install()   # python-pptx XML 이름 변환 결과 기억 (결과 같음, 2026-12-21 최적화)

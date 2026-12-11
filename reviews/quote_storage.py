"""견적서 원본 파일 저장소 (2026-12-11 강재규)

웹서버의 /home/mirero/ITAM_ADDFILES/estimate/<연도>/ 에 둔다 (settings.QUOTE_FILES_ROOT, 상위 ADDFILES_ROOT).
MEDIA 밖이라 주소로 바로 열리지 않고, 로그인한 사용자만 견적 API로 내려받는다.
경로는 쓸 때마다 설정에서 읽는다 (마이그레이션에 경로가 박히지 않고, 테스트의 override_settings도 따름).
"""
import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class QuoteStorage(FileSystemStorage):
    @property
    def base_location(self):
        return str(settings.QUOTE_FILES_ROOT)

    @property
    def location(self):
        return os.path.abspath(self.base_location)


def quote_storage():
    return QuoteStorage()

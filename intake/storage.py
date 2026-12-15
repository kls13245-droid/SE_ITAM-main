"""사내 입고 첨부 파일 저장소 (2026-12-15 박동인)

웹서버의 ADDFILES_ROOT/intake/<종류>/<연도>/ 에 둔다 (settings.INTAKE_FILES_ROOT).
MEDIA 밖이라 주소로 바로 열리지 않고, 로그인한 사용자만 사내 입고 API로 내려받는다.
경로는 쓸 때마다 설정에서 읽는다 (견적서 저장소 reviews/quote_storage.py와 같은 방식).
"""
import os

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible


@deconstructible
class IntakeStorage(FileSystemStorage):
    @property
    def base_location(self):
        return str(settings.INTAKE_FILES_ROOT)

    @property
    def location(self):
        return os.path.abspath(self.base_location)


def intake_storage():
    return IntakeStorage()

"""견적서 원본 파일 저장소 (2026-12-11 강재규)

웹서버의 /home/mirero/ITAM_ADDFILES/estimate/<연도>/ 에 둔다 (settings.QUOTE_FILES_ROOT).
MEDIA 밖이라 주소로 바로 열리지 않고, 로그인한 사용자만 견적 API로 내려받는다.
호출형(callable)으로 넘겨 경로가 마이그레이션에 박히지 않게 한다.
"""
from django.conf import settings
from django.core.files.storage import FileSystemStorage


def quote_storage():
    return FileSystemStorage(location=str(settings.QUOTE_FILES_ROOT))

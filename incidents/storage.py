"""서비스 레포트 첨부 저장소 (2026-12-29 박정식)

웹서버의 ADDFILES_ROOT/service_report/<발생·접수 연도>/ 에 둔다 (settings.SERVICE_REPORT_ROOT).
MEDIA 밖이라 주소로 바로 열리지 않고, 로그인한 사용자만 API로 내려받는다.
경로는 쓸 때마다 설정에서 읽는다 (intake/storage.py 와 같은 방식).
"""
import os
import uuid

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible

MAX_MB = 19   # nginx client_max_body_size 20m 안쪽
EXTENSIONS = ('pdf', 'jpg', 'jpeg', 'png', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'hwp', 'hwpx', 'txt', 'zip', 'msg', 'eml')


@deconstructible
class ReportStorage(FileSystemStorage):
    @property
    def base_location(self):
        return str(settings.SERVICE_REPORT_ROOT)

    @property
    def location(self):
        return os.path.abspath(self.base_location)


def report_storage():
    return ReportStorage()


def upload_to(obj, name):
    """원본 이름은 DB에 두고, 디스크에는 건 번호 + 임의 값으로 (한글·긴 이름·겹침 문제 없게)"""
    return f"{obj.incident.occurred_on.year}/INC{obj.incident_id}-{uuid.uuid4().hex[:8]}{os.path.splitext(name)[1].lower()}"

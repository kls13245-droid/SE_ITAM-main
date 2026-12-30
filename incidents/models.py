from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords

from .storage import report_storage, upload_to


def user_name(user):
    """화면에 보일 계정 이름: 등록된 실명(성+이름), 없으면 아이디 (corpit 과 같은 순서)"""
    return (f'{user.last_name}{user.first_name}'.strip() or user.username) if user else ''


class Incident(models.Model):
    """장애·PM 후속 조치·유지보수 한 건. 주간보고의 '[장애] 제목 | 상태' 한 줄이 된다."""
    KIND_CHOICES = [('FAULT', '장애'), ('PM', 'PM (후속 조치)'), ('MAINT', '유지 보수')]
    # 주간보고 줄 앞에 붙는 꼬리표
    KIND_TAG = {'FAULT': '장애', 'PM': 'PM', 'MAINT': '유지보수'}
    # 접수·취소 추가 (2026-12-29 박정식). 취소 = 끝난 건: 건수 표·주간보고·작업 보드에서 빼고, 연결 장비 상태는 되돌림
    STATUS_CHOICES = [('RECEIVED', '접수'), ('IN_PROGRESS', '진행 중'), ('WAIT', '대기'), ('HOLD', '보류'), ('DONE', '완료'), ('CANCELED', '취소')]
    OPEN_STATUSES = ('RECEIVED', 'IN_PROGRESS', 'WAIT', 'HOLD')
    # 유형마다 날짜 이름이 다름 (칸은 같음): 장애·PM = 발생일·조치일·완료일, 유지보수 = 접수일·진행일·완료일
    DATE_LABELS = {'MAINT': ('접수일', '진행일', '완료일')}
    # 내용 칸 (필드, 이름). 적은 칸만 주간보고 글에 나간다. 재발방지대책은 장애·PM 만
    # (2026-12-30 박정식) 이전 유지보수 웹페이지 양식을 합침: 접수 내용·결과, 완료조건·접수 정보. 유지보수 화면은 접수 내용·조치만
    DETAIL_FIELDS = (('intake_text', '접수 내용'), ('symptom', '현상'), ('cause_text', '원인'), ('action_text', '조치'),
                     ('result_text', '결과'), ('prevention', '재발방지대책'))
    CHECKS = (('RECEIVE', '접수'), ('CAUSE', '원인 분석'), ('ACTION', '조치'), ('RESULT', '결과정리'))   # 완료조건
    CHARGE_CHOICES = [('PAID', '유상'), ('FREE', '무상')]
    # 글자 칸 (필드, 이름, 최대 길이)
    INTAKE_FIELDS = (('receiver', '접수자', 50), ('requester', '요청자', 100), ('pjt_code', '프로젝트 코드', 60))
    # 원인 (2026-12-17 강민수: H/W 현황과 연동). H/W 현황 장비와 연결된 건이면 진행 중 동안 장비 상태를 바꿈 (incidents/sync.py)
    CAUSE_CHOICES = [('HW', 'H/W Parts 불량'), ('FW', 'F/W(펌웨어)'), ('OS', 'OS 문제'), ('SW', '제품·SW'), ('NET', '네트워크'), ('ETC', '기타')]

    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='FAULT', verbose_name="유형")
    title = models.CharField(max_length=200, verbose_name="제목")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='IN_PROGRESS', verbose_name="상태")
    occurred_on = models.DateField(verbose_name="발생일 (유지보수: 접수일)")
    action_on = models.DateField(null=True, blank=True, verbose_name="조치일 (유지보수: 진행일)")
    done_on = models.DateField(null=True, blank=True, verbose_name="완료일")
    checks = models.JSONField(default=list, blank=True, verbose_name="완료조건")   # 끝낸 CHECKS 키
    receiver = models.CharField(max_length=50, blank=True, default='', verbose_name="접수자")
    received_on = models.DateField(null=True, blank=True, verbose_name="접수일 (장애·PM)")   # 유지보수는 occurred_on 이 접수일
    pjt_code = models.CharField(max_length=60, blank=True, default='', db_index=True, verbose_name="프로젝트 코드")
    requester = models.CharField(max_length=100, blank=True, default='', verbose_name="요청자")
    charge = models.CharField(max_length=5, choices=CHARGE_CHOICES, blank=True, default='', verbose_name="유무상")
    due_on = models.DateField(null=True, blank=True, verbose_name="납기일")
    intake_text = models.TextField(blank=True, default='', verbose_name="접수 내용")
    result_text = models.TextField(blank=True, default='', verbose_name="결과")
    symptom = models.TextField(blank=True, default='', verbose_name="현상")
    cause_text = models.TextField(blank=True, default='', verbose_name="원인 내용")
    action_text = models.TextField(blank=True, default='', verbose_name="조치")
    prevention = models.TextField(blank=True, default='', verbose_name="재발방지대책")
    asset_name = models.CharField(max_length=200, blank=True, verbose_name="관련 장비")
    field_asset = models.ForeignKey('assets.FieldAsset', null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name='incidents', verbose_name="연결된 현장 장비")
    hide_in_report = models.BooleanField(default=False, verbose_name="주간보고에서 빼기")
    cause = models.CharField(max_length=10, choices=CAUSE_CHOICES, blank=True, default='', verbose_name="원인")
    parts = models.JSONField(default=list, blank=True, verbose_name="불량 부품")  # FieldAsset.HEALTH_PARTS 중 (원인 HW)
    asset_status_before = models.CharField(max_length=50, blank=True, verbose_name="장애 전 장비 상태")  # 완료 때 되돌릴 값
    auto_created = models.BooleanField(default=False, verbose_name="H/W 현황에서 자동 등록")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+', verbose_name="작성자")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="작성 시각")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['-occurred_on', '-id']
        verbose_name = verbose_name_plural = "장애·유지보수 건"

    @property
    def date_labels(self):
        return self.DATE_LABELS.get(self.kind, ('발생일', '조치일', '완료일'))

    def __str__(self):
        return f"[{self.KIND_TAG.get(self.kind, self.kind)}] {self.title} | {self.get_status_display()}"


class IncidentLog(models.Model):
    """진행 기록 한 줄. 주간보고에서 건 아래 들여쓴 줄이 된다."""
    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name='logs', verbose_name="건")
    date = models.DateField(null=True, blank=True, verbose_name="날짜")
    text = models.TextField(verbose_name="내용")
    level = models.PositiveSmallIntegerField(default=1, verbose_name="들여쓰기 (1~3)")
    assignee = models.CharField(max_length=50, blank=True, default='', verbose_name="담당자")   # 비어 있으면 입력자를 보여 준다 (예전 기록·자동 기록)
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+', verbose_name="입력자")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="입력 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['order', 'id']
        verbose_name = verbose_name_plural = "진행 기록"

    def __str__(self):
        return f"{self.date or ''} {self.text[:40]}"


class IncidentFile(models.Model):
    """서비스 레포트 첨부 (한 건에 여러 개). 원본은 서버 보관소에 (incidents/storage.py)"""
    incident = models.ForeignKey(Incident, on_delete=models.CASCADE, related_name='files', verbose_name="건")
    file = models.FileField(storage=report_storage, upload_to=upload_to, max_length=200, verbose_name="파일")
    file_name = models.CharField(max_length=255, verbose_name="원본 파일 이름")
    size = models.PositiveIntegerField(default=0, verbose_name="크기 (바이트)")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+', verbose_name="올린 사람")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="올린 시각")

    class Meta:
        ordering = ['id']
        verbose_name = verbose_name_plural = "서비스 레포트"

    def __str__(self):
        return self.file_name


class ReportBaseline(models.Model):
    """건수 표 보정값. ITAM 건으로 센 숫자에 더한다 (ITAM을 쓰기 전 건, 표를 직접 고친 차이).

    표에서 숫자를 직접 고치면 '고친 값 - ITAM 건으로 센 값'이 여기 저장된다.
    그래서 나중에 건이 추가·완료되어도 표가 그만큼 따라 움직인다.
    """
    year = models.PositiveIntegerField(verbose_name="연도")
    kind = models.CharField(max_length=10, choices=Incident.KIND_CHOICES, verbose_name="유형")
    done_before = models.IntegerField(default=0, verbose_name="완료 보정 (ITAM 이전 완료 건수 등)")
    adj_in_progress = models.IntegerField(default=0, verbose_name="진행 중 보정")
    adj_waiting = models.IntegerField(default=0, verbose_name="보류 및 대기 보정")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")

    class Meta:
        unique_together = [('year', 'kind')]
        ordering = ['-year', 'kind']
        verbose_name = verbose_name_plural = "이전 완료 건수"

    def __str__(self):
        return f"{self.year} {self.get_kind_display()}: {self.done_before}"


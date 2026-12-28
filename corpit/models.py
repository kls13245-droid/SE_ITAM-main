"""사내 전산 (2026-12-21 박정식 요청)

회사가 보관하거나 직접 쓰는 장비 — 전산팀 비품(사내 서버·업무용 PC 등)과 납품되지 않아 남은 장비.
고객 납품 장비(사내 입고·사이트 현황)와 표를 섞지 않는다. 설계: docs/superpowers/specs/2026-12-21-corpit-design.md

 - 키 = 관리코드(mgmt_no) + H/W S/N. PJT 코드는 없다 (납품 미진행 장비의 원래 PJT는 입고 이력 메모에만).
 - 상태: 재고(창고) → 개인 지급(사무실) / 사내 서버 운영(전산실·IDC, 랙) → 회수 → 재고 …, 고객사 공급·폐기는 끝.
 - 위치·랙은 사이트 현황(Campus·Building·Rack)과 따로 둔다 (사내 입고 IntakeRack 과 같은 방식).
"""
from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords


class CorpLocation(models.Model):
    OFFICE, WAREHOUSE, ROOM, IDC = 'OFFICE', 'WAREHOUSE', 'ROOM', 'IDC'
    KIND_CHOICES = [(OFFICE, '사무실'), (WAREHOUSE, '창고'), (ROOM, '사내 전산실'), (IDC, '외부 IDC')]

    name = models.CharField(max_length=100, unique=True, verbose_name="위치 이름")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, verbose_name="종류")
    address = models.CharField(max_length=200, blank=True, verbose_name="주소")
    note = models.CharField(max_length=300, blank=True, verbose_name="메모")
    is_active = models.BooleanField(default=True, verbose_name="사용")
    history = HistoricalRecords()

    class Meta:
        ordering = ['kind', 'name']
        verbose_name = verbose_name_plural = "사내 전산 위치"

    def __str__(self):
        return self.name


class CorpRack(models.Model):
    location = models.ForeignKey(CorpLocation, on_delete=models.PROTECT, related_name='racks', verbose_name="위치")
    name = models.CharField(max_length=50, verbose_name="랙 이름")
    total_u = models.PositiveIntegerField(default=42, verbose_name="총 U 높이")
    floor = models.CharField(max_length=20, blank=True, verbose_name="층")
    room = models.CharField(max_length=50, blank=True, verbose_name="구역")
    note = models.CharField(max_length=300, blank=True, verbose_name="메모")
    history = HistoricalRecords()

    class Meta:
        ordering = ['location', 'name']
        constraints = [models.UniqueConstraint(fields=['location', 'name'], name='corpit_rack_unique_name')]
        verbose_name = verbose_name_plural = "사내 전산 랙"

    def __str__(self):
        return f'{self.location.name} - {self.name}'


class CorpAsset(models.Model):
    KIND_CHOICES = [('server', '서버'), ('desktop', '데스크톱'), ('notebook', '노트북'), ('etc', '기타')]
    MGMT_PREFIX = {'server': 'SV', 'desktop': 'PC', 'notebook': 'NB', 'etc': 'ET'}
    SOURCE_CHOICES = [('purchase', '비품 구매'), ('undelivered', '납품 미진행')]
    STOCK, ASSIGNED, INSERVICE, SUPPLIED, DISPOSED = 'STOCK', 'ASSIGNED', 'INSERVICE', 'SUPPLIED', 'DISPOSED'
    STATUS_CHOICES = [(STOCK, '재고'), (ASSIGNED, '개인 지급'), (INSERVICE, '사내 서버 운영'),
                      (SUPPLIED, '고객사 공급'), (DISPOSED, '폐기')]

    mgmt_no = models.CharField(max_length=30, unique=True, verbose_name="관리코드")
    serial_number = models.CharField(max_length=100, unique=True, verbose_name="H/W S/N")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, verbose_name="구분")
    maker = models.CharField(max_length=50, blank=True, verbose_name="제조사")
    model_name = models.CharField(max_length=150, blank=True, verbose_name="모델")
    cpu = models.CharField(max_length=150, blank=True, verbose_name="CPU")
    memory = models.CharField(max_length=100, blank=True, verbose_name="메모리")
    disk = models.CharField(max_length=150, blank=True, verbose_name="디스크")
    os = models.CharField(max_length=100, blank=True, verbose_name="OS")
    hostname = models.CharField(max_length=150, blank=True, verbose_name="호스트명")
    ip = models.CharField(max_length=200, blank=True, verbose_name="IP")
    purchased_on = models.DateField(null=True, blank=True, verbose_name="구매일")
    vendor = models.CharField(max_length=100, blank=True, verbose_name="구매처")
    warranty_until = models.DateField(null=True, blank=True, verbose_name="워런티 만료일")
    team = models.CharField(max_length=100, db_index=True, verbose_name="운영 팀")
    manager_main = models.CharField(max_length=50, db_index=True, verbose_name="관리 담당 (정)")
    manager_sub = models.CharField(max_length=50, blank=True, db_index=True, verbose_name="관리 담당 (부)")
    source = models.CharField(max_length=12, choices=SOURCE_CHOICES, default='purchase', verbose_name="출처")
    intake_server = models.OneToOneField('intake.IntakeServer', on_delete=models.SET_NULL, null=True, blank=True,
                                         related_name='corp_asset', verbose_name="사내 입고 장비 (납품 미진행)")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STOCK, db_index=True, verbose_name="상태")
    location = models.ForeignKey(CorpLocation, on_delete=models.PROTECT, null=True, blank=True,
                                 related_name='assets', verbose_name="운영 위치")
    rack = models.ForeignKey(CorpRack, on_delete=models.PROTECT, null=True, blank=True, related_name='assets', verbose_name="랙")
    start_u = models.PositiveIntegerField(null=True, blank=True, verbose_name="시작 U")
    size_u = models.PositiveIntegerField(default=1, verbose_name="크기 (U)")
    user_name = models.CharField(max_length=50, blank=True, verbose_name="사용자")
    dept = models.CharField(max_length=100, blank=True, verbose_name="부서")
    purpose = models.CharField(max_length=200, blank=True, verbose_name="용도")
    pm_cycle_months = models.PositiveIntegerField(null=True, blank=True, verbose_name="PM 주기 (개월)")
    note = models.TextField(blank=True, verbose_name="메모")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="만든 시각")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['mgmt_no']
        verbose_name = verbose_name_plural = "사내 전산 장비"

    def __str__(self):
        return self.mgmt_no


class CorpEvent(models.Model):
    KIND_CHOICES = [
        ('IN_PURCHASE', '구매 입고'), ('IN_UNDELIVERED', '납품 미진행 전환'), ('IN_RETURN', '회수'),
        ('OUT_ASSIGN', '개인 지급'), ('OUT_SERVER', '사내 서버 투입'), ('OUT_SUPPLY', '고객사 공급'),
        ('OUT_DISPOSE', '폐기'), ('MOVE', '위치 이동'),
    ]
    asset = models.ForeignKey(CorpAsset, on_delete=models.CASCADE, related_name='events', verbose_name="장비")
    kind = models.CharField(max_length=15, choices=KIND_CHOICES, verbose_name="종류")
    date = models.DateField(verbose_name="일자")
    from_where = models.CharField(max_length=200, blank=True, verbose_name="출발")
    to_where = models.CharField(max_length=200, blank=True, verbose_name="도착")
    party = models.CharField(max_length=200, blank=True, verbose_name="상대 (사용자·부서 / 고객사·사이트)")
    note = models.TextField(blank=True, verbose_name="메모")
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="처리자")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']
        verbose_name = verbose_name_plural = "사내 전산 이력"


class CorpPM(models.Model):
    RESULT_CHOICES = [('ok', '정상'), ('fixed', '조치'), ('issue', '이상')]
    asset = models.ForeignKey(CorpAsset, on_delete=models.CASCADE, related_name='pms', verbose_name="장비")
    date = models.DateField(verbose_name="점검일")
    items = models.JSONField(default=list, blank=True, verbose_name="점검 항목")
    result = models.CharField(max_length=6, choices=RESULT_CHOICES, default='ok', verbose_name="결과")
    worker = models.CharField(max_length=50, blank=True, verbose_name="담당자")
    note = models.TextField(blank=True, verbose_name="메모")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-id']
        verbose_name = verbose_name_plural = "사내 전산 PM"


class CorpVendor(models.Model):
    """사내 전산 외주 항목별 대표 연락처 (2026-12-29 박정식) — 서버 / NETWORK / GW …"""
    category = models.CharField(max_length=50, unique=True, verbose_name="항목")
    company = models.CharField(max_length=100, blank=True, verbose_name="업체명")
    sales_name = models.CharField(max_length=50, blank=True, verbose_name="영업 담당")
    sales_phone = models.CharField(max_length=100, blank=True, verbose_name="영업 전화")
    maint_name = models.CharField(max_length=50, blank=True, verbose_name="유지보수 담당")
    maint_phone = models.CharField(max_length=100, blank=True, verbose_name="유지보수 전화")
    note = models.CharField(max_length=300, blank=True, verbose_name="메모")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="수정한 사람")
    history = HistoricalRecords()

    class Meta:
        ordering = ['order', 'id']
        verbose_name = verbose_name_plural = "사내 전산 외주 연락처"

    def __str__(self):
        return self.category

"""수명 주기·S/W 관리대장 (2026-12-09, 박정식 요청)

monday '[라이센스]구독 라이센스 관리' 보드를 대신하고, 보드가 없던 영구 라이선스와 장비별 워런티를 더한다.

기록 방식: **날짜를 고치지 않고 기간을 한 줄씩 쌓는다.**
  - 구독을 갱신하거나 유지보수·워런티를 연장하면 기간 줄을 새로 추가한다.
  - 지금 만료일 = 가장 늦게 끝나는 기간 줄의 종료일. 상태(사용 중·만료 임박·만료·지원 종료)는 저장하지 않고 계산한다.

라이선스 키는 암호화해 저장하고(crypto.py), 보기·복사할 때마다 열람 기록(LicenseKeyAccess)을 남긴다.
장비 연결은 장비 표 통합 결정 전이라 제조사 S/N 글자로 한다 (개념설계 14장 1번).
"""
from django.conf import settings
from django.db import models
from simple_history.models import HistoricalRecords


class License(models.Model):
    """S/W 라이선스 (구매 단위 1건 = 1줄). 고객사에 납품한 구매 S/W(OS·가상화·상용 SW)만."""
    KIND_CHOICES = [('subscription', '구독'), ('perpetual', '영구')]
    # 수량 기준: 심의 License basis와 같은 뜻의 큰 분류
    BASIS_CHOICES = [('core', 'Core'), ('socket', 'Socket'), ('cpu', 'CPU'), ('vm', 'VM'), ('server', '서버(대)'),
                     ('user', '사용자'), ('device', '장비'), ('ha', '이중화'), ('etc', '기타')]
    # 영구 라이선스 형태: OEM·DSP는 처음 설치한 장비에 귀속(다른 장비로 옮길 수 없음)
    FORM_CHOICES = [('oem', 'OEM'), ('dsp', 'DSP (H/W 번들)'), ('vl', 'VL (볼륨)'), ('retail', '리테일'), ('etc', '기타')]
    BOUND_FORMS = ('oem', 'dsp')

    kind = models.CharField(max_length=12, choices=KIND_CHOICES, verbose_name="유형")
    name = models.CharField(max_length=150, blank=True, verbose_name="관리 이름 (예: NRD-V vSphere)")
    product = models.ForeignKey('catalog.PartCode', on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='licenses', verbose_name="제품 (CIS 품목)")
    product_name = models.CharField(max_length=200, verbose_name="제품명")
    maker = models.CharField(max_length=50, blank=True, verbose_name="제조사")
    version = models.CharField(max_length=50, blank=True, verbose_name="버전")
    edition = models.CharField(max_length=80, blank=True, verbose_name="에디션")
    basis = models.CharField(max_length=10, choices=BASIS_CHOICES, default='core', verbose_name="수량 기준")
    quantity = models.PositiveIntegerField(default=0, verbose_name="수량")
    pjt = models.ForeignKey('core.PjtCode', on_delete=models.SET_NULL, null=True, blank=True,
                            related_name='licenses', verbose_name="PJT 코드")
    customer = models.CharField(max_length=100, blank=True, verbose_name="고객사·현장 (PJT가 없을 때)")
    supplier = models.CharField(max_length=100, blank=True, verbose_name="공급사")
    # 영구 전용
    form = models.CharField(max_length=8, choices=FORM_CHOICES, blank=True, verbose_name="라이선스 형태 (영구)")
    certificate_no = models.CharField(max_length=150, blank=True, verbose_name="증서·COA 번호")
    account_no = models.CharField(max_length=150, blank=True, verbose_name="계약·계정 번호")
    evidence = models.CharField(max_length=255, blank=True, verbose_name="증빙 보관 위치")
    purchased_on = models.DateField(null=True, blank=True, verbose_name="구매일")
    retired = models.BooleanField(default=False, verbose_name="폐기")
    note = models.TextField(blank=True, verbose_name="메모")
    source = models.CharField(max_length=100, blank=True, verbose_name="들어온 곳 (monday 이관 등)")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="등록자")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="등록 시각")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['kind', 'product_name', 'name', 'id']
        verbose_name = verbose_name_plural = "S/W 라이선스"

    def __str__(self):
        return f"{self.name or self.product_name} ({self.get_kind_display()})"

    @property
    def bound_to_device(self):
        return self.kind == 'perpetual' and self.form in self.BOUND_FORMS


class LicensePeriod(models.Model):
    """라이선스 기간 1회 (갱신·연장마다 1줄). 구독 = 사용 기간, 영구 = 유지보수(기술지원·업그레이드 권리) 기간."""
    KIND_CHOICES = [('use', '사용 기간 (구독)'), ('support', '유지보수 기간')]
    REASON_CHOICES = [('new', '신규'), ('renew', '갱신'), ('extend', '연장'), ('fix', '정정'), ('import', '이관')]

    license = models.ForeignKey(License, on_delete=models.CASCADE, related_name='periods', verbose_name="라이선스")
    kind = models.CharField(max_length=8, choices=KIND_CHOICES, verbose_name="구분")
    start = models.DateField(null=True, blank=True, verbose_name="시작일")
    end = models.DateField(verbose_name="종료일")
    contract_no = models.CharField(max_length=150, blank=True, verbose_name="계약·주문 번호")
    reason = models.CharField(max_length=8, choices=REASON_CHOICES, default='new', verbose_name="사유")
    note = models.CharField(max_length=255, blank=True, verbose_name="메모")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="처리자")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="입력 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['license', '-end', '-id']
        verbose_name = verbose_name_plural = "라이선스 기간"


class LicenseAllocation(models.Model):
    """라이선스 할당 (설치 1건). 해제일이 비어 있으면 지금 쓰는 중."""
    TARGET_CHOICES = [('device', '장비 (S/N)'), ('vm', 'VM')]

    license = models.ForeignKey(License, on_delete=models.CASCADE, related_name='allocations', verbose_name="라이선스")
    target = models.CharField(max_length=6, choices=TARGET_CHOICES, default='device', verbose_name="대상")
    serial_number = models.CharField(max_length=100, blank=True, db_index=True, verbose_name="장비 S/N")
    hostname = models.CharField(max_length=150, blank=True, verbose_name="호스트명 (VM이면 VM 이름)")
    quantity = models.PositiveIntegerField(default=1, verbose_name="사용 수량")
    installed_version = models.CharField(max_length=50, blank=True, verbose_name="설치 버전")
    start = models.DateField(null=True, blank=True, verbose_name="설치일")
    end = models.DateField(null=True, blank=True, verbose_name="해제일")
    note = models.CharField(max_length=255, blank=True, verbose_name="메모")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="입력 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['license', 'end', 'hostname', 'id']
        verbose_name = verbose_name_plural = "라이선스 할당"


class LicenseKey(models.Model):
    """라이선스 키 (암호화 저장). 화면에는 끝 4자리만 보이고, '보기'를 누르면 열람 기록을 남기고 보여 준다."""
    license = models.ForeignKey(License, on_delete=models.CASCADE, related_name='keys', verbose_name="라이선스")
    label = models.CharField(max_length=100, blank=True, verbose_name="구분 (예: vCenter, 호스트 1)")
    secret = models.TextField(verbose_name="암호화한 키")
    hint = models.CharField(max_length=8, blank=True, verbose_name="끝 4자리")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="등록자")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="등록 시각")

    class Meta:
        ordering = ['license', 'id']
        verbose_name = verbose_name_plural = "라이선스 키"


class LicenseKeyAccess(models.Model):
    """라이선스 키 열람 기록. 키를 지워도 기록은 남는다 (key는 SET_NULL, 라이선스·구분은 글자로 복사)."""
    ACTION_CHOICES = [('create', '등록'), ('view', '보기'), ('copy', '복사'), ('delete', '삭제'), ('import', '이관')]

    key = models.ForeignKey(LicenseKey, on_delete=models.SET_NULL, null=True, blank=True, related_name='accesses',
                            verbose_name="키")
    license = models.ForeignKey(License, on_delete=models.SET_NULL, null=True, blank=True, related_name='key_accesses',
                                verbose_name="라이선스")
    key_label = models.CharField(max_length=150, blank=True, verbose_name="키 (기록용 글자)")
    action = models.CharField(max_length=8, choices=ACTION_CHOICES, verbose_name="동작")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='+', verbose_name="사용자")
    at = models.DateTimeField(auto_now_add=True, verbose_name="시각")

    class Meta:
        ordering = ['-at', '-id']
        verbose_name = verbose_name_plural = "라이선스 키 열람 기록"


class WarrantyPeriod(models.Model):
    """장비별 워런티 기간 1회 (최초·연장마다 1줄). 지금 워런티 종료 = 같은 S/N의 가장 늦은 종료일."""
    REASON_CHOICES = [('initial', '최초'), ('extend', '연장'), ('fix', '정정'), ('import', '이관')]

    serial_number = models.CharField(max_length=100, db_index=True, verbose_name="장비 S/N")
    hostname = models.CharField(max_length=150, blank=True, verbose_name="호스트명")
    maker = models.CharField(max_length=50, blank=True, verbose_name="제조사")
    model_name = models.CharField(max_length=150, blank=True, verbose_name="모델")
    start = models.DateField(null=True, blank=True, verbose_name="시작일")
    end = models.DateField(verbose_name="종료일")
    grade = models.CharField(max_length=100, blank=True, verbose_name="등급 (예: 3년 NBD)")
    part = models.ForeignKey('catalog.PartCode', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                             verbose_name="워런티 품목 (CIS)")
    contract_no = models.CharField(max_length=150, blank=True, verbose_name="계약 번호")
    reason = models.CharField(max_length=8, choices=REASON_CHOICES, default='initial', verbose_name="사유")
    note = models.CharField(max_length=255, blank=True, verbose_name="메모")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="처리자")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="입력 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['serial_number', '-end', '-id']
        verbose_name = verbose_name_plural = "워런티 기간"

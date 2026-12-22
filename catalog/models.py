from django.db import models
from simple_history.models import HistoricalRecords


# ---------------------------------------------------------------------------
# 기준정보 (2026-12-08 DB 재설계로 reviews 앱에서 옮김)
#   입고·셋업도 같이 쓰므로 심의(reviews)와 따로 둔다.
#   DB 표 이름은 예전 그대로(reviews_*) 두어 데이터를 옮기지 않는다 (Meta.db_table, history table_name).
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# 기준정보: 심의 매크로 엑셀의 '이름 관리자' 항목을 옮겨 온 것
# ---------------------------------------------------------------------------
class PartCode(models.Model):
    """품목별 CIS 코드 (이름 관리자의 code_* 항목, DB 시트 G·H열)"""
    name = models.CharField(max_length=150, verbose_name="품목")
    key = models.CharField(max_length=150, blank=True, verbose_name="이름 관리자 이름 (예: code_R660)")
    # 벤더(제조사): 같은 품목이라도 벤더마다 CIS가 다를 때 (예: SSD 480 DELL / HPE). 비우면 공통.
    #   PPT·배포용 엑셀은 서버·스토리지 제조사와 같은 벤더 줄을 먼저 찾고, 없으면 공통 줄을 쓴다
    vendor = models.CharField(max_length=50, blank=True, verbose_name="벤더 (비우면 공통)")
    # 용도 (2026-12-22): 같은 용량이라도 서버용과 스토리지용은 CIS가 다르다. 비우면 공통
    USAGE_CHOICES = [('server', '서버'), ('storage', '스토리지')]
    usage = models.CharField(max_length=10, choices=USAGE_CHOICES, blank=True, default='', verbose_name="용도 (비우면 공통)")
    cis_code = models.CharField(max_length=50, blank=True, verbose_name="CIS 코드")
    # 확인 상태 (2026-12-22): 비우면 아직 확인 안 함. 코드를 바꾸면 다시 비운다
    VERIFY_CHOICES = [('suspect', '오류 의심'), ('ok', '확정')]
    verify = models.CharField(max_length=10, choices=VERIFY_CHOICES, blank=True, default='', verbose_name="CIS 확인 상태")
    customer_name = models.CharField(max_length=150, blank=True, default='', verbose_name="고객사 등록명")
    # 분류: monday 'SE파트 - CIS코드 관리' 보드의 그룹과 같게 나눈다
    CATEGORY_CHOICES = [
        ('server', '서버'), ('storage', '스토리지'), ('cpu', 'CPU'), ('memory', '메모리'), ('gpu', 'GPU'),
        ('disk', 'DISK'), ('software', 'Software'), ('etc', 'ETC'), ('warranty', 'Warranty'), ('mirero', '미래로'),
    ]
    # 출처: CIS 코드를 어디서 받아 넣었는지 (마지막으로 코드를 넣은 곳)
    SOURCE_CHOICES = [('macro', '매크로 엑셀'), ('manual', '화면 입력'), ('ppt', '심의 PPT'), ('monday', 'monday 보드')]
    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES, blank=True, verbose_name="분류")
    # ETC 세부 구분 (2026-12-22). 심의·monday 분류는 ETC 그대로 두고 화면에서만 나눈다. 비우면 모델 Spec·심의 줄로 자동 판단
    SUBTYPE_CHOICES = [('switch', '스위치'), ('san', 'SAN 스위치'), ('rack', 'Rack'), ('kvm', 'KVM'), ('pdu', 'PDU'), ('other', '기타')]
    subtype = models.CharField(max_length=10, choices=SUBTYPE_CHOICES, blank=True, verbose_name="ETC 구분 (비우면 자동)")
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, blank=True, verbose_name="CIS 출처")
    source_note = models.CharField(max_length=255, blank=True, verbose_name="출처 메모 (PPT 파일·monday 품목 이름)")
    source_date = models.DateField(null=True, blank=True, verbose_name="출처 기준일 (monday 업데이트 날짜 등)")
    monday_item_id = models.CharField(max_length=30, blank=True, verbose_name="monday 품목 번호")
    monday_status = models.CharField(max_length=20, blank=True, verbose_name="monday 상태 (사용·단종·불확실)")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords(table_name='reviews_historicalpartcode')

    class Meta:
        db_table = 'reviews_partcode'
        ordering = ['name', 'vendor', 'usage']
        unique_together = [('name', 'vendor', 'usage')]
        verbose_name = verbose_name_plural = "품목 CIS 코드"

    def __str__(self):
        return f"{self.name}{' ' + self.vendor if self.vendor else ''} ({self.cis_code or '코드 없음'})"


class ValueAlias(models.Model):
    """같은 품목의 다른 표기 (예: PPT 'DDR5_32GB' = 기준정보 'DDR5_32').
    구매 사양 화면에서 '기존 항목과 같음'을 고르면 생기고, 다음 PPT 가져오기부터 자동으로 바꿔 넣는다."""
    list_name = models.CharField(max_length=150, verbose_name="선택 목록 (예: MEMORY)")
    alias = models.CharField(max_length=150, verbose_name="다른 표기 (PPT 글자)")
    value = models.CharField(max_length=150, verbose_name="기준정보 값")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords(table_name='reviews_historicalvaluealias')

    class Meta:
        db_table = 'reviews_valuealias'
        ordering = ['list_name', 'alias']
        unique_together = [('list_name', 'alias')]
        verbose_name = verbose_name_plural = "기준정보 별칭"

    def __str__(self):
        return f"{self.list_name}: {self.alias} → {self.value}"


class MasterList(models.Model):
    """선택 목록 (이름 관리자의 범위 이름. 예: 제조사_서버, 서버모델_DELL, OS, List_R760)"""
    name = models.CharField(max_length=150, unique=True, verbose_name="이름")
    group = models.CharField(max_length=50, blank=True, verbose_name="분류")
    values = models.JSONField(default=list, blank=True, verbose_name="값 목록")
    source = models.CharField(max_length=200, blank=True, verbose_name="원본 범위 (예: DB!$B$2:$B$3)")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords(table_name='reviews_historicalmasterlist')

    class Meta:
        db_table = 'reviews_masterlist'
        ordering = ['group', 'name']
        verbose_name = verbose_name_plural = "선택 목록"

    def __str__(self):
        return self.name


class CpuSpec(models.Model):
    """CPU 호환 모델 시트 (CPU 이름 → 클럭, 코어 수)"""
    name = models.CharField(max_length=150, unique=True, verbose_name="CPU")
    clock = models.CharField(max_length=30, blank=True, verbose_name="클럭 (GHz)")
    cores = models.CharField(max_length=30, blank=True, verbose_name="코어 수")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords(table_name='reviews_historicalcpuspec')

    class Meta:
        db_table = 'reviews_cpuspec'
        ordering = ['name']
        verbose_name = verbose_name_plural = "CPU 사양"

    def __str__(self):
        return self.name


# ---------------------------------------------------------------------------
# 서버 모델별 PCIe 슬롯 (구매 사양의 NIC·HBA·GPU 장착 가능 여부 검사용)
#   기존 표는 건드리지 않는 추가 표. 슬롯 구성은 JSON 한 칸에 담아 DB 구조를 바꿀 때 옮기기 쉽게 둔다.
# ---------------------------------------------------------------------------
class ServerSlotSpec(models.Model):
    """서버 모델 하나의 PCIe 슬롯 정보 (제조사 공개 사양서 기준 초안 + 사용자 확인)

    configs   : 라이저 구성 목록. 앞에 있는 구성부터 맞춰 본다.
                [{"name": "라이저 1+2 (기본)", "slots": [{"lanes": "x16", "height": "FH", "cpu2": false}, ...]}]
                height: FH(전체 높이) / LP(로우 프로파일) / ""(사양서에 없음)
                cpu2  : 두 번째 CPU가 있어야 쓰는 슬롯
    nic_slots : 전용 NIC 슬롯 (OCP 3.0 / rNDC / FlexibleLOM). PCIe 슬롯과 따로 센다.
                [{"kind": "OCP 3.0", "cpu2": false}]
    """
    STATUS_CHOICES = [('DRAFT', '사양서 초안'), ('CHECK', '확인 필요'), ('OK', '확인 완료')]

    model = models.CharField(max_length=100, unique=True, verbose_name="서버 모델 (선택 목록 값과 같게)")
    maker = models.CharField(max_length=50, blank=True, verbose_name="제조사")
    sockets = models.PositiveSmallIntegerField(default=2, verbose_name="CPU 소켓 수")
    configs = models.JSONField(default=list, blank=True, verbose_name="라이저 구성별 PCIe 슬롯")
    nic_slots = models.JSONField(default=list, blank=True, verbose_name="전용 NIC 슬롯 (OCP·rNDC·FlexibleLOM)")
    gpu_note = models.CharField(max_length=255, blank=True, verbose_name="GPU 장착 메모")
    status = models.CharField(max_length=5, choices=STATUS_CHOICES, default='DRAFT', verbose_name="확인 상태")
    note = models.TextField(blank=True, verbose_name="확인할 점·메모")
    source = models.CharField(max_length=500, blank=True, verbose_name="근거 (제조사 사양서 주소)")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords(table_name='reviews_historicalserverslotspec')

    class Meta:
        db_table = 'reviews_serverslotspec'
        ordering = ['maker', 'model']
        verbose_name = verbose_name_plural = "서버 PCIe 슬롯"

    def __str__(self):
        return self.model


# ---------------------------------------------------------------------------
# NW·ETC 모델 ↔ Spec 연결 (구매 사양에서 모델을 고르면 Spec을 자동으로 채움)
#   선택 목록(모델_{구분}_{제조사}, Spec_{구분}_{제조사})은 제조사 단위라 어느 모델이 어느 Spec인지 모른다.
#   그 짝을 따로 적어 두는 추가 표. 기존 표는 바꾸지 않는다.
# ---------------------------------------------------------------------------
class ModelSpecLink(models.Model):
    """모델 하나의 기준 Spec (제조사 공식 사양 기준 초안 + 사용자 확인)
    group: 선택 목록 이름의 가운데 부분 (스위치 / Rack / KVM / 기타). NW와 ETC의 SAN은 '스위치'"""
    STATUS_CHOICES = [('DRAFT', '초안'), ('OK', '확인')]

    group = models.CharField(max_length=20, verbose_name="구분 (스위치·Rack·KVM·기타)")
    maker = models.CharField(max_length=50, verbose_name="제조사 (선택 목록 이름과 같게)")
    model = models.CharField(max_length=100, verbose_name="모델 (선택 목록 값과 같게)")
    spec = models.CharField(max_length=150, verbose_name="Spec (선택 목록 값과 같게)")
    status = models.CharField(max_length=5, choices=STATUS_CHOICES, default='DRAFT', verbose_name="확인 상태")
    source = models.CharField(max_length=500, blank=True, verbose_name="출처 (제조사 공식 사양 주소)")
    checked_on = models.DateField(null=True, blank=True, verbose_name="확인일")
    note = models.TextField(blank=True, verbose_name="메모")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords(table_name='reviews_historicalmodelspeclink')

    class Meta:
        db_table = 'reviews_modelspeclink'
        ordering = ['group', 'maker', 'model']
        verbose_name = verbose_name_plural = "모델별 Spec"

    def __str__(self):
        return f'{self.maker} {self.model}'


# ---------------------------------------------------------------------------
# 모델 수명 주기 (2026-12-09): monday 'SE파트 - H/W EOL 및 EOSL' 보드를 대신한다
#   - 제조사가 모델 단위로 발표하는 EOL(판매 종료)·EOSL(기술지원 종료)을 모델마다 한 줄로 둔다.
#   - 장비는 모델 이름으로 따라간다 (장비마다 날짜를 적지 않음).
#   - 날짜를 바꿀 때는 사유를 받아 변경 이력(history_change_reason)에 남긴다.
#   - S/W(OS·가상화 버전)의 지원 종료도 분류 'software'로 같은 표에 둔다.
# ---------------------------------------------------------------------------
class ModelLifecycle(models.Model):
    CATEGORY_CHOICES = [
        ('server', '서버'), ('storage', '스토리지'), ('gpu', 'GPU'), ('switch', '스위치'),
        ('software', 'S/W'), ('etc', '기타'),
    ]
    # 발표 상태: 날짜가 비어 있을 때 '아직 발표 없음'과 '아직 안 적음'을 구분한다
    ANNOUNCE_CHOICES = [('announced', '발표됨'), ('none', '미발표'), ('unknown', '미확인')]

    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES, verbose_name="분류")
    maker = models.CharField(max_length=50, verbose_name="제조사")
    model = models.CharField(max_length=150, verbose_name="모델")
    eol_date = models.DateField(null=True, blank=True, verbose_name="EOL (판매 종료)")
    eosl_date = models.DateField(null=True, blank=True, verbose_name="EOSL (기술지원 종료)")
    announce = models.CharField(max_length=10, choices=ANNOUNCE_CHOICES, default='unknown', verbose_name="발표 상태")
    successor = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='predecessors', verbose_name="대체 모델")
    source = models.CharField(max_length=255, blank=True, verbose_name="출처 (제조사 공지 링크·문서)")
    checked_on = models.DateField(null=True, blank=True, verbose_name="마지막 확인일")
    note = models.TextField(blank=True, verbose_name="메모")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['category', 'maker', 'model']
        unique_together = [('category', 'maker', 'model')]
        verbose_name = verbose_name_plural = "모델 수명 주기 (EOL·EOSL)"

    def __str__(self):
        return f"{self.maker} {self.model}"


class DirectPrice(models.Model):
    """직접 구매 단가 (2026-12-11 강재규): Windows Server·Oracle 등 우리가 직접 사는 라이선스.
    업체 견적에 OEM 줄이 없으면 이 단가 × 사양 수량을 비용 표에 넣는다. key = reviews.spec.SW_PRODUCTS 키"""
    key = models.CharField(max_length=30, unique=True, verbose_name="제품 키 (win_vl·win_dsp·oracle_ee …)")
    unit_price = models.FloatField(null=True, blank=True, verbose_name="단가 (원, 공급가)")
    unit_note = models.CharField(max_length=50, blank=True, verbose_name="단위 (예: 2Core당 1 Copy)")
    base_date = models.DateField(null=True, blank=True, verbose_name="기준일")
    note = models.CharField(max_length=255, blank=True, verbose_name="메모")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['key']
        verbose_name = verbose_name_plural = "직접 구매 단가"

    def __str__(self):
        return f"{self.key} {self.unit_price or ''}"


# ---------------------------------------------------------------------------
# CPU 성능 점수 (SPEC CPU 결과, 2026-12-15 강재규)
#   spec.org 'Dump All Records As CSV' 파일을 받은 그대로(필요한 칸만) 넣어 두고 점수는 계산해서 쓴다.
#   고객사(삼성전자) 계산식: CPU 모델 + Chips 수가 같은 결과 → 4종(int·fp × rate·speed)마다 Base 평균 → 그 4개 값의 평균.
#   SPEC CPU 2017은 2026-11-17 은퇴 → 마지막 파일(2026-12-14)을 고정본으로 보관 (이전 세대 CPU 비교용).
#   CPU 2026 결과는 점수 단위가 달라 2017과 섞지 않는다 (같이 보관만).
# ---------------------------------------------------------------------------
class SpecSnapshot(models.Model):
    """spec.org에서 받은 결과 파일 한 개 (받은 날짜별)"""
    SUITE_CHOICES = [('cpu2017', 'SPEC CPU 2017'), ('cpu2026', 'SPEC CPU 2026')]
    suite = models.CharField(max_length=10, choices=SUITE_CHOICES, verbose_name="벤치마크")
    file_name = models.CharField(max_length=200, verbose_name="파일 이름")
    downloaded_on = models.DateField(null=True, blank=True, verbose_name="받은 날짜 (파일 이름 기준)")
    row_count = models.PositiveIntegerField(default=0, verbose_name="결과 건수")
    is_active = models.BooleanField(default=False, verbose_name="점수 계산에 사용")
    note = models.CharField(max_length=255, blank=True, verbose_name="메모")
    imported_at = models.DateTimeField(auto_now=True, verbose_name="가져온 시각")

    class Meta:
        ordering = ['suite', '-downloaded_on']
        unique_together = [('suite', 'file_name')]
        verbose_name = verbose_name_plural = "SPEC 결과 파일"

    def __str__(self):
        return f"{self.get_suite_display()} {self.downloaded_on or self.file_name}"


class SpecResult(models.Model):
    """SPEC 결과 1건 (spec.org CSV 한 줄)"""
    snapshot = models.ForeignKey(SpecSnapshot, on_delete=models.CASCADE, related_name='results', verbose_name="결과 파일")
    benchmark = models.CharField(max_length=20, verbose_name="종류 (CINT2017rate 등)")
    processor = models.CharField(max_length=150, verbose_name="Processor")
    chips = models.PositiveSmallIntegerField(null=True, verbose_name="# Chips")
    cores = models.PositiveIntegerField(null=True, verbose_name="# Cores")
    threads_per_core = models.PositiveSmallIntegerField(null=True, verbose_name="# Threads per core")
    base = models.FloatField(null=True, verbose_name="Base Result")
    peak = models.FloatField(null=True, verbose_name="Peak Result")
    vendor = models.CharField(max_length=100, blank=True, verbose_name="Hardware Vendor")
    system = models.CharField(max_length=255, blank=True, verbose_name="System")
    published = models.CharField(max_length=10, blank=True, verbose_name="Published (예: Jan-2025)")
    disclosure = models.CharField(max_length=150, blank=True, verbose_name="결과 페이지 (spec.org 경로)")

    class Meta:
        indexes = [models.Index(fields=['snapshot', 'processor', 'chips'])]
        verbose_name = verbose_name_plural = "SPEC 결과"

    def __str__(self):
        return f"{self.processor} ×{self.chips} {self.benchmark} {self.base}"

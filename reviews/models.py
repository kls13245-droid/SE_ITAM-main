from django.db import models
from simple_history.models import HistoricalRecords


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
    cis_code = models.CharField(max_length=50, blank=True, verbose_name="CIS 코드")
    # 분류: monday 'SE파트 - CIS코드 관리' 보드의 그룹과 같게 나눈다
    CATEGORY_CHOICES = [
        ('server', '서버'), ('storage', '스토리지'), ('cpu', 'CPU'), ('memory', '메모리'), ('gpu', 'GPU'),
        ('disk', 'DISK'), ('software', 'Software'), ('etc', 'ETC'), ('warranty', 'Warranty'), ('mirero', '미래로'),
    ]
    # 출처: CIS 코드를 어디서 받아 넣었는지 (마지막으로 코드를 넣은 곳)
    SOURCE_CHOICES = [('macro', '매크로 엑셀'), ('manual', '화면 입력'), ('ppt', '심의 PPT'), ('monday', 'monday 보드')]
    category = models.CharField(max_length=10, choices=CATEGORY_CHOICES, blank=True, verbose_name="분류")
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, blank=True, verbose_name="CIS 출처")
    source_note = models.CharField(max_length=255, blank=True, verbose_name="출처 메모 (PPT 파일·monday 품목 이름)")
    source_date = models.DateField(null=True, blank=True, verbose_name="출처 기준일 (monday 업데이트 날짜 등)")
    monday_item_id = models.CharField(max_length=30, blank=True, verbose_name="monday 품목 번호")
    monday_status = models.CharField(max_length=20, blank=True, verbose_name="monday 상태 (사용·단종·불확실)")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['name', 'vendor']
        unique_together = [('name', 'vendor')]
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
    history = HistoricalRecords()

    class Meta:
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
    history = HistoricalRecords()

    class Meta:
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
    history = HistoricalRecords()

    class Meta:
        ordering = ['name']
        verbose_name = verbose_name_plural = "CPU 사양"

    def __str__(self):
        return self.name


# ---------------------------------------------------------------------------
# 심의건과 산출물
# ---------------------------------------------------------------------------
class ReviewCase(models.Model):
    # DB에는 영문 코드, 화면에는 한글 (서버 장비 표의 WAIT/'입고 대기'와 같은 방식)
    STATUS_CHOICES = [
        ('DRAFT', '작성중'),      # 구매 사양 항목 입력 중
        ('REVIEW', '심의중'),     # PPT를 만들어 심의에 올림
        ('APPROVED', '승인'),     # 심의 통과
        ('PURCHASE', '구매중'),   # 발주 진행
        ('RECEIVED', '입고완료'), # 장비가 ITAMS에 등록됨
        ('REJECTED', '반려'),     # 심의에서 떨어짐. 다시 작성중으로 돌릴 수 있음
        ('DONE', '완료'),         # 사용자가 '완료' 버튼으로 끝냄 (2026-12-07)
    ]
    # 지금 화면에서 쓰는 상태: 새 심의건 = 작성중, 사용자가 '완료'를 누르면 완료. 나머지는 예전 값 호환용
    # 현황판의 3구분 (대기 / 진행 / 완료)
    #   대기: 다른 쪽에서 만드는 견적서가 올라오면 그 건을 대기로 보여 줄 예정. 지금은 어떤 상태도 대기로 세지 않는다
    STAGE_CHOICES = [('WAIT', '대기'), ('PROGRESS', '진행'), ('DONE', '완료')]
    STATUS_STAGE = {
        'DRAFT': 'PROGRESS', 'REJECTED': 'PROGRESS',
        'REVIEW': 'PROGRESS', 'APPROVED': 'PROGRESS', 'PURCHASE': 'PROGRESS',
        'RECEIVED': 'DONE', 'DONE': 'DONE',
    }

    title = models.CharField(max_length=200, verbose_name="업무명")
    line = models.CharField(max_length=100, blank=True, verbose_name="라인명")
    product = models.CharField(max_length=100, blank=True, verbose_name="제품")
    year = models.CharField(max_length=4, blank=True, verbose_name="심의 연도")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='DRAFT', verbose_name="상태")
    # 구매 사양을 어디서 읽어 PPT를 만들지: 화면에서 입력한 표(FORM) 또는 올린 엑셀(EXCEL)
    INPUT_CHOICES = [('FORM', '화면 입력'), ('EXCEL', '엑셀 올리기')]
    input_mode = models.CharField(max_length=5, choices=INPUT_CHOICES, default='FORM', verbose_name="구매 사양 입력 방식")
    note = models.TextField(blank=True, verbose_name="메모")
    source_excel = models.FileField(upload_to='reviews/source/', blank=True, verbose_name="구매 사양 엑셀")
    source_name = models.CharField(max_length=255, blank=True, verbose_name="올린 엑셀 파일 이름")
    source_uploaded_at = models.DateTimeField(null=True, blank=True, verbose_name="엑셀 올린 시각")
    # PPT로 만든 심의건: 올린 원본 PPT. 있으면 PPT 내려받기 때 템플릿 대신 이 파일에 ITAMS가 만드는 표·구성도만 바꿔 끼운다
    source_ppt = models.FileField(upload_to='reviews/source_ppt/', blank=True, verbose_name="올린 원본 PPT")
    source_ppt_name = models.CharField(max_length=255, blank=True, verbose_name="올린 PPT 파일 이름")
    created_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='review_cases', verbose_name="작성자")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="작성 시각")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['-updated_at']
        verbose_name = verbose_name_plural = "심의건"

    def __str__(self):
        return self.title

    @property
    def stage(self):
        return self.STATUS_STAGE.get(self.status, 'PROGRESS')


class ReviewProject(models.Model):
    """심의 문서 하나에 묶인 과제(PJT) (2026-12-07)

    심의건 1 : 과제 N. 과제가 2개 이상일 때만 행을 만든다 (과제가 하나면 행 없이 심의건의 업무명·제품을 그대로 쓴다).
    과제가 2개 이상이면 모든 구매 사양 줄은 반드시 과제 하나에 속한다 ('공용' 없음).
    PPT: 추진 내용 표는 과제마다 한 쪽, 변경 내용·HW/SW 자원 현황·비용 표는 과제 순서로 묶는다.
    """
    case = models.ForeignKey(ReviewCase, on_delete=models.CASCADE, related_name='projects', verbose_name="심의건")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    name = models.CharField(max_length=100, verbose_name="과제명 (예: AMADEUS 가상화)")
    product = models.CharField(max_length=100, blank=True, verbose_name="제품")
    history = HistoricalRecords()

    class Meta:
        ordering = ['case', 'order', 'id']
        verbose_name = verbose_name_plural = "심의 과제"

    def __str__(self):
        return self.name


class SpecItem(models.Model):
    """화면에서 입력한 구매 사양 한 줄 (엑셀 '구매 사양' 시트의 장비·라이선스 한 행)

    공통 칸(유형·장비명·제조사·모델·수량)은 열로 두고, 구역마다 다른 칸은 data(JSON)에 둔다.
      서버    : os, cpu, cpu_qty, mem, mem_qty,
                disks [{type, size, unit, qty}], hbas·nics·gpus [{model, qty}] (필요한 만큼. 예전 disk1·hba 등 고정 칸은 읽을 때 바꿈)
                + SW-수량산정: vm_win, vm_linux, core, sw {제품 키: 수량 (직접 입력하는 제품)}
      스토리지: disks [{type, size, count, ratio}]
      ETC·NW  : spec
      License : version, edition, basis (SW-수량산정 제품 키. 비우면 수량 직접 입력)

    origin: 기존 장비(이미 보유, 구매 안 함) / 신규 장비. 서버·스토리지·ETC·NW 줄에서 고른다.
            License 줄: auto(서버 줄의 구분으로 보유·구매 수량을 나눔) / new(모두 구매) / existing(모두 보유)
    """
    BLOCK_CHOICES = [('server', '서버'), ('storage', '스토리지'), ('etc', 'ETC'), ('nw', 'NW'), ('license', 'License')]
    ORIGIN_CHOICES = [('new', '신규'), ('existing', '기존'), ('auto', '자동 (서버 따라, License만)')]

    case = models.ForeignKey(ReviewCase, on_delete=models.CASCADE, related_name='spec_items', verbose_name="심의건")
    # 과제가 2개 이상인 심의건: 이 줄이 속한 과제 (저장할 때 비어 있거나 다른 심의건 과제면 첫 과제로 맞춤)
    # 과제가 하나(행 없음)면 비어 있음
    project = models.ForeignKey(ReviewProject, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='spec_items', verbose_name="과제")
    block =models.CharField(max_length=10, choices=BLOCK_CHOICES, verbose_name="구역")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    kind = models.CharField(max_length=50, blank=True, verbose_name="유형")
    name = models.CharField(max_length=100, blank=True, verbose_name="장비명")
    usage = models.CharField(max_length=100, blank=True, verbose_name="용도 (비우면 자동)")
    maker = models.CharField(max_length=50, blank=True, verbose_name="제조사")
    model = models.CharField(max_length=100, blank=True, verbose_name="모델")
    qty = models.FloatField(null=True, blank=True, verbose_name="수량")
    origin = models.CharField(max_length=10, choices=ORIGIN_CHOICES, default='new', verbose_name="기존/신규 장비")
    from_source = models.BooleanField(default=False, verbose_name="원본 줄 (PPT·엑셀에서 가져옴. 아니면 화면에서 추가)")
    note = models.CharField(max_length=255, blank=True, verbose_name="비고")
    data = models.JSONField(default=dict, blank=True, verbose_name="구역별 사양")
    history = HistoricalRecords()

    class Meta:
        ordering = ['case', 'order', 'id']
        verbose_name = verbose_name_plural = "구매 사양 줄"

    def __str__(self):
        return f"{self.get_block_display()} {self.name or self.model}"


class ReviewOutput(models.Model):
    """'PPT 만들기'를 한 번 누를 때마다 남는 결과 (PPT, 배포용 엑셀, 실행 기록)"""
    case = models.ForeignKey(ReviewCase, on_delete=models.CASCADE, related_name='outputs', verbose_name="심의건")
    pptx = models.FileField(upload_to='reviews/output/', blank=True, verbose_name="PPT")
    xlsx = models.FileField(upload_to='reviews/output/', blank=True, verbose_name="배포용 엑셀")
    log = models.TextField(blank=True, verbose_name="실행 기록")
    ok = models.BooleanField(default=True, verbose_name="성공")
    created_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='review_outputs', verbose_name="실행자")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="만든 시각")

    class Meta:
        ordering = ['-created_at']
        verbose_name = verbose_name_plural = "심의자료 산출물"


class PptTemplate(models.Model):
    """PPT 템플릿. 가장 최근에 올린 '사용' 템플릿 하나로 PPT를 만든다"""
    name = models.CharField(max_length=255, verbose_name="파일 이름")
    file = models.FileField(upload_to='reviews/template/', verbose_name="템플릿 파일")
    is_active = models.BooleanField(default=True, verbose_name="사용")
    uploaded_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="올린 사람")
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name="올린 시각")

    class Meta:
        ordering = ['-uploaded_at']
        verbose_name = verbose_name_plural = "PPT 템플릿"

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
    history = HistoricalRecords()

    class Meta:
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
    history = HistoricalRecords()

    class Meta:
        ordering = ['group', 'maker', 'model']
        verbose_name = verbose_name_plural = "모델별 Spec"

    def __str__(self):
        return f'{self.maker} {self.model}'


# ---------------------------------------------------------------------------
# 시각 정정 기록 (서버 시계가 틀렸던 때 남은 시각을 fix_clock_skew 명령으로 고친 내역)
#   이력은 원칙적으로 고치지 않는다. 고칠 때는 언제·누가·어느 구간을 얼마나 옮겼는지 여기에 남긴다.
# ---------------------------------------------------------------------------
class ClockFix(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="정정한 시각")
    operator = models.CharField(max_length=150, blank=True, verbose_name="정정한 사람 (서버 계정·메모)")
    start = models.DateTimeField(verbose_name="잘못 기록된 구간 시작 (기록된 시각 기준)")
    end = models.DateTimeField(verbose_name="잘못 기록된 구간 끝 (기록된 시각 기준)")
    shift_seconds = models.IntegerField(verbose_name="옮긴 시간 (초, 음수 = 앞당김)")
    count = models.PositiveIntegerField(default=0, verbose_name="고친 기록 수")
    reason = models.CharField(max_length=255, blank=True, verbose_name="사유")
    detail = models.JSONField(default=list, blank=True, verbose_name="고친 기록 [{표, id, 칸, 원래 시각, 고친 시각}]")

    class Meta:
        ordering = ['-created_at']
        verbose_name = verbose_name_plural = "시각 정정 기록"

from django.db import models
from simple_history.models import HistoricalRecords

# 기준정보(PartCode·MasterList·CpuSpec·ValueAlias·ServerSlotSpec·ModelSpecLink)는 catalog 앱으로 옮김 (2026-12-08)


# ---------------------------------------------------------------------------
# 심의건과 산출물
# ---------------------------------------------------------------------------
class ReviewCaseQuerySet(models.QuerySet):
    def reviews(self):
        """심의 대상만 (유지보수 파츠 견적 건 제외). 심의 목록·현황판·발주·셋업 문서처럼 심의를 전제로 하는 곳에서 쓴다"""
        return self.exclude(kind='PARTS')


class ReviewCase(models.Model):
    objects = ReviewCaseQuerySet.as_manager()

    # 건 구분 (2026-12-22): 유지보수 파츠 = 장비 파츠 불량 등으로 받은 견적. 심의·구매 사양(Spec 산정) 없이 견적만 비교·채택한다.
    #   견적 화면·파츠 단가를 같이 쓰려고 심의건과 같은 표에 두고 이 값으로 나눈다 (기획: 구매 엔진의 Parts 유형 = 심의 생략)
    KIND_CHOICES = [('REVIEW', '심의'), ('PARTS', '유지보수 파츠')]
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

    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='REVIEW', db_index=True, verbose_name="건 구분")
    # 유지보수 파츠 건이 나온 장애·유지보수 건 (선택)
    incident = models.ForeignKey('incidents.Incident', on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='part_cases', verbose_name="장애·유지보수 건")
    title = models.CharField(max_length=200, verbose_name="업무명")
    line = models.CharField(max_length=100, blank=True, verbose_name="라인명")
    # 라인 코드 = PJT 코드 둘째 구간 6자리 (SECC3W). 라인명(line)은 화면·심의 문구용 우리말 이름, 파일 이름에는 코드의 라인 3자리 (2026-12-22)
    line_code = models.CharField(max_length=6, blank=True, db_index=True, verbose_name="사업장+라인 코드")
    product = models.CharField(max_length=100, blank=True, verbose_name="제품")
    # 과제 상세 '추진 배경' 끝 문구 (2026-12-17 강재규). 비우면 구매 사양으로 자동 (HW 신규 납품·HW 증설·S/W 업그레이드 …)
    purpose = models.CharField(max_length=100, blank=True, verbose_name="추진 구분")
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
    # 바탕 PPT에서 뺄 쪽 (원본 PPT 슬라이드 id 목록, 미리 보기에서 고름, 2026-12-09)
    source_skip = models.JSONField(default=list, blank=True, verbose_name="바탕 PPT에서 뺄 쪽 (슬라이드 id)")
    # 바탕 엑셀 (2026-12-11, 수정본 올리기): 사람이 고친 배포용 엑셀. 있으면 배포용 엑셀을 이 파일에 만들어 넣는다
    #   ITAMS 시트(구매 사양·SW-수량산정·리소스 산정·과제)만 바꾸고 다른 시트와 리소스 산정 아래 표의 노란 칸 값은 그대로 둔다
    base_excel = models.FileField(upload_to='reviews/base_excel/', blank=True, verbose_name="바탕 엑셀 (수정본)")
    base_excel_name = models.CharField(max_length=255, blank=True, verbose_name="바탕 엑셀 파일 이름")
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

    # 심의를 통과한 상태: 발주로 넘어가므로 견적을 바꾸려면 관리자 확인이 필요하다 (2026-12-22 강재규)
    PASSED_STATUSES = ('DONE', 'APPROVED', 'PURCHASE', 'RECEIVED')

    @property
    def passed(self):
        return not self.is_parts and self.status in self.PASSED_STATUSES

    @property
    def is_parts(self):
        return self.kind == 'PARTS'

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
                + SW-수량산정: vm_win, vm_linux(RHEL), vm_free(무상 Linux), core, sw {제품 키: 수량 (직접 입력하는 제품)}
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
    # 기준정보 FK (2026-12-08 DB 재설계). 글자(model·data.cpu)는 그대로 두고, 저장할 때 맞는 기준정보를 찾아 같이 기억한다.
    #   기준정보 이름이 바뀌면 이 FK로 이어진 줄의 글자도 따라 바뀐다 (catalog_links.follow_rename).
    part_code = models.ForeignKey('catalog.PartCode', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='spec_items', verbose_name="품목 CIS (기준정보)")
    cpu_spec = models.ForeignKey('catalog.CpuSpec', on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='spec_items', verbose_name="CPU (기준정보)")
    slot_spec = models.ForeignKey('catalog.ServerSlotSpec', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='spec_items', verbose_name="PCIe 슬롯 (기준정보)")
    model_spec = models.ForeignKey('catalog.ModelSpecLink', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='spec_items', verbose_name="모델별 Spec (기준정보)")
    history = HistoricalRecords()

    class Meta:
        ordering = ['case', 'order', 'id']
        verbose_name = verbose_name_plural = "구매 사양 줄"

    def save(self, *args, **kwargs):
        from .catalog_links import resolve_links
        resolve_links(self)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.get_block_display()} {self.name or self.model}"


class ReviewDiagram(models.Model):
    """심의 PPT 구성도·랙 실장도 편집값 (2026-12-08)

    자동 배치·자동값은 저장하지 않고 구매 사양으로 늘 다시 계산하고, 사용자가 편집 화면에서 고친 값만 data에 둔다.
      rack: {'units': {'<구매 사양 줄 id>#<대 순번>': {u, rack, size, w, lan, pip, ha, vm, priv}}, 'spec': {'<랙 번호>': {rack_size, pdu}}}
      res: 리소스 산정 탭 {'rows': {'<줄 id>': {'host': {열: 값}, 'guests': [{열: 값}]}}} (reviews/resource.py)
      sw: SW 아키텍처 탭 {'title', 'order', 'boxes': {박스 키: {고친 칸}}} (reviews/swarch.py)
      hw: HW 아키텍처 탭 {'order', 'boxes': {키: {status, nets}}} (reviews/hwarch.py). VM은 '리소스 산정' 이름
      dbms: DBMS 구성 탭 {'servers': [줄 id], 'pages': {쪽 키: {칸: 값}}} (reviews/dbms.py, 2026-12-15)
      ppt: PPT 문구·도형 탭 {'slides': {쪽 키: {도형 키: {text, x, y, w, h}}}} (reviews/pptedit.py, 2026-12-15)
    변경 이력(history)이 '저장한 버전'이 된다.
    """
    KIND_CHOICES = [('rack', '랙 실장도'), ('res', '리소스 산정'), ('hw', 'HW 구성'), ('sw', 'SW 아키텍처'),
                    ('ppt', 'PPT 문구·도형'), ('dbms', 'DBMS 구성')]

    case = models.ForeignKey(ReviewCase, on_delete=models.CASCADE, related_name='diagrams', verbose_name="심의건")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, verbose_name="종류")
    data = models.JSONField(default=dict, blank=True, verbose_name="고친 값")
    updated_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="저장한 사람")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="저장 시각")
    history = HistoricalRecords()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['case', 'kind'], name='uniq_review_diagram_case_kind')]
        verbose_name = verbose_name_plural = "심의 구성도 편집값"

    def __str__(self):
        return f"{self.case} {self.get_kind_display()}"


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
    # 심의건마다 만든 순서 버전 0.1, 0.2, … 1.0 … (파일 이름 '라인_제품_v0.3_날짜'에 씀, 2026-12-08)
    version = models.CharField(max_length=10, blank=True, verbose_name="버전")
    # 만든 자료(gen) / 사람이 고쳐서 다시 올린 수정본(edit, 2026-12-11). 수정본의 version은 고친 원본의 버전
    KIND_CHOICES = [('gen', '만든 자료'), ('edit', '수정본')]
    kind = models.CharField(max_length=5, choices=KIND_CHOICES, default='gen', verbose_name="구분")
    # 수정본 파일 버전 (2026-12-15): 사람이 고친 final 문서 이름의 버전 ('…_v0.5_20261214.pptx' → 0.5).
    # 원본 버전(version)보다 클 때만 넣음 → 목록에 'v0.5 수정본', 다음 만들기는 v0.6, 바뀐 값은 앞 버전 수정본과 비교
    file_version = models.CharField(max_length=10, blank=True, verbose_name="수정본 파일 버전")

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


# ---------------------------------------------------------------------------
# 견적 (2026-12-11 강재규): H/W SPEC 산정 → 견적요청 → 조정 → … → 확정 → 심의
#   견적요청 한 번 = 회차(QuoteRound). 회차마다 공급사 견적서(Quote)를 올려 심의 구조로 나눠 비교하고 하나를 채택한다.
#   비용 표에는 채택 견적이 있는 가장 최근 회차를 쓴다.
# ---------------------------------------------------------------------------
from .quote_storage import quote_storage  # noqa: E402


class QuoteRound(models.Model):
    STAGE_CHOICES = [('SPEC', 'SPEC 산정'), ('REVIEW', '심의 중')]

    case = models.ForeignKey(ReviewCase, on_delete=models.CASCADE, related_name='quote_rounds', verbose_name="심의건")
    no = models.PositiveIntegerField(verbose_name="회차")
    stage = models.CharField(max_length=10, choices=STAGE_CHOICES, default='SPEC', verbose_name="단계")
    # 회차를 만들 때의 구매 사양 줄 사본 (services.item_dict 모양). "몇 차 사양으로 받은 견적인지" 보존
    spec_snapshot = models.JSONField(default=list, blank=True, verbose_name="구매 사양 사본")
    requested_on = models.DateField(null=True, blank=True, verbose_name="견적 요청일")
    note = models.TextField(blank=True, verbose_name="메모")
    created_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="만든 사람")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="만든 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['case', 'no']
        unique_together = [('case', 'no')]
        verbose_name = verbose_name_plural = "견적 회차"

    def __str__(self):
        return f"{self.case} {self.no}차"


class Quote(models.Model):
    """공급사 견적서 한 건 (엑셀 시트 하나)"""
    # 회차가 없으면 '단가용' 견적서 (2026-12-22 강재규): 심의·유지보수 건 없이 파츠 단가 화면에서 올린 것. 파츠 단가에만 쓴다
    round = models.ForeignKey(QuoteRound, on_delete=models.CASCADE, null=True, blank=True, related_name='quotes', verbose_name="회차")
    vendor = models.CharField(max_length=100, blank=True, verbose_name="공급사")
    maker = models.CharField(max_length=30, blank=True, verbose_name="서버 제조사 (HPE·DELL)")
    quote_no = models.CharField(max_length=100, blank=True, verbose_name="견적 번호")
    quote_date = models.DateField(null=True, blank=True, verbose_name="견적일")
    file = models.FileField(storage=quote_storage, upload_to='%Y/', blank=True, verbose_name="원본 견적서")
    file_name = models.CharField(max_length=255, blank=True, verbose_name="원본 파일 이름")
    sheet = models.CharField(max_length=100, blank=True, verbose_name="시트")
    fmt = models.CharField(max_length=20, blank=True, verbose_name="양식 (tobedone·tni)")
    conditions = models.JSONField(default=dict, blank=True, verbose_name="기본 조건 (납기·결제·유효기간·보증)")
    total_supply = models.FloatField(null=True, blank=True, verbose_name="견적서 합계 (공급가)")
    # total_supply는 견적서에 적힌 그대로 (VAT 포함일 수도 있음 → quote_service.vat_kind로 판단)
    read_total = models.FloatField(null=True, blank=True, verbose_name="읽은 줄 합계 (공급가)")
    # 단가 기준일 (2026-12-22 강재규): 파츠별 최신 단가의 '최신'. 등록일이 아니라 파일 이름의 날짜 → 파일이 만들어진 날짜 (quote_date.py)
    PRICE_DATE_SRC = [('name', '파일 이름'), ('file', '파일 만든 날짜'), ('quote', '견적서 견적일'), ('upload', '등록일'),
                      ('manual', '직접 입력')]
    price_date = models.DateField(null=True, blank=True, db_index=True, verbose_name="단가 기준일")
    price_date_src = models.CharField(max_length=6, choices=PRICE_DATE_SRC, blank=True, verbose_name="기준일 출처")
    adopted = models.BooleanField(default=False, verbose_name="채택")
    # 견적 합치기 (2026-12-22 강재규): 쪼개진 견적(같은 업체 시트 2개 등)을 한 건으로. 합쳐진 쪽은 줄·묶음을
    # 대표 견적으로 옮기고(src_quote에 원래 견적 기록) 화면·비교·채택에서 빠진다. 원본 파일·합계는 그대로 둔다.
    merged_into = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True,
                                    related_name='merged_parts', verbose_name="합친 대표 견적")
    uploaded_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+', verbose_name="올린 사람")
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name="올린 시각")
    note = models.TextField(blank=True, verbose_name="메모")
    history = HistoricalRecords()

    class Meta:
        ordering = ['round', 'id']
        verbose_name = verbose_name_plural = "견적서"

    def __str__(self):
        return f"{self.round or '단가용'} {self.vendor} {self.sheet}".strip()

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.adopted:   # 채택은 회차마다 하나
            Quote.objects.filter(round_id=self.round_id, adopted=True).exclude(pk=self.pk).update(adopted=False)


class QuoteGroup(models.Model):
    """견적서 안의 묶음 (서버 1종 ×n대, Rack 묶음, 스토리지 등). 구역 머리(section)는 자식이 각자 독립."""
    KIND_CHOICES = [('server', '서버'), ('item', '품목 묶음'), ('section', '구역')]

    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name='groups', verbose_name="견적서")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    label = models.CharField(max_length=150, blank=True, verbose_name="묶음 이름 (P/N 칸)")
    desc = models.CharField(max_length=500, blank=True, verbose_name="내역")
    qty = models.FloatField(default=1, verbose_name="수량")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='item', verbose_name="종류")
    spec_items = models.ManyToManyField(SpecItem, blank=True, related_name='quote_groups', verbose_name="매핑한 구매 사양 줄")
    src_quote = models.ForeignKey(Quote, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                                  verbose_name="합치기 전 견적서")

    class Meta:
        ordering = ['quote', 'order', 'id']
        verbose_name = verbose_name_plural = "견적 묶음"

    def __str__(self):
        return f"{self.label} ×{self.qty:g}"


class QuoteLine(models.Model):
    """견적서 원본 한 줄 (Mainboard 합산 전 그대로)"""
    CATEGORY_CHOICES = [
        ('mainboard', 'Mainboard'), ('cpu', 'CPU'), ('memory', 'Memory'), ('disk', 'Disk'), ('gpu', 'GPU'),
        ('service', 'Service'), ('controller', 'Controller'), ('item', '품목'), ('os', 'OS'), ('oracle', 'Oracle'),
        ('note', '설명'),
    ]
    quote = models.ForeignKey(Quote, on_delete=models.CASCADE, related_name='lines', verbose_name="견적서")
    group = models.ForeignKey(QuoteGroup, on_delete=models.CASCADE, null=True, blank=True, related_name='lines',
                              verbose_name="묶음")
    # 서버 묶음 밖 교체 부품(예: 삼성 Parts)을 붙일 서버 묶음
    target_group = models.ForeignKey(QuoteGroup, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                                     verbose_name="교체 부품 대상 묶음")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    row = models.PositiveIntegerField(default=0, verbose_name="엑셀 행")
    label = models.CharField(max_length=50, blank=True, verbose_name="A열 글자")
    part_no = models.CharField(max_length=100, blank=True, verbose_name="P/N")
    desc = models.CharField(max_length=500, blank=True, verbose_name="내역")
    qty = models.FloatField(null=True, blank=True, verbose_name="수량")
    unit_supply = models.FloatField(null=True, blank=True, verbose_name="공급 단가")
    amount_supply = models.FloatField(null=True, blank=True, verbose_name="공급 합계")
    unit_list = models.FloatField(null=True, blank=True, verbose_name="소비자 단가")
    amount_list = models.FloatField(null=True, blank=True, verbose_name="소비자 합계")
    per_unit = models.BooleanField(default=False, verbose_name="금액이 대당 (투비던 서버 부품)")
    head = models.BooleanField(default=False, verbose_name="묶음 머리 줄 (합계에 넣지 않음)")
    category = models.CharField(max_length=12, choices=CATEGORY_CHOICES, blank=True, verbose_name="분류")
    auto_category = models.CharField(max_length=12, blank=True, verbose_name="자동 분류")
    spec_item = models.ForeignKey(SpecItem, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='quote_lines', verbose_name="매핑한 구매 사양 줄")
    # 부품별 가격 추이용 (규칙은 나중에): 같은 부품이면 같은 열쇠, 부품 1개 공급가
    part_key = models.CharField(max_length=150, blank=True, db_index=True, verbose_name="부품 열쇠")
    unit_part_price = models.FloatField(null=True, blank=True, verbose_name="부품 1개 공급가")
    warn = models.CharField(max_length=200, blank=True, verbose_name="확인")
    # 메모리 규격 (2026-12-22): 내역에서 자동으로 읽고(catalog.mem_spec), 사람이 고친 줄만 여기에 저장. 비면 자동값
    mem = models.JSONField(default=dict, blank=True, verbose_name="메모리 규격 (고친 값)")
    # 삼성 제조 확인 결과 (2026-12-29): {status: samsung·exempt·replace, note, by, on}. 비면 아직 확인 안 함
    maker_check = models.JSONField(default=dict, blank=True, verbose_name="삼성 제조 확인 결과")
    src_quote = models.ForeignKey(Quote, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                                  verbose_name="합치기 전 견적서")

    class Meta:
        ordering = ['quote', 'order', 'id']
        verbose_name = verbose_name_plural = "견적 줄"

    def __str__(self):
        return f"{self.part_no or self.label} {self.desc[:40]}"


class ReviewCasePjt(models.Model):
    """심의건(견적 건)의 PJT 코드 (2026-12-11 H/W SPEC 산정 › 견적서). monday PJT 표(끝 01)에서 고른 코드, 여러 개."""
    case = models.ForeignKey(ReviewCase, on_delete=models.CASCADE, related_name='pjts', verbose_name="심의건")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    code = models.CharField(max_length=60, verbose_name="PJT 코드")
    pjt = models.ForeignKey('core.PjtCode', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                            verbose_name="monday PJT 코드")

    class Meta:
        ordering = ['case', 'order', 'id']
        unique_together = [('case', 'code')]
        verbose_name = verbose_name_plural = "심의건 PJT 코드"

    def __str__(self):
        return self.code

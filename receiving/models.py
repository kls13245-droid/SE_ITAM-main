"""발주·납품 비교와 입고 장비 (2026-12-08 DB 재설계)

흐름 (강민수 정리, 2026-12-07)
  의뢰·H/W Spec 산정 → 초기 견적(비교 안 함) → 심의 초안·수정 반복 → 심의 최종본
  ADB 심의 최종본(= 최종 견적서)을 '심의 자료'로 부른다 (2026-12-09 '발주서'에서 이름 바꿈)
  심의 자료 ↔ 납품확인서(= 납품내역서) 비교 → 확정 → 입고 장비(1대 = 1줄) → 사내 셋업 → 서버 현황

연결 키
  Project.project_code (회사 프로젝트 코드, PK) ← 비교 자료·비교 회차·입고 장비가 모두 가리킴
  Project.case → 심의건 (심의 1건 : 프로젝트 N개)
  SourceItem.spec_item → 심의 자료 줄이 나온 구매 사양 줄
  ReceivingUnit.server_asset / field_asset → 랙 장비 / 서버 현황 (셋업 뒤)
"""
from django.db import models
from simple_history.models import HistoricalRecords


class Project(models.Model):
    """회사 프로젝트 코드 하나. 모든 비교·입고의 기준."""
    STATUS_CHOICES = [('OPEN', '진행'), ('DONE', '완료')]

    project_code = models.CharField(max_length=30, primary_key=True, verbose_name="프로젝트 코드")
    # 심의 1건에 프로젝트 여러 개 (2026-12-07 확정)
    case = models.ForeignKey('reviews.ReviewCase', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='receiving_projects', verbose_name="심의건")
    # 심의 문서에 과제(PJT)가 2개 이상이면 이 프로젝트가 맡는 과제 (비우면 심의건 전체)
    review_project = models.ForeignKey('reviews.ReviewProject', on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='receiving_projects', verbose_name="심의 과제")
    name = models.CharField(max_length=200, blank=True, verbose_name="프로젝트 이름")
    customer = models.CharField(max_length=100, blank=True, verbose_name="고객사")
    line = models.CharField(max_length=100, blank=True, verbose_name="라인")
    status = models.CharField(max_length=5, choices=STATUS_CHOICES, default='OPEN', verbose_name="상태")
    note = models.TextField(blank=True, verbose_name="메모")
    created_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="만든 사람")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="만든 시각")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['-updated_at']
        verbose_name = verbose_name_plural = "프로젝트"

    def __str__(self):
        return f"{self.project_code} {self.name}".strip()


class SourceDoc(models.Model):
    """비교 자료 한 건 (심의 자료·납품확인서·고객 자료)"""
    KIND_CHOICES = [
        ('PO', '심의 자료 (= ADB 심의 최종본)'),
        ('DELIVERY', '납품확인서 (= 납품내역서)'),
        ('CUSTOMER', '고객 자료'),   # 양식은 고객 검수표 스캔본을 받은 뒤 정함
    ]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='docs', verbose_name="프로젝트")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, verbose_name="자료 종류")
    doc_no = models.CharField(max_length=100, blank=True, verbose_name="문서 번호 (발주·납품 번호)")
    vendor = models.CharField(max_length=100, blank=True, verbose_name="공급사·보낸 곳")
    received_on = models.DateField(null=True, blank=True, verbose_name="받은 날")
    file = models.FileField(upload_to='receiving/docs/', blank=True, verbose_name="원본 파일 (엑셀·PDF·스캔)")
    file_name = models.CharField(max_length=255, blank=True, verbose_name="원본 파일 이름")
    # 심의 자료: ADB 심의 구매 사양을 가져온 시각. 이 뒤에 심의가 바뀌면 '최신 아님'으로 알린다
    review_snapshot_at = models.DateTimeField(null=True, blank=True, verbose_name="심의 사양 기준 시각")
    note = models.TextField(blank=True, verbose_name="메모")
    created_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="올린 사람")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="올린 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['project', 'kind', '-created_at']
        verbose_name = verbose_name_plural = "비교 자료"

    def __str__(self):
        return f"{self.project_id} {self.get_kind_display()} {self.doc_no}".strip()


class SourceItem(models.Model):
    """비교 자료 안의 품목 한 줄 (제품 단위)"""
    doc = models.ForeignKey(SourceDoc, on_delete=models.CASCADE, related_name='items', verbose_name="비교 자료")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    block = models.CharField(max_length=10, blank=True, verbose_name="구역 (server·storage·etc·nw·license)")
    name = models.CharField(max_length=100, blank=True, verbose_name="장비명·역할 (예: DB 서버)")
    summary = models.CharField(max_length=300, blank=True, verbose_name="요약 줄 (납품확인서)")
    parts = models.JSONField(default=list, blank=True, verbose_name="부품 목록 (품번·이름·수량·S/N)")
    maker = models.CharField(max_length=50, blank=True, verbose_name="제조사")
    model = models.CharField(max_length=150, blank=True, verbose_name="모델·제품명")
    part_no = models.CharField(max_length=100, blank=True, verbose_name="품번")
    qty = models.FloatField(null=True, blank=True, verbose_name="수량")
    # 자동 대조할 사양 항목 {"CPU": "...", "메모리": "...", ...}. 자료에 있는 항목만.
    specs = models.JSONField(default=dict, blank=True, verbose_name="사양 항목")
    serial_number = models.CharField(max_length=500, blank=True, verbose_name="S/N (자료에 있을 때, 여러 개면 쉼표)")
    # 심의 자료 줄이 나온 구매 사양 줄 (ADB 심의)
    spec_item = models.ForeignKey('reviews.SpecItem', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='source_items', verbose_name="구매 사양 줄")

    class Meta:
        ordering = ['doc', 'order', 'id']
        verbose_name = verbose_name_plural = "비교 자료 줄"

    def __str__(self):
        return f"{self.model} × {self.qty}"


class CheckRound(models.Model):
    """비교 한 번 (기준 자료 ↔ 비교 자료). 다시 비교하면 새 회차를 만든다."""
    STATUS_CHOICES = [('CHECKING', '확인 중'), ('CONFIRMED', '확정')]

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='rounds', verbose_name="프로젝트")
    base_doc = models.ForeignKey(SourceDoc, on_delete=models.PROTECT, related_name='rounds_as_base',
                                 verbose_name="기준 자료 (심의 자료)")
    target_doc = models.ForeignKey(SourceDoc, on_delete=models.PROTECT, related_name='rounds_as_target',
                                   verbose_name="비교 자료 (납품확인서 등)")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='CHECKING', verbose_name="상태")
    confirmed_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+', verbose_name="확정한 사람")
    confirmed_at = models.DateTimeField(null=True, blank=True, verbose_name="확정 시각")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="비교 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['-created_at']
        verbose_name = verbose_name_plural = "비교 회차"


class CheckLine(models.Model):
    """비교 결과 한 줄. 제품 줄(level=PRODUCT)과 그 제품의 사양 항목 줄(level=ITEM)"""
    LEVEL_CHOICES = [('PRODUCT', '제품'), ('ITEM', '항목')]
    RESULT_CHOICES = [
        ('same', '일치'), ('product', '다른 제품'), ('qty', '수량 차이'), ('missing', '누락'),
        ('added', '추가'), ('changed', '변경'), ('unsure', '확인 필요'),
    ]

    round = models.ForeignKey(CheckRound, on_delete=models.CASCADE, related_name='lines', verbose_name="비교 회차")
    parent = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='children',
                               verbose_name="제품 줄 (항목 줄일 때)")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    level = models.CharField(max_length=7, choices=LEVEL_CHOICES, default='PRODUCT', verbose_name="구분")
    base_item = models.ForeignKey(SourceItem, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='+', verbose_name="기준 줄")
    target_item = models.ForeignKey(SourceItem, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+', verbose_name="비교 줄")
    field = models.CharField(max_length=30, blank=True, verbose_name="항목 (제품 줄은 비움)")
    base_value = models.CharField(max_length=300, blank=True, verbose_name="기준 값")
    target_value = models.CharField(max_length=300, blank=True, verbose_name="비교 값")
    result = models.CharField(max_length=10, choices=RESULT_CHOICES, verbose_name="결과")
    reason = models.CharField(max_length=300, blank=True, verbose_name="차이 사유")
    reason_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='+', verbose_name="사유 적은 사람")
    history = HistoricalRecords()

    class Meta:
        ordering = ['round', 'order', 'id']
        verbose_name = verbose_name_plural = "비교 결과 줄"

    @property
    def needs_reason(self):
        # 심의에 없는 품목(추가)은 참고로만 보여 주고 사유를 받지 않는다 (2026-12-18 강민수: 심의 기준으로 비교)
        return self.result not in ('same', 'added') and not self.reason.strip()


class ReceivingUnit(models.Model):
    """입고 장비 (1대 = 1줄). 납품 확인을 확정하면 생기고, 셋업을 거쳐 서버 현황으로 넘어간다."""
    STAGE_CHOICES = [('WAIT', '셋업 대기'), ('INHOUSE', '사내 셋업'), ('ONSITE', '고객사 셋업'), ('OPER', '운영')]

    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name='units', verbose_name="프로젝트")
    source_item = models.ForeignKey(SourceItem, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='units', verbose_name="납품 줄")
    spec_item = models.ForeignKey('reviews.SpecItem', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='receiving_units', verbose_name="구매 사양 줄")
    seq = models.PositiveIntegerField(default=1, verbose_name="같은 줄 안 순번")
    block = models.CharField(max_length=10, blank=True, verbose_name="구역")
    maker = models.CharField(max_length=50, blank=True, verbose_name="제조사")
    model = models.CharField(max_length=150, blank=True, verbose_name="모델")
    # 제조사 S/N은 겹치면 저장이 막힌다 (비어 있으면 허용)
    serial_number = models.CharField(max_length=100, null=True, blank=True, unique=True, verbose_name="제조사 S/N")
    # 호스트명·IP·스위치 포트는 겹쳐도 저장되고 경고만 한다 (기획 7장)
    hostname = models.CharField(max_length=150, blank=True, verbose_name="호스트명")
    ipmi_ip = models.CharField(max_length=100, blank=True, verbose_name="IPMI IP")
    service_ip = models.CharField(max_length=200, blank=True, verbose_name="Service IP")
    switch_port = models.CharField(max_length=100, blank=True, verbose_name="스위치·포트")
    stage = models.CharField(max_length=8, choices=STAGE_CHOICES, default='WAIT', verbose_name="단계")
    server_asset = models.OneToOneField('assets.ServerAsset', on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name='receiving_unit', verbose_name="랙 장비")
    field_asset = models.OneToOneField('assets.FieldAsset', on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='receiving_unit', verbose_name="서버 현황 장비")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="만든 시각")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['project', 'block', 'model', 'seq', 'id']
        verbose_name = verbose_name_plural = "입고 장비"

    def save(self, *args, **kwargs):
        self.serial_number = (self.serial_number or '').strip() or None
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.model} #{self.seq} ({self.serial_number or 'S/N 없음'})"


class DeliveryAttachment(models.Model):
    """랙 화면에서 첨부한 납품확인서 원본 (2026-12-28 강민수)
    비교 자료(SourceDoc)와 따로 둔다: 비교·확정에는 쓰지 않고 보기만 한다.
    rack: 첨부한 랙 (그 랙에서는 늘 보임) / project: 고른 프로젝트 (그 프로젝트 장비가 있는 다른 랙에서도 보임)"""
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True,
                                related_name='attachments', verbose_name="프로젝트")
    rack = models.ForeignKey('assets.Rack', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='delivery_attachments', verbose_name="첨부한 랙")
    file = models.FileField(upload_to='receiving/attach/%Y/', verbose_name="파일 (PDF·엑셀·스캔 그림)")
    file_name = models.CharField(max_length=255, verbose_name="원본 파일 이름")
    note = models.CharField(max_length=200, blank=True, verbose_name="메모")
    uploaded_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+', verbose_name="올린 사람")
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name="올린 시각")

    class Meta:
        ordering = ['-uploaded_at']
        verbose_name = verbose_name_plural = "납품확인서 첨부"

    def __str__(self):
        return f"{self.project_id or '-'} {self.file_name}"

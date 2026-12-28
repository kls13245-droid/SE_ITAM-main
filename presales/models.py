"""설계 › 가SPEC (2026-12-28 박동인 요청)

흐름도 연결점 ①(기준정보 → 가SPEC)·②(가SPEC → H/W Spec 산정)를 채운다.
  고객사·사이트 capa + 표준사양서(제품별) + 품목·기존 견적 단가  →  가SPEC  →  가견적 산출서
  →  'H/W Spec 산정으로 넘기기' = 심의건(작성중) + 구매 사양 줄을 만들어 견적요청을 바로 시작

  StandardSpec  표준사양서. 제품별 기본 구성 (기존 심의건·가SPEC에서 복사해 만들 수 있음)
  SiteCapa      사이트(건물)별 capa. 랙 U는 사이트 현황(랙·실장 장비)에서 자동, 전력·포트·IP는 직접 입력
  PreSpec       가SPEC 한 건. PJT 코드 발급 전에도 시작 → 번호 PS-YY-NNN, PJT 코드는 나중에(넘길 때) 연결

줄(lines)은 구매 사양 줄(reviews.SpecItem)과 같은 모양의 JSON 목록이다:
  {block, kind, name, maker, model, qty, origin, note, data{...구역별 사양}, unit_price(직접 넣은 대당 단가, 선택)}
  → 넘길 때 reviews.services.save_items로 그대로 구매 사양이 된다 (앞 단계 값을 다시 적지 않음).
DB 재설계 중이라 기존 표는 건드리지 않는 추가형(새 앱 + JSON 칸)으로 둔다.
"""
from django.db import models
from simple_history.models import HistoricalRecords


class StandardSpec(models.Model):
    STATUS_CHOICES = [('DRAFT', '초안'), ('OK', '확정')]

    product = models.CharField(max_length=50, db_index=True, verbose_name="제품 (DM·MiDEWS·ADC …)")
    name = models.CharField(max_length=150, verbose_name="이름 (예: DM 기본 구성 · HA)")
    version = models.PositiveIntegerField(default=1, verbose_name="버전")
    status = models.CharField(max_length=5, choices=STATUS_CHOICES, default='DRAFT', verbose_name="상태")
    lines = models.JSONField(default=list, blank=True, verbose_name="구성 줄 (구매 사양 줄 모양)")
    source_case = models.ForeignKey('reviews.ReviewCase', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+', verbose_name="복사해 온 심의건")
    source_label = models.CharField(max_length=200, blank=True, verbose_name="출처 설명")
    note = models.TextField(blank=True, verbose_name="메모")
    created_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="만든 사람")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="만든 시각")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['product', 'name', '-version']
        verbose_name = verbose_name_plural = "표준사양서"

    def __str__(self):
        return f"{self.product} {self.name} v{self.version}"


class SiteCapa(models.Model):
    """사이트(건물)별 남은 capa. site = 사이트 기준표 코드(H·P·T …), building = 기준 건물 코드(P1·T1 …, 비우면 사이트 전체)"""
    site = models.CharField(max_length=5, verbose_name="사이트 코드")
    building = models.CharField(max_length=20, blank=True, verbose_name="건물 (비우면 사이트 전체)")
    free_u = models.PositiveIntegerField(null=True, blank=True, verbose_name="남은 랙 U (직접 입력, 비우면 사이트 현황 자동값)")
    new_racks = models.PositiveIntegerField(null=True, blank=True, verbose_name="새로 놓을 수 있는 랙 자리 수")
    free_power_w = models.PositiveIntegerField(null=True, blank=True, verbose_name="남은 전력 (W)")
    free_ports = models.PositiveIntegerField(null=True, blank=True, verbose_name="남은 스위치 포트")
    free_ips = models.PositiveIntegerField(null=True, blank=True, verbose_name="남은 IP (Public·Private 합)")
    note = models.TextField(blank=True, verbose_name="메모 (반입 조건·전기 공사 일정 등)")
    checked_on = models.DateField(null=True, blank=True, verbose_name="확인일")
    updated_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="고친 사람")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['site', 'building']
        unique_together = [('site', 'building')]
        verbose_name = verbose_name_plural = "사이트 capa"

    def __str__(self):
        return f"{self.site} {self.building or '(전체)'}"


class PreSpec(models.Model):
    STATUS_CHOICES = [('DRAFT', '작성 중'), ('DONE', '가견적 확정'), ('HANDED', 'Spec 산정으로 넘김')]
    BASIS_CHOICES = [('latest', '최근 단가'), ('avg3', '최근 3건 평균'), ('min', '1년 안 최저가')]

    no = models.CharField(max_length=20, unique=True, verbose_name="가SPEC 번호 (PS-26-001)")
    title = models.CharField(max_length=200, verbose_name="업무명")
    line_code = models.CharField(max_length=6, blank=True, db_index=True, verbose_name="고객사+라인 코드 (SECC3W)")
    line_name = models.CharField(max_length=100, blank=True, verbose_name="라인 이름")
    site = models.CharField(max_length=5, blank=True, verbose_name="사이트 코드")
    building = models.CharField(max_length=20, blank=True, verbose_name="건물")
    product = models.CharField(max_length=50, blank=True, verbose_name="제품")
    kind = models.CharField(max_length=20, blank=True, verbose_name="구분 (신규·증설·업그레이드·교체)")
    standard = models.ForeignKey(StandardSpec, on_delete=models.SET_NULL, null=True, blank=True,
                                 related_name='prespecs', verbose_name="불러온 표준사양서")
    pjt_code = models.CharField(max_length=60, blank=True, verbose_name="PJT 코드 (있으면)")
    status = models.CharField(max_length=6, choices=STATUS_CHOICES, default='DRAFT', verbose_name="상태")
    price_basis = models.CharField(max_length=6, choices=BASIS_CHOICES, default='latest', verbose_name="단가 기준")
    contingency = models.FloatField(default=10, verbose_name="예비율 (%) — 단가 변동 대비")
    lines = models.JSONField(default=list, blank=True, verbose_name="사양 줄 (구매 사양 줄 모양)")
    estimate = models.JSONField(default=dict, blank=True, verbose_name="확정한 가견적 (확정 때 사본)")
    case = models.ForeignKey('reviews.ReviewCase', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='prespecs', verbose_name="넘긴 심의건 (H/W Spec 산정)")
    handed_at = models.DateTimeField(null=True, blank=True, verbose_name="넘긴 시각")
    note = models.TextField(blank=True, verbose_name="메모")
    created_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="만든 사람")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="만든 시각")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['-updated_at', '-id']
        verbose_name = verbose_name_plural = "가SPEC"

    def __str__(self):
        return f"{self.no} {self.title}"

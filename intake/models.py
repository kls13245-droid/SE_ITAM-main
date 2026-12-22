"""사내 입고 (유지보수 › 4 사내 입고, 2026-12-15 박동인)

회사 셋업실의 '사내 입고 전용 랙'에 장비를 올려 셋업하는 동안의 기록.
  IntakeRack    랙 하나 — 용도(무슨 목적), 프로젝트(PJT 코드, 기준정보에서 고름)
  IntakeServer  랙에 올린 장비 한 대 — U 위치, 호스트명, S/N(겹치면 저장 막음)
  IntakeMac     장비의 포트별 MAC (여러 줄, 붙여넣기로 한꺼번에)
  IntakeFile    첨부 파일 — 표준 셋업 구성(프로젝트), 랙 셋업 정보(랙), Parts 정보(장비), 납품확인서(프로젝트)
사이트 현황(고객사 랙)과는 따로 둔다 (사용자 결정). 나중에 납품 때 사이트 현황 랙 장비로 옮기는 기능을 붙인다.
"""
import re

from django.db import models
from simple_history.models import HistoricalRecords

from .storage import intake_storage


class IntakeRack(models.Model):
    name = models.CharField(max_length=50, verbose_name="랙 이름")
    purpose = models.CharField(max_length=200, blank=True, verbose_name="용도 (무슨 목적의 랙인지)")
    pjt_code = models.CharField(max_length=60, blank=True, db_index=True, verbose_name="프로젝트(PJT) 코드")
    location = models.CharField(max_length=100, blank=True, verbose_name="위치 (예: 3층 셋업실 Row A)")
    total_u = models.PositiveIntegerField(default=42, verbose_name="총 U 높이")
    note = models.TextField(blank=True, verbose_name="메모")
    created_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="만든 사람")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="만든 시각")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['name', 'id']
        verbose_name = verbose_name_plural = "사내 입고 랙"

    def __str__(self):
        return self.name


class IntakeServer(models.Model):
    TYPE_CHOICES = [('server', '서버'), ('storage', '스토리지'), ('switch', '스위치'), ('kvm', 'KVM')]   # KVM 2026-12-15

    # 사이트 현황으로 넘긴 장비는 rack 을 비우고(origin_rack 에 원래 랙) 기록으로 남긴다 (2026-12-18 강민수)
    rack = models.ForeignKey(IntakeRack, on_delete=models.PROTECT, related_name='servers', null=True, blank=True, verbose_name="랙")
    start_u = models.PositiveIntegerField(verbose_name="시작 U")
    size_u = models.PositiveIntegerField(default=1, verbose_name="크기 (U)")
    asset_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default='server', verbose_name="종류")
    hostname = models.CharField(max_length=150, blank=True, verbose_name="호스트명")
    maker = models.CharField(max_length=50, blank=True, verbose_name="제조사")
    model_name = models.CharField(max_length=150, blank=True, verbose_name="모델")
    # 유지보수 정 키 = S/N (12/11 회의). 겹치면 저장을 막고, 비어 있으면 여러 대 허용
    serial_number = models.CharField(max_length=100, null=True, blank=True, unique=True, verbose_name="제조사 S/N")
    note = models.TextField(blank=True, verbose_name="메모")
    # 셋업 자료(랙 셋업 정보 엑셀)에서 읽은 값 (2026-12-15): ip·bmc(iDRAC/iLO)·gpu·note·vms[{name, core, mem, os,
    #   volumes{C:..}, private_ip, public_ip, note}]·file(읽은 파일 id)·file_name. 계정·비밀번호는 넣지 않는다.
    setup = models.JSONField(default=dict, blank=True, verbose_name="셋업 정보")
    # 후면 포트 구성·연결 (assets/rear.py, 사이트 현황과 같은 형식, 2026-12-15)
    rear = models.JSONField(default=dict, blank=True, verbose_name="후면 포트")
    # 발주·납품 비교에서 확정한 입고 장비에서 자동 등록 (2026-12-18 강민수)
    receiving_unit = models.OneToOneField('receiving.ReceivingUnit', on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name='intake_server', verbose_name="입고 장비 (발주·납품 비교)")
    # 사이트 현황·H/W 현황으로 넘김 (2026-12-18 강민수)
    origin_rack = models.ForeignKey(IntakeRack, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='transferred_servers', verbose_name="넘기기 전 랙")
    transferred_to = models.ForeignKey('assets.ServerAsset', on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='intake_records', verbose_name="넘긴 랙 장비 (사이트 현황)")
    transferred_where = models.CharField(max_length=300, blank=True, verbose_name="넘긴 곳 (캠퍼스 › 건물 › 랙 U)")
    transferred_at = models.DateTimeField(null=True, blank=True, verbose_name="넘긴 시각")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="만든 시각")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['rack', '-start_u', 'id']
        verbose_name = verbose_name_plural = "사내 입고 장비"

    def save(self, *args, **kwargs):
        from assets.models import std_model_name
        self.serial_number = (self.serial_number or '').strip() or None
        self.model_name = std_model_name(self.model_name, self.asset_type or 'server')
        super().save(*args, **kwargs)

    def __str__(self):
        return self.hostname or self.model_name or f'U{self.start_u}'


MAC_HEX = re.compile(r'[^0-9A-Fa-f]')
MAC_FIND = re.compile(r'(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{2}[:\-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f])'
                      r'|(?<![0-9A-Fa-f.])[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}\.[0-9A-Fa-f]{4}(?![0-9A-Fa-f.])'
                      r'|(?<![0-9A-Fa-f])[0-9A-Fa-f]{12}(?![0-9A-Fa-f])')


def normalize_mac(value):
    """AA-BB-CC-DD-EE-FF · aabb.ccdd.eeff · AABBCCDDEEFF → AA:BB:CC:DD:EE:FF. 모양이 틀리면 None"""
    raw = str(value or '').strip()
    if not MAC_FIND.fullmatch(raw):
        return None
    h = MAC_HEX.sub('', raw).upper()
    return ':'.join(h[i:i + 2] for i in range(0, 12, 2))


class IntakeMac(models.Model):
    server = models.ForeignKey(IntakeServer, on_delete=models.CASCADE, related_name='macs', verbose_name="장비")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    port = models.CharField(max_length=60, blank=True, verbose_name="포트 (예: NIC1-1, iLO)")
    mac = models.CharField(max_length=17, verbose_name="MAC 주소")
    note = models.CharField(max_length=200, blank=True, verbose_name="메모")

    class Meta:
        ordering = ['server', 'order', 'id']
        verbose_name = verbose_name_plural = "MAC 주소"

    def __str__(self):
        return f'{self.port} {self.mac}'.strip()


def _upload_to(instance, filename):
    from django.utils import timezone
    return f'{instance.kind.lower()}/{timezone.localdate().year}/{filename}'


class IntakeFile(models.Model):
    """첨부 파일. 종류마다 붙는 곳이 다르다 (KIND_TARGET)."""
    KIND_CHOICES = [
        ('STD_SETUP', '표준 셋업 구성'),     # 프로젝트(PJT)마다
        ('RACK_SETUP', '랙 셋업 정보'),      # 랙마다 (프로젝트마다 구성이 조금씩 달라 랙 단위로 둠)
        ('PARTS', 'Parts 정보'),             # 랙에 올림 → 읽어서 장비별 부품 목록(IntakePart) + 짝지어진 장비 (예전: 장비마다)
        ('DELIVERY', '납품확인서'),          # 프로젝트(PJT)마다 (발주·납품 비교에 같은 PJT 자료가 있으면 함께 보여 줌)
    ]
    KIND_TARGET = {'STD_SETUP': 'pjt', 'DELIVERY': 'pjt', 'RACK_SETUP': 'rack', 'PARTS': 'rack'}

    kind = models.CharField(max_length=10, choices=KIND_CHOICES, verbose_name="종류")
    pjt_code = models.CharField(max_length=60, blank=True, db_index=True, verbose_name="프로젝트(PJT) 코드")
    rack = models.ForeignKey(IntakeRack, on_delete=models.CASCADE, null=True, blank=True, related_name='files',
                             verbose_name="랙")
    server = models.ForeignKey(IntakeServer, on_delete=models.CASCADE, null=True, blank=True, related_name='files',
                               verbose_name="장비")
    # Parts 정보는 랙에 한 번 올리고 파일 안의 장비 이름·S/N으로 랙 장비와 짝짓는다 (2026-12-15). 짝지어진 장비들
    matched_servers = models.ManyToManyField(IntakeServer, blank=True, related_name='matched_files',
                                             verbose_name="짝지어진 장비")
    file = models.FileField(storage=intake_storage, upload_to=_upload_to, verbose_name="파일")
    file_name = models.CharField(max_length=255, verbose_name="원본 파일 이름")
    size = models.PositiveIntegerField(default=0, verbose_name="크기 (바이트)")
    note = models.CharField(max_length=200, blank=True, verbose_name="메모")
    uploaded_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+', verbose_name="올린 사람")
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name="올린 시각")

    class Meta:
        ordering = ['kind', '-uploaded_at', 'id']
        verbose_name = verbose_name_plural = "사내 입고 첨부 파일"

    def __str__(self):
        return f'{self.get_kind_display()} {self.file_name}'


class IntakePart(models.Model):
    """장비 한 대의 부품 (Parts 정보 파일에서 읽음). 같은 장비에 새 파일을 반영하면 통째로 바뀐다."""
    server = models.ForeignKey(IntakeServer, on_delete=models.CASCADE, related_name='parts', verbose_name="장비")
    source = models.ForeignKey(IntakeFile, on_delete=models.SET_NULL, null=True, blank=True, related_name='parts',
                               verbose_name="읽은 파일")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    category = models.CharField(max_length=50, blank=True, verbose_name="구분 (SSD/HDD·CPU·Memory 등)")
    maker = models.CharField(max_length=60, blank=True, verbose_name="제조사")
    part_no = models.CharField(max_length=100, blank=True, verbose_name="Part No")
    model = models.CharField(max_length=255, blank=True, verbose_name="모델")
    qty = models.PositiveIntegerField(default=1, verbose_name="수량")
    serials = models.JSONField(default=list, blank=True, verbose_name="부품 S/N 목록")

    class Meta:
        ordering = ['server', 'order', 'id']
        verbose_name = verbose_name_plural = "사내 입고 장비 부품"

    def __str__(self):
        return f'{self.category} {self.model} x{self.qty}'


class IntakeMemory(models.Model):
    """장비 한 대에 실제로 꽂힌 메모리 (확정 값, 2026-12-22). 규격이 같은 모듈은 한 줄.
    견적·납품확인서 값을 미리 보여 주고 사람이 확정하면 저장한다. Parts 파일을 다시 올리면 IntakePart 는
    통째로 바뀌므로 따로 둔다. 유지보수 때 S/N으로 찾아 같은 규격 부품을 요청하는 데 쓴다."""
    server = models.ForeignKey(IntakeServer, on_delete=models.CASCADE, related_name='memories', verbose_name="장비")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    gen = models.CharField(max_length=8, blank=True, verbose_name="세대 (DDR4·DDR5)")
    gb = models.PositiveIntegerField(verbose_name="모듈 용량 (GB)")
    mts = models.PositiveIntegerField(null=True, blank=True, verbose_name="속도 (MT/s)")
    rank = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="랭크")
    width = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name="칩 폭 (x4·x8)")
    module_type = models.CharField(max_length=8, blank=True, verbose_name="종류 (RDIMM·UDIMM)")
    qty = models.PositiveIntegerField(default=1, verbose_name="수량")
    confirmed_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+', verbose_name="확정한 사람")
    confirmed_at = models.DateTimeField(auto_now_add=True, verbose_name="확정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['server', 'order', 'id']
        verbose_name = verbose_name_plural = "사내 입고 장비 메모리"

    def spec(self):
        return {'gen': self.gen or None, 'gb': self.gb, 'mts': self.mts, 'rank': self.rank, 'width': self.width,
                'type': self.module_type or None, 'qty': self.qty}

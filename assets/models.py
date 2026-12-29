from django.db import models
from simple_history.models import HistoricalRecords


def std_model_name(name, kind='server'):
    """모델명을 표준 표기로 (2026-12-21 Spec 통일, catalog.spec_norm). monday CSV·화면·사내 입고 어디서 저장해도 같게"""
    from catalog.spec_norm import norm_model
    return norm_model(name, kind)[0] if name else name
class Campus(models.Model):
    """Level 1: 사업장 (예: 기흥, 화성, 평택)"""
    # 지역 (2026-12-17 강민수): 사이트 기준표(화성·평택 …)에 없는 캠퍼스를 추가할 때 고름 → 사이트 현황에서 그 지역 아래에 보임.
    # 기준표 사이트는 표의 지역을 쓰므로 비워 둬도 됨. 비어 있고 기준표에도 없으면 '미분류'
    REGIONS = (('국내', '국내'), ('미국', '미국'), ('중국', '중국'))
    name = models.CharField(max_length=100, verbose_name="캠퍼스 이름")
    region = models.CharField(max_length=10, choices=REGIONS, blank=True, default='', verbose_name="지역")

    def __str__(self):
        return self.name

class Building(models.Model):
    """Level 2: 건물/동 (예: S1, NRD-K)"""
    campus = models.ForeignKey(Campus, on_delete=models.CASCADE, related_name='buildings', verbose_name="소속 캠퍼스")
    name = models.CharField(max_length=100, verbose_name="건물/동 이름")

    def __str__(self):
        return f"[{self.campus.name}] {self.name}"

class Rack(models.Model):
    """Level 3: 랙 단위 정보"""
    building = models.ForeignKey(Building, on_delete=models.CASCADE, related_name='racks', verbose_name="소속 건물")
    name = models.CharField(max_length=50, verbose_name="랙 이름 (예: NRD-K-RACK-01)")
    location = models.CharField(max_length=100, blank=True, verbose_name="상세 위치 메모 (예: 출입문 옆)")
    # 데이터센터 안 실제 위치 (2026-12-18 강민수): 좌표 X·Y — 숫자(예: 12) 또는 s숫자(예: s12, 데이터센터마다 다름)
    #   층·실/구역은 선택 (한 데이터센터 안에서 구역을 나눌 때). 사이트 현황 '위치 배치도'가 이 값으로 그림
    floor = models.CharField(max_length=20, blank=True, verbose_name="층 (예: 3F, B1)")
    room = models.CharField(max_length=50, blank=True, verbose_name="실·구역 (예: 전산실 A)")
    x = models.CharField(max_length=10, blank=True, verbose_name="X 좌표 (예: 12, s12)")
    y = models.CharField(max_length=10, blank=True, verbose_name="Y 좌표 (예: 5, s5)")
    total_u_space = models.IntegerField(default=42, verbose_name="총 U 높이")

    def __str__(self):
        return f"{self.building.name} - {self.name}"

class ServerAsset(models.Model):
    """Level 4: 서버 본체 및 개별 장비 정보"""
    STATUS_CHOICES = [
        ('WAIT', '입고 대기'),
        ('SETUP', '셋업 진행'),
        ('HOLD', '셋업 보류'),   # 2026-12-11 작업 보드 '보류' 칸
        ('OPER', '납품/운영'),
        ('MAINT', '장애/수리'),
        ('IDLE', '유휴/폐기'),
    ]

    rack = models.ForeignKey(Rack, on_delete=models.SET_NULL, null=True, blank=True, related_name='servers', verbose_name="실장된 랙")
    
    # 프로토타입에 맞춘 추가 필드들
    hostname = models.CharField(max_length=100, blank=True, verbose_name="호스트네임 (예: kr-gh-nrdk-db01)")
    model_name = models.CharField(max_length=100, verbose_name="서버 모델명")
    
    start_u = models.IntegerField(null=True, blank=True, verbose_name="시작 위치 (U)")
    size_u = models.IntegerField(default=1, verbose_name="차지하는 크기 (U)")
    
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='WAIT', verbose_name="현재 상태")
    setup_year = models.CharField(max_length=4, blank=True, verbose_name="도입년도")
    # 셋업 단계(입고 대기·셋업 진행·셋업 보류) → 납품/운영으로 바뀐 날. 작업 보드 '완료' 칸은 올해 이 날짜가 있는 장비만 보여 준다
    #   (운영 장비 전체가 완료 칸에 쌓이지 않도록). 다시 셋업 단계로 돌리면 지운다. save()가 채움.
    setup_done_on = models.DateField(null=True, blank=True, verbose_name="셋업 완료일")
    description = models.TextField(blank=True, verbose_name="자산 용도/설명")
    
    # 상세 제원 (CPU, RAM, GPU, IP 등은 JSON으로 유연하게 저장)
    os_version = models.CharField(max_length=100, blank=True, verbose_name="OS 버전")
    
    specs = models.JSONField(default=dict, blank=True, verbose_name="상세 제원 (JSON)")

    # S/N·IP·현장 장비 연결은 칸이 기준 (2026-12-08 DB 재설계). 예전엔 specs JSON 안에만 있어 중복을 막거나 찾기 어려웠다.
    #   화면·CSV 호환을 위해 specs에도 같은 값을 둔다 (os_version과 같은 방식). 저장할 때 save()가 둘을 맞춘다.
    #   S/N은 겹치면 저장이 막힌다 (비어 있으면 여러 대 허용). IP·호스트명은 겹쳐도 저장되고 경고만 한다.
    serial_number = models.CharField(max_length=100, null=True, blank=True, unique=True, verbose_name="S/N")
    mgmt_ip = models.CharField(max_length=200, blank=True, verbose_name="관리 IP (iDRAC/iLO)")
    public_ip = models.CharField(max_length=200, blank=True, verbose_name="Public IP")
    private_ip = models.CharField(max_length=200, blank=True, verbose_name="Private IP")
    virtual_ip = models.CharField(max_length=200, blank=True, verbose_name="Virtual IP")
    field_asset = models.ForeignKey('FieldAsset', on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='rack_servers', verbose_name="연결된 현장 장비")
    history = HistoricalRecords()

    # specs 키 → 칸 이름
    SPEC_COLUMNS = ('serial_number', 'mgmt_ip', 'public_ip', 'private_ip', 'virtual_ip')

    @classmethod
    def from_db(cls, db, field_names, values):
        obj = super().from_db(db, field_names, values)
        obj._loaded_specs = dict(obj.specs) if isinstance(obj.specs, dict) else {}
        obj._loaded_status = obj.status if 'status' in field_names else None
        return obj

    def sync_spec_columns(self):
        """specs ↔ 칸을 맞춘다. 불러온 뒤 specs 쪽 값이 바뀌었으면 specs를, 아니면 칸을 기준으로 삼는다.
        (화면·CSV·현장 장비 동기화는 specs에 쓰고, 새 코드는 칸에 쓴다)"""
        specs = dict(self.specs) if isinstance(self.specs, dict) else {}
        loaded = getattr(self, '_loaded_specs', None)
        for key in self.SPEC_COLUMNS:
            in_specs = key in specs
            spec_val = (specs.get(key) or '').strip() if in_specs else ''
            if in_specs and (loaded is None or spec_val != (loaded.get(key) or '').strip()):
                value = spec_val
            else:
                value = (getattr(self, key) or '').strip()
            if key == 'serial_number':
                setattr(self, key, value or None)
            else:
                setattr(self, key, value)
            specs[key] = value
        fid = specs.get('field_asset_id')
        if fid not in (None, '') and (loaded is None or str(fid) != str(loaded.get('field_asset_id') or '')):
            try:
                fid = int(fid)
            except (TypeError, ValueError):
                fid = None
            if fid and FieldAsset.objects.filter(id=fid).exists():
                self.field_asset_id = fid
        if self.field_asset_id:
            specs['field_asset_id'] = self.field_asset_id
        self.specs = specs

    SETUP_STAGE = ('WAIT', 'SETUP', 'HOLD')   # 셋업 단계 상태

    def mark_setup_done(self):
        """셋업 단계 → 납품/운영이면 셋업 완료일 = 오늘, 다시 셋업 단계면 지움 (어느 화면에서 바꿔도 같게)"""
        before = getattr(self, '_loaded_status', None)
        if self.status in self.SETUP_STAGE:
            self.setup_done_on = None
        elif self.status == 'OPER' and before in self.SETUP_STAGE and not self.setup_done_on:
            from django.utils import timezone
            self.setup_done_on = timezone.localdate()

    def save(self, *args, **kwargs):
        self.sync_spec_columns()
        self.mark_setup_done()
        self.model_name = std_model_name(self.model_name, (self.specs or {}).get('asset_type') or 'server')
        if kwargs.get('update_fields') is not None and 'status' in kwargs['update_fields']:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {'setup_done_on'}
        super().save(*args, **kwargs)
        self._loaded_specs = dict(self.specs)
        self._loaded_status = self.status

    def __str__(self):
        return f"{self.hostname or self.model_name} ({self.rack.name if self.rack else '미실장'})"


class FieldAsset(models.Model):
    """고객사 현장에 설치된 장비 (PM 점검 대상). 랙 실장도와는 따로 관리한다.

    지금은 monday 'SE파트 - PM 현황' 보드에서 가져온 스냅샷을 담는다.
    상태·PM 상태 등은 monday의 표기를 그대로 저장한다.
    """
    HEALTH_PARTS = ('cpu', 'memory', 'network', 'disk', 'fans', 'cache_battery')
    # 종류 (2026-12-16 강민수: 'H/W 현황'을 서버 H/W · 스토리지 H/W 로 나눔). 새 장비는 모델명으로 추정(guess_hw_type), 화면에서 고칠 수 있음
    HW_TYPES = (('server', '서버'), ('storage', '스토리지'))

    monday_item_id = models.CharField(max_length=30, unique=True, null=True, blank=True, verbose_name="monday 항목 ID")
    hostname = models.CharField(max_length=150, verbose_name="호스트명")
    hw_type = models.CharField(max_length=10, choices=HW_TYPES, default='server', db_index=True, verbose_name="종류")
    site_group = models.CharField(max_length=100, blank=True, verbose_name="현장/제품 그룹")
    complex = models.CharField(max_length=50, blank=True, verbose_name="단지")
    product = models.CharField(max_length=50, blank=True, verbose_name="제품명")
    status = models.CharField(max_length=50, blank=True, verbose_name="상태")
    model_name = models.CharField(max_length=100, blank=True, verbose_name="모델")
    serial_number = models.CharField(max_length=100, blank=True, verbose_name="S/N")
    ipmi_ip = models.CharField(max_length=100, blank=True, verbose_name="IPMI IP")
    public_ip = models.CharField(max_length=200, blank=True, verbose_name="Public IP")
    private_ip = models.CharField(max_length=200, blank=True, verbose_name="Private IP")
    ipmi_status = models.CharField(max_length=50, blank=True, verbose_name="IPMI 상태")
    pm_date = models.DateField(null=True, blank=True, verbose_name="PM 날짜")
    pm_status = models.CharField(max_length=50, blank=True, verbose_name="PM 상태")
    # PM 현황 (2026-12-29 박정식): 비어 있으면 비대상. 완료·미완료는 저장하지 않고 assets/pm.py 에서 계산
    pm_basis = models.CharField(max_length=10, blank=True, default='', verbose_name="PM 구분",
                                choices=[('CONTRACT', '유지보수 계약'), ('SALES', '영업 판단')])
    pm_cycle = models.CharField(max_length=10, blank=True, default='', verbose_name="PM 주기",
                                choices=[('MONTH', '월별'), ('QUARTER', '분기별'), ('HALF', '반기별'), ('YEAR', '연별')])
    pm_plan_date = models.DateField(null=True, blank=True, verbose_name="PM 예정일")
    warranty_end = models.DateField(null=True, blank=True, verbose_name="워런티 종료")
    health = models.JSONField(default=dict, blank=True, verbose_name="부품 상태")
    note = models.TextField(blank=True, verbose_name="비고")
    imported_at = models.DateTimeField(null=True, blank=True, verbose_name="마지막 가져온 시각")
    # ITAM에서 직접 고친 장비는 monday CSV를 다시 가져와도 덮어쓰지 않는다
    locally_modified = models.BooleanField(default=False, verbose_name="ITAM에서 수정됨")
    history = HistoricalRecords()

    class Meta:
        ordering = ['complex', 'site_group', 'hostname']
        verbose_name = verbose_name_plural = "현장 장비 (PM)"

    def save(self, *args, **kwargs):
        self.model_name = std_model_name(self.model_name, self.hw_type)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.hostname} ({self.site_group})"


class PMRecord(models.Model):
    """현장 장비 PM(정기 점검) 기록. 점검할 때마다 한 건씩 쌓인다.

    가장 최근 기록의 날짜·결과·부품 상태가 장비 목록의 PM 정보로 반영된다.
    """
    PM_STATUSES = ('완료', '확인 필요', '미사용')

    asset = models.ForeignKey(FieldAsset, on_delete=models.CASCADE, related_name='pm_records', verbose_name="장비")
    pm_date = models.DateField(verbose_name="점검일")
    pm_status = models.CharField(max_length=20, default='완료', verbose_name="점검 결과")
    health = models.JSONField(default=dict, blank=True, verbose_name="부품 상태")
    worker = models.CharField(max_length=100, blank=True, verbose_name="작업자")
    note = models.TextField(blank=True, verbose_name="작업 내용")
    created_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="입력자")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="입력 시각")

    class Meta:
        ordering = ['-pm_date', '-id']
        verbose_name = verbose_name_plural = "PM 점검 기록"

    def __str__(self):
        return f"{self.asset.hostname} {self.pm_date} {self.pm_status}"


class UserSetting(models.Model):
    """사용자별 화면 설정 (예: 사이드바 메뉴 배치). key 하나에 JSON 값 하나."""
    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, related_name='itam_settings', verbose_name="사용자")
    key = models.CharField(max_length=50, verbose_name="항목")
    value = models.JSONField(default=dict, blank=True, verbose_name="값")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")

    class Meta:
        unique_together = [('user', 'key')]
        verbose_name = verbose_name_plural = "사용자 화면 설정"

    def __str__(self):
        return f"{self.user.username} · {self.key}"

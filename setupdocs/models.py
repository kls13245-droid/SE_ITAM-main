"""설계 › 3 셋업 문서 (2026-12-16 강재규 요청, 시안 https://claude.ai/artifact/2npTYU2hvUHX2vBZYx4SXh)

심의를 통과한 사양(또는 심의 없는 기타 사이트)으로 대별 hostname·IP·VM·스토리지 계획을 만든다.
  SetupDoc        셋업 문서 하나 — 출처(심의 기반 / 심의 없음), PJT 코드(회사 발급 전사 코드만, 비면 경고), 템플릿(제품 시트)
  SetupUnit       장비 줄 1대 = 1줄 (서버·스토리지·SAN·스위치·KVM). 문서를 만들 때 대수만큼 만들고 id는 끝까지 고정
  SetupGuest      VM 호스트 서버에 붙는 Guest OS 줄
  HostnameChange  hostname 변경 이력 (이전 값 → 새 값, 사유, 처리자)

장비 줄 키 (업무 흐름도 '설비 라이프사이클 연결점 분석' 0장·4-1장)
  입고 전 = PJT코드 + HOSTNAME (같은 PJT코드 안에서 hostname이 겹치면 저장 막음)
  넘기기(발주 확정 또는 사내 입고로) 때 hostname 잠금
  입고 때 S/N 칸을 채우면 그 줄은 S/N이 키 (줄 id는 그대로라 다른 표의 참조를 고칠 필요 없음)

흐름 (12/16 강재규)
  심의 기반 → 설계 › 4 발주 → 유지보수 › 5 사내 입고
  심의 없는 기타 사이트 → 발주 없이 유지보수 › 5 사내 입고 (발주는 구매부서)
  PJT 코드가 없으면 경고만 띄우고 다음 단계로 넘김 (목록의 'PJT 코드 없음'으로 계속 확인)

템플릿 칸 = 테일러 Setup 문서 (제품별 방화벽 포트 제외)
  Physical: PJT · Hostname · S/N · MGMT IP / Storage: Group · volume /
  OS INFO: Hypervisor IP · Guest OS Hostname · Core · MEM · OS · Local Volume · Storage Volume(+ HA 할당 10GB) /
  Network: Public IP · Private IP(VIP) / 비고
"""
from django.db import models
from simple_history.models import HistoricalRecords


class SetupDoc(models.Model):
    SOURCE_CHOICES = [('review', '심의 기반'), ('none', '심의 없음 · 기타 사이트')]
    STATUS_CHOICES = [
        ('DRAFT', '작성 중'),
        ('HANDED', '넘김 · hostname 잠금'),   # 심의 기반 = 발주로, 심의 없음 = 사내 입고로
        ('RECEIVING', '입고 중'),             # S/N을 채우는 중
        ('DONE', '입고 완료'),                # 모든 장비 줄에 S/N
    ]

    title = models.CharField(max_length=200, verbose_name="문서 이름")
    source = models.CharField(max_length=10, choices=SOURCE_CHOICES, default='review', verbose_name="출처")
    case = models.ForeignKey('reviews.ReviewCase', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='setup_docs', verbose_name="심의건")
    review_project = models.ForeignKey('reviews.ReviewProject', on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='setup_docs', verbose_name="심의 과제")
    # PJT 코드: 회사(monday)에서 발급한 전사 코드만. MiSM에서 만들지 않는다. 비어 있으면 경고
    pjt_code = models.CharField(max_length=60, blank=True, db_index=True, verbose_name="PJT 코드")
    pjt = models.ForeignKey('core.PjtCode', on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
                            verbose_name="PJT 코드 (기준정보)")
    product = models.CharField(max_length=30, blank=True, verbose_name="템플릿 제품 (DM·MiDEWS·ADC …)")
    site = models.CharField(max_length=100, blank=True, verbose_name="사이트")
    kind = models.CharField(max_length=30, blank=True, verbose_name="구분 (신규·증설·교체·DEMO 등)")
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='DRAFT', verbose_name="상태")
    version = models.PositiveIntegerField(default=1, verbose_name="문서 버전")
    handed_at = models.DateTimeField(null=True, blank=True, verbose_name="넘긴 시각")
    handed_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='+', verbose_name="넘긴 사람")
    note = models.TextField(blank=True, verbose_name="메모")
    created_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="만든 사람")
    created_at = models.DateTimeField(auto_now_add=True, verbose_name="만든 시각")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")
    history = HistoricalRecords()

    class Meta:
        ordering = ['-updated_at', '-id']
        verbose_name = verbose_name_plural = "셋업 문서"

    def __str__(self):
        return self.title

    @property
    def next_step(self):
        """넘긴 뒤 가는 곳: 심의 기반 = 발주, 심의 없음 = 사내 입고 (발주는 구매부서)"""
        return 'po' if self.source == 'review' else 'intake'


class SetupUnit(models.Model):
    KIND_CHOICES = [('server', '서버'), ('storage', '스토리지'), ('san', 'SAN 스위치'), ('switch', '스위치'),
                    ('kvm', 'KVM'), ('etc', '기타')]

    doc = models.ForeignKey(SetupDoc, on_delete=models.CASCADE, related_name='units', verbose_name="셋업 문서")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='server', verbose_name="종류")
    spec_item = models.ForeignKey('reviews.SpecItem', on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='+', verbose_name="심의 구매 사양 줄")
    review_name = models.CharField(max_length=100, blank=True, verbose_name="심의 묶음 이름 (A/S·01~03)")
    model_name = models.CharField(max_length=150, blank=True, verbose_name="모델")
    # Physical
    hostname = models.CharField(max_length=150, blank=True, verbose_name="Hostname")
    serial_number = models.CharField(max_length=100, null=True, blank=True, unique=True, verbose_name="S/N")
    mgmt_ip = models.CharField(max_length=200, blank=True, verbose_name="MGMT IP")
    # Storage
    storage_group = models.CharField(max_length=100, blank=True, verbose_name="Storage Group")
    volume = models.CharField(max_length=300, blank=True, verbose_name="volume")
    # OS INFO
    hypervisor_ip = models.CharField(max_length=100, blank=True, verbose_name="Hypervisor IP")
    guest_name = models.CharField(max_length=150, blank=True, verbose_name="Guest OS Hostname (VM 관리 이름, 예: vCenter)")
    core = models.CharField(max_length=20, blank=True, verbose_name="Core")
    mem = models.CharField(max_length=20, blank=True, verbose_name="MEM")
    os = models.CharField(max_length=60, blank=True, verbose_name="OS")
    local_volume = models.CharField(max_length=200, blank=True, verbose_name="Local Volume")
    storage_volume = models.CharField(max_length=300, blank=True, verbose_name="Storage Volume")
    ha_volume = models.CharField(max_length=20, blank=True, verbose_name="HA 할당 용량 (GB)")
    # Network
    public_ip = models.CharField(max_length=200, blank=True, verbose_name="Public IP")
    private_ip = models.CharField(max_length=300, blank=True, verbose_name="Private IP (VIP)")
    # 스토리지·NW 장비
    usable = models.CharField(max_length=60, blank=True, verbose_name="Usable 용량")
    used_by = models.CharField(max_length=200, blank=True, verbose_name="사용 제품")
    note = models.CharField(max_length=300, blank=True, verbose_name="비고")
    # 심의에서 가져온 값 {hostname, core, mem, os} — 심의와 다르게 고친 칸을 보여 줄 때 씀 (심의 원본은 고치지 않음)
    review_values = models.JSONField(default=dict, blank=True, verbose_name="심의 값")
    locked = models.BooleanField(default=False, verbose_name="hostname 잠금")
    sn_filled_at = models.DateTimeField(null=True, blank=True, verbose_name="S/N 채운 시각 (키 교체)")
    history = HistoricalRecords()

    class Meta:
        ordering = ['doc', 'order', 'id']
        verbose_name = verbose_name_plural = "셋업 문서 장비 줄"

    def save(self, *args, **kwargs):
        self.serial_number = (self.serial_number or '').strip() or None
        super().save(*args, **kwargs)

    def __str__(self):
        return self.hostname or f'{self.get_kind_display()} #{self.id}'

    @property
    def key_label(self):
        """지금 키: S/N이 있으면 S/N, 없으면 PJT코드 + HOSTNAME (PJT 코드가 없으면 'PJT 코드 대기')"""
        if self.serial_number:
            return f'S/N {self.serial_number}'
        return f"{self.doc.pjt_code or 'PJT 코드 대기'} + {self.hostname or '(hostname 없음)'}"


class SetupGuest(models.Model):
    unit = models.ForeignKey(SetupUnit, on_delete=models.CASCADE, related_name='guests', verbose_name="VM 호스트")
    order = models.PositiveIntegerField(default=0, verbose_name="순서")
    hostname = models.CharField(max_length=150, blank=True, verbose_name="Guest OS Hostname")
    core = models.CharField(max_length=20, blank=True, verbose_name="Core")
    mem = models.CharField(max_length=20, blank=True, verbose_name="MEM")
    os = models.CharField(max_length=60, blank=True, verbose_name="OS")
    local_volume = models.CharField(max_length=200, blank=True, verbose_name="Local Volume")
    storage_volume = models.CharField(max_length=300, blank=True, verbose_name="Storage Volume")
    public_ip = models.CharField(max_length=200, blank=True, verbose_name="Public IP")
    private_ip = models.CharField(max_length=300, blank=True, verbose_name="Private IP")
    note = models.CharField(max_length=300, blank=True, verbose_name="비고")
    review_values = models.JSONField(default=dict, blank=True, verbose_name="심의 값")

    class Meta:
        ordering = ['unit', 'order', 'id']
        verbose_name = verbose_name_plural = "셋업 문서 VM"

    def __str__(self):
        return self.hostname


class HostnameChange(models.Model):
    unit = models.ForeignKey(SetupUnit, on_delete=models.CASCADE, related_name='hostname_changes', verbose_name="장비 줄")
    old = models.CharField(max_length=150, blank=True, verbose_name="이전 hostname")
    new = models.CharField(max_length=150, blank=True, verbose_name="새 hostname")
    reason = models.CharField(max_length=300, blank=True, verbose_name="사유")
    doc_version = models.PositiveIntegerField(default=1, verbose_name="문서 버전")
    changed_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+', verbose_name="처리자")
    changed_at = models.DateTimeField(auto_now_add=True, verbose_name="바꾼 시각")

    class Meta:
        ordering = ['-changed_at', '-id']
        verbose_name = verbose_name_plural = "hostname 변경 이력"

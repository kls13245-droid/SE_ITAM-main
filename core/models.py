from django.db import models


class PjtCode(models.Model):
    """monday '프로젝트 코드' 보드의 PJT 코드를 그대로 옮겨 둔 표.

    - 원본은 monday이고 ITAM은 가져와서 쓰기만 한다 (화면에서 만들거나 고치지 않음).
    - code는 monday 이름에서 보이지 않는 글자·앞뒤 공백만 뺀 값. 그 밖의 글자는 바꾸지 않는다.
    - 형식이 맞으면 구간별로 나눠 둔다: H26-SEC15L-IRS40-01
        sales_year=2026, customer=SEC, line=15L, product=IRS, version=40, suffix=01
      나눈 값은 대문자로 맞춘다 (원래 표기는 code에 남음).
    - 사이트는 이 표에 두지 않는다. 고객사+라인(customer_line)으로 CustomerCode를 찾아 붙인다.
    - 같은 코드가 monday에 여러 건 있을 수 있어 code는 고유가 아니다. 고유값은 monday 항목 ID.
    - monday에서 지워진 항목은 지우지 않고 is_active=False로 남긴다 (다른 표가 참조할 수 있음).
    """
    monday_item_id = models.CharField(max_length=80, unique=True, verbose_name="monday 항목 ID")
    code = models.CharField(max_length=60, db_index=True, verbose_name="PJT 코드")
    raw_name = models.CharField(max_length=255, blank=True, verbose_name="monday 원래 이름 (그대로)")

    # 형식이 맞을 때만 채운다
    sales_year = models.CharField(max_length=4, blank=True, verbose_name="매출 기준 연도 (H26 → 2026)")
    customer = models.CharField(max_length=3, blank=True, db_index=True, verbose_name="고객사 약어")
    line = models.CharField(max_length=3, blank=True, verbose_name="라인 코드")
    product = models.CharField(max_length=3, blank=True, db_index=True, verbose_name="제품(솔루션) 약어")
    version = models.CharField(max_length=2, blank=True, verbose_name="제품 버전")
    suffix = models.CharField(max_length=2, blank=True, verbose_name="내부 구분 (01·51 등)")

    # monday 열 값 (표기 그대로)
    monday_group = models.CharField(max_length=100, blank=True, verbose_name="monday 그룹")
    code_type = models.CharField(max_length=50, blank=True, verbose_name="코드 구분 (매출·관리 등)")
    monday_status = models.CharField(max_length=50, blank=True, verbose_name="monday 상태 (사용 중 등)")
    monday_year = models.CharField(max_length=20, blank=True, verbose_name="monday 매출 년도 열")
    monday_updated_at = models.DateTimeField(null=True, blank=True, verbose_name="monday 수정 시각")

    issues = models.JSONField(default=list, blank=True, verbose_name="확인할 점 (형식 불일치 등)")
    is_active = models.BooleanField(default=True, verbose_name="monday에 있음")
    synced_at = models.DateTimeField(null=True, blank=True, verbose_name="마지막으로 가져온 시각")

    class Meta:
        verbose_name = "PJT 코드"
        verbose_name_plural = "PJT 코드 (monday)"
        ordering = ['-sales_year', 'code']

    def __str__(self):
        return self.code

    @classmethod
    def main_codes(cls):
        """끝이 01 인 (외부·대표) PJT 코드만. 형식이 맞으면 suffix, 안 맞으면 코드 끝 글자로 판단 (51 등 내부 구분은 뺌)"""
        return cls.objects.filter(is_active=True).filter(
            models.Q(suffix='01') | models.Q(suffix='', code__endswith='01'))

    @property
    def customer_line(self):
        return f"{self.customer}{self.line}" if self.customer else ''


class CustomerCode(models.Model):
    """monday '고객사 코드' 보드(고객사+라인)를 그대로 옮겨 둔 표.

    - code = 고객사 3자리 + 라인 3자리 (예: SECC3W). PJT 코드의 두 번째 구간과 같은 값이라 이걸로 연결한다.
    - 사이트(사업부)는 이 표에만 있다. 화면에서 PJT 코드를 보여 줄 때 code로 찾아 사이트를 붙인다.
      (PJT 표에 사이트를 복사해 두지 않으므로, 이 표만 고치면 PJT 화면에 바로 반영된다)
    - monday에 같은 code가 여러 건일 수 있다 (예: SECALL → 사이트 4개). 고유값은 monday 항목 ID.
    """
    monday_item_id = models.CharField(max_length=60, unique=True, verbose_name="monday 항목 ID")
    code = models.CharField(max_length=30, db_index=True, verbose_name="고객사+라인 코드")
    raw_name = models.CharField(max_length=255, blank=True, verbose_name="monday 원래 이름 (그대로)")
    customer = models.CharField(max_length=50, blank=True, verbose_name="고객사")
    line = models.CharField(max_length=50, blank=True, verbose_name="라인")
    site = models.CharField(max_length=50, blank=True, verbose_name="사이트 (사업부)")
    customer_group = models.CharField(max_length=50, blank=True, verbose_name="고객사 그룹")
    description = models.TextField(blank=True, verbose_name="설명")
    monday_updated_at = models.DateTimeField(null=True, blank=True, verbose_name="monday 수정 시각")
    issues = models.JSONField(default=list, blank=True, verbose_name="확인할 점")
    is_active = models.BooleanField(default=True, verbose_name="monday에 있음")
    synced_at = models.DateTimeField(null=True, blank=True, verbose_name="마지막으로 가져온 시각")

    class Meta:
        verbose_name = "고객사 코드"
        verbose_name_plural = "고객사 코드 (monday)"
        ordering = ['code']

    def __str__(self):
        return self.code


class SiteOffice(models.Model):
    """monday '사업장' 보드: 사업장 이름 → 사이트(사업부) 코드.

    - 예: 삼성전자 Foundry 8인치 → FOU, 삼성전자 Memory → MEM. 한 사이트에 사업장이 여러 개일 수 있다.
    - PJT 코드와 직접 이어지는 열은 없다. 화면에서는 PJT → 고객사 코드 표(고객사+라인 → 사이트 코드)
      → 이 표(사이트 코드 → 사업장 이름·설명) 순서로 이어서 보여 준다.
    - code = 사업장 이름 (monday 항목 이름). 고유값은 monday 항목 ID (엑셀로 넣으면 'file:이름#번호').
    """
    monday_item_id = models.CharField(max_length=130, unique=True, verbose_name="monday 항목 ID")
    code = models.CharField(max_length=100, db_index=True, verbose_name="사업장 이름")
    raw_name = models.CharField(max_length=255, blank=True, verbose_name="monday 원래 이름 (그대로)")
    site = models.CharField(max_length=50, blank=True, db_index=True, verbose_name="사이트 (사업부) 코드")
    description = models.TextField(blank=True, verbose_name="설명")
    monday_updated_at = models.DateTimeField(null=True, blank=True, verbose_name="monday 수정 시각")
    issues = models.JSONField(default=list, blank=True, verbose_name="확인할 점")
    is_active = models.BooleanField(default=True, verbose_name="monday에 있음")
    synced_at = models.DateTimeField(null=True, blank=True, verbose_name="마지막으로 가져온 시각")

    class Meta:
        verbose_name = "사업장"
        verbose_name_plural = "사업장 (monday)"
        ordering = ['site', 'code']

    def __str__(self):
        return self.code


class ProductVersion(models.Model):
    """monday '제품 버전' 보드: 미래로 제품(솔루션)과 버전 (2026-12-22).

    - code = monday 이름 그대로 (예: ADC60, M-ATOMS10). 끝 두 자리 숫자를 버전, 앞을 제품 약어로 나눈다.
      끝이 두 자리 숫자가 아니면 버전을 비우고 확인할 점에 적는다.
    - PJT 코드 세 번째 구간(제품3+버전2)과 같은 값이라 product+version 으로 PJT 코드와 이어진다.
    - PJT 코드에는 있는데 이 보드에 없는 버전은 저장하지 않고, 목록을 보여 줄 때 PjtCode 에서 찾아 더한다.
    """
    monday_item_id = models.CharField(max_length=130, unique=True, verbose_name="monday 항목 ID")
    code = models.CharField(max_length=60, db_index=True, verbose_name="제품+버전")
    raw_name = models.CharField(max_length=255, blank=True, verbose_name="monday 원래 이름 (그대로)")
    product = models.CharField(max_length=60, blank=True, db_index=True, verbose_name="제품 약어")
    version = models.CharField(max_length=2, blank=True, verbose_name="버전")
    name = models.CharField(max_length=200, blank=True, verbose_name="제품명")
    family = models.CharField(max_length=100, blank=True, verbose_name="제품군")
    status = models.CharField(max_length=50, blank=True, verbose_name="상태 (진행·완료·종료)")
    base_version = models.CharField(max_length=100, blank=True, verbose_name="BASE 버전")
    description = models.TextField(blank=True, verbose_name="제품 설명")
    monday_updated_at = models.DateTimeField(null=True, blank=True, verbose_name="monday 수정 시각")
    issues = models.JSONField(default=list, blank=True, verbose_name="확인할 점")
    is_active = models.BooleanField(default=True, verbose_name="monday에 있음")
    synced_at = models.DateTimeField(null=True, blank=True, verbose_name="마지막으로 가져온 시각")

    class Meta:
        verbose_name = "미래로 제품 버전"
        verbose_name_plural = "미래로 제품 버전 (monday)"
        ordering = ['product', 'version', 'code']

    def __str__(self):
        return self.code


class MondaySync(models.Model):
    """monday에서 가져오기를 한 번 할 때마다 보드별로 한 줄 (누가·언제·몇 건)."""
    KIND_CHOICES = [('pjt', 'PJT 코드'), ('cust', '고객사 코드'), ('site', '사업장'), ('prod', '제품 버전')]

    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default='pjt', verbose_name="대상")
    board_id = models.CharField(max_length=30, blank=True, verbose_name="monday 보드 ID")
    started_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True, verbose_name="실행한 사람")
    started_at = models.DateTimeField(auto_now_add=True, verbose_name="실행 시각")
    ok = models.BooleanField(default=False, verbose_name="성공")
    total = models.PositiveIntegerField(default=0, verbose_name="가져온 건수")
    created = models.PositiveIntegerField(default=0, verbose_name="새로 추가")
    updated = models.PositiveIntegerField(default=0, verbose_name="바뀜")
    deactivated = models.PositiveIntegerField(default=0, verbose_name="monday에서 사라짐")
    with_issues = models.PositiveIntegerField(default=0, verbose_name="확인할 점 있음")
    message = models.TextField(blank=True, verbose_name="메시지 (실패 이유 등)")

    class Meta:
        verbose_name = "monday 가져오기 기록"
        verbose_name_plural = "monday 가져오기 기록"
        ordering = ['-started_at']


class CodeName(models.Model):
    """코드의 우리말 이름 (2026-12-22 강재규 정리). PJT 코드 둘째 구간 = 사업장 3자리 + 라인 3자리 (H26-SECC3W-… → SEC + C3W)

    - 3자리 = 사업장 이름 (SEC → 삼성), 6자리 = 라인명 (SECC3W → 삼성전자 천안사업장 WP C3L). 라인명은 사업장마다 따로라 6자리로 둔다
    - 화면·심의 문구에는 이 이름을, 파일 이름·hostname에는 코드 3자리를 쓴다. 이름이 없는 코드는 코드 그대로 보인다
    - 처음 값은 core/code_names.json (정리표 + monday 라인·고객사 보드). 고치는 곳은 관리 화면(/admin)
    """
    code = models.CharField(max_length=6, unique=True, verbose_name="코드 (사업장 3자리 또는 사업장+라인 6자리)")
    name = models.CharField(max_length=100, verbose_name="이름")
    updated_at = models.DateTimeField(auto_now=True, verbose_name="수정 시각")

    class Meta:
        verbose_name = verbose_name_plural = "사업장·라인 이름"
        ordering = ['code']

    def __str__(self):
        return f'{self.code} {self.name}'

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)

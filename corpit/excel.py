"""사내 전산 엑셀 입고 (2026-12-21) — 첫 줄 머리글, 둘째 줄부터 장비 한 대씩.
줄마다 따로 저장해 틀린 줄만 빼고 나머지는 등록한다 (틀린 줄은 줄 번호·이유를 돌려줌)."""
import io

from django.db import transaction
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from assets.services import ValidationError

from . import services as sv
from .models import CorpAsset, CorpLocation

# (머리글, 장비 칸) — 칸 순서 = 설계 계획 Task 2
COLUMNS = [
    ('구분', 'kind'), ('관리코드', 'mgmt_no'), ('S/N', 'serial_number'), ('제조사', 'maker'), ('모델', 'model_name'),
    ('CPU', 'cpu'), ('메모리', 'memory'), ('디스크', 'disk'), ('OS', 'os'), ('hostname', 'hostname'), ('IP', 'ip'),
    ('구매일', 'purchased_on'), ('구매처', 'vendor'), ('워런티 만료일', 'warranty_until'), ('운영 팀', 'team'),
    ('관리 담당(정)', 'manager_main'), ('관리 담당(부)', 'manager_sub'), ('창고', 'location'),
    ('PM 주기(개월)', 'pm_cycle_months'), ('메모', 'note'),
]
KIND_BY_LABEL = {label: key for key, label in CorpAsset.KIND_CHOICES}
REQUIRED = ('구분', 'S/N', '운영 팀', '관리 담당(정)', '창고')


def template_bytes():
    wb = Workbook()
    ws = wb.active
    ws.title = '사내 전산 입고'
    ws.append([h for h, _ in COLUMNS])
    for i, (h, _) in enumerate(COLUMNS, 1):
        c = ws.cell(row=1, column=i)
        c.font = Font(bold=True, color='FFFFFF' if h in REQUIRED else '000000')
        c.fill = PatternFill('solid', fgColor='EA580C' if h in REQUIRED else 'E2E8F0')
        ws.column_dimensions[c.column_letter].width = max(10, len(h) * 2 + 2)
    dv = DataValidation(type='list', formula1='"' + ','.join(KIND_BY_LABEL) + '"', allow_blank=False)
    ws.add_data_validation(dv)
    dv.add('A2:A1000')
    ws.append(['노트북', '', 'ABC123XYZ', 'LG', 'gram 16', 'i7-1360P', '16GB', 'SSD 512GB', 'Windows 11', '', '',
               '2026-12-01', '', '2029-11-30', '전산팀', '박정식', '', '본사 창고', 12, '예시 줄 — 지우고 쓰세요'])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def import_assets(f, user):
    try:
        ws = load_workbook(f, data_only=True).active
    except Exception:
        raise ValidationError('엑셀(.xlsx) 파일을 읽을 수 없습니다.')
    rows = ws.iter_rows(values_only=True)
    header = [sv._s(h) for h in next(rows, [])]
    missing = [h for h in REQUIRED if h not in header]
    if missing:
        raise ValidationError(f"머리글이 양식과 다릅니다. 없는 칸: {', '.join(missing)} — 양식을 내려받아 써 주세요.")
    idx = {h: header.index(h) for h, _ in COLUMNS if h in header}
    locs = {x.name: x for x in CorpLocation.objects.all()}
    created, errors = [], []
    for n, row in enumerate(rows, start=2):
        if not row or all(sv._s(v) == '' for v in row):
            continue
        data = {field: row[idx[h]] if h in idx and idx[h] < len(row) else '' for h, field in COLUMNS}
        try:
            label = sv._s(data['kind'])
            data['kind'] = KIND_BY_LABEL.get(label, label)
            loc_name = sv._s(data['location'])
            if loc_name not in locs:
                raise ValidationError(f'창고 "{loc_name}"이(가) 위치 목록에 없습니다.')
            data['location'] = locs[loc_name].id
            with transaction.atomic():
                created.append(sv.create_asset(data, user).mgmt_no)
        except ValidationError as e:
            errors.append({'row': n, 'error': str(e)})
    return {'created': len(created), 'mgmt_nos': created, 'errors': errors}

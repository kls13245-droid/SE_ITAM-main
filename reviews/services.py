"""투자심의 자료(ADB-Doc) 처리 로직: 기준정보 가져오기, PPT·배포용 엑셀 만들기."""
import contextlib
import contextvars
import datetime
import io
import re
import os
import shutil
import tempfile
import traceback
from pathlib import Path

import openpyxl
from django.conf import settings
from django.core.files import File
from django.db import transaction
from django.utils import timezone

from assets.services import ValidationError
from . import spec
from .models import PptTemplate, ReviewCase, ReviewOutput, ReviewProject, SpecItem
from catalog.disk_types import DISK_TYPES
from catalog.models import CpuSpec, MasterList, PartCode

MAX_EXCEL_SIZE = 20 * 1024 * 1024   # nginx client_max_body_size(20m)와 맞춤
EXCEL_EXT = ('.xlsx', '.xlsm')
SRC_SHEET = '구매 사양'
CPU_SHEET = 'CPU 호환 모델'


def _text(v):
    """셀 값을 화면에 보이는 문자열로 (정수형 실수는 소수점 없이)"""
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def _is_error(v):
    return isinstance(v, str) and v.startswith('#') and v.endswith(('!', '?', 'A'))


def load_workbook(data):
    """업로드한 엑셀(bytes)을 값 기준으로 연다. 열 수 없으면 ValidationError"""
    try:
        return openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception as e:  # zip 손상, 암호(DRM) 걸린 파일 등
        raise ValidationError(
            f'엑셀 파일을 열 수 없습니다. 회사 보안(DRM)이 걸려 있으면 해제한 뒤 다시 올려 주세요. ({type(e).__name__})')


def _fill_formula_values(values, formulas):
    """ITAM이 내려준 배포용 엑셀(수식, 2026-12-11)을 엑셀에서 열지 않고 바로 올리면 수식 결과가 저장돼 있지 않아 값이 빈다.
    그럴 때만 LibreOffice로 계산한 값으로 바꾼다 (없으면 그대로)"""
    if formulas is None:
        return values
    missing = any(isinstance(c.value, str) and c.value.startswith('=') and values[ws.title][c.coordinate].value is None
                  for ws in formulas.worksheets[:1] for row in ws.iter_rows() for c in row)
    if not missing:
        return values
    vals = recalc_values(formulas)
    if not vals:
        return values
    for ws in formulas.worksheets:
        if ws.title not in vals:
            continue
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.startswith('=') and values[ws.title][c.coordinate].value is None:
                    try:
                        values[ws.title][c.coordinate].value = vals[ws.title][c.coordinate].value
                    except AttributeError:   # 합친 칸
                        pass
    return values


def check_upload(upload, exts=EXCEL_EXT, label='엑셀'):
    if not upload:
        raise ValidationError(f'{label} 파일을 선택해 주세요.')
    if not upload.name.lower().endswith(exts):
        raise ValidationError(f'{", ".join(exts)} 파일만 올릴 수 있습니다.')
    if upload.size > MAX_EXCEL_SIZE:
        raise ValidationError('파일이 너무 큽니다. (최대 20MB)')


# ---------------------------------------------------------------------------
# 기준정보 (이름 관리자) 가져오기
# ---------------------------------------------------------------------------
def list_group(name):
    """이름 관리자 이름으로 화면에 묶어 보여줄 분류를 정한다"""
    head = name.split('_')[0]
    if head == 'List':
        return 'CPU 호환 목록'
    if head in ('제조사', '서버모델', '스토리지모델', 'GPU'):
        return head
    if head in ('모델', 'Spec'):
        return '네트워크·랙·KVM'
    if head == 'SW':
        return 'SW 제품'
    if name.endswith(('_ver', '_Edition')):
        return 'SW 버전·에디션'
    return '기타'


_LABEL_WORDS = {'MEMORY': '메모리', 'DiskType': '디스크 종류'}


def list_label(name):
    """이름 관리자 이름 → 화면에 보일 이름 (엑셀 이름 규칙의 접두어·'_'·'Plus'를 사람이 읽는 형태로)
    예: List_DL380_Gen10Plus → DL380 Gen10+, 모델_스위치_DELL → 스위치 모델 · DELL, vSphere_구독_ver → vSphere 구독 버전"""
    def words(s):
        return re.sub(r'(?<=\d)Plus\b', '+', s.replace('_', ' ')).strip()
    head, _, rest = name.partition('_')
    if head in ('List', '제조사', '서버모델', '스토리지모델', 'GPU', 'SW') and rest:
        return words(rest)
    if head in ('모델', 'Spec') and rest:
        kind, _, maker = rest.partition('_')
        return f"{words(kind)} {'모델' if head == '모델' else '사양'}" + (f' · {words(maker)}' if maker else '')
    for suffix, word in (('_ver', '버전'), ('_Edition', '에디션')):
        if name.endswith(suffix):
            return f'{words(name[:-len(suffix)])} {word}'
    return _LABEL_WORDS.get(name, words(name))


def _range_values(wb, defined_name):
    """이름이 가리키는 범위의 값 목록 (빈칸·오류값 제외)과 (시트, 첫 셀 행, 열) 정보"""
    values, first = [], None
    for sheet, coord in defined_name.destinations:
        if sheet not in wb.sheetnames:
            continue
        cells = wb[sheet][coord.replace('$', '')]
        if not isinstance(cells, tuple):
            cells = ((cells,),)
        elif cells and not isinstance(cells[0], tuple):
            cells = (cells,)
        for row in cells:
            for cell in row:
                if first is None:
                    first = (sheet, cell.row, cell.column)
                v = cell.value
                if v in (None, '') or _is_error(v):
                    continue
                values.append(_text(v))
    return values, first


def read_master(wb):
    """매크로 엑셀에서 (품목 코드, 선택 목록, CPU 사양)을 읽는다"""
    codes, lists, cpus = {}, {}, {}
    for key, dn in wb.defined_names.items():
        if key.startswith('_') or _is_error(dn.attr_text or ''):
            continue
        try:
            values, first = _range_values(wb, dn)
        except Exception:  # 수식형 이름, 다른 파일 참조 등은 건너뜀
            continue
        if first is None:
            continue
        if key.startswith('code_'):
            sheet, row, col = first
            # DB 시트: G열 = 품목 이름, H열 = CIS 코드
            name = _text(wb[sheet].cell(row, col - 1).value) or key[5:]
            codes[name] = {'key': key, 'cis_code': values[0] if values else ''}
        else:
            lists[key] = {'group': list_group(key), 'values': values, 'source': dn.attr_text}
    if CPU_SHEET in wb.sheetnames:
        for row in wb[CPU_SHEET].iter_rows(min_row=2, values_only=True):
            name = _text(row[0] if row else '')
            if name and name not in cpus:
                cpus[name] = {'clock': _text(row[1]) if len(row) > 1 else '',
                              'cores': _text(row[2]) if len(row) > 2 else ''}
    return codes, lists, cpus


def _norm_key(v):
    return re.sub(r'\s+', ' ', str(v or '')).strip().lower()


def _merge(incoming, dry_run):
    """매크로 엑셀 값을 기준정보 DB에 합친다. DB가 기준이라 이미 있는 값은 바꾸거나 지우지 않는다.

    - 없는 품목·목록·CPU는 새로 만들고, 있는 목록에는 없는 값만 뒤에 붙인다
    - 비어 있는 칸(CIS 코드, 클럭·코어)만 엑셀 값으로 채운다
    - 화면·정리 명령으로 지우거나 이름을 바꾼 값은 변경 이력에 남아 있으므로 다시 넣지 않는다 (skipped)
    """
    codes, lists, cpus = incoming
    res = {k: {'added': 0, 'filled': 0, 'skipped': 0, 'total': len(v)}
           for k, v in (('codes', codes), ('lists', lists), ('cpus', cpus))}

    def gone_names(model):
        current = set(model.objects.values_list('name', flat=True))
        return {_norm_key(n) for n in model.history.values_list('name', flat=True).distinct() if n not in current}

    # 품목 CIS 코드
    existing = {_norm_key(p.name): p for p in PartCode.objects.filter(vendor='').order_by('-usage')}   # 용도 공통 줄이 우선
    gone = gone_names(PartCode)
    for name, v in codes.items():
        p = existing.get(_norm_key(name))
        if p is None:
            if _norm_key(name) in gone:
                res['codes']['skipped'] += 1
                continue
            res['codes']['added'] += 1
            if not dry_run:
                PartCode.objects.create(name=name, key=v['key'], cis_code=v['cis_code'],
                                        source='macro' if v['cis_code'].strip() else '')
        elif not p.cis_code.strip() and v['cis_code'].strip():
            res['codes']['filled'] += 1
            if not dry_run:
                p.cis_code = v['cis_code']
                p.source, p.source_note, p.source_date = 'macro', '', None
                p.save()

    # 선택 목록
    existing = {m.name.lower(): m for m in MasterList.objects.all()}
    gone = gone_names(MasterList)
    for name, v in lists.items():
        m = existing.get(name.lower())
        if m is None:
            if _norm_key(name) in gone:
                res['lists']['skipped'] += 1
                continue
            res['lists']['added'] += 1
            if not dry_run:
                MasterList.objects.create(name=name, **v)
            continue
        have = {_norm_key(x) for x in m.values}
        removed = {_norm_key(x) for h in m.history.all() for x in (h.values or [])} - have
        new = []
        for x in v['values']:
            k = _norm_key(x)
            if k in have or k in {_norm_key(n) for n in new}:
                continue
            if k in removed:
                res['lists']['skipped'] += 1
                continue
            new.append(x)
        if new:
            res['lists']['added'] += len(new)
            if not dry_run:
                m.values = m.values + new
                m.save()

    # CPU 사양
    existing = {_norm_key(c.name): c for c in CpuSpec.objects.all()}
    gone = gone_names(CpuSpec)
    for name, v in cpus.items():
        c = existing.get(_norm_key(name))
        if c is None:
            if _norm_key(name) in gone:
                res['cpus']['skipped'] += 1
                continue
            res['cpus']['added'] += 1
            if not dry_run:
                CpuSpec.objects.create(name=name, **v)
        elif (not c.clock and v['clock']) or (not c.cores and v['cores']):
            res['cpus']['filled'] += 1
            if not dry_run:
                c.clock, c.cores = c.clock or v['clock'], c.cores or v['cores']
                c.save()
    return res


def import_master(data, dry_run=False):
    """심의 매크로 엑셀의 이름 관리자 내용을 기준정보 DB에 합친다 (DB가 기준: 없는 것만 추가, 빈칸만 채움)"""
    wb = load_workbook(data)
    codes, lists, cpus = read_master(wb)
    if not codes and not lists:
        raise ValidationError('이름 관리자 항목을 찾지 못했습니다. 심의 매크로 엑셀(.xlsm)이 맞는지 확인해 주세요.')
    with transaction.atomic():
        res = _merge((codes, lists, cpus), dry_run)
    if dry_run:
        res['missing_cis'] = sorted(n for n, v in codes.items() if not re.match(r'^Q4\w{2}-\w+$', v['cis_code'].strip()))
    return res


def add_list_value(name, value, clock='', cores=''):
    """선택 목록에 값 하나를 더한다 (목록이 없으면 새로 만든다). CPU 호환 목록이면 CPU 사양도 같이 넣는다"""
    name, value = str(name or '').strip(), str(value or '').strip()
    if not name or not value:
        raise ValidationError('목록 이름과 추가할 값을 입력해 주세요.')
    if len(name) > 150 or len(value) > 150:
        raise ValidationError('이름이나 값이 너무 깁니다.')
    if name.lower() == 'disktype' and value not in DISK_TYPES:
        raise ValidationError(f"디스크 종류는 {' · '.join(DISK_TYPES)} 중에서만 고릅니다.")
    is_cpu = name.startswith('List_')
    clock, cores = str(clock or '').strip(), str(cores or '').strip()
    if is_cpu and not CpuSpec.objects.filter(name=value).exists() and not (clock and cores):
        raise ValidationError('새 CPU는 클럭(GHz)과 코어 수도 입력해 주세요.')
    with transaction.atomic():
        lst, created = MasterList.objects.get_or_create(
            name=name, defaults={'group': list_group(name), 'values': [], 'source': '화면에서 추가'})
        if value not in lst.values:
            from .vendors import check_maker_values
            check_maker_values(name, lst.values, [*lst.values, value])
            lst.values = [*lst.values, value]
            lst.save()
        if is_cpu and clock and cores:
            cpu, _ = CpuSpec.objects.get_or_create(name=value)
            if (cpu.clock, cpu.cores) != (clock, cores):
                cpu.clock, cpu.cores = clock, cores
                cpu.save()
    return list_dict(lst)


def add_list_values(items):
    """'목록에 없는 값 모두 추가': 여러 (목록, 값)을 한 번에 더한다. 하나라도 안 되면 아무것도 넣지 않는다"""
    if not isinstance(items, list) or not items:
        raise ValidationError('추가할 값을 골라 주세요.')
    if len(items) > 200:
        raise ValidationError('한 번에 200개까지 추가할 수 있습니다.')
    out = {}
    with transaction.atomic():
        for it in items:
            it = it if isinstance(it, dict) else {}
            try:
                lst = add_list_value(it.get('name'), it.get('value'), it.get('clock'), it.get('cores'))
            except ValidationError as e:
                raise ValidationError(f"{it.get('value') or '(빈 값)'}: {e}") from e
            out[lst['name']] = lst
    return list(out.values())


def save_aliases(items):
    """'기존 항목과 같음': [{list_name, alias(다른 표기), value(기준정보 값)}] 저장 (같은 표기는 덮어씀, 변경 이력이 남음)"""
    from catalog.models import ValueAlias
    if not isinstance(items, list) or not items:
        raise ValidationError('연결할 값을 골라 주세요.')
    out = []
    with transaction.atomic():
        for it in items:
            it = it if isinstance(it, dict) else {}
            name, alias, value = (str(it.get(k) or '').strip() for k in ('list_name', 'alias', 'value'))
            if not name or not alias or not value:
                raise ValidationError('목록 이름·다른 표기·기준정보 값을 모두 넣어 주세요.')
            if max(len(name), len(alias), len(value)) > 150:
                raise ValidationError('이름이나 값이 너무 깁니다.')
            if alias == value:
                raise ValidationError(f"'{alias}'은(는) 기준정보 값과 글자가 같아 별칭으로 둘 필요가 없어요.")
            a, created = ValueAlias.objects.get_or_create(list_name=name, alias=alias, defaults={'value': value})
            if not created and a.value != value:
                a.value = value
                a.save()
            out.append(alias_dict(a))
    return out


def alias_dict(a):
    return {'id': a.id, 'list_name': a.list_name, 'label': list_label(a.list_name), 'alias': a.alias, 'value': a.value,
            'updated_at': a.updated_at.isoformat() if a.updated_at else None}


def list_dict(m):
    from .master_edit import part_category
    return {'id': m.id, 'name': m.name, 'label': list_label(m.name), 'group': m.group, 'values': m.values,
            'source': m.source, 'category': part_category(m.name)}


# ---------------------------------------------------------------------------
# 구매 사양 엑셀 → PPT, 배포용 엑셀
# ---------------------------------------------------------------------------
def read_case_info(wb):
    """구매 사양 시트에서 업무명을 읽어 온다 (없으면 빈 문자열).
    legacy: 2024 양식(시트 이름 앞 번호 '1.구매 사양', HBA·NIC Port 칸·NIC 02)이라 PPT 엔진이 바로 못 읽는 파일 (2026-12-14)"""
    src = spec.find_sheet(wb, SRC_SHEET)
    if src is None:
        raise ValidationError(f"'{SRC_SHEET}' 시트가 없습니다. 투자심의 구매 사양 엑셀이 맞는지 확인해 주세요. "
                              f"(이 파일의 시트: {', '.join(wb.sheetnames[:8])})")
    legacy = src != SRC_SHEET or spec.legacy_parts(wb[src]) is not None
    from .engine import make_ppt
    try:
        return {'title': make_ppt.task_name(make_ppt.Sheet(wb[src])), 'legacy': legacy}
    except Exception:
        return {'title': '', 'legacy': legacy}


def attach_source(case, upload):
    """심의건에 구매 사양 엑셀을 붙인다 (예전 파일은 지움)"""
    check_upload(upload)
    data = upload.read()
    info = read_case_info(load_workbook(data))
    upload.seek(0)
    if case.source_excel:
        case.source_excel.delete(save=False)
    case.source_excel.save(upload.name, upload, save=False)
    case.source_name = upload.name
    case.source_uploaded_at = timezone.now()
    return info


def active_template():
    """PPT 템플릿 경로. 화면에서 올린 템플릿 → 설정(REVIEW_PPT_TEMPLATE) 순서"""
    tpl = PptTemplate.objects.filter(is_active=True).first()
    if tpl and tpl.file:
        return Path(tpl.file.path), tpl.name
    path = getattr(settings, 'REVIEW_PPT_TEMPLATE', '')
    if path and Path(path).is_file():
        return Path(path), Path(path).name
    return None, None


def safe_stem(text):
    return re.sub(r'[\\/:*?"<>|\s]+', '_', text or '').strip('_')[:60] or 'review'


# ---------------------------------------------------------------------------
# 화면에서 입력하는 구매 사양
# ---------------------------------------------------------------------------
ITEM_TEXT = {'kind': 50, 'name': 100, 'usage': 100, 'maker': 50, 'model': 100, 'note': 255}
MAX_ITEMS = 300


def item_dict(o):
    return {'id': o.id, 'block': o.block, 'kind': o.kind, 'name': o.name, 'usage': o.usage, 'maker': o.maker,
            'model': o.model, 'qty': spec.clean_num(o.qty), 'origin': o.origin, 'from_source': o.from_source, 'note': o.note,
            'project': o.project_id,
            'data': spec.normalize_server(o.data) if o.block == 'server' else (o.data or {})}


def case_items(case):
    return [item_dict(o) for o in case.spec_items.all()]


# ---------------------------------------------------------------------------
# 과제(PJT): 심의 문서 하나에 과제 여러 개 (2026-12-07)
#   과제가 2개 이상일 때만 ReviewProject 행을 둔다. 하나면 행 없이 심의건의 업무명·제품을 쓴다
#   과제가 2개 이상이면 모든 구매 사양 줄은 반드시 과제 하나에 속한다 ('공용' 없음)
# ---------------------------------------------------------------------------
MAX_PROJECTS = 10


def project_dict(p):
    return {'id': p.id, 'name': p.name, 'product': p.product}


def case_projects(case):
    """[{id, name, product}] 순서대로. 과제가 하나뿐인 심의건은 []"""
    return [project_dict(p) for p in case.projects.all()] if case.pk else []


def ppt_projects(case):
    """엑셀·PPT용 과제 목록 [{id, name, product}]. 2개 미만이면 [] (예전처럼 한 과제로 만든다)"""
    projects = case_projects(case)
    return projects if len(projects) >= 2 else []


def clean_projects(rows):
    """화면에서 보낸 과제 목록 검사: [{id?, name, product}]"""
    if not isinstance(rows, list):
        raise ValidationError('과제 형식이 잘못되었습니다.')
    if len(rows) > MAX_PROJECTS:
        raise ValidationError(f'과제는 {MAX_PROJECTS}개까지 넣을 수 있습니다.')
    out, names = [], set()
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict):
            raise ValidationError(f'{i}번째 과제 형식이 잘못되었습니다.')
        name = str(r.get('name') or '').strip()[:100]
        product = str(r.get('product') or '').strip()[:100]
        if len(rows) >= 2 and not name:
            raise ValidationError(f'{i}번째 과제의 과제명을 입력해 주세요.')
        if name and name in names:
            raise ValidationError(f"과제명 '{name}'이(가) 두 번 들어 있습니다. 과제마다 다른 이름으로 적어 주세요.")
        names.add(name)
        out.append({'id': r.get('id') if isinstance(r.get('id'), int) else None, 'name': name, 'product': product})
    return out


def joined_products(projects):
    """과제들의 제품 (같은 제품은 한 번만, '·'로 이음). 파일 이름·목록 표시용"""
    seen = []
    for p in projects:
        v = (p.get('product') if isinstance(p, dict) else p.product) or ''
        if v and v not in seen:
            seen.append(v)
    return '·'.join(seen)


def save_projects(case, rows):
    """과제 목록 저장. case는 저장된 심의건이어야 한다

    2개 이상: id가 있는 과제는 고치고, 새 과제는 만들고, 빠진 과제는 지운다.
              지운 과제의 줄과 과제가 비어 있는 줄은 첫 과제로 옮긴다. 심의건 '제품' = 과제 제품들
    1개 이하: 과제 행을 모두 지우고(줄의 과제도 비움) 한 과제로 돌아간다. 1개면 그 제품을 심의건 '제품'으로
    """
    items = clean_projects(rows)
    with transaction.atomic():
        existing = {p.id: p for p in case.projects.all()}
        if len(items) < 2:
            case.spec_items.update(project=None)
            case.projects.all().delete()
            if items and items[0]['product']:
                case.product = items[0]['product'][:100]
            case.save()
            return []
        kept = []
        for order, it in enumerate(items):
            obj = existing.pop(it['id'], None) if it['id'] else None
            if obj is None:
                obj = ReviewProject.objects.create(case=case, order=order, name=it['name'], product=it['product'])
            elif (obj.order, obj.name, obj.product) != (order, it['name'], it['product']):
                obj.order, obj.name, obj.product = order, it['name'], it['product']
                obj.save()
            kept.append(obj)
        first = kept[0]
        # 지울 과제의 줄 → 첫 과제 (SET_NULL로 비우기 전에 옮겨 둔다). 과제가 빈 줄도 첫 과제로
        case.spec_items.filter(project__in=list(existing.values())).update(project=first)
        case.spec_items.filter(project__isnull=True).update(project=first)
        for obj in existing.values():
            obj.delete()
        case.product = joined_products(items)[:100]
        case.save()
    return case_projects(case)


def _clean_data(block, data):
    """구역별 사양(JSON): 정해진 키만, 글자는 200자까지"""
    if not isinstance(data, dict):
        return {}

    def val(v):
        if isinstance(v, bool) or v is None:
            return ''
        if isinstance(v, (int, float)):
            return spec.clean_num(v)
        return str(v).strip()[:200]

    # PPT 용도: HW 자원 현황 '용도 및 사용 범위' 칸 글 (비고와 따로). 장비 구역만
    use = {'ppt_use': val(data.get('ppt_use'))} if val(data.get('ppt_use')) else {}
    if block == 'server':
        out = {k: val(data.get(k)) for k in spec.SERVER_KEYS}
        sw = data.get('sw') if isinstance(data.get('sw'), dict) else {}
        out['sw'] = {k: val(v) for k, v in sw.items() if k in spec.SW_BY_KEY and val(v) not in ('', 0)}
        for key, parts in spec.server_parts(data).items():
            out[key] = [{**{f: val(p.get(f)) for f in spec.PART_FIELDS[key]}, **({'add': True} if p.get('add') is True else {})}
                        for p in parts]   # add: 기존 서버 증설 부품
        return dict(out, **use)
    if block == 'storage':
        disks = data.get('disks') if isinstance(data.get('disks'), list) else []
        # add: 기존 스토리지에 이번에 더하는 디스크 (용량 증설, 2026-12-09), purpose: 디스크 용도 (리소스 산정 '용도' 칸, 2026-12-11)
        return dict({'disks': [{**{k: val(d.get(k)) for k in ('type', 'size', 'unit', 'count', 'ratio', 'purpose', 'usable_in', 'usable_unit')},
                                **({'add': True} if d.get('add') is True else {}),
                                **({'dae': True} if d.get('dae') is True else {})}
                               for d in disks[:20] if isinstance(d, dict)]}, **use)
    if block in ('etc', 'nw'):
        # active: SAN 스위치 활성 포트 라이선스 수 (Spec과 따로, 문서에는 'Spec (24Active)'로 이어 씀, 2026-12-21)
        extra = {}
        for key in ('active', 'pdu_amp', 'pdu_qty'):   # pdu_*: Rack과 함께 공급하는 PDU 용량(A)·수량 (2026-12-22)
            n = spec.num(data.get(key))
            if n and n > 0:
                extra[key] = int(n)
        return dict({'spec': val(data.get('spec'))}, **extra, **use)
    basis = val(data.get('basis'))
    return {'version': val(data.get('version')), 'edition': val(data.get('edition')),
            'basis': basis if basis in spec.SW_BY_KEY else ''}


def clean_items(rows):
    if not isinstance(rows, list):
        raise ValidationError('구매 사양 형식이 잘못되었습니다.')
    if len(rows) > MAX_ITEMS:
        raise ValidationError(f'구매 사양은 {MAX_ITEMS}줄까지 입력할 수 있습니다.')
    out = []
    for i, r in enumerate(rows, 1):
        if not isinstance(r, dict) or r.get('block') not in spec.BLOCKS:
            raise ValidationError(f'{i}번째 줄의 구역이 잘못되었습니다.')
        it = {'block': r['block'], 'data': _clean_data(r['block'], r.get('data'))}
        for k, n in ITEM_TEXT.items():
            it[k] = str(r.get(k) or '').strip()[:n]
        q = r.get('qty')
        it['qty'] = spec.num(q)
        if q not in (None, '') and it['qty'] is None:
            raise ValidationError(f"{i}번째 줄({it['name'] or it['model'] or spec.BLOCK_LABEL[it['block']]})의 수량은 숫자로 입력해 주세요.")
        if r['block'] == 'server':
            it['kind'] = '서버'
        elif r['block'] == 'storage':
            it['kind'] = '스토리지'
        if r['block'] == 'license':
            spec.normalize_license(it)   # '자사SW' → 'SW', '미래로' → '미래로시스템' (2026-12-15)
        it['origin'] = spec.origin_of(r)
        it['from_source'] = r.get('from_source') is True
        it['id'] = r.get('id') if isinstance(r.get('id'), int) else None
        # 과제 id (과제가 2개 이상인 심의건). 저장할 때 그 심의건 과제인지 다시 맞춘다
        p = r.get('project')
        it['project'] = p if isinstance(p, int) and not isinstance(p, bool) else None
        out.append(it)
    return out


def save_items(case, rows):
    """화면 표 전체를 저장 (id가 있는 줄은 고치고, 새 줄은 만들고, 빠진 줄은 지움)"""
    items = clean_items(rows)
    # 구역 순서(서버 → 스토리지 → ETC → NW → License), 같은 구역은 화면 순서 그대로
    items.sort(key=lambda it: spec.BLOCKS.index(it['block']))
    # 과제: 과제가 2개 이상이면 모든 줄이 과제 하나에 속한다. 비었거나 다른 심의건 과제면 첫 과제
    project_ids = list(case.projects.values_list('id', flat=True))
    for it in items:
        if not project_ids:
            it['project'] = None
        elif it['project'] not in project_ids:
            it['project'] = project_ids[0]
    with transaction.atomic():
        existing = {o.id: o for o in case.spec_items.all()}
        for order, it in enumerate(items):
            fields = {('project_id' if k == 'project' else k): v for k, v in it.items() if k != 'id'}
            obj = existing.pop(it['id'], None) if it['id'] else None
            if obj is None:
                SpecItem.objects.create(case=case, order=order, **fields)
            elif obj.order != order or any(getattr(obj, k) != v for k, v in fields.items()):
                for k, v in fields.items():
                    setattr(obj, k, v)
                obj.order = order
                obj.save()
        for obj in existing.values():
            obj.delete()
        ReviewCase.objects.filter(pk=case.pk).update(updated_at=timezone.now())
    return case_items(case)


def calc_items(items):
    from . import slots
    out = spec.compute(items, spec.Master.from_db())
    for row, r in zip(out['rows'], slots.check_items(items)):
        if r is not None:
            row['slots'] = r
    return out


def missing_codes():
    """심의건 구매 사양에서 'CIS 확인'(이름 관리자에 품목 없음)으로 나오는 품목과 그 품목을 쓰는 심의건.
    CIS 코드 관리 화면에서 '품목 없음' 줄로 보여 주고 바로 추가할 수 있게 품목 이름·이름 관리자 이름을 같이 돌려준다."""
    from .models import ReviewCase
    master = spec.Master.from_db()
    found = {}
    for case in ReviewCase.objects.prefetch_related('spec_items').order_by('id'):
        items = case_items(case)
        if not items:
            continue
        master.missing = {}
        spec.compute(items, master)
        for (k, v), (name, key, vendor) in master.missing.items():
            row = found.setdefault((k, v), {'name': name, 'key': key, 'vendor': vendor, 'category': master.cats.get(k, ''), 'cases': []})
            if not row['category']:
                row['category'] = master.cats.get(k, '')
            row['cases'].append({'id': case.id, 'title': case.title or f'#{case.id}'})
    from .cis_sync import VENDOR_CATS, guess_category
    for r in found.values():   # DISK·메모리만 벤더(서버·스토리지 제조사)를 붙여 추가하게 권함
        # 분류: 심의 줄 종류(서버 CPU·메모리, License 유형 자사SW 등)로 정한 것, 없으면 이름으로 추정 (2026-12-15)
        r['category'] = r['category'] or guess_category(r['name'], r['key'])
        if r['category'] not in VENDOR_CATS:
            r['vendor'] = ''
    return sorted(found.values(), key=lambda r: (r['name'].upper(), r['vendor']))


def read_excel_items(data):
    """구매 사양 엑셀 bytes → (줄, 경고)"""
    values = load_workbook(data)
    try:
        formulas = openpyxl.load_workbook(io.BytesIO(data))
    except Exception:
        formulas = None
    values = _fill_formula_values(values, formulas)
    try:
        items, warnings = spec.read_items(values, formulas)
    except ValueError as e:
        raise ValidationError(str(e))
    if not items:
        raise ValidationError("'구매 사양' 시트에서 장비 줄을 찾지 못했습니다.")
    return items, warnings


def import_items(case, data=None):
    """올린 엑셀(없으면 심의건에 올려 둔 엑셀)의 구매 사양을 화면 표로 옮긴다. 기존 입력은 바뀐다"""
    if data is None:
        if not case.source_excel:
            raise ValidationError('불러올 구매 사양 엑셀이 없습니다. 엑셀을 골라 주세요.')
        with case.source_excel.open('rb') as f:
            data = f.read()
    items, warnings = read_excel_items(data)
    for it in items:
        it['id'] = None
        it['from_source'] = True   # 원본에서 가져온 줄 (화면에서 '줄 추가'한 줄과 구분)
    with transaction.atomic():
        case.spec_items.all().delete()
        saved = save_items(case, items)
        case.input_mode = 'FORM'
        case.save(update_fields=['input_mode', 'updated_at'])
    return saved, warnings


PPT_EXT = ('.pptx',)


def is_ppt(upload):
    return bool(upload) and upload.name.lower().endswith(PPT_EXT)


def read_ppt(data, file_name=''):
    """완성된 투자심의 PPT → {'info', 'items', 'warnings'} (기준정보에 없는 값은 그대로 두고 경고)"""
    from . import ppt_read
    try:
        out = ppt_read.read_ppt(data, ppt_read.master_lists(), file_name=file_name)
    except ValueError as e:
        raise ValidationError(str(e))
    if not out['items']:
        raise ValidationError('PPT에서 장비·라이선스 줄을 찾지 못했습니다.')
    return out


def import_ppt_items(case, data, file_name=''):
    """PPT 내용으로 구매 사양 표를 바꾼다 (기존 입력은 지워짐). (저장된 줄, 경고, PPT에서 읽은 심의건 정보)"""
    out = read_ppt(data, file_name)
    for it in out['items']:
        it['id'] = None
        it['from_source'] = True
    with transaction.atomic():
        case.spec_items.all().delete()
        saved = save_items(case, out['items'])
        case.input_mode = 'FORM'
        case.save(update_fields=['input_mode', 'updated_at'])
    return saved, out['warnings'], out['info']


def import_ppt_excel_items(case, ppt_data, ppt_name, excel_data):
    """PPT + 엑셀 함께 (2026-12-16): 두 파일을 각각 읽어 장비명으로 맞춰 합친다 (reviews/merge_src.py).
    (저장된 줄, 경고, PPT에서 읽은 심의건 정보)"""
    from . import merge_src
    out = read_ppt(ppt_data, ppt_name)
    xl_items, xl_warnings = read_excel_items(excel_data)
    items, merge_warnings = merge_src.merge(out['items'], xl_items)
    for it in items:
        it['id'] = None
        it['from_source'] = True
    with transaction.atomic():
        case.spec_items.all().delete()
        saved = save_items(case, items)
        case.input_mode = 'FORM'
        case.save(update_fields=['input_mode', 'updated_at'])
    head = [f'PPT와 엑셀을 함께 읽어 합쳤습니다 (PPT {len(out["items"])}줄 + 엑셀 {len(xl_items)}줄 → {len(saved)}줄). '
            'CPU·메모리 표기·License·NW 유형은 PPT, NIC·HBA·코어·VM 수·스토리지 가용률은 엑셀 값입니다.']
    # PPT만 올렸을 때의 'VM 수·코어 수는 PPT에 없어 비워 뒀어요' 안내는 엑셀 값으로 채웠으므로 뺀다
    ppt_warnings = [w for w in out['warnings'] if 'PPT에 없어 비워' not in w]
    return saved, head + merge_warnings + ppt_warnings + [f'(엑셀) {w}' for w in xl_warnings], out['info']


def attach_ppt(case, data, file_name):
    """올린 원본 PPT를 심의건에 보관한다 (예전 파일은 지움). 저장은 부르는 쪽에서"""
    from django.core.files.base import ContentFile
    if case.source_ppt:
        case.source_ppt.delete(save=False)
    case.source_ppt.save(Path(file_name).name or 'review.pptx', ContentFile(data), save=False)
    case.source_ppt_name = Path(file_name).name[:255]
    case.source_skip = []   # 새 원본이면 뺄 쪽도 새로 고름


def build_spec_excel(case, path, for_engine=True):
    """화면에서 입력한 구매 사양으로 엑셀을 만든다 (PPT 엔진이 읽는 칸 배치).
    for_engine=False(사람이 내려받는 엑셀)면 엔진 전용 시트('랙 실장'·'HW 구성'·'SW 구성')는 넣지 않는다"""
    items = case_items(case)
    if not items:
        raise ValidationError('구매 사양을 먼저 입력해 주세요.')
    wb = spec.build_workbook(case.title, items, spec.Master.from_db(), projects=ppt_projects(case),
                             **(rack_args(case) if for_engine else user_args(case)))
    if case.base_excel:   # 바탕 엑셀(수정본)의 노란 칸(스토리지 필요량·여유율 등)도 옮김 → 수량 산정 근거 쪽 (2026-12-11)
        from . import revision
        with case.base_excel.open('rb') as f:
            revision.carry_resource_inputs(f.read(), wb)
        reapply_res_cells(case, wb)   # ITAM에서 채운 칸이 우선
    wb.save(path)
    return path


def _check_ready(case):
    """PPT를 만들 수 있는지 확인하고 (화면 입력 여부, 템플릿 경로)를 돌려준다"""
    use_form = case.input_mode == 'FORM'
    if use_form and not case.spec_items.exists():
        raise ValidationError('구매 사양을 먼저 입력해 주세요.')
    if use_form:
        from . import slots
        over = slots.blocking_errors(case_items(case))
        if over:
            raise ValidationError('PCIe 슬롯이 모자란 서버가 있어 PPT를 만들지 않았습니다. NIC·HBA·GPU 수를 줄이거나 '
                                  '모델을 바꿔 주세요. 슬롯 정보가 틀렸다면 기준정보 메뉴 > PCIe 슬롯에서 고칠 수 있습니다.\n'
                                  + '\n'.join(over))
    if not use_form and not case.source_excel:
        raise ValidationError('먼저 구매 사양 엑셀을 올려 주세요.')
    tpl_path, _ = active_template()
    if tpl_path is None:
        raise ValidationError('PPT 템플릿이 없습니다. 템플릿(.pptx)을 먼저 올려 주세요.')
    return use_form, tpl_path


def _build_ppt(case, tmp, stem, stamp, use_form, tpl_path, version=''):
    """tmp 폴더에 PPT를 만든다 (generate·미리 보기 공용). (PPT 경로, 실행 기록)을 돌려준다. 엔진 오류는 그대로 올린다
    version: 만든 자료 버전 (PPT 안에 심의건 id와 함께 숨겨 넣음 → 고친 PPT를 '수정본 올리기'로 올리면 알아봄, 2026-12-11)"""
    from .engine import make_ppt
    if use_form:
        src = build_spec_excel(case, tmp / f'{stem}.xlsx')
    else:
        ext = Path(case.source_name or case.source_excel.name).suffix.lower() or '.xlsx'
        src = tmp / f'{stem}{ext}'
        with case.source_excel.open('rb') as f, open(src, 'wb') as out:
            shutil.copyfileobj(f, out)
    ppt_path = tmp / f'{stem}_투자심의_{stamp}.pptx'
    base_ppt = bool(case.source_ppt)
    try:
        _, log = make_ppt.run(src, tpl_path, tmp / 'generated.pptx' if base_ppt else ppt_path, mark=not base_ppt)
        if base_ppt:
            log += merge_into_source(case, tmp, tmp / 'generated.pptx', ppt_path, log)
    except SystemExit as e:  # 시트 없음 등 엔진이 알려 주는 오류
        raise ValidationError(str(e))
    if use_form:   # 구성도 편집 'PPT 문구·도형' 탭에서 고친 글·위치 (2026-12-15)
        from . import pptedit
        try:
            pptedit.apply(ppt_path, diagram_data(case, 'ppt'), log)
        except Exception as e:
            log.append(f'[확인] PPT 문구·도형 편집값을 넣지 못함: {e!r} (PPT는 그대로 쓸 수 있음)')
    if use_form:   # 다음 심의 때 이 PPT를 올려도 표에 없는 값(NIC·HBA 등)을 살릴 수 있게 구매 사양을 숨겨 넣음
        from . import ppt_embed, revision
        try:
            ppt_embed.write(ppt_path, revision.mark_payload(case, version))
            log.append('[완료] 구매 사양을 PPT 안에 숨겨 넣음 (다음 심의 때 이 PPT를 올리면 NIC·HBA를 채움)')
        except Exception as e:
            log.append(f'[확인] 구매 사양을 PPT 안에 넣지 못함: {e!r} (PPT는 그대로 쓸 수 있음)')
    # 서버 임시 경로는 화면에 보여줄 필요가 없으므로 파일 이름만 남김
    log = [re.sub(r'저장: .*[\\/]', '저장: ', line) for line in log]
    if base_ppt:
        log = [line.replace('저장: generated.pptx', f'저장: {ppt_path.name}') for line in log]
    log.insert(1, '[입력] 화면에서 입력한 구매 사양' if use_form else f'[입력] 올린 엑셀: {case.source_name}')
    if base_ppt:
        log.insert(2, f'[바탕] 올린 원본 PPT: {case.source_ppt_name} (ITAMS가 만드는 표·구성도만 바꾸고 나머지 쪽은 원본 그대로)')
    return ppt_path, log


def doc_name(case, day=None, version=''):
    """만든 자료 파일 이름: 라인_제품_v버전_날짜 (예: P4M_AGS_v0.3_20261208). 라인·제품이 없으면 업무명 (2026-12-08)
    라인은 라인 코드 3자리, 코드가 없는 건만 라인명 (2026-12-22)"""
    day = day or timezone.localtime().strftime('%Y%m%d')
    head = '_'.join(p for p in (case.line_code[3:] or case.line, case.product) if p) or case.title
    return safe_stem(f'{head}_v{version}_{day}' if version else f'{head}_{day}')


def next_version(case):
    """심의건의 다음 만든 자료 버전: 0.1씩 올림 (지운 자료가 있어도 가장 큰 버전 다음)"""
    vs = []
    for row in case.outputs.values_list('version', 'file_version'):   # 수정본 파일 버전(v0.5)도 (2026-12-15)
        for v in row:
            try:
                vs.append(float(v))
            except (TypeError, ValueError):
                pass
    return f'{(round(max(vs) * 10) if vs else 0) / 10 + 0.1:.1f}'


def output_name(o, kind):
    """내려받는 파일 이름 (저장소가 같은 이름이면 붙이는 임의 글자 없이). 수정본은 '_수정본'을 붙임 (2026-12-11)"""
    tail = '_수정본' if getattr(o, 'kind', 'gen') == 'edit' else ''
    return f"{doc_name(o.case, timezone.localtime(o.created_at).strftime('%Y%m%d'), getattr(o, 'file_version', '') or o.version)}{tail}.{kind}"


def _merge_base_excel(case, new_bytes, log):
    """만든 배포용 엑셀(바이트)을 바탕 엑셀(수정본)에 넣은 바이트. 기록은 log에 덧붙임"""
    import openpyxl
    from . import revision
    with case.base_excel.open('rb') as f:
        base = f.read()
    wb, notes = revision.merge_excel(base, openpyxl.load_workbook(io.BytesIO(new_bytes)))
    reapply_res_cells(case, wb)   # ITAM(엑셀 미리 보기)에서 채운 아래 표 노란 칸이 수정본 값보다 우선 (2026-12-15)
    log += [n.replace('배포용 엑셀 수정본', f'배포용 엑셀 수정본({case.base_excel_name})', 1) for n in notes]
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def reapply_res_cells(case, wb):
    from . import resource
    if spec.RESOURCE_SHEET in wb.sheetnames:
        resource.apply_cells(wb[spec.RESOURCE_SHEET], diagram_data(case, 'res').get('cells'))


def generate(case, user=None):
    """심의건의 구매 사양(화면 입력 또는 올린 엑셀)으로 PPT와 배포용 엑셀을 만들어 ReviewOutput으로 남긴다"""
    use_form, tpl_path = _check_ready(case)
    stamp = timezone.localtime().strftime('%Y%m%d_%H%M')
    stem = safe_stem('_'.join(p for p in (case.year, case.line_code[3:] or case.line, case.product, case.title) if p))
    output = ReviewOutput(case=case, created_by=user, version=next_version(case))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        try:
            ppt_path, log = _build_ppt(case, tmp, stem, stamp, use_form, tpl_path, output.version)
        except ValidationError:
            raise
        except Exception:
            output.ok = False
            output.log = traceback.format_exc()[-4000:]
            output.save()
            raise ValidationError('PPT를 만들다가 오류가 났습니다. 실행 기록을 확인해 주세요.')
        if use_form:   # 채택 견적에 단가가 없는 줄 (2026-12-22): 비용 표 단가가 비므로 실행 기록에도 남김
            from .quote_service import missing_prices
            miss = missing_prices(case)
            if miss:
                log.append(f"[확인 필요] 채택 견적에 단가가 없는 구매 사양 {len(miss)}줄: "
                           + ', '.join(f"{m['name'] or m['model']} ({m['reason']})" for m in miss[:10]) + (' 등' if len(miss) > 10 else ''))
        output.log = '\n'.join(log)
        output.ok = not any(line.startswith('[오류]') for line in log)
        base = doc_name(case, version=output.version)
        with open(ppt_path, 'rb') as f:
            output.pptx.save(f'{base}.pptx', File(f), save=False)
        dist = sorted(tmp.glob(f'{stem}_배포용_*.xlsx'))
        if use_form and dist:
            # 화면 입력이면 배포용 엑셀은 배포용 양식으로 다시 만든다 (License는 구매하는 줄만, 기존 장비는 회색)
            wb = spec.build_workbook(case.title, case_items(case), spec.Master.from_db(), dist=True,
                                     projects=ppt_projects(case), **user_args(case))
            from . import revision
            revision.write_excel_mark(wb, revision.mark_payload(case, output.version))   # 수정본을 올리면 알아보게 (2026-12-11)
            wb.save(dist[-1])
        if dist and case.base_excel:   # 바탕 엑셀(수정본)에 ITAMS 시트만 바꿔 넣음 (2026-12-11)
            dist[-1].write_bytes(_merge_base_excel(case, dist[-1].read_bytes(), log))
            output.log = '\n'.join(log)
        if dist:
            with open(dist[-1], 'rb') as f:
                output.xlsx.save(f'{base}.xlsx', File(f), save=False)
        output.save()
    ReviewCase.objects.filter(pk=case.pk).update(updated_at=timezone.now())
    return output


# ---------------------------------------------------------------------------
# 미리 보기: '만든 자료'에 남기지 않고 지금 입력값으로 PPT를 만들어 표·슬라이드(PDF)로 보여 준다
# ---------------------------------------------------------------------------
def soffice_path():
    """PPT → PDF 변환에 쓰는 LibreOffice 실행 파일 (없으면 None)
    순서: 환경 변수 ITAM_SOFFICE → 공식 RPM 최신판 /opt/libreoffice<버전>/program/soffice → PATH의 soffice
    (RHEL dnf 7.1은 PowerPoint와 다르게 그리는 곳이 많아 공식 최신판을 먼저 쓴다, 2026-12-09)"""
    env = os.environ.get('ITAM_SOFFICE', '').strip()
    if env and os.path.isfile(env):
        return env
    import glob
    import re as _re

    def ver(p):
        m = _re.search(r'/opt/libreoffice(\d+(?:\.\d+)*)/', p)
        return tuple(int(x) for x in m.group(1).split('.')) if m else ()
    opt = sorted((p for p in glob.glob('/opt/libreoffice*/program/soffice') if os.path.isfile(p)), key=ver)
    if opt:
        return opt[-1]
    return shutil.which('soffice') or shutil.which('libreoffice')


SOFFICE_WAIT = 60      # 다른 변환이 끝나길 기다리는 최대 초 (gunicorn 120초 안에 끝나게, 2026-12-16)
SOFFICE_RUN = 55       # 변환 한 번의 최대 초


def run_soffice(cmd, tmp, timeout=SOFFICE_RUN):
    """LibreOffice 한 번 실행. 시간을 넘기면 자식까지 모두 끝낸다 (2026-12-16)
    원인: soffice는 셸 스크립트 → soffice.bin을 띄우므로 subprocess.run(timeout, capture_output)은 스크립트만 죽이고
    soffice.bin이 쥔 출력 통로를 끝까지 기다려 시간 제한이 듣지 않았음 → gunicorn 120초 강제 종료(502), soffice.bin은 남음.
    새 프로세스 묶음으로 띄우고 출력은 버려(통로 없음), 넘기면 묶음 전체를 SIGKILL"""
    import signal
    import subprocess
    p = subprocess.Popen(cmd, cwd=tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                         env={**os.environ, 'HOME': str(tmp)})
    try:
        return p.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        p.wait()
        raise


@contextlib.contextmanager
def soffice_lock(wait=SOFFICE_WAIT, cancelled=None):
    """LibreOffice 변환은 서버 전체에서 한 번에 하나만 (2026-12-16)
    원인: 미리 보기를 열고 탭을 빠르게 누르면 PDF·엑셀 계산이 한꺼번에 몰려 gunicorn 일꾼 3개가 모두 LibreOffice를 돌리다
    120초를 넘겨 강제 종료 → nginx 502. 일꾼끼리(다른 프로세스) 파일 잠금으로 줄을 세운다. 기다리다 넘치면 안내 오류"""
    import fcntl
    import time
    path = Path(tempfile.gettempdir()) / 'mism_soffice.lock'
    with open(path, 'a+') as f:
        end = time.monotonic() + wait
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if cancelled and cancelled():
                    raise ValidationError('미리 보기를 취소했습니다.')
                if time.monotonic() > end:
                    raise ValidationError('서버가 다른 문서를 PDF·엑셀로 바꾸는 중이라 기다리다 멈췄습니다. 잠시 뒤 다시 눌러 주세요.')
                time.sleep(0.3)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _preview_ppt(case, tmp):
    use_form, tpl_path = _check_ready(case)
    try:
        return _build_ppt(case, tmp, 'preview', 'preview', use_form, tpl_path)
    except ValidationError:
        raise
    except Exception:
        raise ValidationError('미리 보기 PPT를 만들다가 오류가 났습니다. PPT 만들기로 실행 기록을 확인해 주세요.')


def _cell_text(cell):
    return '\n'.join(p.text for p in cell.text_frame.paragraphs).strip()


def ppt_tables(path):
    """PPT의 표를 슬라이드별로 꺼낸다: [{no, title, tables: [[[{t, cs, rs}...] 행...] 표...]}] (표 없는 슬라이드는 뺌)"""
    from pptx import Presentation
    out = []
    for no, slide in enumerate(Presentation(path).slides, 1):
        title = ''
        if slide.shapes.title is not None and slide.shapes.title.has_text_frame:
            title = slide.shapes.title.text_frame.text.strip()
        texts = [sh.text_frame.text.strip() for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
        title = title or (texts[0] if texts else '')
        tables = []
        for sh in slide.shapes:
            if not sh.has_table:
                continue
            rows = []
            for row in sh.table.rows:
                cells = []
                for cell in row.cells:
                    if cell.is_spanned:      # 병합된 칸의 나머지 부분
                        continue
                    c = {'t': _cell_text(cell)}
                    if cell.is_merge_origin:
                        c['cs'], c['rs'] = cell.span_width, cell.span_height
                    cells.append(c)
                rows.append(cells)
            tables.append(rows)
        if tables:
            out.append({'no': no, 'title': title.splitlines()[0][:80] if title else f'슬라이드 {no}', 'tables': tables})
    return out


def slide_titles(path):
    """모든 쪽 제목 [{no, title}] (구성도 편집 창에서 고치는 탭의 쪽으로 바로 가기, 2026-12-15)"""
    from pptx import Presentation
    from .ppt_merge import slide_title
    return [{'no': no, 'title': slide_title(sl)} for no, sl in enumerate(Presentation(str(path)).slides, 1)]


def preview_tables(case):
    with tempfile.TemporaryDirectory() as tmp:
        ppt_path, log = _preview_ppt(case, Path(tmp))
        out = {'slides': ppt_tables(ppt_path), 'log': log, 'pdf': bool(soffice_path()), 'titles': slide_titles(ppt_path)}
        if case.source_ppt:
            out['pages'] = output_pages(case, Path(tmp), ppt_path)
        return out


def output_pages(case, tmp, ppt_path):
    """바탕 PPT 심의건의 쪽 목록 (미리 보기 '쪽 빼기', 2026-12-09)
    [{no: 만든 PPT 쪽 번호 또는 None(뺀 쪽), id: 원본 슬라이드 id 또는 None(ITAMS가 새로 넣은 쪽), title, skipped}]"""
    from pptx import Presentation
    from . import ppt_merge
    src = tmp / 'source_pages.pptx'
    with case.source_ppt.open('rb') as f, open(src, 'wb') as out:
        shutil.copyfileobj(f, out)
    orig = {p['id']: p for p in ppt_merge.source_pages(src)}
    skip = {int(x) for x in case.source_skip or []}
    pages, seen = [], set()
    for no, sl in enumerate(Presentation(str(ppt_path)).slides, 1):
        sid = ppt_merge.source_id_of(sl)
        o = orig.get(sid)
        seen.add(sid)
        pages.append({'no': no, 'id': sid if o else None, 'src_no': o['no'] if o else None,
                      'title': ppt_merge.slide_title(sl), 'skipped': False})
    for sid in sorted(skip):
        if sid in orig and sid not in seen:
            pages.append({'no': None, 'id': sid, 'src_no': orig[sid]['no'], 'title': orig[sid]['title'], 'skipped': True})
    return pages


def set_source_skip(case, ids):
    """뺄 원본 쪽 저장 (원본에 있는 슬라이드 id만)"""
    from . import ppt_merge
    if not case.source_ppt:
        raise ValidationError('바탕으로 올린 원본 PPT가 없습니다.')
    if not isinstance(ids, list):
        raise ValidationError('뺄 쪽 목록 형식이 잘못되었습니다.')
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / 'source.pptx'
        with case.source_ppt.open('rb') as f, open(src, 'wb') as out:
            shutil.copyfileobj(f, out)
        known = {p['id'] for p in ppt_merge.source_pages(src)}
    case.source_skip = sorted({int(x) for x in ids if str(x).isdigit() and int(x) in known})
    case.save(update_fields=['source_skip', 'updated_at'])
    return case.source_skip


# ---------------------------------------------------------------------------
# 엑셀 미리 보기: 내려받는 구매 사양 엑셀을 시트별 표로 (병합·색·숨긴 칸 반영, 2026-12-08)
# ---------------------------------------------------------------------------
PREVIEW_SHEETS = (spec.SRC_SHEET, spec.SW_SHEET, spec.RESOURCE_SHEET)
PREVIEW_MAX_ROWS, PREVIEW_MAX_COLS = 400, 60


def preview_workbook(case):
    """미리 볼 엑셀 (openpyxl). 화면 입력이면 '만든 자료'와 같은 배포용 엑셀, 엑셀을 올렸으면 올린 엑셀(계산값)"""
    import openpyxl
    if case.input_mode == 'FORM':
        if not case.spec_items.exists():
            raise ValidationError('구매 사양을 먼저 입력해 주세요.')
        wb = spec.build_workbook(case.title, case_items(case), spec.Master.from_db(), dist=True,
                                 projects=ppt_projects(case), **user_args(case))
        if case.base_excel:   # 바탕 엑셀(수정본)이 있으면 만든 자료와 같게 노란 칸 값을 옮긴 시트로 (2026-12-11)
            buf = io.BytesIO()
            wb.save(buf)
            return openpyxl.load_workbook(io.BytesIO(_merge_base_excel(case, buf.getvalue(), [])))
        return wb
    if not case.source_excel:
        raise ValidationError('먼저 구매 사양 엑셀을 올려 주세요.')
    with case.source_excel.open('rb') as f:
        return openpyxl.load_workbook(io.BytesIO(f.read()), data_only=True)


def _preview_value(v, fmt=''):
    if v is None:
        return ''
    if isinstance(v, bool):
        return 'TRUE' if v else 'FALSE'
    if isinstance(v, (int, float)) and '%' in (fmt or ''):   # 사용율 등 % 서식은 엑셀처럼 24.3% (0.243으로 보이던 것, 2026-12-10)
        m = re.search(r'0\.(0+)%', fmt)
        return f'{v * 100:.{len(m.group(1)) if m else 0}f}%'
    if isinstance(v, (int, float)) and ',' in (fmt or ''):
        return f'{v:,.0f}'
    if isinstance(v, float):
        return str(spec.clean_num(round(v, 4)))
    if hasattr(v, 'strftime'):
        return v.strftime('%Y-%m-%d')
    return str(v).strip()


def _rgb(color):
    """openpyxl 색 → '#RRGGBB' (테마 색 등 알 수 없으면 None)"""
    try:
        if color is not None and color.type == 'rgb' and isinstance(color.rgb, str) and len(color.rgb) == 8:
            return None if color.rgb == '00000000' else '#' + color.rgb[2:]   # 00000000 = 색 없음(기본값)
    except Exception:
        pass
    return None


def recalc_values(wb):
    """수식 계산값: LibreOffice로 한 번 열어 저장한 사본을 data_only로 읽음 ({시트 이름: 시트}). LibreOffice가 없거나 실패하면 None
    (openpyxl로 만든 엑셀은 수식 결과가 없어 미리 보기에 '=IFERROR(…)'가 글자로 보였음, 2026-12-10)"""
    import openpyxl
    exe = soffice_path()
    if not exe:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        src, out = tmp / 'in.xlsx', tmp / 'out'
        wb.save(src)
        cmd = [exe, f'-env:UserInstallation=file://{tmp / "lo_profile"}', '--headless', '--norestore',
               '--convert-to', 'xlsx', '--outdir', str(out), str(src)]
        try:
            with soffice_lock():
                run_soffice(cmd, tmp)
            vb = openpyxl.load_workbook(out / 'in.xlsx', data_only=True)
        except Exception:
            return None
        return {n: vb[n] for n in vb.sheetnames}


def sheet_preview(ws, values=None, keys=None):
    """시트 → {name, rows: [[{t, cs?, rs?, b?, bg?, fg?, k?, v?, p?}...]...], cut: 잘렸는지}. 숨긴 행·열은 빼고 병합은 칸 수로
    keys: {(행, 열 글자): 입력 키} — 미리 보기에서 고칠 수 있는 칸 (k = 키, v = 지금 값, p = % 칸)"""
    from openpyxl.utils import get_column_letter, range_boundaries
    max_r, max_c = ws.max_row or 0, ws.max_column or 0
    # 끝의 빈 행·열은 뺀다 (서식만 있는 큰 시트)
    last_r = last_c = 0
    first_c = None   # 앞쪽 빈 열도 뺀다 (SW-수량산정 시트는 B열부터)
    for row in ws.iter_rows(min_row=1, max_row=min(max_r, PREVIEW_MAX_ROWS * 3), max_col=min(max_c, PREVIEW_MAX_COLS)):
        for cell in row:
            if cell.value not in (None, ''):
                last_r, last_c = max(last_r, cell.row), max(last_c, cell.column)
                first_c = cell.column if first_c is None else min(first_c, cell.column)
    hidden_c = set()
    for key, dim in ws.column_dimensions.items():
        if dim.hidden:
            lo, hi = (dim.min or 0), (dim.max or 0)
            if not lo:
                lo = hi = range_boundaries(f'{key}1')[0]
            hidden_c.update(range(lo, hi + 1))
    hidden_r = {r for r, dim in ws.row_dimensions.items() if dim.hidden}
    cut = last_r > PREVIEW_MAX_ROWS
    rows_v = [r for r in range(1, min(last_r, PREVIEW_MAX_ROWS) + 1) if r not in hidden_r]
    cols_v = [c for c in range(first_c or 1, last_c + 1) if c not in hidden_c]
    rset, cset = set(rows_v), set(cols_v)
    span, covered = {}, set()
    for rng in ws.merged_cells.ranges:
        c1, r1, c2, r2 = rng.min_col, rng.min_row, rng.max_col, rng.max_row
        rr = [r for r in range(r1, r2 + 1) if r in rset]
        cc = [c for c in range(c1, c2 + 1) if c in cset]
        if not rr or not cc:
            continue
        span[(rr[0], cc[0])] = (len(rr), len(cc), ws.cell(r1, c1))   # 값·서식은 병합 첫 칸
        covered.update((r, c) for r in rr for c in cc if (r, c) != (rr[0], cc[0]))
    rows = []
    for r in rows_v:
        cells = []
        for c in cols_v:
            if (r, c) in covered:
                continue
            rs, cs, src = span.get((r, c), (1, 1, None))
            cell = src or ws.cell(r, c)
            v = cell.value
            if isinstance(v, str) and v.startswith('=') and values is not None:   # 수식 → 계산값
                v = values.cell(cell.row, cell.column).value
            d = {'t': _preview_value(v, cell.number_format)}
            k = (keys or {}).get((cell.row, cell.column_letter))
            if k:
                raw = cell.value
                d['k'] = k
                d['v'] = '' if raw is None or (isinstance(raw, str) and raw.startswith('=')) else raw
                if '%' in (cell.number_format or ''):
                    d['p'] = 1
            if rs > 1:
                d['rs'] = rs
            if cs > 1:
                d['cs'] = cs
            if cell.font is not None and cell.font.b:
                d['b'] = 1
            if cell.fill is not None and cell.fill.fill_type == 'solid':
                bg = _rgb(cell.fill.fgColor)
                if bg and bg.upper() != '#FFFFFF':
                    d['bg'] = bg
            fg = _rgb(cell.font.color) if cell.font is not None else None
            if fg and fg.upper() not in ('#000000',):
                d['fg'] = fg
            cells.append(d)
        rows.append(cells)
    widths = [round((ws.column_dimensions[get_column_letter(c)].width or 8.43) * 7 + 5) for c in cols_v]   # 엑셀 너비 → px
    return {'name': ws.title, 'rows': rows, 'cut': cut,
            'cols': [get_column_letter(c) for c in cols_v], 'widths': widths}


def preview_excel(case):
    """엑셀 미리 보기: 구매 사양·SW-수량산정·리소스 산정 시트 (없으면 보이는 시트 앞 2개)"""
    wb = preview_workbook(case)
    names = [n for n in PREVIEW_SHEETS if n in wb.sheetnames and wb[n].sheet_state == 'visible']
    if not names:
        names = [n for n in wb.sheetnames if wb[n].sheet_state == 'visible'][:2]
    vals = recalc_values(wb) if case.input_mode == 'FORM' else None   # 올린 엑셀은 이미 계산값으로 읽음
    keys = {}
    if case.input_mode == 'FORM' and spec.RESOURCE_SHEET in names:   # 리소스 산정 노란 칸은 미리 보기에서 바로 입력 (2026-12-15)
        from . import resource
        keys[spec.RESOURCE_SHEET] = resource.input_map(wb[spec.RESOURCE_SHEET], case_items(case))
    return {'sheets': [sheet_preview(wb[n], (vals or {}).get(n), keys.get(n)) for n in names]}


_A = '{http://schemas.openxmlformats.org/drawingml/2006/main}'


def strip_clear_text_outline(ppt_path):
    """미리 보기 PDF용: 완전히 투명한 글자 윤곽선(a:ln, alpha 0)을 지운다 (2026-12-09)
    서버 LibreOffice(RHEL dnf 7.x)는 윤곽선이 있는 글자를 속이 빈 글자로 그려, 투명 윤곽선 글자가 통째로 사라졌다
    (예: ADMS 바탕 PPT 1쪽 Data Flow 상자 글). PowerPoint에서는 투명 윤곽선이 보이지 않으므로 지워도 모양이 같다.
    내려받는 PPT는 건드리지 않고 미리 보기용 파일만 고친다. 지운 수를 돌려준다"""
    from pptx import Presentation
    prs = Presentation(str(ppt_path))
    n = 0
    for slide in prs.slides:
        for ln in list(slide._element.iter(_A + 'ln')):
            par = ln.getparent()
            if par is None or par.tag not in (_A + 'rPr', _A + 'defRPr', _A + 'endParaRPr'):
                continue
            fill = ln.find(_A + 'solidFill')
            alpha = fill.find('.//' + _A + 'alpha') if fill is not None else None
            if fill is not None and alpha is not None and int(alpha.get('val', '100000')) == 0:
                par.remove(ln)
                n += 1
    if n:
        prs.save(str(ppt_path))
    return n


PDF_CACHE_KEEP = 24 * 3600    # 만든 PDF를 다시 쓰는 시간 (같은 내용이면 변환 안 함, 2026-12-16)
PDF_CACHE_MAX = 200


def keep_slides(ppt_path, match):
    """match(정규식)에 제목이 맞는 쪽만 남긴다 → 남긴 쪽 [{no(원래 번호), title}]. 맞는 쪽이 없으면 ValidationError
    편집 창 '이 쪽 미리 보기': PPT는 전체를 만들되 PDF는 그 쪽만 바꿔 빠르게 (2026-12-16)"""
    import re
    from pptx import Presentation
    from .ppt_merge import slide_title
    try:
        rx = re.compile(match, re.I)
    except re.error:
        raise ValidationError('미리 볼 쪽 이름이 잘못되었습니다.')
    prs = Presentation(str(ppt_path))
    ids = prs.slides._sldIdLst
    kept = []
    H = prs.slide_height
    for no, (sid, sl) in enumerate(zip(list(ids), list(prs.slides)), 1):
        title = slide_title(sl)
        # 첫 글상자가 범례('신규' 등)인 쪽은 제목을 못 찾던 것 (2026-12-16, DAMS HW 구성도): 쪽 위쪽 글 전체로도 찾음
        head = '\n'.join(sh.text_frame.text.strip() for sh in sl.shapes
                        if sh.has_text_frame and sh.text_frame.text.strip() and (sh.top or 0) < H * 0.15)
        if rx.search(title or '') or rx.search(head):
            title = title if rx.search(title or '') else next(
                (ln for ln in head.splitlines() if rx.search(ln)), head)[:120]
            kept.append({'no': no, 'title': title})
        else:
            prs.part.drop_rel(sid.rId)      # 관계까지 끊어야 저장할 때 쪽 파일도 빠진다
            ids.remove(sid)
    if not kept:
        raise ValidationError('이 탭이 그리는 쪽이 지금 문서에 없습니다. 저장했는지, 구매 사양에 해당 장비가 있는지 확인해 주세요.')
    prs.save(str(ppt_path))
    return kept


def ppt_digest(ppt_path):
    """PPT 내용의 지문 (만든 시각 등 문서 속성은 빼고). 같으면 PDF도 같으므로 다시 바꾸지 않는다"""
    import hashlib
    import zipfile
    h = hashlib.sha256()
    with zipfile.ZipFile(ppt_path) as z:
        for n in sorted(z.namelist()):
            if n.startswith('docProps/'):
                continue
            h.update(n.encode())
            h.update(z.read(n))
    return h.hexdigest()


def _pdf_cache():
    d = Path(tempfile.gettempdir()) / 'mism_pdf_cache'
    d.mkdir(exist_ok=True)
    return d


def _cache_trim(d):
    import time
    files = sorted(d.glob('*.pdf'), key=lambda f: f.stat().st_mtime, reverse=True)
    for i, f in enumerate(files):
        if i >= PDF_CACHE_MAX or time.time() - f.stat().st_mtime > PDF_CACHE_KEEP:
            f.unlink(missing_ok=True)


def preview_pdf(case, meta=None, wait=SOFFICE_WAIT, run=SOFFICE_RUN, only=None, cancelled=None):
    """미리 보기 PDF 바이트. LibreOffice가 없으면 ValidationError
    meta(dict)를 주면 쪽 제목(titles)·바탕 PPT 쪽 목록(pages)도 채움 → 표 API를 따로 부르지 않아 PPT를 한 번만 만듦 (2026-12-15)
    only(정규식): 그 쪽만 PDF로 (meta['only'] = 남긴 쪽). 내용이 같으면 전에 바꾼 PDF를 그대로 씀 (meta['cached'])"""
    import os
    exe = soffice_path()
    if not exe:
        raise ValidationError('서버에 LibreOffice가 없어 슬라이드 미리 보기를 만들 수 없습니다. '
                              '관리자에게 설치를 요청해 주세요 (RHEL: sudo dnf install libreoffice-impress google-noto-sans-cjk-ttc-fonts).')
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        ppt_path, _ = _preview_ppt(case, tmp)
        if meta is None:
            meta = {}
        meta['titles'] = slide_titles(ppt_path)
        if only:
            meta['only'] = keep_slides(ppt_path, only)
        elif case.source_ppt:
            meta['pages'] = output_pages(case, tmp, ppt_path)
        strip_clear_text_outline(ppt_path)
        cache = _pdf_cache() / f'{ppt_digest(ppt_path)}.pdf'
        if cache.exists():
            os.utime(cache)
            meta['cached'] = True
            return cache.read_bytes()
        # 사용자 프로필을 임시 폴더에 두어 동시에 여러 개를 바꿔도 서로 막지 않게 한다
        cmd = [exe, f'-env:UserInstallation=file://{tmp / "lo_profile"}', '--headless', '--norestore',
               '--convert-to', 'pdf', '--outdir', str(tmp), str(ppt_path)]
        import subprocess
        try:
            with soffice_lock(wait, cancelled):
                if cancelled and cancelled():
                    raise ValidationError('미리 보기를 취소했습니다.')
                run_soffice(cmd, tmp, run)
        except subprocess.TimeoutExpired:
            raise ValidationError(f'슬라이드 미리 보기(PDF) 변환이 {run}초를 넘겨 멈췄습니다. 잠시 뒤 다시 해 주세요.')
        pdf = ppt_path.with_suffix('.pdf')
        if not pdf.exists():
            raise ValidationError('슬라이드 미리 보기(PDF)로 바꾸지 못했습니다.')
        data = pdf.read_bytes()
        try:
            part = cache.with_suffix('.part')
            part.write_bytes(data)
            part.replace(cache)
            _cache_trim(cache.parent)
        except OSError:
            pass
        return data


def merge_into_source(case, tmp, generated, out_path, engine_log):
    """템플릿으로 만든 새 PPT에서 ITAMS 부분만 올린 원본 PPT에 바꿔 끼운다 (ppt_merge)"""
    from . import ppt_merge
    orig = tmp / 'source.pptx'
    with case.source_ppt.open('rb') as f, open(orig, 'wb') as out:
        shutil.copyfileobj(f, out)
    try:
        return ['--- 올린 원본 PPT에 바꿔 끼우기 ---'] + ppt_merge.merge(orig, generated, out_path, engine_log,
                                                                      skip=case.source_skip)
    except Exception as e:   # 원본을 열 수 없는 등: 템플릿으로 만든 PPT를 그대로 내려준다
        shutil.copyfile(generated, out_path)
        return [f'[오류] 올린 원본 PPT에 바꿔 끼우지 못해 템플릿으로 만든 PPT를 그대로 저장했습니다: {e!r}']


# ---------------------------------------------------------------------------
# 구성도 편집: 랙 실장도 (2026-12-08)
#   자동 배치·자동값은 구매 사양으로 늘 다시 계산하고, 고친 값만 ReviewDiagram.data에 저장한다
#   'PPT·엑셀 만들기'·미리 보기는 저장한 편집값으로 '랙 실장' 시트를 만든다 (편집하지 않았으면 자동 배치 그대로)
# ---------------------------------------------------------------------------
_DRAFTS = contextvars.ContextVar('review_diagram_drafts', default=None)


def diagram_data(case, kind):
    """저장한 편집값. 미리 보기 중(use_drafts)이면 화면에서 고치고 아직 저장하지 않은 값 (2026-12-15)"""
    drafts = _DRAFTS.get()
    if drafts is not None and drafts[0] == case.pk and kind in drafts[1]:
        return drafts[1][kind]
    from .models import ReviewDiagram
    d = ReviewDiagram.objects.filter(case=case, kind=kind).first()
    return (d.data or {}) if d else {}


def diagram_saved(case, kind):
    """한 번이라도 저장했거나(빈 값 포함) 미리 보기 중 화면 값이 있으면 그 값, 아니면 None
    (DBMS 구성 쪽은 DBA가 고친 원본 쪽을 덮어쓰므로 탭에서 한 번 저장한 심의건만 만든다, 2026-12-15)"""
    drafts = _DRAFTS.get()
    preview = drafts is not None and drafts[0] == case.pk
    if preview and kind in drafts[1]:
        return drafts[1][kind]
    from .models import ReviewDiagram
    d = ReviewDiagram.objects.filter(case=case, kind=kind).first()
    if d is None and preview:
        return {}   # 미리 보기는 저장 전에도 그 쪽을 보여 줌 (화면에서 고치지 않았어도)
    return (d.data or {}) if d else None


DRAFT_KINDS = ('res', 'rack', 'hw', 'sw', 'dbms', 'ppt')   # 검사 순서: HW·SW는 리소스 산정(VM 이름)을 보고 검사


@contextlib.contextmanager
def use_drafts(case, raw):
    """구성도 편집 창에서 저장 전 값으로 미리 보기: {종류: data} (없는 종류는 저장한 값). 값은 저장할 때처럼 검사"""
    if not isinstance(raw, dict):
        raw = {}
    cleaners = {'res': clean_res_data, 'rack': clean_rack_data, 'hw': clean_hw_data, 'sw': clean_sw_data,
                'ppt': clean_ppt_data, 'dbms': clean_dbms_data}
    got = {}
    token = _DRAFTS.set((case.pk, got))
    try:
        for kind in DRAFT_KINDS:
            if isinstance(raw.get(kind), dict):
                got[kind] = cleaners[kind](case, raw[kind])
        yield
    finally:
        _DRAFTS.reset(token)


def rack_product(case):
    return (case.product or '').split('·')[0].strip()


def rack_args(case):
    """build_workbook에 넘길 구성도 편집 인수 (랙 실장도·리소스 산정·SW 아키텍처)"""
    return {'rack_data': diagram_data(case, 'rack'), 'product': rack_product(case), 'line': case.line, 'purpose': case.purpose,
            'res_data': res_data_of(case), 'sw_data': {**diagram_data(case, 'sw'), '_base': sw_base(case)}, 'hw_data': diagram_data(case, 'hw'),
            'dbms_data': _dbms_with_base(case), 'prices': quote_prices(case)}
    # HW·SW 아키텍처는 저장하지 않아도 자동값으로 그림 (저장 전엔 적용이 안 되던 것, 2026-12-08)


def _dbms_with_base(case):
    data = diagram_saved(case, 'dbms')
    return None if data is None else {**data, '_base': dbms_base(case)}


def user_args(case):
    """사람이 보는 엑셀(내려받기·배포용·미리 보기): 리소스 산정 값만 넣고 엔진 전용 시트는 만들지 않음 (2026-12-08)"""
    return {'product': rack_product(case), 'line': case.line, 'res_data': res_data_of(case),
            'prices': quote_prices(case), 'purpose': case.purpose}


def quote_prices(case):
    """채택 견적 금액 (견적 비교, 2026-12-11) → PPT 비용 표 단가·금액"""
    from .quote_service import cost_prices
    return cost_prices(case)


def diagram_versions(case, kind, count_fn):
    """저장한 버전 (변경 이력, 최근 30개): [{id, at, by, count, data}]"""
    from .models import ReviewDiagram
    d = ReviewDiagram.objects.filter(case=case, kind=kind).first()
    if not d:
        return []
    out = []
    for h in d.history.order_by('-history_date')[:30]:
        who = h.history_user or h.updated_by
        out.append({'id': h.history_id, 'at': h.history_date.isoformat(),
                    'by': (who.get_full_name() or who.username) if who else '',
                    'count': count_fn(h.data or {}), 'data': h.data or {}})
    return out


def rack_versions(case):
    from . import rack
    return diagram_versions(case, 'rack', rack.edited_count)


def _save_diagram(case, kind, data, user):
    from .models import ReviewDiagram
    d = ReviewDiagram.objects.filter(case=case, kind=kind).first() or ReviewDiagram(case=case, kind=kind)
    d.data = data
    d.updated_by = user if user is not None and user.is_authenticated else None
    d.save()


# 리소스 산정 탭: 엑셀 '리소스 산정' 시트 서버 리소스 표의 노란 칸·VM 이름 (2026-12-08)
def res_payload(case, data=None):
    from catalog import gpu_spec
    from . import resource
    if data is None:
        data = diagram_data(case, 'res')
    data = resource.with_base_values(data, base_res_values(case))   # 원본 엑셀 리소스 산정 값 (2026-12-17)
    data = resource.with_base_guests(data, base_vm_names(case))   # 저장한 VM 줄이 없으면 원본 VM 이름 (2026-12-16)
    names = {p['id']: p['name'] for p in ppt_projects(case)}
    return {'data': data, 'rows': resource.rows(case_items(case), data, spec.Master.from_db(), names),
            'host_fields': resource.HOST_FIELDS, 'guest_fields': resource.GUEST_FIELDS,
            'gpu_specs': gpu_spec.table(),   # 기준 GPU 모델 → FP32·MEM (2026-12-21)
            'versions': diagram_versions(case, 'res', resource.filled_count)}


def clean_res_data(case, raw):
    from . import resource
    try:
        return resource.clean_data(raw, case_items(case))
    except ValueError as e:
        raise ValidationError(str(e))


def save_res(case, raw, user=None):
    data = clean_res_data(case, raw)
    _save_diagram(case, 'res', data, user)
    return res_payload(case, data)


# HW 아키텍처 탭 (2026-12-08)
def hw_layout(case, data):
    from . import hwarch
    return hwarch.layout(case_items(case), data, res_data_of(case), spec.Master.from_db())


def hw_payload(case, data=None):
    from . import hwarch
    if data is None:
        data = diagram_data(case, 'hw')
    return {'data': data, 'layout': hw_layout(case, data), 'versions': diagram_versions(case, 'hw', hwarch.edited_count)}


def clean_hw_data(case, raw):
    from . import hwarch
    try:
        return hwarch.clean_data(raw, case_items(case), res_data_of(case))
    except ValueError as e:
        raise ValidationError(str(e))


def save_hw(case, raw, user=None):
    data = clean_hw_data(case, raw)
    _save_diagram(case, 'hw', data, user)
    return hw_payload(case, data)


# SW 아키텍처 탭 (2026-12-08)
_SW_BASE_CACHE = {}


def sw_base(case, items=None):
    """바탕(원본) PPT의 SW 구성도에서 읽은 박스 값 (2026-12-16, DAMS: 올린 원본의 프로그램·VM이 SW 탭에 안 보이던 것)
    같은 파일·같은 서버 이름이면 다시 읽지 않음"""
    from . import swarch
    if not case.source_ppt:
        return []
    hosts = swarch.base_hosts(case_items(case) if items is None else items)
    try:
        size = case.source_ppt.size
    except Exception:
        return []
    key = (case.pk, case.source_ppt.name, size, tuple(hosts))
    if key not in _SW_BASE_CACHE:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / 'source.pptx'
                with case.source_ppt.open('rb') as f, open(src, 'wb') as o:
                    shutil.copyfileobj(f, o)
                val = swarch.read_ppt_values(src, hosts)
        except Exception:
            val = []
        if len(_SW_BASE_CACHE) > 64:
            _SW_BASE_CACHE.clear()
        _SW_BASE_CACHE[key] = val
    return _SW_BASE_CACHE[key]


def base_vm_names(case, items=None):
    """원본(바탕 엑셀·올린 엑셀의 리소스 산정 시트 → 원본 PPT SW 구성도) VM 이름 {줄 id: [이름]} (2026-12-16)"""
    from . import swarch
    from .ppt_read import squash
    items = case_items(case) if items is None else items
    out = {}
    for f in (case.base_excel, case.source_excel):
        if not f:
            continue
        names = _excel_vm_names(f)
        if names:
            by = {squash(h): v for h, v in names.items()}
            for it in items:
                if it.get('block') == 'server':
                    v = by.get(squash(spec._host_name(it)))
                    if v and str(it.get('id')) not in out:
                        out[str(it.get('id'))] = list(v)
    for k, v in swarch.base_vm_names(items, sw_base(case, items)).items():
        out.setdefault(k, v)
    return out


_RES_XL_CACHE = {}
_VM_XL_CACHE = {}


def _excel_vm_names(f):
    """올린 엑셀의 리소스 산정 VM 이름 (같은 파일이면 다시 읽지 않음, _excel_res_values와 같은 방식 — 2026-12-21 최적화)
    한 번 'PPT·엑셀 만들기'에 rack_args·user_args가 각각 불러 같은 파일을 두 번 열던 것"""
    from . import resource
    try:
        key = (getattr(f, 'path', '') or f.name, f.size)
    except Exception:
        return {}
    if key not in _VM_XL_CACHE:
        try:
            with f.open('rb') as fh:
                _VM_XL_CACHE[key] = resource.read_excel_vm_names(fh.read())
        except Exception:
            _VM_XL_CACHE[key] = {}
        if len(_VM_XL_CACHE) > 32:
            _VM_XL_CACHE.pop(next(iter(_VM_XL_CACHE)))
    return {h: list(v) for h, v in _VM_XL_CACHE[key].items()}


def _excel_res_values(f):
    """올린 엑셀의 리소스 산정 값 (같은 파일이면 다시 읽지 않음)"""
    from . import resource
    try:
        key = (f.name, f.size)
    except Exception:
        return {}
    if key not in _RES_XL_CACHE:
        try:
            with f.open('rb') as fh:
                _RES_XL_CACHE[key] = resource.read_excel_values(fh.read())
        except Exception:
            _RES_XL_CACHE[key] = {}
        if len(_RES_XL_CACHE) > 32:
            _RES_XL_CACHE.pop(next(iter(_RES_XL_CACHE)))
    return _RES_XL_CACHE[key]


def base_res_values(case, items=None):
    """원본(바탕 엑셀·올린 엑셀) 리소스 산정 시트 값 {줄 id: {'host', 'guests', 'vm'}} (2026-12-17 강재규:
    엑셀 리소스 산정 시트로 만든 심의건인데 기준서버·사용율 값이 탭에 비어 있던 것)"""
    from .ppt_read import squash
    items = case_items(case) if items is None else items
    out = {}
    for f in (case.base_excel, case.source_excel):
        if not f:
            continue
        vals = _excel_res_values(f)
        if not vals:
            continue
        vm = {squash(g['E']): {k: v for k, v in g.items() if k in ('OS', 'DATA')}
              for g in (vals.get('__vm__') or {}).get('guests', [])}
        by = {squash(h): v for h, v in vals.items() if h != '__vm__'}
        for it in items:
            if it.get('block') != 'server' or str(it.get('id')) in out:
                continue
            v = by.get(squash(spec._host_name(it)))
            if v or vm:
                out[str(it.get('id'))] = {'host': dict((v or {}).get('host') or {}),
                                          'guests': [dict(g) for g in (v or {}).get('guests') or []], 'vm': vm}
    return out


def res_data_of(case, items=None):
    """리소스 산정 값 + 저장한 VM 줄이 없는 서버는 원본 VM 이름 (SW·HW·랙 탭과 PPT 만들기에 씀)"""
    from . import resource
    data = resource.with_base_values(diagram_data(case, 'res'), base_res_values(case, items))
    return resource.with_base_guests(data, base_vm_names(case, items))


def sw_layout(case, data):
    from . import swarch
    items = case_items(case)
    return swarch.layout(items, data, res_data_of(case), case.title, rack_product(case), ppt_projects(case),
                         base=sw_base(case, items))


def sw_payload(case, data=None):
    from . import swarch
    if data is None:
        data = diagram_data(case, 'sw')
    return {'data': data, 'layout': sw_layout(case, data),
            'suggest': sorted(set(swarch.SW_LABEL.values()) | {'IIS', 'NLB', 'Docker', 'Kafka', '.NET', 'Tomcat', 'Nginx', 'HA-Proxy'}),
            'versions': diagram_versions(case, 'sw', swarch.edited_count)}


def clean_sw_data(case, raw):
    from . import swarch
    try:
        items = case_items(case)
        return swarch.clean_data(raw, items, res_data_of(case), case.title, rack_product(case),
                                 ppt_projects(case), base=sw_base(case, items))
    except ValueError as e:
        raise ValidationError(str(e))


def save_sw(case, raw, user=None):
    data = clean_sw_data(case, raw)
    _save_diagram(case, 'sw', data, user)
    return sw_payload(case, data)


# DBMS 구성 탭 (2026-12-15): 'Ⅰ. 과제 개요 – 3. DBMS 구성' 쪽 값
def dbms_base(case):
    """기준 파일(수정본)에서 읽은 DBMS 쪽 값 {'ppt': [쪽마다 {칸: 값}], 'cells': 기준 엑셀 Storage 표} (2026-12-15)
    사람이 v0.5 같은 수정본 PPT에 채운 사용자 수·1일 발생량 등이 MiSM 화면·미리 보기에서 비어 보이던 것"""
    from . import dbms
    out = {}
    if case.source_ppt:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / 'source.pptx'
                with case.source_ppt.open('rb') as f, open(src, 'wb') as o:
                    shutil.copyfileobj(f, o)
                out['ppt'] = dbms.read_ppt_values(src)
        except Exception:
            pass
    if case.base_excel:
        try:
            with case.base_excel.open('rb') as f:
                out['cells'] = dbms.read_excel_cells(f.read())
        except Exception:
            pass
    return out


def dbms_pages(case, data):
    from . import dbms
    return dbms.pages(case_items(case), data, res_data_of(case), spec.Master.from_db(), ppt_projects(case), case.title,
                      base=dbms_base(case))


def dbms_payload(case, data=None):
    from . import dbms
    if data is None:
        data = diagram_data(case, 'dbms')
    items = case_items(case)
    return {'data': data, 'saved': diagram_saved(case, 'dbms') is not None,
            'pages': dbms_pages(case, data), 'fields': dbms.FIELDS, 'kinds': dbms.KINDS,
            'archs': [[k, dbms.ARCH_LABEL[k]] for k in dbms.ARCHS],
            'servers': [{'id': it.get('id'), 'host': dbms._host(it), 'auto': it.get('id') in dbms.auto_db_ids(items)}
                        for it in items if it.get('block') == 'server'],
            'versions': diagram_versions(case, 'dbms', dbms.edited_count)}


def clean_dbms_data(case, raw):
    from . import dbms
    try:
        data = dbms.clean_data(raw, case_items(case))
    except ValueError as e:
        raise ValidationError(str(e))
    return dbms.strip_auto(data, dbms_pages(case, data))


def save_dbms(case, raw, user=None):
    data = clean_dbms_data(case, raw)
    _save_diagram(case, 'dbms', data, user)
    return dbms_payload(case, data)


# PPT 문구·도형 탭 (2026-12-15): 만든 PPT의 글·도형 위치를 고친 값만 저장, 만들 때 덮어씀
def ppt_payload(case, data=None):
    """편집값을 얹기 전 PPT의 쪽·도형 목록 (지금 미리 보기 편집값으로 PPT를 한 번 만듦)"""
    from . import pptedit
    if data is None:
        data = diagram_data(case, 'ppt')
    drafts = _DRAFTS.get()
    token = _DRAFTS.set((case.pk, {**(drafts[1] if drafts and drafts[0] == case.pk else {}), 'ppt': {}}))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            ppt_path, _ = _preview_ppt(case, Path(tmp))
            out = pptedit.listing(ppt_path, data)
    finally:
        _DRAFTS.reset(token)
    return {'data': data, **out, 'versions': diagram_versions(case, 'ppt', pptedit.edited_count)}


def clean_ppt_data(case, raw):
    from . import pptedit
    try:
        return pptedit.clean_data(raw)
    except ValueError as e:
        raise ValidationError(str(e))


def save_ppt(case, raw, user=None):
    data = clean_ppt_data(case, raw)
    _save_diagram(case, 'ppt', data, user)
    from . import pptedit
    return {'data': data, 'versions': diagram_versions(case, 'ppt', pptedit.edited_count)}


def rack_layout(case, data):
    """편집 화면용 배치 결과. 장비마다 Product 칸 글(과제가 여럿이면 과제명, 아니면 제품)과
    앞면 그림(face: 유지보수 랙 실장도와 같은 Visio 스텐실, 없으면 None — 심의 PPT·셋업 문서와 같은 규칙, 2026-12-23)을 붙인다"""
    from assets import rack_faces
    from . import rack
    lay = rack.layout(case_items(case), data, rack_product(case))
    names = {p['id']: p['name'] for p in ppt_projects(case)}
    for d in lay['devices']:   # Product 칸은 서버만 (원본 실장도처럼 스위치·스토리지·KVM·CTR은 비움)
        d['product'] = (names.get(d.get('project')) or rack_product(case)) if d['kind'] in ('server', 'gpu') else ''
        d['face'] = rack_faces.public(rack_faces.for_rack_device(d.get('model'), d.get('maker'), d['size'], d['kind']))
    return lay


def rack_payload(case, data=None):
    if data is None:
        data = diagram_data(case, 'rack')
    return {'data': data, 'layout': rack_layout(case, data), 'projects': case_projects(case),
            'product': rack_product(case), 'versions': rack_versions(case)}


def clean_rack_data(case, raw):
    from . import rack
    try:
        return rack.clean_data(raw, case_items(case))
    except ValueError as e:
        raise ValidationError(str(e))


def save_rack(case, raw, user=None):
    data = clean_rack_data(case, raw)
    _save_diagram(case, 'rack', data, user)
    return rack_payload(case, data)


# ---------------------------------------------------------------------------
# 심의건 복사 (2026-12-09): 이전 심의건을 통째로 복사해 다음 심의를 시작한다 (PPT를 거치면 NIC·HBA 등이 빠지던 것)
#   구매 사양 줄·과제·구성도 편집값(랙 실장도·리소스 산정·HW·SW 아키텍처)을 옮긴다. 만든 자료·올린 파일은 옮기지 않음
#   as_existing: 이전 심의에서 산 장비·라이선스를 '기존'으로 (다음 심의에서는 이미 보유한 장비)
# ---------------------------------------------------------------------------
def _remap_diagram(kind, data, ids):
    """구성도 편집값 안의 구매 사양 줄 id를 새 줄 id로"""
    import copy as _copy
    data = _copy.deepcopy(data or {})
    sub = lambda k: re.sub(r'^(dev:)?(\d+)(#\d+)?$', lambda m: f"{m.group(1) or ''}{ids.get(int(m.group(2)), m.group(2))}{m.group(3) or ''}", str(k))  # noqa: E731
    if kind == 'rack' and isinstance(data.get('units'), dict):
        data['units'] = {sub(k): v for k, v in data['units'].items()}
    if kind == 'res' and isinstance(data.get('rows'), dict):
        data['rows'] = {sub(k): v for k, v in data['rows'].items()}
    if kind == 'hw':
        if isinstance(data.get('boxes'), dict):
            data['boxes'] = {(sub(k) if str(k).startswith('dev:') else k): v for k, v in data['boxes'].items()}
        if isinstance(data.get('dorder'), list):
            data['dorder'] = [sub(k) for k in data['dorder']]
    return data


def copy_case(case, user=None, title='', as_existing=True):
    from .models import ReviewDiagram, ReviewProject
    title = (title or '').strip() or f'{case.title} (복사)'
    if len(title) > 200:
        raise ValidationError('업무명이 너무 깁니다.')
    with transaction.atomic():
        new = ReviewCase.objects.create(title=title, line=case.line, line_code=case.line_code, product=case.product, purpose=case.purpose, year=case.year,
                                        note=case.note, input_mode='FORM', created_by=user)
        pmap = {}
        for p in case.projects.all().order_by('order'):
            pmap[p.id] = ReviewProject.objects.create(case=new, order=p.order, name=p.name, product=p.product)
        ids = {}
        for o in case.spec_items.all().order_by('order'):
            old_id = o.id
            o.pk = o.id = None
            o.case = new
            o.project = pmap.get(o.project_id) if o.project_id else None
            if as_existing:
                o.origin = 'existing'
            o.save()
            ids[old_id] = o.id
        for d in ReviewDiagram.objects.filter(case=case):
            ReviewDiagram.objects.create(case=new, kind=d.kind, data=_remap_diagram(d.kind, d.data, ids), updated_by=user)
    return new

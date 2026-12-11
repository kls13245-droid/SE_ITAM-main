"""수정본 올리기 (2026-12-11)

'PPT·엑셀 만들기'로 만든 자료를 사람이 직접 고친 뒤(다른 파트 쪽 수정, 단가, 노란 칸 등) 다시 올리면
새 심의건을 만들지 않고 같은 심의건의 다음 버전 바탕으로 쓴다.

  1) 바탕 바꾸기: 올린 PPT는 바탕 PPT(source_ppt), 올린 엑셀은 바탕 엑셀(base_excel)이 된다.
     구매 사양 줄·구성도 편집값은 그대로 둔다 (예전 'PPT 다시 불러오기'는 줄을 모두 지우고 새로 만들어
     줄 id에 묶인 랙·리소스 산정·HW·SW 편집값이 끊겼다).
     - PPT: 다음 'PPT 만들기'부터 이 수정본에 ITAMS가 만드는 표·구성도만 바꿔 끼운다 (ppt_merge, 예전과 같음).
     - 엑셀: 배포용 엑셀을 이 수정본에 만들어 넣는다 (merge_excel). ITAMS 시트(OWN_SHEETS)만 바꾸고
       다른 시트는 그대로, '리소스 산정' 아래 표(디스크·스토리지·DB 등)의 노란 칸 값은 수정본 값을 옮겨 적는다.
       서버 리소스 표(맨 위)는 DB 값(리소스 산정 탭)이 기준이고, 수정본 값은 3)으로 반영한다.
  2) 버전 표시: 만든 자료 안에 심의건 id·버전·구매 사양(줄 id 포함)·리소스 산정 값을 숨겨 넣는다
     (PPT는 Custom XML, 엑셀은 숨긴 시트 '_ITAM'). 올린 파일이 어느 심의건 몇 버전을 고친 것인지 알아본다.
  3) 바뀐 값 비교 (compare): 세 가지를 맞대어 본다.
       - 사람이 바꾼 값 = 같은 버전 원본 파일을 읽은 값 ↔ 수정본을 읽은 값
         (같은 읽기 방식으로 읽으므로 표에 없는 값·표기 차이는 서로 지워지고 사람이 고친 칸만 남는다)
       - 만든 뒤 ITAM에서 바뀐 값 = 숨겨 넣은 값 ↔ 지금 DB  →  양쪽 다 바뀐 칸은 '충돌'로 표시하고 기본 선택하지 않음
     사용자가 고른 것만 반영(apply)한다. 줄 id를 유지한 채 고치므로 구성도 편집값이 그대로 남는다.
     엑셀 수정본은 '리소스 산정' 서버 리소스 표의 노란 칸·VM 이름도 비교해 리소스 산정 탭(ReviewDiagram res)에 반영한다.
"""
import io
import json
import re
from copy import copy, deepcopy
from pathlib import Path

import openpyxl
from django.core.files.base import ContentFile
from django.utils import timezone
from openpyxl.cell.cell import MergedCell
from openpyxl.utils import column_index_from_string

from assets.services import ValidationError
from . import ppt_embed, resource, spec
from .models import ReviewCase, ReviewOutput

MARK_SHEET = '_ITAM'
OWN_SHEETS = (spec.SRC_SHEET, spec.SW_SHEET, spec.RESOURCE_SHEET, spec.PROJECT_SHEET, MARK_SHEET)
INPUT_RGB = spec.INPUT_FILL.fgColor.rgb[-6:]   # 노란 칸 (직접 입력)
CHUNK = 30000                                  # 엑셀 셀 하나에 넣을 글자 수 (셀 한도 32767)
KINDS = {'.pptx': 'pptx', '.xlsx': 'xlsx'}


class Mismatch(Exception):
    """다른 심의건에서 만든 파일 (force로 그래도 올릴 수 있음)"""


# ---------------------------------------------------------------------------
# 버전 표시 (숨긴 값)
# ---------------------------------------------------------------------------
def mark_payload(case, version):
    from .services import case_items, diagram_data
    return ppt_embed.payload(case.title, case_items(case), case.product, case.line,
                             case_id=case.id, version=version or '', res=diagram_data(case, 'res'))


def write_excel_mark(wb, data):
    """숨긴 시트 '_ITAM'에 JSON을 나눠 적는다 (엑셀에서 열고 저장해도 남음, 화면에는 안 보임)"""
    if MARK_SHEET in wb.sheetnames:
        wb.remove(wb[MARK_SHEET])
    ws = wb.create_sheet(MARK_SHEET)
    body = json.dumps(data, ensure_ascii=False, separators=(',', ':'))
    for i in range(0, max(len(body), 1), CHUNK):
        ws.cell(i // CHUNK + 1, 1, body[i:i + CHUNK])
    ws.sheet_state = 'veryHidden'
    return ws


def read_excel_mark(wb):
    if MARK_SHEET not in wb.sheetnames:
        return None
    ws = wb[MARK_SHEET]
    body = ''.join(str(ws.cell(r, 1).value or '') for r in range(1, ws.max_row + 1))
    try:
        out = json.loads(body)
    except ValueError:
        return None
    return out if isinstance(out, dict) and isinstance(out.get('items'), list) else None


def _open_xlsx(data):
    try:
        return openpyxl.load_workbook(io.BytesIO(data))
    except Exception:
        raise ValidationError('엑셀 파일을 열 수 없습니다. .xlsx 파일인지 확인해 주세요.')


def read_mark(data, kind):
    if kind == 'pptx':
        return ppt_embed.read(data)
    return read_excel_mark(_open_xlsx(data))


# ---------------------------------------------------------------------------
# 엑셀: 바탕(수정본)에 ITAMS 시트만 바꿔 넣기
# ---------------------------------------------------------------------------
def _text(v):
    return spec.text(v)


def _is_input(cell):
    f = cell.fill
    rgb = getattr(f.fgColor, 'rgb', None) if f is not None and f.fill_type == 'solid' else None
    return isinstance(rgb, str) and rgb[-6:].upper() == INPUT_RGB


def _is_formula(v):
    return isinstance(v, str) and v.startswith('=')


def copy_sheet(src, dst):
    """다른 통합 문서로 시트 내용 복사 (값·서식·병합·너비·높이·틀 고정·숨김). openpyxl은 통합 문서 사이 복사를 못 해서 직접"""
    for rng in src.merged_cells.ranges:
        dst.merge_cells(str(rng))
    for row in src.iter_rows():
        for c in row:
            d = dst.cell(c.row, c.column)
            if not isinstance(c, MergedCell) and not isinstance(d, MergedCell):
                d.value = c.value
            if c.has_style:
                d.font, d.fill, d.border = copy(c.font), copy(c.fill), copy(c.border)
                d.alignment, d.protection = copy(c.alignment), copy(c.protection)
                d.number_format = c.number_format
    for k, cd in src.column_dimensions.items():
        nd = dst.column_dimensions[k]
        nd.width, nd.hidden, nd.outlineLevel, nd.min, nd.max = cd.width, cd.hidden, cd.outlineLevel, cd.min, cd.max
    for k, rd in src.row_dimensions.items():
        nd = dst.row_dimensions[k]
        nd.height, nd.hidden, nd.outlineLevel = rd.height, rd.hidden, rd.outlineLevel
    for cf in src.conditional_formatting:   # 조건부 서식 (스토리지 usable 부족 빨간 칸 등)
        for rule in cf.rules:
            dst.conditional_formatting.add(str(cf.sqref), rule)
    dst.freeze_panes = src.freeze_panes
    dst.sheet_view.showGridLines = src.sheet_view.showGridLines
    dst.sheet_state = src.sheet_state
    dst.sheet_format = copy(src.sheet_format)


def _row_sigs(ws):
    """'리소스 산정' 아래 표(■ 제목 아래)의 줄 이름표: (제목, B열 묶음, ITAMS가 쓴 글자, 같은 이름표 순번) → 행
    서버 리소스 표(첫 ■ 위)는 DB(리소스 산정 탭) 값이 기준이라 넣지 않는다"""
    out, section, group, seen = {}, None, '', {}
    for r in range(1, ws.max_row + 1):
        b = _text(ws.cell(r, 2).value)
        if b.startswith('■'):
            section, group = b, ''
            continue
        if section is None:
            continue
        if b:
            group = b
        label = tuple(_text(c.value) for c in ws[r][2:]
                      if c.value not in (None, '') and not _is_input(c) and not _is_formula(c.value))
        key = (section, group, label)
        n = seen.get(key, 0)
        seen[key] = n + 1
        out[key + (n,)] = r
    return out


def _snapshot_inputs(ws):
    """수정본 시트의 노란 칸 값 {이름표: (행, {열: 값})}"""
    snap = {}
    for sig, r in _row_sigs(ws).items():
        vals = {c.column_letter: c.value for c in ws[r]
                if not isinstance(c, MergedCell) and _is_input(c) and c.value not in (None, '')}
        if vals:
            snap[sig] = (r, vals)
    return snap


def _apply_inputs(ws, snap):
    """새로 만든 시트의 같은 이름표 줄 노란 칸에 수정본 값을 옮김. (옮긴 칸, 위치가 바뀌어 못 옮긴 수식, 못 찾은 줄)"""
    sigs = _row_sigs(ws)
    moved = skipped = 0
    for sig, (src_r, vals) in snap.items():
        r = sigs.get(sig)
        if r is None:
            continue
        for col, v in vals.items():
            cell = ws[f'{col}{r}']
            if isinstance(cell, MergedCell) or not _is_input(cell):
                continue
            if _is_formula(v) and src_r != r:   # 줄이 밀렸으면 수식 참조가 틀어지므로 옮기지 않음
                skipped += 1
                continue
            if cell.value != v:
                cell.value = v
                moved += 1
    return moved, skipped, sum(1 for s in snap if s not in sigs)


def carry_resource_inputs(base_bytes, wb):
    """바탕 엑셀(수정본)의 '리소스 산정' 아래 표 노란 칸 값을 새로 만든 통합 문서 wb에 옮김 (PPT 엔진용 엑셀에도, 2026-12-11)
    → 사람이 채운 스토리지 필요량·여유율이 '수량 산정 근거' 쪽에 나옴. 옮긴 칸 수"""
    if spec.RESOURCE_SHEET not in wb.sheetnames:
        return 0
    try:
        base = openpyxl.load_workbook(io.BytesIO(base_bytes))
    except Exception:
        return 0
    if spec.RESOURCE_SHEET not in base.sheetnames:
        return 0
    return _apply_inputs(wb[spec.RESOURCE_SHEET], _snapshot_inputs(base[spec.RESOURCE_SHEET]))[0]


def merge_excel(base_bytes, new_wb):
    """바탕 엑셀(수정본)에 새로 만든 배포용 엑셀의 ITAMS 시트를 바꿔 넣는다. (통합 문서, 기록 목록)"""
    log = []
    try:
        base = openpyxl.load_workbook(io.BytesIO(base_bytes))
    except Exception:
        return new_wb, ['[확인] 바탕 엑셀을 열지 못해 새로 만든 배포용 엑셀을 그대로 씀']
    try:
        import zipfile
        z = zipfile.ZipFile(io.BytesIO(base_bytes))
        pics = sum(1 for n in z.namelist() if n.startswith('xl/drawings/') and n.endswith('.xml'))
        if pics:
            log.append(f'[확인] 바탕 엑셀의 그림·도형·차트({pics}개 시트)는 옮기지 못함 (엑셀 프로그램 기능)')
    except Exception:
        pass
    replaced = []
    for name in new_wb.sheetnames:
        src = new_wb[name]
        old = base[name] if name in base.sheetnames else None
        idx = base.sheetnames.index(name) if old is not None else len(base.sheetnames)
        snap = _snapshot_inputs(old) if old is not None and name == spec.RESOURCE_SHEET else None
        if old is not None:
            base.remove(old)
        dst = base.create_sheet(name, idx)
        copy_sheet(src, dst)
        replaced.append(name)
        if snap:
            moved, skipped, lost = _apply_inputs(dst, snap)
            log.append(f'[유지] 리소스 산정 아래 표의 노란 칸 {moved}칸을 수정본 값으로 옮김'
                       + (f' (줄 위치가 바뀐 수식 {skipped}칸은 옮기지 않음)' if skipped else '')
                       + (f' · 구매 사양이 바뀌어 찾지 못한 줄 {lost}줄' if lost else ''))
    for name in OWN_SHEETS:   # 이번에 만들지 않은 ITAMS 시트(예: 과제를 하나로 줄임)는 지움
        if name in base.sheetnames and name not in new_wb.sheetnames:
            base.remove(base[name])
    kept = [n for n in base.sheetnames if n not in OWN_SHEETS]
    log.insert(0, f"[바탕] 배포용 엑셀 수정본에 ITAMS 시트({', '.join(n for n in replaced if n != MARK_SHEET)})만 바꿔 넣음"
               + (f" · 그대로 둔 시트: {', '.join(kept)}" if kept else ''))
    base.active = base.sheetnames.index(spec.SRC_SHEET) if spec.SRC_SHEET in base.sheetnames else 0
    for ws in base.worksheets:
        ws.sheet_view.tabSelected = ws.title == spec.SRC_SHEET
    return base, log


# ---------------------------------------------------------------------------
# 수정본 올리기
# ---------------------------------------------------------------------------
def kind_of(file_name):
    return KINDS.get(Path(file_name or '').suffix.lower())


NAME_VERSION = re.compile(r'_v(\d+\.\d+)_\d{8}')
UPLOAD_LOG = re.compile(r'^\[수정본\] (.+?) 올림', re.M)


def _name_version(case, file_name, need_head):
    """파일 이름의 버전 ('라인_제품_v0.3_20261211…' → '0.3'). need_head면 이 심의건의 이름 규칙으로 시작할 때만"""
    from .services import doc_name
    stem = Path(file_name or '').stem
    m = NAME_VERSION.search(stem)
    if not m:
        return ''
    head = doc_name(case, version='x').split('_vx_')[0]
    if need_head and not stem.startswith(head + '_v'):
        return ''
    return m.group(1)


def origin(case, mark, file_name):
    """올린 파일이 어느 심의건 몇 버전에서 나왔는지: (구분, 버전)
      ours   : 심의건 id가 이 심의건 (2026-12-11 이후 만든 자료)
      legacy : 심의건 id가 없는 예전 표시(12/9~12/11 PPT, 구매 사양만) — 업무명이 같거나 파일 이름이 이 심의건 규칙이면,
               또는 표시가 없는 파일인데 파일 이름이 이 심의건 규칙('라인_제품_v0.3_날짜')이면. 버전은 파일 이름에서
      other  : 다른 심의건 id
      unknown: 알 수 없음 (비교하지 않고 바탕으로만)"""
    cid = (mark or {}).get('case_id')
    if cid is not None:
        return ('ours', str(mark.get('version') or '')[:10]) if cid == case.id else ('other', str(mark.get('version') or '')[:10])
    if mark and (mark.get('title') or '') == case.title:
        v = _name_version(case, file_name, need_head=False)
    else:
        v = _name_version(case, file_name, need_head=True)
    return ('legacy', v) if v else ('unknown', '')


def upload(case, data, file_name, user=None, force=False):
    """수정본을 바탕으로 두고 '수정본' 자료(ReviewOutput kind=edit)를 남긴다. 구매 사양·편집값은 그대로"""
    from .services import attach_ppt, doc_name
    kind = kind_of(file_name)
    if kind is None:
        raise ValidationError('수정본은 만든 자료에서 내려받아 고친 .pptx 또는 .xlsx 파일만 올릴 수 있습니다.')
    if kind == 'pptx':
        try:
            from pptx import Presentation
            Presentation(io.BytesIO(data))
        except Exception:
            raise ValidationError('PPT 파일을 열 수 없습니다. .pptx 파일인지 확인해 주세요.')
    mark = read_mark(data, kind)
    src, version = origin(case, mark, file_name)
    if src == 'other' and not force:
        other = ReviewCase.objects.filter(id=mark['case_id']).first()
        raise Mismatch(f"다른 심의건('{other.title if other else mark.get('title') or '지운 심의건'}')"
                       f"{' v' + mark['version'] if mark.get('version') else ''}에서 만든 파일입니다.")
    name = Path(file_name).name[:255]
    log = [f"[수정본] {name} 올림 ({user.username if user is not None and user.is_authenticated else '-'})"]
    if kind == 'pptx':
        attach_ppt(case, data, name)
        case.save(update_fields=['source_ppt', 'source_ppt_name', 'source_skip', 'updated_at'])
        log.append('[바탕] 다음 PPT 만들기부터 이 PPT에 ITAMS가 만드는 표·구성도만 바꿔 끼움')
    else:
        if case.base_excel:
            case.base_excel.delete(save=False)
        case.base_excel.save(name, ContentFile(data), save=False)
        case.base_excel_name = name
        case.save(update_fields=['base_excel', 'base_excel_name', 'updated_at'])
        log.append('[바탕] 다음 PPT·엑셀 만들기부터 배포용 엑셀을 이 파일에 만들어 넣음 (ITAMS 시트만 바꾸고 다른 시트·노란 칸 값은 유지)')
    if src == 'legacy':
        log.append(f'[확인] 심의건 표시가 없는 예전 파일 → 파일 이름의 v{version}을 이 심의건 원본으로 보고 비교함')
    elif src == 'unknown':
        log.append('[확인] 어느 심의건·버전에서 만든 파일인지 알 수 없어(예전 파일·이름 바뀜) 바뀐 값은 비교하지 않음')
    elif src == 'other':
        log.append('[확인] 다른 심의건에서 만든 파일을 바탕으로 씀 (바뀐 값은 비교하지 않음)')
        version = ''
    out = ReviewOutput(case=case, created_by=user if user is not None and user.is_authenticated else None,
                       version=version, kind='edit', log='\n'.join(log))
    getattr(out, kind).save(f"{doc_name(case, version=version)}_수정본.{kind}", ContentFile(data), save=False)
    out.save()
    ReviewCase.objects.filter(pk=case.pk).update(updated_at=timezone.now())
    return out


# ---------------------------------------------------------------------------
# 바뀐 값 비교
# ---------------------------------------------------------------------------
TOP_FIELDS = ('name', 'kind', 'maker', 'model', 'qty', 'usage', 'note', 'origin')
LABELS = {'name': '장비명', 'kind': '유형', 'maker': '제조사', 'model': '모델', 'qty': '수량', 'usage': '업무',
          'note': '비고', 'origin': '기존/신규', 'data.os': 'OS', 'data.cpu': 'CPU', 'data.cpu_qty': 'CPU 수',
          'data.mem': '메모리', 'data.mem_qty': '메모리 수', 'data.mem_add': '메모리 증설', 'data.disks': '디스크',
          'data.nics': 'NIC', 'data.hbas': 'HBA', 'data.gpus': 'GPU', 'data.vm_win': 'Windows VM 수',
          'data.vm_linux': 'Linux VM 수', 'data.core': 'Core', 'data.sw': 'SW 수량', 'data.spec': 'Spec',
          'data.version': '버전', 'data.edition': 'Edition', 'data.basis': '수량 기준', 'data.ppt_use': 'PPT 용도'}
RES_LABELS = {c: label for c, label, _ in resource.HOST_FIELDS}
RES_LABELS.update({c: label for c, label, _ in resource.GUEST_FIELDS})


def _deep(v):
    if isinstance(v, bool):
        return v
    if isinstance(v, float):
        return int(v) if v.is_integer() else round(v, 6)
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, list):
        return [_deep(x) for x in v]
    if isinstance(v, dict):
        return {k: _deep(x) for k, x in v.items() if x not in (None, '')}
    return '' if v is None else v


def _norm(v):
    v = _deep(v)
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False, sort_keys=True) if v else ''
    return v


def _flat(it):
    out = {f: _norm(it.get(f)) for f in TOP_FIELDS}
    for k, v in (it.get('data') or {}).items():
        out[f'data.{k}'] = _norm(v)
    return out


def _get(it, path):
    if path.startswith('data.'):
        return (it.get('data') or {}).get(path[5:])
    return it.get(path)


def _squash(s):
    from .ppt_read import squash
    return squash(s)


def _row_key(it):
    if it.get('block') == 'license':
        return ('License', _squash(it.get('maker')), _squash(it.get('model')))
    return ('HW', _squash(it.get('name') or spec.default_name(it) or it.get('model')))


def _keyed(items):
    out, seen = {}, {}
    for it in items:
        k = _row_key(it)
        n = seen.get(k, 0)
        seen[k] = n + 1
        out[k + ((n,) if n else ())] = it
    return out


def _target(it):
    if it.get('block') == 'license':
        return ' '.join(p for p in (_text(it.get('maker')), _text(it.get('model'))) if p) or 'License'
    return _text(it.get('name')) or spec.default_name(it) or _text(it.get('model'))


def _show(path, v):
    """화면에 보일 값"""
    v = _deep(v)
    if v in ('', None, [], {}):
        return '(없음)'
    if path == 'data.disks' and isinstance(v, list):
        return ', '.join(f"{d.get('type', '')} {d.get('size', '')}{d.get('unit', '')}×{d.get('qty', d.get('count', ''))}".strip()
                         for d in v if isinstance(d, dict))
    if isinstance(v, list) and all(isinstance(x, dict) for x in v):
        return ', '.join(f"{x.get('model') or x.get('E') or ''}×{x.get('qty', '')}".rstrip('×') for x in v)
    if isinstance(v, dict):
        return ', '.join(f'{k} {x}' for k, x in v.items())
    if path == 'origin':
        return spec.ORIGIN_LABEL.get(v, v)
    return str(v)


def _read_items(data, kind):
    """파일 → 구매 사양 줄 (PPT는 표에서, 엑셀은 '구매 사양' 시트에서). 읽지 못하면 None"""
    try:
        if kind == 'pptx':
            from . import ppt_read
            return ppt_read.read_ppt(data, ppt_read.master_lists())['items']
        from .services import load_workbook
        items, _ = spec.read_items(load_workbook(data), _open_xlsx(data))
        return items
    except Exception:
        return None


def read_res_table(wb):
    """엑셀 '리소스 산정' 서버 리소스 표 → {호스트: {'host': {열: 값}, 'guests': [{열: 값}]}} (노란 칸·VM 이름)"""
    if spec.RESOURCE_SHEET not in wb.sheetnames:
        return {}
    ws = wb[spec.RESOURCE_SHEET]

    def vals(r, kinds):
        out = {}
        for col, kind in kinds.items():
            v = ws[f'{col}{r}'].value
            if _is_formula(v):
                continue
            if kind == 'p' and isinstance(v, (int, float)) and not isinstance(v, bool):
                v = round(v * 100, 4)   # 엑셀은 0.243(24.3%) → 화면 값 24.3
            v = resource._value(kind, v)
            if v is not None:
                out[col] = v
        return out
    out, cur = {}, None
    for r in range(spec.RES_FIRST_ROW, ws.max_row + 1):
        if _text(ws[f'B{r}'].value).startswith('■'):
            break
        host, kind = _text(ws[f'D{r}'].value), _text(ws[f'F{r}'].value).upper()
        if host:
            cur = out.setdefault(host, {'host': vals(r, resource.HOST_KIND), 'guests': []})
        elif kind == 'VM' and cur is not None:
            cur['guests'].append(vals(r, resource.GUEST_KIND))
    return out


def _guests_norm(gs):
    gs = [_deep(g) for g in gs or [] if isinstance(g, dict)]
    while gs and not gs[-1]:
        gs.pop()
    return json.dumps(gs, ensure_ascii=False, sort_keys=True)


def _diff_items(orig, edit, sent, cur, kind):
    """사람이 바꾼 줄·칸 목록 (원본 읽은 값 ↔ 수정본 읽은 값), 지금 DB·숨긴 값과 맞대어 상태를 붙임"""
    O, E, C = _keyed(orig), _keyed(edit), _keyed(cur)
    S_id = {s['id']: s for s in sent if isinstance(s, dict) and s.get('id')}
    S = _keyed([s for s in sent if isinstance(s, dict)])
    out = []
    for k in [k for k in O if k in E]:
        fo, fe = _flat(O[k]), _flat(E[k])
        now = C.get(k)
        for path in sorted(set(fo) | set(fe), key=lambda p: (p.startswith('data.'), p)):
            if fo.get(path, '') == fe.get(path, ''):
                continue
            ch = {'key': f"field|{'/'.join(map(str, k))}|{path}", 'group': '구매 사양', 'type': 'field', 'path': path,
                  'target': _target(E[k]), 'label': LABELS.get(path, path),
                  'before': _show(path, _get(O[k], path)), 'after': _show(path, _get(E[k], path)),
                  'value': _get(E[k], path)}
            if now is None:
                out.append(ch | {'status': 'gone', 'current': '(지금 구매 사양에 없음)', 'can_apply': False})
                continue
            fc = _flat(now).get(path, '')
            if fc == fe.get(path, ''):
                continue   # 이미 같은 값 (ITAM에서도 같게 고침)
            s = S_id.get(now.get('id')) or S.get(k)
            changed = s is not None and _flat(s).get(path, '') != fc
            caution = ''
            if kind == 'xlsx' and now.get('block') == 'license' and path == 'qty':
                caution = '배포용 엑셀의 License 수량은 보유+구매 합계입니다. 구매 수량이 맞는지 확인 후 반영하세요.'
            elif kind == 'pptx' and path == 'data.os':
                caution = 'PPT에서는 OS를 SW 구성도 글자로 추정해 읽습니다.'
            out.append(ch | {'status': 'conflict' if changed else 'ok', 'current': _show(path, _get(now, path)),
                             'item_id': now['id'], 'caution': caution, 'can_apply': True})
    for k in [k for k in E if k not in O]:
        if k in C:
            continue
        out.append({'key': f"add|{'/'.join(map(str, k))}", 'group': '구매 사양', 'type': 'add', 'path': '',
                    'target': _target(E[k]), 'label': '줄 추가', 'before': '(없음)',
                    'after': ' '.join(p for p in (spec.BLOCK_LABEL.get(E[k].get('block'), ''), _text(E[k].get('model')),
                                                  f"×{spec.clean_num(spec.num(E[k].get('qty')))}") if p),
                    'current': '(없음)', 'value': E[k], 'status': 'ok', 'can_apply': True,
                    'caution': 'PPT 표에서 읽은 줄이라 표에 없는 사양(NIC·HBA 등)은 비어 있습니다.' if kind == 'pptx' else ''})
    for k in [k for k in O if k not in E]:
        now = C.get(k)
        if now is None:
            continue
        out.append({'key': f"remove|{'/'.join(map(str, k))}", 'group': '구매 사양', 'type': 'remove', 'path': '',
                    'target': _target(now), 'label': '줄 삭제', 'before': '있음', 'after': '(수정본에서 지움)',
                    'current': '있음', 'item_id': now['id'], 'status': 'ok', 'can_apply': True,
                    'caution': '이 줄에 붙은 구성도 편집값(랙 실장도·리소스 산정 등)도 함께 지워집니다.'})
    return out


def _diff_res(orig_wb, edit_wb, sent_res, cur_res, cur_items, has_sent):
    """'리소스 산정' 서버 리소스 표의 노란 칸·VM 줄 비교"""
    ro, rn = read_res_table(orig_wb), read_res_table(edit_wb)
    ids = {spec._host_name(it): str(it['id']) for it, _ in resource.servers(cur_items)}
    cur_rows, sent_rows = (cur_res or {}).get('rows') or {}, (sent_res or {}).get('rows') or {}
    out = []
    for host in [h for h in ro if h in rn]:
        iid = ids.get(host)
        if iid is None:
            continue
        ho, he = ro[host]['host'], rn[host]['host']
        now, was = cur_rows.get(iid) or {}, sent_rows.get(iid) or {}
        for col in sorted(set(ho) | set(he), key=column_index_from_string):
            if _norm(ho.get(col)) == _norm(he.get(col)):
                continue
            cv = (now.get('host') or {}).get(col)
            if _norm(cv) == _norm(he.get(col)):
                continue
            changed = has_sent and _norm((was.get('host') or {}).get(col)) != _norm(cv)
            out.append({'key': f'res|{iid}|host.{col}', 'group': '리소스 산정', 'type': 'res', 'path': f'host.{col}',
                        'target': host, 'label': RES_LABELS.get(col, col), 'item_id': int(iid),
                        'before': _show('', ho.get(col)), 'after': _show('', he.get(col)), 'current': _show('', cv),
                        'value': he.get(col), 'status': 'conflict' if changed else 'ok', 'caution': '', 'can_apply': True})
        go, ge = ro[host]['guests'], rn[host]['guests']
        if _guests_norm(go) != _guests_norm(ge):
            cg = now.get('guests')
            if cg is not None and _guests_norm(cg) == _guests_norm(ge):
                continue
            changed = has_sent and _guests_norm(was.get('guests')) != _guests_norm(cg)

            def names(gs):
                gs = [g for g in gs or [] if isinstance(g, dict)]
                return f"{len(gs)}줄 " + (', '.join(_text(g.get('E')) for g in gs if _text(g.get('E'))) or '(이름 없음)')
            out.append({'key': f'res|{iid}|guests', 'group': '리소스 산정', 'type': 'res', 'path': 'guests',
                        'target': host, 'label': 'VM GUEST 줄 (이름·값)', 'item_id': int(iid),
                        'before': names(go), 'after': names(ge), 'current': names(cg) if cg is not None else '(기본 빈 줄)',
                        'value': ge, 'status': 'conflict' if changed else 'ok', 'caution': '', 'can_apply': True})
    return out


def compare(case, edit):
    """수정본(ReviewOutput kind=edit)과 원본·지금 DB를 맞대어 바뀐 값 목록을 만든다"""
    from .services import case_items, diagram_data
    kind = 'pptx' if edit.pptx else 'xlsx'
    report = {'output_id': edit.id, 'file_kind': kind, 'version': edit.version, 'basis': '', 'changes': [], 'notes': []}
    with getattr(edit, kind).open('rb') as f:
        data = f.read()
    mark = read_mark(data, kind)
    m = UPLOAD_LOG.search(edit.log or '')   # 올릴 때 파일 이름 (저장 이름은 '…_수정본'으로 바뀜)
    src, version = origin(case, mark, m.group(1) if m else '')
    if src == 'other':
        report['notes'].append('다른 심의건에서 만든 파일이라 바뀐 값을 비교하지 않습니다. 바탕으로만 씁니다.')
        return report
    version = version or edit.version
    if src == 'unknown' and not version:
        report['notes'].append("어느 버전에서 만든 파일인지 알 수 없어(예전 파일이거나 파일 이름의 '_v0.3_'이 바뀜) "
                               '비교할 원본을 찾지 못했습니다. 바탕으로만 씁니다.')
        return report
    report['version'] = version
    mark = mark or {}
    if src == 'legacy':
        report['notes'].append(f'12/11 이전에 만든 파일이라 파일 이름의 v{version}으로 원본을 찾았습니다.'
                               + ('' if mark.get('items') else ' 만든 뒤 ITAM에서 바뀐 칸(양쪽 변경)은 확인하지 못합니다.'))
    if case.input_mode != 'FORM':
        report['notes'].append("구매 사양을 엑셀로 올린 심의건이라 바뀐 값은 반영하지 않습니다 (바탕으로만 씀). "
                               "'화면에서 입력'으로 바꾸면 비교할 수 있습니다.")
        return report
    orig = case.outputs.filter(kind='gen', version=version).first()
    if orig is None or not getattr(orig, kind):
        report['notes'].append(f"비교할 원본(v{version} 만든 자료)이 지워져 바뀐 값을 찾을 수 없습니다. 바탕으로만 씁니다.")
        return report
    report['basis'] = f"v{orig.version} 만든 자료 ({timezone.localtime(orig.created_at).strftime('%Y-%m-%d %H:%M')})"
    with getattr(orig, kind).open('rb') as f:
        odata = f.read()
    o_items, e_items = _read_items(odata, kind), _read_items(data, kind)
    cur = case_items(case)
    if o_items is None or e_items is None:
        report['notes'].append('표를 읽지 못해 구매 사양 비교를 건너뛰었습니다.')
    else:
        report['changes'] += _diff_items(o_items, e_items, mark.get('items') or [], cur, kind)
    if kind == 'xlsx':
        report['changes'] += _diff_res(_open_xlsx(odata), _open_xlsx(data), mark.get('res'),
                                       diagram_data(case, 'res'), cur, 'res' in mark)
    for c in report['changes']:
        c['pick'] = c['can_apply'] and c['status'] == 'ok' and not c.get('caution')
    if not report['changes']:
        report['notes'].append('원본과 비교해 ITAM에 반영할 값이 없습니다 (사람이 고친 부분은 ITAMS가 만들지 않는 쪽·칸입니다).')
    return report


def _set(row, path, v):
    if path.startswith('data.'):
        d = dict(row.get('data') or {})
        if v in (None, ''):
            d.pop(path[5:], None)
        else:
            d[path[5:]] = deepcopy(v)
        row['data'] = d
    else:
        row[path] = '' if v is None else v


def apply(case, edit, keys, user=None):
    """고른 변경만 반영. 줄 id를 유지한 채 고치므로 구성도 편집값이 남는다. (반영 건수, 새 비교 결과)"""
    from .services import _save_diagram, case_items, diagram_data, save_items
    report = compare(case, edit)
    keys = set(keys or [])
    picked = [c for c in report['changes'] if c['key'] in keys and c['can_apply']]
    items = [c for c in picked if c['type'] in ('field', 'add', 'remove')]
    res = [c for c in picked if c['type'] == 'res']
    if items:
        rows = case_items(case)
        by_id = {r['id']: r for r in rows}
        drop = set()
        for c in items:
            if c['type'] == 'field' and c['item_id'] in by_id:
                _set(by_id[c['item_id']], c['path'], c['value'])
            elif c['type'] == 'add':
                rows.append(dict(deepcopy(c['value']), id=None, from_source=True))
            elif c['type'] == 'remove':
                drop.add(c['item_id'])
        try:
            save_items(case, [r for r in rows if r.get('id') not in drop])
        except ValidationError as e:
            raise ValidationError(f'반영하지 못했습니다: {e}')
    if res:
        data = deepcopy(diagram_data(case, 'res'))
        rows = data.setdefault('rows', {})
        for c in res:
            e = rows.setdefault(str(c['item_id']), {})
            if c['path'] == 'guests':
                e['guests'] = deepcopy(c['value'])
            else:
                host = e.setdefault('host', {})
                col = c['path'].split('.', 1)[1]
                if c['value'] in (None, ''):
                    host.pop(col, None)
                else:
                    host[col] = c['value']
        _save_diagram(case, 'res', resource.clean_data(data, case_items(case)), user)
    if picked:
        who = user.username if user is not None and user.is_authenticated else '-'
        edit.log = (edit.log + '\n' if edit.log else '') + (
            f"[반영] {timezone.localtime().strftime('%Y-%m-%d %H:%M')} {who}: "
            + ', '.join(f"{c['target']} {c['label']}" for c in picked[:20]) + (f' 외 {len(picked) - 20}건' if len(picked) > 20 else ''))
        edit.save(update_fields=['log'])
    return len(picked), compare(case, edit)


def pending(case):
    """만들기 전 확인 (2026-12-11): 마지막으로 만든 뒤 올린 수정본(종류별 최신)에 ITAM 값과 다른 칸이 남아 있으면 목록.
    그대로 만들면 ITAMS 표·시트는 ITAM 값으로 다시 만들어지므로(수동으로 고친 값이 덮임) 사용자가 먼저 확인하게 한다.
    한 번 만들고 나면(확인하고 진행했으면) 그 수정본은 다시 묻지 않는다."""
    last = case.outputs.filter(kind='gen').order_by('-created_at').values_list('created_at', flat=True).first()
    edits = case.outputs.filter(kind='edit').order_by('-created_at')
    if last is not None:
        edits = edits.filter(created_at__gt=last)
    out, seen = [], set()
    for e in edits:
        kind = 'pptx' if e.pptx else 'xlsx'
        if kind in seen:
            continue
        seen.add(kind)
        rep = compare(case, e)
        rows = [c for c in rep['changes'] if c.get('can_apply')]
        if rows:
            out.append({'output_id': e.id, 'version': rep.get('version') or e.version, 'file_kind': kind,
                        'count': len(rows), 'conflicts': sum(1 for c in rows if c['status'] == 'conflict'),
                        'changes': [{k: c.get(k) for k in ('group', 'target', 'label', 'after', 'current', 'status')}
                                    for c in rows[:30]]})
    return out

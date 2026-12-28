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
from .xlstyle import copy_cell_style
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
            if c.has_style:   # 같은 서식 묶음은 번호를 기억해 다시 씀 (xlstyle, 결과 같음 — 2026-12-21 최적화)
                copy_cell_style(c, d)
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
    old = '_'.join(p for p in (case.line, case.product) if p)   # 라인명으로 만들던 예전 파일 이름도 (2026-12-22)
    if need_head and not stem.startswith((head + '_v', old + '_v')):
        return ''
    return m.group(1)


STANDARD = '기준정보'
KIND_LABEL = {'pptx': 'PPT', 'xlsx': '배포용 엑셀'}


def _vnum(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def file_version_of(file_name):
    """사람이 고친 final 문서 이름의 버전 ('(미래로시스템)분석실_M-ADMS27_v0.5_20261214.pptx' → '0.5', 2026-12-15)"""
    m = NAME_VERSION.search(Path(file_name or '').stem)
    return m.group(1) if m else ''


def prior_edit(case, edit, kind):
    """파일 버전이 있는 수정본(v0.5)이 이어 고친 앞 버전 수정본: 같은 원본에서 나온 더 낮은 파일 버전 중 가장 높은 것 (2026-12-15)"""
    me = _vnum(edit.file_version)
    if me is None:
        return None
    best, key = None, None
    qs = case.outputs.filter(kind='edit', version=edit.version, created_at__lt=edit.created_at).exclude(id=edit.id)
    for o in qs.exclude(file_version=''):
        v = _vnum(o.file_version)
        if v is None or v >= me or not getattr(o, kind):
            continue
        if key is None or (v, o.created_at) > key:
            best, key = o, (v, o.created_at)
    return best


def _content_version(case, mark, kind):
    """예전 표시(심의건 id 없음, 12/9~12/11 PPT): 만든 자료 파일 안 표시의 구매 사양과 똑같은 것 → 그 버전.
    수정본은 원본의 숨긴 값을 그대로 갖고 있으므로 파일 이름을 바꿔도(v0.3 → v0.4) 원본을 찾는다"""
    if not mark or not isinstance(mark.get('items'), list):
        return ''
    want = _norm(mark['items'])
    for o in case.outputs.filter(kind='gen').order_by('-created_at'):
        f = getattr(o, kind)
        if not f:
            continue
        try:
            with f.open('rb') as fh:
                m = read_mark(fh.read(), kind)
        except Exception:
            continue
        if m and _norm(m.get('items')) == want:
            return o.version
    return ''


def origin(case, mark, file_name, kind='pptx'):
    """올린 파일이 어느 심의건 몇 버전에서 나왔는지: (구분, 버전, 찾은 방법)
      ours   : 심의건 id가 이 심의건 (2026-12-11 이후 만든 자료) — 방법 'mark'
      legacy : 예전 파일 — 숨긴 구매 사양이 만든 자료와 같으면 'content', 아니면 파일 이름 '_v0.3_'으로 'name'
               (업무명이 같거나 파일 이름이 이 심의건 규칙 '라인_제품_v0.3_날짜'일 때만)
      other  : 다른 심의건 id
      unknown: 알 수 없음 → 비교 창에서 원본 버전을 골라 받음"""
    cid = (mark or {}).get('case_id')
    if cid is not None:
        v = str(mark.get('version') or '')[:10]
        return ('ours' if cid == case.id else 'other'), v, 'mark'
    v = _content_version(case, mark, kind)
    if v:
        return 'legacy', v, 'content'
    v = _name_version(case, file_name, need_head=not (mark and (mark.get('title') or '') == case.title))
    return ('legacy', v, 'name') if v else ('unknown', '', '')


def _check_file(data, name):
    kind = kind_of(name)
    if kind is None:
        raise ValidationError('수정본은 만든 자료에서 내려받아 고친 .pptx 또는 .xlsx 파일만 올릴 수 있습니다.')
    if kind == 'pptx':
        try:
            from pptx import Presentation
            Presentation(io.BytesIO(data))
        except Exception:
            raise ValidationError(f'PPT 파일을 열 수 없습니다: {name}')
    else:
        _open_xlsx(data)
    return kind


def _plan(case, files, force=False):
    """올릴 파일 살펴보기 — 저장하지 않음 (2026-12-15 확인 단계와 올리기가 같이 씀).
    → {infos, version(원본 버전), target(세트로 묶을 수정본), file_version, low(이미 있는 더 높은 번호)}"""
    if not files:
        raise ValidationError('올릴 파일을 골라 주세요.')
    infos = []
    for data, name in files:
        kind = _check_file(data, name)
        if any(i['kind'] == kind for i in infos):
            raise ValidationError('PPT와 배포용 엑셀은 한 개씩만 함께 올릴 수 있습니다.')
        mark = read_mark(data, kind)
        src, version, how = origin(case, mark, name, kind)
        if src == 'other' and not force:
            other = ReviewCase.objects.filter(id=mark['case_id']).first()
            raise Mismatch(f"{name}: 다른 심의건('{other.title if other else mark.get('title') or '지운 심의건'}')"
                           f"{' v' + mark['version'] if mark.get('version') else ''}에서 만든 파일입니다.")
        infos.append({'data': data, 'name': Path(name).name[:255], 'kind': kind, 'src': src,
                      'version': version if src != 'other' else '', 'how': how})
    vers = {i['version'] for i in infos if i['version']}
    if len(vers) > 1:
        raise ValidationError('PPT와 엑셀이 서로 다른 버전에서 나온 파일입니다 ('
                              + ', '.join(f"{KIND_LABEL[i['kind']]} v{i['version']}" for i in infos if i['version'])
                              + '). 같은 버전 세트로 올려 주세요.')
    version = vers.pop() if vers else ''
    target = None
    if len(infos) == 1:
        last = case.outputs.filter(kind='gen').order_by('-created_at').values_list('created_at', flat=True).first()
        cand = case.outputs.filter(kind='edit').order_by('-created_at')
        if last is not None:
            cand = cand.filter(created_at__gt=last)
        cand = cand.first()
        k = infos[0]['kind']
        fv1 = file_version_of(infos[0]['name'])
        if (cand is not None and not getattr(cand, k) and (not version or not cand.version or cand.version == version)
                and (not fv1 or not cand.file_version or cand.file_version == fv1)):
            target = cand
    base_v = (target.version if target is not None and target.version else '') or version
    # 파일 버전 (2026-12-15): 사람이 붙인 final 문서 버전(v0.5)이 원본 버전보다 크면 그 수정본의 버전으로 씀
    fvs = [v for v in (file_version_of(i['name']) for i in infos) if _vnum(v) is not None]
    fv = (target.file_version if target is not None else '') or (max(fvs, key=float) if fvs else '')
    if fv and _vnum(base_v) is not None and float(fv) <= float(base_v):
        fv = ''
    low = None
    if fv and not (target is not None and target.file_version):
        others = case.outputs.exclude(id=target.id) if target is not None else case.outputs.all()
        top = max([x for row in others.values_list('version', 'file_version') for x in map(_vnum, row) if x is not None],
                  default=None)
        low = top if top is not None and float(fv) < top else None
    return {'infos': infos, 'version': version, 'target': target, 'file_version': fv, 'low': low}


class _Mem:
    """저장하지 않은 파일 (확인 단계에서 FileField 대신)"""
    def __init__(self, data):
        self.data = data

    def __bool__(self):
        return True

    def open(self, mode='rb'):
        return io.BytesIO(self.data)


def check(case, files, force=False, base=None):
    """수정본 올리기 전 확인 (2026-12-15): 저장·바탕 교체 없이 비교 결과와 올리면 어떻게 되는지 → {plan, report}"""
    pl = _plan(case, files, force)
    t = pl['target']
    draft = ReviewOutput(case=case, kind='edit', version=pl['version'] or (t.version if t is not None else ''),
                         file_version=pl['file_version'],
                         log='\n'.join(f"[수정본] {i['name']} 올림" for i in pl['infos']))
    draft.created_at = timezone.now()
    mem = {i['kind']: _Mem(i['data']) for i in pl['infos']}
    report = compare(case, _Draft(draft, mem), base=base)
    from .services import next_version
    nv = next_version(case)
    if pl['file_version'] and _vnum(pl['file_version']) >= (_vnum(nv) or 0):
        nv = f"{float(pl['file_version']) + 0.1:.1f}"
    plan = {
        'files': [{'name': i['name'], 'kind': i['kind'], 'label': KIND_LABEL[i['kind']]} for i in pl['infos']],
        'version': draft.version, 'file_version': pl['file_version'], 'next_version': nv,
        'paired': t is not None,
        'paired_with': (KIND_LABEL['xlsx' if pl['infos'][0]['kind'] == 'pptx' else 'pptx'] if t is not None else ''),
        'low': f"{pl['low']:.1f}" if pl['low'] is not None else '',
        'other': any(i['src'] == 'other' for i in pl['infos']),
    }
    return {'plan': plan, 'report': report}


class _Draft:
    """compare()가 읽는 수정본 모양 (저장하지 않은 ReviewOutput + 메모리 파일)"""
    def __init__(self, out, mem):
        self._out, self._mem = out, mem

    def __getattr__(self, name):
        if name in ('pptx', 'xlsx'):
            return self._mem.get(name)
        return getattr(self._out, name)


def upload(case, files, user=None, force=False):
    """수정본 올리기 (2026-12-11 세트). files = [(바이트, 파일 이름)] — PPT·배포용 엑셀을 함께(한 세트) 또는 하나만.
      - 올린 파일은 바탕(PPT → source_ppt, 엑셀 → base_excel)이 되고 구매 사양·편집값은 그대로.
      - 함께 올리면 수정본 한 줄(ReviewOutput kind=edit, pptx·xlsx 둘 다).
      - 하나만 올렸을 때(예외): 마지막으로 만든 뒤 올린 가장 최근 수정본에 그 종류가 비어 있고 원본 버전이 같으면
        그 줄에 붙여 세트로 묶는다. 아니면(같은 종류를 다시 올림·버전 다름) 새 줄.
      - 수정본의 version = 고친 원본의 버전, file_version = 파일 이름의 final 문서 버전(v0.5, 원본보다 클 때)
    → (수정본, 세트로 묶었는지)"""
    from .services import attach_ppt, doc_name
    pl = _plan(case, files, force)
    infos, version, target = pl['infos'], pl['version'], pl['target']
    set_version = version or (target.version if target is not None else '')
    who = user.username if user is not None and user.is_authenticated else '-'
    log = []
    for i in infos:
        log.append(f"[수정본] {i['name']} 올림 ({who})")
        if i['kind'] == 'pptx':
            attach_ppt(case, i['data'], i['name'])
            case.save(update_fields=['source_ppt', 'source_ppt_name', 'source_skip', 'updated_at'])
            log.append('[바탕] 다음 PPT 만들기부터 이 PPT에 ITAMS가 만드는 표·구성도만 바꿔 끼움')
        else:
            if case.base_excel:
                case.base_excel.delete(save=False)
            case.base_excel.save(i['name'], ContentFile(i['data']), save=False)
            case.base_excel_name = i['name']
            case.save(update_fields=['base_excel', 'base_excel_name', 'updated_at'])
            log.append('[바탕] 다음 PPT·엑셀 만들기부터 배포용 엑셀을 이 파일에 만들어 넣음 (ITAMS 시트만 바꾸고 다른 시트·노란 칸 값은 유지)')
        label = KIND_LABEL[i['kind']]
        if i['src'] == 'legacy':
            log.append(f"[확인] {label}: 파일 안에 버전 표시가 없어 "
                       + ('만든 자료와 내용을 맞대어' if i['how'] == 'content' else '파일 이름으로')
                       + f" v{i['version']}에서 이어진 파일로 봄")
        elif i['src'] == 'unknown' and set_version:
            log.append(f'[확인] {label}: 버전 표시가 없어 같은 세트의 v{set_version}으로 봄')
        elif i['src'] == 'unknown':
            log.append(f"[확인] {label}: 어느 버전을 고친 파일인지 알 수 없음 → '바뀐 값'에서 원본 버전을 골라 주세요")
        elif i['src'] == 'other':
            log.append(f'[확인] {label}: 다른 심의건에서 만든 파일을 바탕으로 씀 (바뀐 값은 비교하지 않음)')
    if target is not None:
        other = KIND_LABEL['xlsx' if infos[0]['kind'] == 'pptx' else 'pptx']
        log.append(f'[세트] 먼저 올린 {other} 수정본과 한 세트로 묶음')
        target.log = (target.log + '\n' if target.log else '') + '\n'.join(log)
        target.version = target.version or version
        out = target
    else:
        out = ReviewOutput(case=case, created_by=user if user is not None and user.is_authenticated else None,
                           version=version, kind='edit', log='\n'.join(log))
    fv = pl['file_version']
    if fv and not out.file_version:
        out.file_version = fv
        msg = f"[버전] 파일 이름의 v{fv}로 등록" + (f" (원본 v{out.version}에서 이어 고친 파일)" if out.version else '')
        if pl['low'] is not None:
            msg += f" — 이미 있는 v{pl['low']:.1f}보다 낮은 번호입니다. 파일 이름을 확인해 주세요"
        out.log = (out.log + '\n' if out.log else '') + msg
    for i in infos:
        getattr(out, i['kind']).save(f"{doc_name(case, version=out.file_version or out.version)}_수정본.{i['kind']}",
                                     ContentFile(i['data']), save=False)
    out.save()
    ReviewCase.objects.filter(pk=case.pk).update(updated_at=timezone.now())
    return out, target is not None


def set_version(case, edit, version, user=None):
    """원본 버전을 사용자가 고름 (예전 파일·이름 바뀜 등으로 알 수 없을 때)"""
    if not case.outputs.filter(kind='gen', version=version).exists():
        raise ValidationError(f'v{version}로 만든 자료가 없습니다.')
    who = user.username if user is not None and user.is_authenticated else '-'
    edit.version = version
    edit.log = (edit.log + '\n' if edit.log else '') + f'[원본 버전] v{version} 선택 ({who})'
    if edit.file_version and (_vnum(edit.file_version) or 0) <= float(version):
        edit.file_version = ''   # 파일 버전은 원본보다 클 때만
    edit.save(update_fields=['version', 'log', 'file_version'])
    return edit


# ---------------------------------------------------------------------------
# 바뀐 값 비교
# ---------------------------------------------------------------------------
TOP_FIELDS = ('name', 'kind', 'maker', 'model', 'qty', 'usage', 'note', 'origin')
LABELS = {'name': '장비명', 'kind': '유형', 'maker': '제조사', 'model': '모델', 'qty': '수량', 'usage': '업무',
          'note': '비고', 'origin': '기존/신규', 'data.os': 'OS', 'data.cpu': 'CPU', 'data.cpu_qty': 'CPU 수',
          'data.mem': '메모리', 'data.mem_qty': '메모리 수', 'data.mem_add': '메모리 증설', 'data.disks': '디스크',
          'data.nics': 'NIC', 'data.hbas': 'HBA', 'data.gpus': 'GPU', 'data.vm_win': 'Windows VM 수',
          'data.vm_linux': 'RHEL VM 수', 'data.vm_free': '무상 Linux VM 수', 'data.core': 'Core', 'data.sw': 'SW 수량', 'data.spec': 'Spec', 'data.active': 'Active 포트(라이선스)', 'data.pdu_amp': 'PDU 용량(A)', 'data.pdu_qty': 'PDU 수량',
          'data.version': '버전', 'data.edition': 'Edition', 'data.basis': '수량 기준', 'data.ppt_use': 'PPT 용도'}
# PPT에는 없거나 추정으로만 읽는 항목 (2026-12-14): 호스트별 OS·라이선스 매핑은 PPT 표에 없고(OS는 SW 구성도 글자로 추정),
# VM 수·Core·호스트별 SW 수량·라이선스 수량 기준은 비워 읽으며, 비고에는 VM 추정 글자가 섞임 → PPT 비교에서는 빼고 엑셀에서만 비교
PPT_SKIP = {'data.os', 'data.sw', 'data.vm_win', 'data.vm_linux', 'data.vm_free', 'data.core', 'data.basis', 'note'}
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
    """비교용 값. 디스크·NIC·HBA·GPU 같은 목록은 순서만 바뀐 것은 같은 값으로 (2026-12-14)"""
    out = {f: _norm(it.get(f)) for f in TOP_FIELDS}
    for k, v in (it.get('data') or {}).items():
        if isinstance(v, list):
            parts = sorted(json.dumps(_deep(x), ensure_ascii=False, sort_keys=True) for x in v if x not in (None, '', {}))
            out[f'data.{k}'] = json.dumps(parts, ensure_ascii=False) if parts else ''
        else:
            out[f'data.{k}'] = _norm(v)
    return out


def _get(it, path):
    if path.startswith('data.'):
        return (it.get('data') or {}).get(path[5:])
    return it.get(path)


def _squash(s):
    from .ppt_read import squash
    return squash(s)


def _auto_name(it):
    """이름을 비워 둔 줄의 자동 이름. default_name은 (이름, 용도)를 돌려준다"""
    return spec.default_name(it)[0].strip('_')


def _row_key(it):
    if it.get('block') == 'license':
        return ('License', _squash(it.get('maker')), _squash(it.get('model')))
    return ('HW', _squash(it.get('name') or _auto_name(it) or it.get('model')))


def _keyed(items):
    out, seen = {}, {}
    for it in items:
        k = _row_key(it)
        n = seen.get(k, 0)
        seen[k] = n + 1
        out[k + ((n,) if n else ())] = it
    return out


def _target(it):
    if it.get('block') == 'license':   # '제조사 · 제품명' (2026-12-15: 'Oracle Oracle Database'처럼 붙어 보이던 것)
        return ' · '.join(p for p in (_text(it.get('maker')), _text(it.get('model'))) if p) or 'License'
    return _text(it.get('name')) or _auto_name(it) or _text(it.get('model'))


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


def _read_items(data, kind, hidden=None, hw=None):
    """파일 → 구매 사양 줄 (PPT는 표에서, 엑셀은 '구매 사양' 시트에서). 읽지 못하면 None
    hidden: PPT에 숨긴 값이 없을 때 대신 쓸 원본의 숨긴 값. hw: 목록을 주면 PPT HW 자원 현황 표의 글자를 담아 줌"""
    try:
        if kind == 'pptx':
            from . import ppt_read
            out = ppt_read.read_ppt(data, ppt_read.master_lists(), hidden=hidden)
            if hw is not None:
                hw += out['hw']
            return out['items']
        from .services import _fill_formula_values, load_workbook
        # 만든 원본은 수식 결과가 저장돼 있지 않아 Core·License 합계가 비어 읽히고, 엑셀에서 저장한 수정본과 달라 보였다
        # → 비어 있으면 계산한 값으로 (2026-12-28)
        formulas = _open_xlsx(data)
        items, _ = spec.read_items(_fill_formula_values(load_workbook(data), formulas), formulas)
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
            cur['guests'].append(vals(r, resource.XL_GUEST_KIND))
    return out


def _guests_norm(gs):
    gs = [_deep(g) for g in gs or [] if isinstance(g, dict)]
    while gs and not gs[-1]:
        gs.pop()
    return json.dumps(gs, ensure_ascii=False, sort_keys=True)


def _add_text(it):
    """'줄 추가'의 수정본 칸: 라이선스는 '기존 · 19C Enterprise · 수량 1', 장비는 '서버 R760 · 수량 2' (2026-12-15)"""
    q = spec.clean_num(spec.num(it.get('qty')))
    qty = f'수량 {q}' if q not in (None, '') else ''
    if it.get('block') == 'license':
        d = it.get('data') or {}
        ver = ' '.join(_text(d.get(f)) for f in ('version', 'edition') if _text(d.get(f)))
        org = spec.ORIGIN_LABEL.get(it.get('origin'), '') if it.get('origin') else ''
        return ' · '.join(p for p in (org, ver, qty) if p) or 'License'
    return ' · '.join(p for p in (f"{spec.BLOCK_LABEL.get(it.get('block'), '')} {_text(it.get('model'))}".strip(), qty) if p)


_PPT_TAIL = re.compile(r'\s*\([^()]*(?:core|코어|ghz)[^()]*\)\s*$', re.I)
_GB_TAIL = re.compile(r'\s*\d+\s*GB\s*$', re.I)


def _same_part(a, b):
    """부품 이름의 표기만 다른지: 'Xeon 6515P (16코어, 2.3GHz)' = 'Xeon 6515P', 'RTX PRO 6000 96GB' = 'RTX PRO6000'.
    용량은 한쪽에만 적혀 있을 때만 무시 (A100 40GB와 80GB는 다른 부품)"""
    a, b = _PPT_TAIL.sub('', _text(a)), _PPT_TAIL.sub('', _text(b))
    if bool(_GB_TAIL.search(a)) != bool(_GB_TAIL.search(b)):
        a, b = _GB_TAIL.sub('', a), _GB_TAIL.sub('', b)
    return bool(a) and _squash(a) == _squash(b)


def _same_notation(path, a, b):
    """PPT에서 읽은 값이 지금 ITAM 값과 표기만 다른지 (2026-12-28: 반영하면 기준정보 이름과 어긋나 CIS 코드를 못 찾음)"""
    if path == 'data.cpu':
        return _same_part(a, b)
    if path in ('data.gpus', 'data.nics', 'data.hbas') and isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return bool(a) and all(_same_part(x.get('model'), y.get('model')) and _text(x.get('qty')) == _text(y.get('qty'))
                               for x, y in zip(a, b))
    return False


def _clean_host(s):
    """PPT 칸에서 줄이 바뀌며 끼어든 빈칸 정리: 'P4M-AGS- VDB' → 'P4M-AGS-VDB'"""
    return re.sub(r'(?<=[-_])\s+(?=\S)', '', _text(s))


def _alias_l3(C, *docs):
    """ITAM에서 25G 스위치를 L3 → L2로 고친 뒤 올린 예전 문서의 '25G L3 스위치'도 같은 줄로 (2026-12-28).
    문서에 L2 줄이 따로 있으면 다른 장비이므로 그대로 둔다"""
    for k in {k for d in docs for k in d}:
        alt = tuple(re.sub(r'25GL3(?=SWITCH|스위치)', '25GL2', x) if isinstance(x, str) else x for x in k)
        if alt != k and k not in C and alt in C and not any(alt in d for d in docs):
            C[k] = C[alt]
    return C


def _renamed_hosts(O, E, C):
    """장비명만 바뀐 줄 {새 키: 앞 키} (2026-12-28). 사라진 줄과 새로 생긴 줄의 구역·제조사·모델이 같고
    짝이 하나뿐일 때만 (여럿이면 어느 것이 바뀐 것인지 알 수 없어 추가·삭제로 둠)"""
    def sig(it):
        return it.get('block'), _squash(it.get('maker')), _squash(it.get('model'))

    def named(it):   # 스위치·Rack 등은 이름을 비워도 자동 이름이 유형을 따라 바뀜 ('25G L3 스위치' → '25G L2 스위치')
        return bool(_text(it.get('name'))) or it.get('block') in ('nw', 'etc')
    gone, new = {}, {}
    for k in O:
        if k not in E and k[0] == 'HW' and k in C and named(O[k]):
            gone.setdefault(sig(O[k]), []).append(k)
    for k in E:
        if k not in O and k[0] == 'HW' and k not in C and named(E[k]):
            new.setdefault(sig(E[k]), []).append(k)
    return {new[s][0]: gone[s][0] for s in new if s[2] and len(new[s]) == 1 and len(gone.get(s, [])) == 1}


def standard_specs(cur):
    """기준정보 '모델 Spec'에 표준이 있는 스위치·Rack·KVM 줄 {줄 id: 표준 Spec} (2026-12-28)"""
    from catalog.models import ModelSpecLink
    from .model_specs import item_group, link_key
    links = {link_key(o.group, o.maker, o.model): o.spec for o in ModelSpecLink.objects.all()}
    out = {}
    for it in cur:
        g = item_group(it)
        s = links.get(link_key(g, it.get('maker'), it.get('model'))) if g and it.get('model') else None
        if s:
            out[it['id']] = s
    return out


def _same_model(a, b):
    """같은 모델의 다른 표기인지: 'JL814A InstantON 1830' = '1830 (JL814A)' (품번이 같음)"""
    from .model_specs import norm_model
    if norm_model(a) == norm_model(b):
        return True
    parts = [{t for t in re.findall(r'[0-9A-Z]+', _text(x).upper()) if len(t) >= 5 and re.search(r'\d', t) and re.search(r'[A-Z]', t)}
             for x in (a, b)]
    return bool(parts[0] & parts[1])


def _standard_changes(cur, std):
    """지금 ITAM 줄의 Spec이 기준정보 표준과 다르면 표준으로 고치는 변경"""
    from catalog.spec_norm import split_spec
    out = []
    for it in cur:
        s, now = std.get(it['id']), _text((it.get('data') or {}).get('spec'))
        if not s or _squash(split_spec(now)[0]) == _squash(s):
            continue
        bk = f"field|{'/'.join(map(str, _row_key(it)))}|data.spec"
        out.append({'key': f'std:{bk}', 'base_key': bk, 'src': STANDARD, 'group': '구매 사양', 'type': 'field', 'path': 'data.spec',
                    'target': _target(it), 'label': 'Spec (표준)', 'before': _show('', now), 'after': s, 'current': _show('', now),
                    'value': s, 'item_id': it['id'], 'status': 'ok', 'caution': '', 'erase': False, 'can_apply': True})
    return out


def _diff_hw_table(o_hw, e_hw, cur, std):
    """HW 자원 현황 표의 기존 장비 글자 (2026-12-28). 기존 장비 줄은 숨긴 값으로 읽어 표에서 고친 글자가 비교에 안 나왔다
    → (변경, 표준 표기로 나올 것). 용도를 고친 것은 변경, 스위치·Rack 등의 모델·Spec은 표기를 ITAM 하나로 맞추므로
    문서에 어떻게 적혔고 무엇으로 나오는지 알려 주기만 한다. 아예 다른 모델로 고친 것은 '확인할 것'"""
    from catalog.spec_norm import doc_spec, split_spec
    O = {_squash(r['host']): r for r in o_hw if r['host']}
    C = _alias_l3(_keyed(cur), {('HW', h): 1 for h in O}, {('HW', _squash(r['host'])): 1 for r in e_hw})
    changes, notes, seen = [], [], set()
    for r in e_hw:
        h = _squash(r['host'])
        now, o = C.get(('HW', h)), O.get(h)
        if now is None or h in seen or r['origin'] != 'existing' or now.get('origin') != 'existing':
            continue
        seen.add(h)
        d = now.get('data') or {}

        def change(path, before, value, caution=''):
            bk = f"field|HW/{h}|{path}"
            return {'key': bk, 'group': '구매 사양', 'type': 'field', 'path': path, 'target': _target(now),
                    'label': LABELS[path], 'before': _show(path, before), 'after': _show(path, value),
                    'current': _show(path, _get(now, path)), 'value': value, 'item_id': now['id'], 'status': 'ok',
                    'caution': caution, 'erase': False, 'can_apply': True}
        use = _text(r['use'])
        if o is not None and use and _squash(use) != _squash(o['use']) and _squash(use) != _squash(d.get('ppt_use')):
            changes.append(change('data.ppt_use', o['use'], use))
        if now.get('block') not in ('nw', 'etc'):
            continue
        if not _same_model(r['model'], now.get('model')):
            if o is not None and not _same_model(r['model'], o['model']):
                changes.append(change('model', o['model'], _text(r['model']), 'PPT에 다른 모델이 적혀 있습니다. 장비가 바뀐 것이 맞는지 확인해 주세요.'))
            continue
        row = {'target': _target(now), 'standard': now['id'] in std, 'items': []}
        if _squash(r['model']) != _squash(now.get('model')):
            row['items'].append({'label': '모델', 'doc': _text(r['model']), 'value': _text(now.get('model'))})
        value = doc_spec(dict(d, spec=std[now['id']], **split_spec(d.get('spec'))[1])) if now['id'] in std else doc_spec(d)
        if _text(r['spec']) and _squash(r['spec']) != _squash(value):
            row['items'].append({'label': 'Spec', 'doc': _text(r['spec']), 'value': value})
        if row['items']:
            notes.append(row)
    return changes, notes


def _diff_items(orig, edit, sent, cur, kind, std=None):
    """사람이 바꾼 줄·칸 목록 (원본 읽은 값 ↔ 수정본 읽은 값), 지금 DB·숨긴 값과 맞대어 상태를 붙임"""
    O, E, C = _keyed(orig), _keyed(edit), _keyed(cur)
    _alias_l3(C, O, E)
    S_id = {s['id']: s for s in sent if isinstance(s, dict) and s.get('id')}
    S = _keyed([s for s in sent if isinstance(s, dict)])
    out = []
    if kind == 'pptx':
        for it in E.values():
            if it.get('block') != 'license' and it.get('name'):
                it['name'] = _clean_host(it['name'])
    hosts = _renamed_hosts(O, E, C)
    for k, ek in [(k, k) for k in O if k in E] + [(o, n) for n, o in hosts.items()]:
        fo, fe = _flat(O[k]), _flat(E[ek])
        now = C.get(k)
        if ek != k and kind == 'pptx':   # 숨긴 값은 앞 이름이라 NIC·HBA를 채우지 못함 → 지운 것으로 보지 않음
            for p in ('data.nics', 'data.hbas'):
                if not fe.get(p):
                    fe[p] = fo.get(p, '')
        for path in sorted(set(fo) | set(fe), key=lambda p: (p.startswith('data.'), p)):
            if kind == 'pptx' and path in PPT_SKIP:
                continue
            if fo.get(path, '') == fe.get(path, ''):
                continue
            ch = {'key': f"field|{'/'.join(map(str, k))}|{path}", 'group': '구매 사양', 'type': 'field', 'path': path,
                  'target': _target(E[ek]), 'label': LABELS.get(path, path),
                  'before': _show(path, _get(O[k], path)), 'after': _show(path, _get(E[ek], path)),
                  'value': _get(E[ek], path)}
            if now is None:
                out.append(ch | {'status': 'gone', 'current': '(지금 구매 사양에 없음)', 'can_apply': False})
                continue
            if path == 'data.spec' and std and now['id'] in std and _same_model(_get(E[ek], 'model'), now.get('model')):
                continue   # 표준이 있는 모델의 Spec은 문서 표기와 상관없이 기준정보 값으로 (2026-12-28)
            if path == 'model' and now.get('block') in ('nw', 'etc') and _same_model(_get(E[ek], path), now.get('model')):
                continue   # 같은 모델의 다른 표기
            fc = _flat(now).get(path, '')
            if fc == fe.get(path, ''):
                continue   # 이미 같은 값 (ITAM에서도 같게 고침)
            if kind == 'pptx' and _same_notation(path, _get(now, path), _get(E[ek], path)):
                continue
            s = S_id.get(now.get('id')) or S.get(k)
            changed = s is not None and _flat(s).get(path, '') != fc
            caution = ''
            if kind == 'xlsx' and now.get('block') == 'license' and path == 'qty':
                caution = '배포용 엑셀의 License 수량은 보유+구매 합계입니다. 구매 수량이 맞는지 확인 후 반영하세요.'
            erase = fe.get(path, '') == '' and fc != ''   # 수정본에 값이 없음 → 반영하면 ITAM 값이 지워짐 (2026-12-28)
            if erase:
                caution = '수정본에서 값을 찾지 못했습니다. 반영하면 지금 ITAM 값이 지워집니다. 일부러 지운 것이 맞을 때만 체크하세요.'
            out.append(ch | {'erase': erase, 'status': 'conflict' if changed else 'ok', 'current': _show(path, _get(now, path)),
                             'item_id': now['id'], 'caution': caution, 'can_apply': True})
    # 제조사가 같고 제품명만 바뀐 라이선스 줄 (예: Oracle 'Oracle' → 'Oracle Database', 2026-12-15) → 줄 추가·삭제 대신 '제품명' 변경
    renamed = {}
    gone_lic = [k for k in O if k not in E and k[0] == 'License']
    for k in [k for k in E if k not in O and k[0] == 'License' and k not in C]:
        old = next((o for o in gone_lic if o[1] == k[1] and o not in renamed.values()), None)
        if old is not None:
            renamed[k] = old
    for k in [k for k in E if k not in O and k not in hosts]:
        if k in C:
            continue
        old = renamed.get(k)
        now = C.get(old) if old is not None else None
        if now is not None:   # ITAM에 앞 이름으로 있는 줄 → 제품명만 고침
            out.append({'key': f"field|{'/'.join(map(str, old))}|model", 'group': '구매 사양', 'type': 'field', 'path': 'model',
                        'target': _target(O[old]), 'label': '제품명', 'before': _text(O[old].get('model')),
                        'after': _text(E[k].get('model')), 'value': E[k].get('model'), 'current': _text(now.get('model')),
                        'item_id': now['id'], 'status': 'ok', 'caution': '', 'can_apply': True})
            continue
        lic = E[k].get('block') == 'license'
        if kind != 'pptx':
            caution = ''
        elif lic:
            caution = "PPT 'SW 자원 현황' 표에서 읽은 줄입니다. 라이선스 방식·단위를 확인 후 반영하세요."
        else:
            caution = 'PPT에는 NIC·HBA 칸이 없어(배포용 엑셀에만 있음) 이 줄의 NIC·HBA는 비어 들어갑니다. 반영 뒤 구매 사양에서 채워 주세요.'
        if old is not None:
            caution = f"앞 파일의 '{_text(O[old].get('model'))}' 줄에서 제품명만 바뀐 줄입니다 (ITAM에는 아직 없음). " + caution
        out.append({'key': f"add|{'/'.join(map(str, k))}", 'group': '구매 사양', 'type': 'add', 'path': '',
                    'target': _target(E[k]), 'label': '줄 추가' + (' (제품명 변경)' if old is not None else ''),
                    'before': f"(없음 · 앞 이름 '{_text(O[old].get('model'))}')" if old is not None else '(없음)',
                    'after': _add_text(E[k]),
                    'current': '(없음)', 'value': E[k], 'status': 'ok', 'can_apply': True, 'caution': caution})
    for k in [k for k in O if k not in E]:
        now = C.get(k)
        if now is None or k in renamed.values() or k in hosts.values():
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


def _usable(dk):
    try:
        return float(dk['size']) * (float(dk['count']) - 2) * float(dk['ratio'])
    except (KeyError, TypeError, ValueError):
        return None


def _keep_ppt_ratio(o_items, e_items, cur):
    """PPT의 스토리지 가용율은 'Usable 32.3TB' 글자에서 거꾸로 셈한 근삿값이다. 사람이 디스크 개수·크기만 고치고
    Usable 글자는 그대로 두면 가용율이 엉뚱하게 바뀌어 보인다(0.701 → 0.42). Usable이 그대로면 가용율은 지금 ITAM 값으로 둔다
    (2026-12-21: PPT·엑셀을 함께 올리면 엑셀 값과 달라 둘 다 체크가 풀리던 것)"""
    O, C = _keyed(o_items), _keyed(cur)
    for k, e in _keyed(e_items).items():
        o = O.get(k)
        if e.get('block') != 'storage' or o is None:
            continue
        ed, od = (e.get('data') or {}).get('disks') or [], (o.get('data') or {}).get('disks') or []
        if len(ed) != 1 or len(od) != 1:
            continue
        ue, uo = _usable(ed[0]), _usable(od[0])
        if ue is None or uo is None or abs(ue - uo) > 0.05 + 0.002 * abs(uo):
            continue   # Usable 글자를 고침 → 사람이 바꾼 가용율
        cd = ((C.get(k) or {}).get('data') or {}).get('disks') or []
        r = cd[0].get('ratio') if len(cd) == 1 and cd[0].get('ratio') not in (None, '') else od[0].get('ratio')
        ed[0]['ratio'] = od[0]['ratio'] = r


def _upload_name(edit, kind):
    """올릴 때 파일 이름 (저장 이름은 '…_수정본'으로 바뀜) — 실행 기록에서"""
    for m in UPLOAD_LOG.finditer(edit.log or ''):
        if kind_of(m.group(1)) == kind:
            return m.group(1)
    return ''


def compare(case, edit, kinds=None, base=None):
    """수정본(ReviewOutput kind=edit, PPT·엑셀 세트)과 원본·지금 DB를 맞대어 바뀐 값 목록을 만든다.
    base (2026-12-15): None이면 파일 버전이 있는 수정본(v0.5)은 앞 버전 수정본(v0.4)과 비교, 'orig'면 ITAM이 만든 원본과"""
    from .services import case_items, diagram_data
    ks = [k for k in ('pptx', 'xlsx') if getattr(edit, k) and (kinds is None or k in kinds)]
    versions = list(case.outputs.filter(kind='gen').exclude(version='').order_by('-created_at')
                    .values_list('version', flat=True))
    report = {'output_id': edit.id, 'file_kind': '+'.join(ks), 'kinds': ks, 'version': edit.version, 'basis': '',
              'changes': [], 'gone': [], 'notes': [], 'need_version': False, 'versions': versions,
              'standard': [], 'file_version': edit.file_version, 'base': 'orig', 'base_label': '', 'prior_label': ''}
    if case.input_mode != 'FORM':
        report['notes'].append("구매 사양을 엑셀로 올린 심의건이라 바뀐 값은 반영하지 않습니다 (바탕으로만 씀). "
                               "'화면에서 입력'으로 바꾸면 비교할 수 있습니다.")
        return report
    cur = case_items(case)
    std = standard_specs(cur)
    basis = []
    for kind in ks:
        label = KIND_LABEL[kind]
        with getattr(edit, kind).open('rb') as f:
            data = f.read()
        mark = read_mark(data, kind)
        src, ver, how = origin(case, mark, _upload_name(edit, kind), kind)
        if src == 'other':
            report['notes'].append(f'{label}: 다른 심의건에서 만든 파일이라 바뀐 값을 비교하지 않습니다. 바탕으로만 씁니다.')
            continue
        version = ver if src == 'ours' else (edit.version or ver)   # 예전 파일은 올릴 때 찾은·사용자가 고른 버전
        if not version:
            report['need_version'] = True
            report['notes'].append(f'{label}: 어느 버전을 고친 파일인지 알 수 없습니다 (이번 기능 전에 만든 파일). '
                                   '아래에서 원본 버전을 골라 주세요.')
            continue
        orig = case.outputs.filter(kind='gen', version=version).first()
        if orig is None or not getattr(orig, kind):
            report['need_version'] = True
            report['notes'].append(f'{label}: v{version}로 만든 {label}이 없습니다 (파일 이름의 버전을 바꿨거나 지운 자료). '
                                   '아래에서 원본 버전을 골라 주세요.')
            continue
        report['version'] = version
        # PPT의 숨긴 값이 사라진 수정본 (다른 이름의 PPT에 옮겨 붙임·보안 프로그램·변환 등, 2026-12-28)
        # 기존 장비 사양과 NIC·HBA는 PPT 비용 표에 없어 숨긴 값으로 채워 읽는다. 원본에만 숨긴 값이 있으면
        # 수정본 쪽만 비어 '(없음)'으로 바뀐 것처럼 보이고, 반영하면 ITAM 사양이 지워졌다 → 원본의 숨긴 값으로 똑같이 채워 읽음
        hidden = None
        if kind == 'pptx' and not mark:
            with orig.pptx.open('rb') as f:
                hidden = read_mark(f.read(), kind)
            if hidden:
                mark = hidden
                report['notes'].append('PPT: 파일 안에 ITAM이 숨겨 둔 구매 사양이 없어(다른 PPT에 옮겨 붙였거나 저장할 때 지워짐), '
                                       f'v{version} 원본의 값으로 채워 비교했습니다.')
        mark = mark or {}
        if src == 'legacy':
            report['notes'].append(f"{label}: 파일 안에 버전 표시가 없어 "
                                   + ('만든 자료와 내용을 맞대어' if how == 'content' else '파일 이름으로')
                                   + f' v{version}에서 이어진 파일로 찾았습니다.'
                                   + ('' if mark.get('items') else ' 만든 뒤 ITAM에서 바뀐 칸(양쪽 변경)은 확인하지 못합니다.'))
        prev = prior_edit(case, edit, kind)
        if prev is not None:
            report['prior_label'] = f'v{prev.file_version} 수정본'
        if prev is not None and base != 'orig':
            orig = prev   # 앞 버전 수정본(v0.4)과 비교 → 이미 본 변경은 다시 나오지 않음
            report['base'] = 'edit'
            report['base_label'] = f'v{prev.file_version} 수정본'
            basis.append(f"{label} v{prev.file_version} 수정본 ({timezone.localtime(prev.created_at).strftime('%m-%d %H:%M')})")
        else:
            report['base_label'] = report['base_label'] or f'v{orig.version}'
            basis.append(f"{label} v{orig.version} ({timezone.localtime(orig.created_at).strftime('%m-%d %H:%M')})")
        with getattr(orig, kind).open('rb') as f:
            odata = f.read()
        o_hw, e_hw = [], []
        o_items, e_items = _read_items(odata, kind, hidden, o_hw), _read_items(data, kind, hidden, e_hw)
        if kind == 'pptx' and o_items is not None and e_items is not None:
            _keep_ppt_ratio(o_items, e_items, cur)
        rows = []
        if o_items is None or e_items is None:
            report['notes'].append(f'{label}: 표를 읽지 못해 구매 사양 비교를 건너뛰었습니다.')
        else:
            rows += _diff_items(o_items, e_items, mark.get('items') or [], cur, kind, std)
            if kind == 'pptx':
                more, report['standard'] = _diff_hw_table(o_hw, e_hw, cur, std)
                have = {c['key'] for c in rows}
                rows += [c for c in more if c['key'] not in have]
        if kind == 'xlsx':
            rows += _diff_res(_open_xlsx(odata), _open_xlsx(data), mark.get('res'), diagram_data(case, 'res'), cur, 'res' in mark)
        for c in rows:
            c['base_key'], c['key'], c['src'] = c['key'], f"{kind}:{c['key']}", label
        report['changes'] += rows
    if basis:
        report['changes'] += _standard_changes(cur, std)
    report['basis'] = ' · '.join(basis)
    # PPT·엑셀에서 같은 칸을 고친 경우: 값이 같으면 한 줄로, 다르면 둘 다 '확인 필요'로 (하나만 골라 반영)
    by = {}
    for c in report['changes']:
        by.setdefault(c['base_key'], []).append(c)
    drop = set()
    for same in by.values():
        if len(same) < 2:
            continue
        if len({_norm(c.get('value')) for c in same}) == 1:
            same[0]['src'] = 'PPT·엑셀'
            drop.update(c['key'] for c in same[1:])
        elif all(c['type'] == 'add' for c in same):
            # 같은 줄을 PPT·엑셀에 모두 더함 → NIC·HBA까지 있는 엑셀 줄을 씀 (2026-12-28)
            keep = next((c for c in same if c['src'] == KIND_LABEL['xlsx']), same[0])
            keep['src'] = 'PPT·엑셀'
            drop.update(c['key'] for c in same if c is not keep)
        else:
            for c in same:
                c['split'] = True
                c['caution'] = (c.get('caution') + ' ' if c.get('caution') else '') + 'PPT와 엑셀에서 다르게 고친 칸입니다. 하나만 골라 반영하세요.'
    report['changes'] = [c for c in report['changes'] if c['key'] not in drop]
    # 반영할 수 없는 줄(만든 뒤 ITAM에서 장비명이 바뀌었거나 지운 장비)은 표에서 빼고 '참고'로 (2026-12-14)
    report['gone'] = [{k: c.get(k) for k in ('src', 'target', 'label', 'before', 'after')}
                      for c in report['changes'] if c['status'] == 'gone']
    report['changes'] = [c for c in report['changes'] if c['status'] != 'gone']
    for c in report['changes']:
        # 수정본이 다음 기준이므로 바뀐 값은 기본으로 적용하고, 사람이 정해야 하는 것만 ask (2026-12-28):
        # ITAM에서도 바뀜 / 값·줄이 지워짐 / PPT와 엑셀이 다름 / 엑셀 License 합계 수량. 줄 추가의 안내(caution)는 알림일 뿐
        c['ask'] = c['status'] != 'ok' or (bool(c.get('caution')) and (c['type'] != 'add' or bool(c.get('split'))))
        c['pick'] = c['can_apply'] and not c['ask']
    report['total'] = len(cur)
    if not report['changes'] and not report['need_version'] and basis:
        report['notes'].append(f"{report['base_label'] or '원본'}과 비교해 ITAM에 반영할 값이 없습니다"
                               + (' (앞 버전에서 반영하지 않은 값은 원본과 비교해 보세요).' if report['base'] == 'edit'
                                  else ' (사람이 고친 부분은 ITAMS가 만들지 않는 쪽·칸입니다).'))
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


def apply(case, edit, keys, user=None, base=None):
    """고른 변경만 반영. 줄 id를 유지한 채 고치므로 구성도 편집값이 남는다. (반영 건수, 새 비교 결과)"""
    from .services import _save_diagram, case_items, diagram_data, save_items
    report = compare(case, edit, base=base)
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
    return len(picked), compare(case, edit, base=base)


def pending(case):
    """만들기 전 확인 (2026-12-11): 마지막으로 만든 뒤 올린 수정본(종류별 최신)에 ITAM 값과 다른 칸이 남아 있거나
    원본 버전을 몰라 비교하지 못했으면 목록. 그대로 만들면 ITAMS 표·시트는 ITAM 값으로 다시 만들어지므로(수동 값이 덮임)
    사용자가 먼저 확인하게 한다. 한 번 만들고 나면(확인하고 진행했으면) 그 수정본은 다시 묻지 않는다."""
    last = case.outputs.filter(kind='gen').order_by('-created_at').values_list('created_at', flat=True).first()
    edits = case.outputs.filter(kind='edit').order_by('-created_at')
    if last is not None:
        edits = edits.filter(created_at__gt=last)
    out, seen = [], set()
    for e in edits:
        ks = [k for k in ('pptx', 'xlsx') if getattr(e, k) and k not in seen]
        seen.update(ks)
        if not ks:
            continue
        rep = compare(case, e, ks, base='orig')   # 앞 버전에서 반영하지 않은 값도 만들면 덮이므로 원본과
        rows = [c for c in rep['changes'] if c.get('can_apply') and c.get('src') != STANDARD]   # 표준 안내는 수정본 값이 아님
        if rows or rep['need_version']:
            out.append({'output_id': e.id, 'version': rep.get('version') or e.version, 'file_kind': '+'.join(ks),
                        'count': len(rows), 'conflicts': sum(1 for c in rows if c['status'] == 'conflict'),
                        'need_version': rep['need_version'],
                        'changes': [{k: c.get(k) for k in ('group', 'target', 'label', 'after', 'current', 'status', 'src')}
                                    for c in rows[:30]]})
    return out

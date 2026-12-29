import json
import os
import tempfile
from pathlib import Path

from django.db import transaction
from django.db.models import Count
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.utils.http import content_disposition_header

from assets.services import ValidationError
from assets.views import api, body, error, require_admin_confirm
from .models import PptTemplate, ReviewCase, ReviewOutput
from catalog.models import CpuSpec, MasterList, ModelSpecLink, PartCode, ServerSlotSpec
from . import cis_info, cis_sync, master_check, master_edit, model_specs, slots, spec
from .services import (PPT_EXT, EXCEL_EXT, active_template, add_list_value, add_list_values, alias_dict, save_aliases, attach_ppt, attach_source, build_spec_excel, calc_items,
                       case_items, case_projects, check_upload, clean_rack_data, rack_payload, save_rack, clean_items, generate, preview_excel, preview_tables, use_drafts, import_items, import_master, import_ppt_items, import_ppt_excel_items, is_ppt,
                       list_dict, missing_codes, read_ppt, safe_stem, save_items, save_projects, set_source_skip, copy_case, next_version)

CASE_FIELDS = ('title', 'line', 'product', 'year', 'status', 'note', 'input_mode', 'purpose')
INPUT_MODES = [m for m, _ in ReviewCase.INPUT_CHOICES]
STATUSES = [s for s, _ in ReviewCase.STATUS_CHOICES]
STATUS_LABELS = dict(ReviewCase.STATUS_CHOICES)
STAGE_LABELS = dict(ReviewCase.STAGE_CHOICES)
# 한글 이름으로 보내도 받아 준다 (예전 화면·스크립트 호환)
STATUS_ALIASES = {label: code for code, label in ReviewCase.STATUS_CHOICES}


def _dt(v):
    return v.isoformat() if v else None


def output_name(o, kind):
    from .services import output_name as _name
    return _name(o, kind)


def output_dict(o):
    # 수정본 순번 (2026-12-14): 같은 원본 버전을 고친 수정본이 여러 개면 'v0.3 수정 1·2·3'으로 구분
    # 파일 버전이 있는 수정본(v0.5)은 같은 파일 버전끼리 센다 (2026-12-15)
    edit_no = (ReviewOutput.objects.filter(case_id=o.case_id, kind='edit', version=o.version, file_version=o.file_version,
                                           created_at__lte=o.created_at).count() if o.kind == 'edit' else 0)
    return {
        'id': o.id, 'ok': o.ok, 'log': o.log, 'created_at': _dt(o.created_at), 'version': o.version, 'kind': o.kind,
        'edit_no': edit_no, 'file_version': o.file_version,
        'created_by': o.created_by.username if o.created_by else '',
        'pptx_name': output_name(o, 'pptx') if o.pptx else '',
        'xlsx_name': output_name(o, 'xlsx') if o.xlsx else '',
    }


def case_dict(c, outputs=False):
    d = {f: getattr(c, f) for f in CASE_FIELDS}
    d.update({
        'id': c.id, 'source_name': c.source_name, 'has_source': bool(c.source_excel),
        'source_ppt_name': c.source_ppt_name if c.source_ppt else '',
        'source_skip': list(c.source_skip or []) if c.source_ppt else [],
        'base_excel_name': c.base_excel_name if c.base_excel else '',
        'source_uploaded_at': _dt(c.source_uploaded_at), 'created_at': _dt(c.created_at),
        'updated_at': _dt(c.updated_at), 'created_by': c.created_by.username if c.created_by else '',
        'status_label': STATUS_LABELS.get(c.status, c.status),
        'stage': c.stage, 'stage_label': STAGE_LABELS[c.stage],
        # 과제(PJT): 2개 이상일 때만 목록이 있다. 비어 있으면 업무명·제품 하나로 된 심의건
        'projects': case_projects(c),
        'pjts': [p.code for p in c.pjts.all()] if c.pk else [],   # PJT 코드 (견적서 메뉴 2026-12-11, ADB 심의 2026-12-15)
    })
    d['passed'] = c.passed
    from .quote_service import incident_brief, parts_state
    d['line_code'] = c.line_code
    d.update(kind=c.kind, parts_state=parts_state(c) if c.pk and c.is_parts else None, incident=incident_brief(c.incident))
    # 견적 상태 (2026-12-22 강재규): 회차·받은 업체·채택 업체와 금액. 상세에는 단가가 비는 줄도
    from .quote_service import missing_prices, quote_brief, unmapped_brief
    d['quote'] = quote_brief(c) if c.pk else {'round': None, 'quotes': [], 'adopted': None}
    if hasattr(c, 'item_count'):
        d['item_count'] = c.item_count
    else:
        d['item_count'] = c.spec_items.count() if c.pk else 0
    if outputs:
        d['quote']['missing'] = missing_prices(c) if c.pk and c.input_mode == 'FORM' else []
        d['quote']['unmapped'] = unmapped_brief(c) if c.pk and c.input_mode == 'FORM' else []
        d['outputs'] = [output_dict(o) for o in c.outputs.select_related('created_by')[:20]]
        d['next_version'] = next_version(c)   # 다음 'PPT·엑셀 만들기' 버전 (수정본 표시 옆 안내)
        # 설계 › 가SPEC에서 넘긴 건 (2026-12-29): 탭 이름·견적 카드의 '가견적 대비'에 씀
        from presales.services import prespec_brief
        d['prespec'] = prespec_brief(c) if c.pk else None
        try:   # 추진 구분 자동값 (비워 두면 이 값, 2026-12-17)
            from .services import case_items
            from .spec import purchase_kind
            d['purpose_auto'] = purchase_kind(case_items(c), c.title) if c.pk else ''
        except Exception:
            d['purpose_auto'] = ''
    else:
        d['output_count'] = getattr(c, 'output_count', None)
    return d


def clean_case(data, partial=False):
    out = {}
    for f in CASE_FIELDS:
        if f in data or not partial:
            out[f] = str(data.get(f) or '').strip()
    if 'status' in out:
        status = out['status'] or 'DRAFT'
        status = STATUS_ALIASES.get(status, status.upper())
        if status not in STATUSES:
            raise ValidationError(f"상태는 {', '.join(STATUS_LABELS.values())} 중 하나여야 합니다.")
        out['status'] = status
    if 'input_mode' in out:
        mode = out['input_mode'].upper() or 'FORM'
        if mode not in INPUT_MODES:
            raise ValidationError('구매 사양 입력 방식은 FORM(화면 입력) 또는 EXCEL(엑셀 올리기)이어야 합니다.')
        out['input_mode'] = mode
    if 'year' in out and out['year'] and not (out['year'].isdigit() and len(out['year']) == 4):
        raise ValidationError('심의 연도는 4자리 숫자로 입력해 주세요. (예: 2026)')
    return out


def _projects_of(data):
    """요청의 과제 목록 (없으면 None = 바꾸지 않음). multipart로 오면 JSON 글자"""
    if 'projects' not in data:
        return None
    rows = data.get('projects')
    if isinstance(rows, str):
        try:
            rows = json.loads(rows or '[]')
        except ValueError:
            raise ValidationError('과제 형식이 잘못되었습니다.')
    return rows


def _file_response(field, filename=None):
    if not field:
        raise Http404
    try:
        return FileResponse(field.open('rb'), as_attachment=True, filename=filename or os.path.basename(field.name))
    except FileNotFoundError:
        raise Http404


# ---------------------------------------------------------------------------
# 심의건
# ---------------------------------------------------------------------------
def board(items):
    """심의 전체 현황판: 연도별 대기·진행·완료 건수 (상태 6단계 → 3구분은 ReviewCase.STATUS_STAGE)"""
    stages = [k for k, _ in ReviewCase.STAGE_CHOICES]

    def row(year, cases):
        r = {'year': year, 'total': len(cases), **{k: 0 for k in stages},
             'by_status': {k: 0 for k in STATUSES}}
        for c in cases:
            r[c['stage']] += 1
            r['by_status'][c['status']] = r['by_status'].get(c['status'], 0) + 1
        return r

    years = sorted({c['year'] for c in items} - {''}, reverse=True)
    if any(not c['year'] for c in items):
        years.append('')   # 연도 없는 심의건
    # 상태가 하나도 없는 구분(지금은 대기)은 현황판에 보이지 않는다
    return {
        'stages': [{'key': k, 'label': label,
                    'statuses': [s for s, st in ReviewCase.STATUS_STAGE.items() if st == k]}
                   for k, label in ReviewCase.STAGE_CHOICES if k in ReviewCase.STATUS_STAGE.values()],
        'status_labels': STATUS_LABELS,
        'all': row('', items),
        'years': [row(y, [c for c in items if c['year'] == y]) for y in years],
    }


@api('GET', 'POST')
def cases(request):
    if request.method == 'GET':
        qs = ReviewCase.objects.reviews().select_related('created_by', 'incident__field_asset').prefetch_related('projects', 'pjts', 'quote_rounds__quotes').annotate(
            output_count=Count('outputs', distinct=True), item_count=Count('spec_items', distinct=True))
        tpl_path, tpl_name = active_template()
        items = [case_dict(c) for c in qs]
        return JsonResponse({'items': items, 'template': tpl_name or '', 'board': board(items)})
    # multipart(엑셀 같이 올림) 또는 JSON 둘 다 받는다
    data = request.POST if request.content_type.startswith('multipart') else body(request)
    fields = clean_case(data)
    case = ReviewCase(created_by=request.user, **fields)
    # PJT 코드 (ADB 심의, 2026-12-15): 파일을 저장하기 전에 코드부터 확인
    pjt_rows = _pjt_rows(data)
    upload = request.FILES.get('file')
    excel = request.FILES.get('excel')   # PPT와 함께 고른 엑셀 (2026-12-16): 둘을 합쳐 구매 사양을 채움
    if is_ppt(upload):
        return _create_from_ppt(request, case, upload, _projects_of(data), pjt_rows, excel=excel)
    if upload:
        info = attach_source(case, upload)
        case.input_mode = 'EXCEL'
        if not case.title:
            case.title = info.get('title') or os.path.splitext(upload.name)[0]
    if not case.title:
        raise ValidationError('업무명을 입력하거나 구매 사양 엑셀을 올려 주세요.')
    projects = _projects_of(data)
    with transaction.atomic():
        case.save()
        if projects is not None:
            save_projects(case, projects)
        if pjt_rows:
            set_pjts(case, None, pjt_rows)
        apply_line(case, data.get('line_code'))
    notice = _legacy_to_form(case, info) if upload else ''
    return JsonResponse(dict(case_dict(case, outputs=True), notice=notice), status=201)


LEGACY_NOTICE = ("2024 양식 엑셀(시트 이름 앞 번호·HBA/NIC Port 칸)이라 PPT 엔진이 바로 읽을 수 없어, "
                 "구매 사양을 화면 표로 옮기고 '화면에서 입력'으로 바꿨습니다. 올린 원본 엑셀은 그대로 보관합니다.")


def _legacy_to_form(case, info):
    """2024 양식 엑셀이면 구매 사양을 화면 표로 옮기고 '화면에서 입력'으로 (2026-12-14). 안내 문구 (아니면 '')"""
    if not (info or {}).get('legacy'):
        return ''
    saved, warnings = import_items(case)
    case.refresh_from_db()
    return LEGACY_NOTICE + (f" 확인할 것 {len(warnings)}건: " + ' / '.join(warnings[:3]) if warnings else '')


def _pjt_rows(data):
    """요청의 PJT 코드를 monday PJT 표에서 확인한 목록 (없으면 None = 바꾸지 않음)"""
    from .quote_service import pjts_of, resolve_pjts
    codes = pjts_of(data)
    return None if codes is None else resolve_pjts(codes)


def set_pjts(case, codes, rows=None):
    from .quote_service import set_pjts as _set
    return _set(case, codes, rows)


def apply_line(case, code=''):
    from .quote_service import apply_line as _apply
    return _apply(case, code)


def _create_from_ppt(request, case, upload, projects=None, pjt_rows=None, excel=None):
    """완성된 투자심의 PPT로 심의건 만들기: 업무명·라인명·제품은 비어 있으면 PPT에서, 구매 사양은 PPT 표에서 채운다

    projects: 새 심의건 창에서 과제를 2개 이상 넣었으면 그 목록. PPT에서 읽은 줄은 모두 첫 과제에 들어간다
    """
    check_upload(upload, exts=PPT_EXT, label='PPT')
    data = upload.read()
    out = read_ppt(data, upload.name)
    if excel:
        # PPT + 엑셀 함께: 엑셀 줄로 PPT의 빈 칸(NIC·HBA·코어·VM 수·스토리지 가용률 등)을 채움 (reviews/merge_src.py)
        from . import merge_src
        from .services import read_excel_items
        check_upload(excel, exts=EXCEL_EXT)
        xl_items, xl_warnings = read_excel_items(excel.read())
        excel.seek(0)
        n_ppt = len(out['items'])
        out['items'], merge_warnings = merge_src.merge(out['items'], xl_items)
        out['warnings'] = [f'PPT와 엑셀을 함께 읽어 합쳤습니다 (PPT {n_ppt}줄 + 엑셀 {len(xl_items)}줄 → {len(out["items"])}줄). '
                           'CPU·메모리 표기·License·NW 유형은 PPT, NIC·HBA·코어·VM 수·스토리지 가용률은 엑셀 값입니다.'] \
            + merge_warnings + [w for w in out['warnings'] if 'PPT에 없어 비워' not in w] + [f'(엑셀) {w}' for w in xl_warnings]
    for k in ('title', 'line', 'product'):
        if not getattr(case, k):
            setattr(case, k, (out['info'].get(k) or '')[:ReviewCase._meta.get_field(k).max_length])
    if not case.title:
        case.title = os.path.splitext(upload.name)[0][:200]
    case.input_mode = 'FORM'
    for it in out['items']:
        it['id'] = None
        it['from_source'] = True   # 원본 PPT에서 가져온 줄
    attach_ppt(case, data, upload.name)   # 내려받을 때 이 원본에 ITAMS 부분만 바꿔 끼움
    if excel:
        attach_source(case, excel)   # 함께 올린 엑셀도 원본으로 보관
    with transaction.atomic():
        case.save()
        if projects is not None:
            save_projects(case, projects)   # 줄보다 먼저: 줄 저장 때 과제가 없으면 첫 과제로 들어감
        if pjt_rows:
            set_pjts(case, None, pjt_rows)
        apply_line(case, request.POST.get('line_code'))
        save_items(case, out['items'])
    case.refresh_from_db()
    warnings = out['warnings'] + _cis_note(cis_sync.auto_fill_from_ppt(case, data, upload.name))
    return JsonResponse({**case_dict(case, outputs=True), 'import_warnings': warnings}, status=201)


def _cis_note(names):
    return [f"PPT 비용 표의 CIS 코드로 CIS 코드 관리에 {len(names)}개 품목을 채웠습니다: {', '.join(names)}"] if names else []


@api('GET', 'PUT', 'DELETE')
def case_detail(request, case_id):
    case = ReviewCase.objects.select_related('created_by').get(id=case_id)
    if request.method == 'GET':
        return JsonResponse(case_dict(case, outputs=True))
    if request.method == 'PUT':
        data = body(request)
        fields = clean_case(data, partial=True)
        if 'title' in fields and not fields['title']:
            raise ValidationError('업무명은 비워 둘 수 없습니다.')
        projects = _projects_of(data)
        pjt_rows = _pjt_rows(data)   # 'pjts'가 있을 때만 바꾼다 (빈 목록이면 모두 뺌)
        with transaction.atomic():
            for k, v in fields.items():
                setattr(case, k, v)
            case.save()
            if projects is not None:   # 과제가 2개 이상이면 심의건 '제품'은 과제 제품들로 바뀐다
                save_projects(case, projects)
            if pjt_rows is not None:
                set_pjts(case, None, pjt_rows)
            if {'pjts', 'line', 'line_code'} & set(data):   # 라인은 PJT 코드에서 (2026-12-22)
                if 'line_code' in data and not data['line_code'] and case.line_code:   # 라인을 비웠거나 코드 없이 적은 경우
                    case.line_code = ''
                    case.save()
                apply_line(case, data.get('line_code'))
        case.refresh_from_db()
        return JsonResponse(case_dict(case, outputs=True))
    require_admin_confirm(request)
    for o in case.outputs.all():
        o.pptx.delete(save=False)
        o.xlsx.delete(save=False)
    if case.source_excel:
        case.source_excel.delete(save=False)
    if case.source_ppt:
        case.source_ppt.delete(save=False)
    if case.base_excel:
        case.base_excel.delete(save=False)
    from .models import Quote
    for q in Quote.objects.filter(round__case=case).exclude(file=''):   # 올린 견적서 원본도 (2026-12-22)
        q.file.delete(save=False)
    case.delete()
    return JsonResponse({'success': True})


@api('POST')
def case_upload(request, case_id):
    case = ReviewCase.objects.get(id=case_id)
    info = attach_source(case, request.FILES.get('file'))
    case.input_mode = 'EXCEL'
    case.save()
    notice = _legacy_to_form(case, info)
    return JsonResponse(dict(case_dict(case, outputs=True), notice=notice))


@api('GET')
def case_source(request, case_id):
    return _file_response(ReviewCase.objects.get(id=case_id).source_excel)


@api('GET', 'DELETE')
def case_source_ppt(request, case_id):
    """보관한 원본 PPT 내려받기 / 빼기 (빼면 다음 PPT 만들기부터 템플릿으로 만든다)"""
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'GET':
        return _file_response(case.source_ppt)
    if case.source_ppt:
        case.source_ppt.delete(save=False)
    case.source_ppt_name = ''
    case.source_skip = []
    case.save(update_fields=['source_ppt', 'source_ppt_name', 'source_skip', 'updated_at'])
    return JsonResponse(case_dict(case, outputs=True))


@api('GET', 'DELETE')
def case_base_excel(request, case_id):
    """바탕 엑셀(수정본) 내려받기 / 빼기 (빼면 다음 만들기부터 배포용 엑셀을 새로 만든다, 2026-12-11)"""
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'GET':
        return _file_response(case.base_excel)
    if case.base_excel:
        case.base_excel.delete(save=False)
    case.base_excel_name = ''
    case.save(update_fields=['base_excel', 'base_excel_name', 'updated_at'])
    return JsonResponse(case_dict(case, outputs=True))


# ---------------------------------------------------------------------------
# 수정본 올리기 (2026-12-11): 고친 PPT·엑셀을 같은 심의건의 바탕으로 + 바뀐 값 골라 반영 (reviews/revision.py)
# ---------------------------------------------------------------------------
def _edit_output(case_id, output_id):
    return ReviewOutput.objects.select_related('case').get(id=output_id, case_id=case_id, kind='edit')


def _revision_files(request):
    files = request.FILES.getlist('file')
    if not files:
        raise ValidationError('올릴 파일을 골라 주세요.')
    if len(files) > 2:
        raise ValidationError('PPT와 배포용 엑셀을 한 개씩, 최대 두 개까지 올릴 수 있습니다.')
    if sum(f.size for f in files) > 80 * 1024 * 1024:
        raise ValidationError('파일이 너무 큽니다 (합계 80MB 이하).')
    return [(f.read(), f.name) for f in files]


@api('POST')
def case_revision_check(request, case_id):
    """수정본 올리기 전 확인 (2026-12-15) {file, force, base} → {plan, report}. 아무것도 저장하지 않음"""
    from . import revision
    case = ReviewCase.objects.get(id=case_id)
    try:
        return JsonResponse(revision.check(case, _revision_files(request), force=request.POST.get('force') in ('1', 'true'),
                                           base=request.POST.get('base') or None))
    except revision.Mismatch as e:
        return error(f'{e} 그래도 이 심의건의 바탕으로 쓸까요?', 409, mismatch=True)


@api('POST')
def case_revision(request, case_id):
    """수정본 올리기 {file: PPT·배포용 엑셀 1~2개, force, keys(JSON 목록), base} → {case, output, report, paired, applied}.
    함께 올리면 한 세트, 하나만 올리면 짝이 빈 최근 수정본에 묶음. 다른 심의건 파일이면 409 (force=1이면 그래도 올림).
    keys가 있으면 올린 뒤 그 변경을 바로 ITAM에 반영 (확인 창에서 고른 것, 2026-12-15)"""
    from . import revision
    case = ReviewCase.objects.get(id=case_id)
    files = _revision_files(request)
    try:
        keys = json.loads(request.POST.get('keys') or '[]')
    except ValueError:
        keys = []
    base = request.POST.get('base') or None
    user = request.user if request.user.is_authenticated else None
    try:
        with transaction.atomic():
            out, paired = revision.upload(case, files, user, force=request.POST.get('force') in ('1', 'true'))
            applied, report = (revision.apply(case, out, [str(k) for k in keys], user, base=base)
                               if isinstance(keys, list) and keys else (0, revision.compare(case, out, base=base)))
    except revision.Mismatch as e:
        return error(f'{e} 그래도 이 심의건의 바탕으로 쓸까요?', 409, mismatch=True)
    case.refresh_from_db()
    return JsonResponse({'case': case_dict(case, outputs=True), 'output': output_dict(out), 'paired': paired,
                         'report': report, 'applied': applied})


@api('POST')
def case_revision_version(request, case_id, output_id):
    """원본 버전 고르기 {version} → 비교 결과 (예전 파일·파일 이름을 바꿔 원본을 못 찾았을 때)"""
    from . import revision
    out = _edit_output(case_id, output_id)
    version = str(body(request).get('version') or '').strip()
    if not version:
        raise ValidationError('원본 버전을 골라 주세요.')
    revision.set_version(out.case, out, version, request.user if request.user.is_authenticated else None)
    case = ReviewCase.objects.get(id=case_id)
    return JsonResponse({'case': case_dict(case, outputs=True), 'report': revision.compare(case, out)})


@api('GET')
def case_revision_pending(request, case_id):
    """만들기 전 확인: 마지막으로 만든 뒤 올린 수정본 중 ITAM 값과 다른 칸 → {pending: [...]} (2026-12-11)"""
    from . import revision
    return JsonResponse({'pending': revision.pending(ReviewCase.objects.get(id=case_id))})


@api('GET')
def case_revision_report(request, case_id, output_id):
    from . import revision
    out = _edit_output(case_id, output_id)
    return JsonResponse(revision.compare(out.case, out, base=request.GET.get('base') or None))


@api('POST')
def case_revision_apply(request, case_id, output_id):
    """고른 변경 반영 {keys: [...]} → {applied, case, report}"""
    from . import revision
    out = _edit_output(case_id, output_id)
    keys = body(request).get('keys')
    if not isinstance(keys, list) or not keys:
        raise ValidationError('반영할 항목을 골라 주세요.')
    n, report = revision.apply(out.case, out, [str(k) for k in keys], request.user if request.user.is_authenticated else None,
                               base=body(request).get('base') or None)
    case = ReviewCase.objects.get(id=case_id)
    return JsonResponse({'applied': n, 'case': case_dict(case, outputs=True), 'report': report})


@api('POST')
def case_copy(request, case_id):
    """심의건 복사 {title, as_existing} → 새 심의건 (구매 사양·과제·구성도 편집값, 2026-12-09)"""
    case = ReviewCase.objects.get(id=case_id)
    data = body(request)
    new = copy_case(case, request.user if request.user.is_authenticated else None, data.get('title') or '',
                    as_existing=data.get('as_existing', True) is not False)
    return JsonResponse(case_dict(new, outputs=True))


@api('PUT')
def case_source_skip(request, case_id):
    """바탕 PPT에서 뺄 쪽 저장 {ids: [원본 슬라이드 id]} (미리 보기 '쪽 빼기', 2026-12-09)"""
    case = ReviewCase.objects.get(id=case_id)
    return JsonResponse({'source_skip': set_source_skip(case, body(request).get('ids'))})


@api('POST')
def case_generate(request, case_id):
    case = ReviewCase.objects.get(id=case_id)
    output = generate(case, request.user)
    return JsonResponse({'output': output_dict(output), 'case': case_dict(case, outputs=True)})


def _drafts(request):
    """미리 보기 본문의 저장 전 편집값 {drafts: {...}} (JSON 본문일 때만, 빈 요청·폼이면 없음)"""
    if not (request.content_type or '').startswith('application/json'):
        return None
    return body(request).get('drafts')


@api('POST')
def case_preview(request, case_id):
    """미리 보기: 지금 입력값으로 PPT를 만들어 표를 슬라이드별로 돌려준다 ('만든 자료'에 남기지 않음)
    본문 {drafts: {res|rack|hw|sw|ppt: data}}: 구성도 편집 창에서 아직 저장하지 않은 값으로 (2026-12-15)"""
    case = ReviewCase.objects.get(id=case_id)
    with use_drafts(case, _drafts(request)):
        return JsonResponse(preview_tables(case))


@api('POST')
def case_preview_excel(request, case_id):
    """엑셀 미리 보기: 내려받는 구매 사양 엑셀의 시트를 표로 (템플릿·PPT 없이 바로)"""
    case = ReviewCase.objects.get(id=case_id)
    with use_drafts(case, _drafts(request)):
        return JsonResponse(preview_excel(case))


@api('POST')
def case_preview_pdf(request, case_id):
    """전체 문서 검토 PDF 만들기 시작 → {job}. 본문 only(정규식) = 그 쪽만 (편집 창 '이 쪽 미리 보기'). 만들기는 요청 밖에서 (gunicorn 120초 제한·502, 2026-12-16)"""
    from . import preview_jobs
    case = ReviewCase.objects.get(id=case_id)
    drafts = _drafts(request)
    only = body(request).get('only') if (request.content_type or '').startswith('application/json') else None
    job = preview_jobs.start(case, request.user, lambda: use_drafts(case, drafts), only=only or None)
    return JsonResponse({'job': job}, status=202)


@api('GET', 'DELETE')
def case_preview_pdf_job(request, case_id, job):
    """작업 상태 {state: running|error, elapsed, error?} 또는 끝났으면 PDF (머리글 X-Preview-Meta = 쪽 제목·바탕 PPT 쪽 목록)"""
    from . import preview_jobs
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'DELETE':
        preview_jobs.cancel(case, request.user, job)
        return JsonResponse({'ok': True})
    st, pdf = preview_jobs.status(case, request.user, job)
    if st['state'] == 'error':
        raise ValidationError(st.get('error') or 'PDF를 만들지 못했습니다.')
    if not pdf:
        return JsonResponse({'state': st['state'], 'elapsed': st['elapsed']})
    if request.GET.get('pdf') != '1':
        # (2026-12-17) 끝나면 쪽 제목·바탕 PPT 쪽 목록은 JSON으로, PDF는 ?pdf=1로 따로.
        # 원인: 예전엔 이 목록을 응답 머리글(X-Preview-Meta)에 실었는데, 쪽이 많은 심의건은 머리글이 8KB를 넘어
        # nginx가 'upstream sent too big header'로 502를 냄 (PDF는 다 만들어 놓고 마지막에 실패)
        return JsonResponse({'state': 'done', 'elapsed': st['elapsed'], 'meta': st.get('meta') or {}})
    res = HttpResponse(pdf.read_bytes(), content_type='application/pdf')
    res['Content-Disposition'] = 'inline; filename="preview.pdf"'
    return res


# ---------------------------------------------------------------------------
# 구성도 편집: 랙 실장도 (2026-12-08)
# ---------------------------------------------------------------------------
@api('GET', 'PUT')
def case_rack(request, case_id):
    """GET: 자동 배치 + 저장한 편집값 + 저장한 버전, PUT {data}: 편집값 저장 (고친 값만)"""
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'PUT':
        return JsonResponse(save_rack(case, body(request).get('data') or {}, request.user))
    return JsonResponse(rack_payload(case))


@api('POST')
def case_rack_calc(request, case_id):
    """저장하지 않고 편집값으로 다시 계산 (편집 화면에서 끌거나 값을 바꿀 때)"""
    case = ReviewCase.objects.get(id=case_id)
    data = clean_rack_data(case, body(request).get('data') or {})
    from .services import rack_layout
    return JsonResponse({'data': data, 'layout': rack_layout(case, data)})


# 구성도 편집: 리소스 산정·SW 아키텍처 탭 (2026-12-08)
@api('GET', 'PUT')
def case_res(request, case_id):
    """GET: 신규 서버 줄(자동값) + 저장한 노란 칸·VM 이름, PUT {data}: 저장"""
    from .services import res_payload, save_res
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'PUT':
        return JsonResponse(save_res(case, body(request).get('data') or {}, request.user))
    return JsonResponse(res_payload(case))


@api('GET', 'PUT', 'POST')
def case_dbms(request, case_id):
    """DBMS 구성 (2026-12-15). GET: 쪽 값(자동 + 고친 칸), PUT {data}: 저장, POST {data, drafts}: 저장하지 않고 다시 계산"""
    from .services import clean_dbms_data, dbms_payload, save_dbms
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'PUT':
        return JsonResponse(save_dbms(case, body(request).get('data') or {}, request.user))
    if request.method == 'POST':
        b = body(request)
        with use_drafts(case, {k: v for k, v in (b.get('drafts') or {}).items() if k != 'dbms'}):
            return JsonResponse(dbms_payload(case, clean_dbms_data(case, b.get('data') or {})))
    return JsonResponse(dbms_payload(case))


@api('GET', 'PUT', 'POST')
def case_ppt(request, case_id):
    """PPT 문구·도형 (2026-12-15). GET: 쪽·도형 목록(자동값) + 저장한 편집값, PUT {data}: 저장,
    POST {drafts}: 저장하지 않은 다른 탭 값으로 PPT를 만들어 목록 (템플릿 필요)"""
    from .services import ppt_payload, save_ppt
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'PUT':
        return JsonResponse(save_ppt(case, body(request).get('data') or {}, request.user))
    if request.method == 'POST':
        with use_drafts(case, _drafts(request)):
            return JsonResponse(ppt_payload(case))
    return JsonResponse(ppt_payload(case))


@api('GET', 'PUT')
def case_sw(request, case_id):
    """GET: 자동 박스 + 저장한 편집값, PUT {data}: 저장 (고친 칸만)"""
    from .services import sw_payload, save_sw
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'PUT':
        return JsonResponse(save_sw(case, body(request).get('data') or {}, request.user))
    return JsonResponse(sw_payload(case))


@api('POST')
def case_sw_calc(request, case_id):
    """저장하지 않고 편집값으로 다시 계산"""
    from .services import clean_sw_data, sw_layout
    case = ReviewCase.objects.get(id=case_id)
    data = clean_sw_data(case, body(request).get('data') or {})
    return JsonResponse({'data': data, 'layout': sw_layout(case, data)})


# ---------------------------------------------------------------------------
# 화면에서 입력하는 구매 사양
# ---------------------------------------------------------------------------
def items_response(case, items, **extra):
    return JsonResponse({'items': items, 'calc': calc_items(items), 'case': case_dict(case, outputs=True), **extra})


@api('GET', 'PUT')
def case_items_view(request, case_id):
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'PUT':
        items = save_items(case, body(request).get('items'))
        case.refresh_from_db()
        return items_response(case, items)
    return items_response(case, case_items(case), sw_products=spec.SW_PRODUCTS, license_basis=spec.LICENSE_BASIS, kinds={
        'etc': spec.ETC_KINDS, 'nw': spec.NW_KINDS, 'license': spec.LICENSE_KINDS})


@api('POST')
def case_items_calc(request, case_id):
    """저장하지 않고 계산값만 (화면에서 입력하는 동안 자동 계산 표시용)"""
    ReviewCase.objects.get(id=case_id)
    items = clean_items(body(request).get('items'))
    return JsonResponse({'calc': calc_items(items)})


@api('POST')
def case_items_import(request, case_id):
    case = ReviewCase.objects.get(id=case_id)
    upload = request.FILES.get('file')
    excel = request.FILES.get('excel')   # PPT와 함께 올린 엑셀 (2026-12-16): 둘을 합쳐 읽음
    if is_ppt(upload) and excel:
        check_upload(upload, exts=PPT_EXT, label='PPT')
        check_upload(excel, exts=EXCEL_EXT)
        data = upload.read()
        items, warnings, _ = import_ppt_excel_items(case, data, upload.name, excel.read())
        excel.seek(0)
        attach_ppt(case, data, upload.name)
        attach_source(case, excel)
        case.save(update_fields=['source_ppt', 'source_ppt_name', 'source_excel', 'source_name', 'source_uploaded_at', 'updated_at'])
        case.refresh_from_db()
        warnings = list(warnings) + _cis_note(cis_sync.auto_fill_from_ppt(case, data, upload.name))
        return items_response(case, items, warnings=warnings)
    if is_ppt(upload):
        check_upload(upload, exts=PPT_EXT, label='PPT')
        data = upload.read()
        items, warnings, _ = import_ppt_items(case, data, upload.name)
        attach_ppt(case, data, upload.name)   # 다시 올리면 보관한 원본도 바꿈
        case.save(update_fields=['source_ppt', 'source_ppt_name', 'updated_at'])
        case.refresh_from_db()
        warnings = list(warnings) + _cis_note(cis_sync.auto_fill_from_ppt(case, data, upload.name))
        return items_response(case, items, warnings=warnings)
    data = None
    if upload:
        check_upload(upload, exts=EXCEL_EXT + PPT_EXT)
        data = upload.read()
    items, warnings = import_items(case, data)
    case.refresh_from_db()
    return items_response(case, items, warnings=warnings)


@api('GET')
def case_items_excel(request, case_id):
    """화면 입력값으로 만든 구매 사양 엑셀 내려받기 (PPT 없이 엑셀만)"""
    case = ReviewCase.objects.get(id=case_id)
    with tempfile.TemporaryDirectory() as tmp:
        path = build_spec_excel(case, Path(tmp) / 'spec.xlsx', for_engine=False)
        data = path.read_bytes()
    from .services import doc_name
    name = f"{doc_name(case)}.xlsx"
    resp = HttpResponse(data, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = content_disposition_header(True, name)
    return resp


@api('DELETE')
def output_delete(request, output_id):
    """만든 자료 한 건 지우기 (PPT·배포용 엑셀 파일도 함께). 지운 뒤 심의건을 돌려준다 (2026-12-08)"""
    o = ReviewOutput.objects.select_related('case').get(id=output_id)
    case = o.case
    for f in (o.pptx, o.xlsx):
        if f:
            f.delete(save=False)
    o.delete()
    return JsonResponse(case_dict(case, outputs=True))


@api('GET')
def output_file(request, output_id, kind):
    o = ReviewOutput.objects.select_related('case').get(id=output_id)
    if kind not in ('pptx', 'xlsx'):
        raise Http404
    return _file_response(getattr(o, kind), output_name(o, kind))


# ---------------------------------------------------------------------------
# PPT 템플릿
# ---------------------------------------------------------------------------
@api('GET', 'POST')
def template(request):
    if request.method == 'POST':
        upload = request.FILES.get('file')
        check_upload(upload, exts=('.pptx',), label='PPT 템플릿')
        tpl = PptTemplate(name=upload.name, uploaded_by=request.user)
        tpl.file.save(upload.name, upload, save=False)
        tpl.save()
        PptTemplate.objects.exclude(id=tpl.id).update(is_active=False)
    _, name = active_template()
    current = PptTemplate.objects.filter(is_active=True).first()
    return JsonResponse({'name': name or '', 'uploaded_at': _dt(current.uploaded_at) if current else None})


@api('GET')
def template_file(request):
    current = PptTemplate.objects.filter(is_active=True).first()
    if not current:
        return error('올려 둔 템플릿이 없습니다.', 404)
    return _file_response(current.file)


# ---------------------------------------------------------------------------
# 기준정보 (이름 관리자)
# ---------------------------------------------------------------------------
@api('GET')
def master(request):
    lists = list(MasterList.objects.all())
    cpu_lists = [m for m in lists if m.name.startswith('List_')]
    from catalog import spec_score
    spec_tbl = spec_score.table()   # CPU 사양 탭: SPEC CPU2017 점수 (칩 수별, 2026-12-15)
    out, info = {}, cis_info.Info()
    if request.GET.get('missing'):  # CIS 코드 관리: 심의건에서 'CIS 확인'으로 나오는데 품목이 없는 것
        from . import vendors
        out['missing_codes'] = cis_info.decorate(missing_codes(), info)
        out['vendors'], out['vendor_groups'] = vendors.names(), vendors.groups()
    return JsonResponse({
        **out,
        'codes': cis_info.all_codes(info),
        'lists': [list_dict(m) for m in lists],
        'cpus': [{**master_edit.cpu_dict(c, cpu_lists), 'spec': spec_tbl.chips_scores(c.name) if spec_tbl else {}}
                 for c in CpuSpec.objects.all()],
        'spec_info': ({'file': spec_tbl.snap.file_name, 'date': spec_tbl.snap.downloaded_on,
                       'count': spec_tbl.snap.row_count} if spec_tbl else None),
        'part_categories': [{'key': k, 'label': v} for k, v in master_edit.PART_CATEGORIES],
        'model_specs': [model_specs.short_dict(o) for o in ModelSpecLink.objects.all()],
    })


@api('GET')
def master_history(request):
    """기준정보 변경 이력. ?kind=codes|lists|cpus [&id=대상 id]"""
    obj_id = request.GET.get('id')
    return JsonResponse({'items': master_edit.history_rows(request.GET.get('kind', ''), int(obj_id) if obj_id else None)})


@api('POST')
def master_lists(request):
    """Part 등록: 새 선택 목록 만들기 (예: 서버모델_SUPERMICRO)"""
    d = body(request)
    return JsonResponse(list_dict(master_edit.create_list(d.get('name'), d.get('values') or [])), status=201)


@api('PUT', 'DELETE')
def master_list_detail(request, list_id):
    """Part 등록: 목록의 값 고치기(추가·이름 바꾸기·삭제·순서) / 목록 통째로 지우기(관리자 확인)"""
    m = MasterList.objects.get(id=list_id)
    if request.method == 'PUT':
        return JsonResponse(list_dict(master_edit.update_list(m, body(request).get('values'))))
    require_admin_confirm(request)
    m.delete()
    return JsonResponse({'success': True})


@api('POST')
def master_cpus(request):
    return JsonResponse(master_edit.cpu_dict(master_edit.save_cpu(body(request))), status=201)


@api('PUT', 'DELETE')
def master_cpu_detail(request, cpu_id):
    cpu = CpuSpec.objects.get(id=cpu_id)
    if request.method == 'PUT':
        return JsonResponse(master_edit.cpu_dict(master_edit.save_cpu(body(request), cpu)))
    require_admin_confirm(request)
    master_edit.delete_cpu(cpu)
    return JsonResponse({'success': True})


@api('POST')
def part_codes(request):
    """CIS 코드 관리: 품목 추가"""
    return JsonResponse(master_edit.code_dict(master_edit.save_code(body(request))), status=201)


@api('GET')
def master_check_view(request):
    """기준정보 검증: 문제 목록 (fix = 바로 정리 가능, ask = 확인 필요, info = 참고)"""
    return JsonResponse({'issues': master_check.check()})


@api('POST')
def master_check_fix(request):
    """공백·빈 값·중복만 정리하고 바뀐 내용과 남은 문제 목록을 돌려준다"""
    changes = master_check.apply_safe()
    return JsonResponse({'changes': changes, 'issues': master_check.check()})


@api('POST')
def master_import(request):
    upload = request.FILES.get('file')
    check_upload(upload)
    return JsonResponse(import_master(upload.read(), dry_run=request.POST.get('mode') == 'preview'))


@api('POST')
def master_list_add(request):
    """구매 사양 화면의 '목록에 추가': 선택 목록에 값을 더한다 (변경 이력이 남음)"""
    d = body(request)
    return JsonResponse(add_list_value(d.get('name'), d.get('value'), d.get('clock'), d.get('cores')))


@api('POST')
def master_list_add_many(request):
    """구매 사양 화면의 '목록에 없는 값 모두 추가': 여러 값을 한 번에 (전부 되거나 전부 안 되거나)"""
    return JsonResponse({'lists': add_list_values(body(request).get('items'))})


@api('GET', 'POST')
def master_aliases(request):
    """기준정보 별칭 (같은 품목의 다른 표기). GET 목록 / POST [{list_name, alias, value}] 저장"""
    from catalog.models import ValueAlias
    if request.method == 'POST':
        return JsonResponse({'items': save_aliases(body(request).get('items'))})
    return JsonResponse({'items': [alias_dict(a) for a in ValueAlias.objects.all()]})


@api('PUT', 'DELETE')
def part_code_update(request, code_id):
    """CIS 코드 관리: 품목·이름 관리자 이름·CIS 코드 고치기 / 품목 삭제(관리자 확인)"""
    p = PartCode.objects.get(id=code_id)
    if request.method == 'PUT':
        return JsonResponse(master_edit.code_dict(master_edit.save_code(body(request), p)))
    require_admin_confirm(request)
    p.delete()
    return JsonResponse({'success': True})


@api('GET')
def part_codes_excel(request):
    """CIS 코드 관리: 전체 품목 엑셀 내려받기 (분류·출처·기준일 포함)"""
    from django.utils import timezone
    res = HttpResponse(cis_sync.codes_excel(),
                       content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    res['Content-Disposition'] = content_disposition_header(True, f"CIS코드_{timezone.localdate():%Y%m%d}.xlsx")
    return res


@api('GET', 'POST')
def part_codes_monday(request):
    """monday 보드와 비교. GET: 서버가 monday API로 바로 읽기(토큰 있을 때) / POST file: 보드를 엑셀로 내보낸 파일"""
    if request.method == 'GET':
        if request.GET.get('info'):
            return JsonResponse({'api': bool(cis_sync.monday_token()), 'board_url': cis_sync.MONDAY_URL})
        rows = cis_sync.fetch_board_api()
    else:
        upload = request.FILES.get('file')
        check_upload(upload)
        rows = cis_sync.parse_board_excel(upload.read())
    res = cis_sync.compare_board(rows)
    if (request.GET.get('format') or request.POST.get('format')) == 'xlsx':   # 비교 결과를 엑셀로
        from django.utils import timezone
        out = HttpResponse(cis_sync.compare_excel(res),
                           content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        out['Content-Disposition'] = content_disposition_header(True, f"CIS_monday비교_{timezone.localdate():%Y%m%d}.xlsx")
        return out
    return JsonResponse(res)


@api('POST')
def part_codes_ppt(request):
    """심의 PPT 비용 표 CIS와 비교. case: 심의건 id (올린 원본 PPT 사용) / file: PPT 파일 (case와 같이 오면 그 심의건 품목 기준)"""
    case_id = request.POST.get('case')
    case = ReviewCase.objects.get(id=int(case_id)) if case_id else None
    upload = request.FILES.get('file')
    if upload:
        if not is_ppt(upload):
            raise ValidationError('PPT(.pptx) 파일을 올려 주세요.')
        return JsonResponse(cis_sync.compare_ppt(case, upload.read(), upload.name))
    if case is None:
        raise ValidationError('심의건이나 PPT 파일을 골라 주세요.')
    return JsonResponse(cis_sync.compare_ppt(case))


@api('POST')
def part_codes_apply(request):
    """비교표에서 고른 줄 반영 {source: monday|ppt, source_note, rows: [...]}"""
    d = body(request)
    done = cis_sync.apply(d.get('rows'), d.get('source'), str(d.get('source_note') or '')[:255])
    return JsonResponse({**done, 'codes': cis_info.all_codes()})


@api('GET')
def part_codes_fillable(request):
    """모든 심의건 원본 PPT를 한 번에 비교: 채울 수 있는 줄 + 채울 수 없는 품목과 이유"""
    return JsonResponse(cis_sync.compare_all_ppt())


@api('POST')
def part_codes_vendor_unify(request):
    """벤더 정리: 여러 표기를 하나로 {to, from: [...]}. 다음부터 그 표기로 적어도 자동으로 맞춘다"""
    from . import vendors
    d = body(request)
    res = vendors.unify(d.get('to'), d.get('from'))
    return JsonResponse({**res, 'vendors': vendors.names(), 'vendor_groups': vendors.groups(), 'codes': cis_info.all_codes()})


@api('POST')
def part_codes_fill_category(request):
    """분류가 빈 품목에 이름으로 추측한 분류 채우기"""
    n = cis_sync.fill_categories()
    return JsonResponse({'filled': n, 'codes': cis_info.all_codes()})


# ---------------------------------------------------------------------------
# 서버 모델별 PCIe 슬롯
# ---------------------------------------------------------------------------
def _server_models():
    """기준정보 서버 모델 목록 [(제조사, 모델)]"""
    out = []
    for m in MasterList.objects.filter(name__startswith='서버모델_'):
        out += [(m.name[len('서버모델_'):], str(v).strip()) for v in m.values if str(v).strip()]
    return out


@api('GET', 'POST')
def slot_specs(request):
    """GET: 슬롯 정보 목록 + 슬롯 정보가 없는 서버 모델 / POST: 모델 추가"""
    if request.method == 'POST':
        return JsonResponse(slots.spec_dict(slots.save_spec(body(request))), status=201)
    specs = list(ServerSlotSpec.objects.all())
    have = {slots.norm_model(s.model) for s in specs}
    listed = _server_models()
    listed_keys = {slots.norm_model(m) for _, m in listed}
    return JsonResponse({
        'items': [dict(slots.spec_dict(s), listed=slots.norm_model(s.model) in listed_keys) for s in specs],
        'missing': [{'maker': mk, 'model': m} for mk, m in listed if slots.norm_model(m) not in have],
        'nic_kinds': list(slots.NIC_KINDS),
    })


@api('PUT', 'DELETE')
def slot_spec_detail(request, spec_id):
    s = ServerSlotSpec.objects.get(id=spec_id)
    if request.method == 'PUT':
        return JsonResponse(slots.spec_dict(slots.save_spec(body(request), s)))
    require_admin_confirm(request)
    s.delete()
    return JsonResponse({'success': True})


@api('POST')
def slot_specs_load(request):
    """제조사 사양서 초안 중 DB에 없는 모델만 넣는다"""
    return JsonResponse(slots.load_defaults())


# ---------------------------------------------------------------------------
# NW·ETC 모델별 Spec (모델을 고르면 Spec 자동 채우기)
# ---------------------------------------------------------------------------
@api('GET', 'POST')
def model_spec_links(request):
    """GET: 모델 Spec 목록 + 연결 없는 모델 + 중복 Spec 후보 / POST: 추가"""
    if request.method == 'POST':
        return JsonResponse(model_specs.link_dict(model_specs.save_link(body(request))), status=201)
    return JsonResponse(model_specs.overview())


@api('PUT', 'DELETE')
def model_spec_link_detail(request, link_id):
    o = ModelSpecLink.objects.get(id=link_id)
    if request.method == 'PUT':
        return JsonResponse(model_specs.link_dict(model_specs.save_link(body(request), o)))
    require_admin_confirm(request)
    o.delete()
    return JsonResponse({'success': True})


@api('POST')
def model_spec_links_load(request):
    """공식 사양 초안 넣기 (화면에서 고친 모델·지운 모델은 건너뜀)"""
    return JsonResponse(model_specs.load_defaults())


@api('POST')
def model_spec_merge(request):
    """중복 Spec 합치기: {list_name, keep, drop: [...]}"""
    d = body(request)
    return JsonResponse(model_specs.merge(d.get('list_name'), d.get('keep'), d.get('drop')))


@api('GET', 'PUT')
def case_hw(request, case_id):
    """HW 아키텍처 탭. GET: 자동 박스 + 편집값, PUT {data}: 저장 (고친 값만)"""
    from .services import hw_payload, save_hw
    case = ReviewCase.objects.get(id=case_id)
    if request.method == 'PUT':
        return JsonResponse(save_hw(case, body(request).get('data') or {}, request.user))
    return JsonResponse(hw_payload(case))

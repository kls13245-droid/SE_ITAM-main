"""사내 입고 API (2026-12-15 박동인)

GET  /api/intake/                         랙 목록
POST /api/intake/racks/                   랙 만들기
GET/PUT/DELETE /api/intake/racks/<id>/    랙 자세히(장비·MAC·파일·프로젝트) / 고치기 / 지우기(장비가 없을 때만)
POST /api/intake/racks/<id>/servers/      장비 올리기
PUT/DELETE /api/intake/servers/<id>/      장비 고치기 / 지우기 (MAC·Parts 파일도 함께)
PUT  /api/intake/servers/<id>/macs/       장비 MAC 목록 통째로 저장
PUT  /api/intake/servers/<id>/memory/     장비 메모리 확정 {rows:[{gen,gb,mts,rank,width,type,qty}]} — 빈 목록이면 확정 풀기
POST /api/intake/racks/<id>/macs/paste/   붙여넣기 {text, apply, replace} — apply 없으면 미리 보기만
POST /api/intake/racks/<id>/parts/        Parts 정보: multipart file (+apply, mapping JSON, fill) — apply 없으면 읽어서 미리 보기만
POST /api/intake/files/                   파일 올리기 (multipart: kind, target, file, note)
GET/DELETE /api/intake/files/<id>/        파일 내려받기 / 지우기
GET  /api/intake/files/<id>/preview/      엑셀을 화면 표로 (팝업 보기)
POST /api/intake/racks/<id>/setup/        셋업 자료(랙 셋업 정보 엑셀)로 랙 채우기 {file_id, apply, skip[]} — apply 없으면 계획만
GET  /api/intake/receiving-docs/<id>/file/  발주·납품 비교에 올린 납품확인서 원본 내려받기 (끌어오기)
"""
from django.http import FileResponse, Http404, JsonResponse

from assets.services import ValidationError
from assets.views import api, body

from . import services as sv
from .models import IntakeFile, IntakeRack, IntakeServer


def _rack_response(rack, **extra):
    reg = getattr(rack, '_registered', None)   # 랙 저장 때 납품 확정 장비를 자동으로 올렸으면 알림
    if reg and reg['placed']:
        extra['registered'] = reg
        extra['warnings'] = list(extra.get('warnings') or []) + reg['warnings']
    return JsonResponse({'rack': sv.rack_detail(rack), 'racks': sv.rack_list(), **extra})


@api('GET')
def overview(request):
    return JsonResponse({'racks': sv.rack_list()})


@api('POST')
def racks(request):
    rack = sv.save_rack(body(request), user=request.user)
    return _rack_response(rack)


@api('GET', 'PUT', 'DELETE')
def rack_detail(request, rack_id):
    rack = IntakeRack.objects.get(id=rack_id)
    if request.method == 'GET':
        return _rack_response(rack)
    if request.method == 'PUT':
        return _rack_response(sv.save_rack(body(request), rack=rack))
    if rack.servers.exists():
        raise ValidationError('랙에 장비가 있어 지울 수 없습니다. 장비를 먼저 지우거나 옮겨 주세요.')
    for f in list(rack.files.all()):
        sv.delete_file(f)
    rack.delete()
    return JsonResponse({'racks': sv.rack_list()})


@api('POST')
def receiving(request, rack_id):
    """같은 PJT 의 납품 확정 장비 중 아직 안 올린 것을 빈 자리에 다시 올림 (2026-12-18)"""
    from .flow import register_receiving
    rack = IntakeRack.objects.get(id=rack_id)
    if not rack.pjt_code:
        raise ValidationError('이 랙에 PJT 코드가 없습니다. 랙 정보에서 PJT 를 먼저 골라 주세요.')
    res = register_receiving(rack.pjt_code)
    return _rack_response(rack, registered=res, warnings=res['warnings'])


@api('POST')
def transfer(request, rack_id):
    """셋업 끝난 장비를 사이트 현황 랙 + H/W 현황으로 넘김. dry_run=true 면 검사만 (2026-12-18)"""
    from .flow import transfer as do_transfer
    rack = IntakeRack.objects.get(id=rack_id)
    data = body(request)
    res = do_transfer(rack, data, user=request.user, dry_run=bool(data.get('dry_run')))
    if not res['done']:
        return JsonResponse({'plan': res})
    return _rack_response(rack, plan=res)


@api('POST')
def add_server(request, rack_id):
    rack = IntakeRack.objects.get(id=rack_id)
    s = sv.save_server(rack, body(request))
    return _rack_response(rack, selected=s.id, warnings=sv.server_warnings(s))


@api('PUT', 'DELETE')
def server_detail(request, server_id):
    s = IntakeServer.objects.select_related('rack').get(id=server_id)
    rack = s.rack
    if request.method == 'PUT':
        data = body(request)
        target = rack
        if data.get('rack') and int(data['rack']) != rack.id:   # 다른 사내 입고 랙으로 옮기기
            target = IntakeRack.objects.get(id=int(data['rack']))
            s.rack = target
        s = sv.save_server(target, data, server=s)
        return _rack_response(target, selected=s.id, warnings=sv.server_warnings(s))
    for f in list(s.files.all()):
        sv.delete_file(f)
    s.delete()
    return _rack_response(rack)


@api('PUT')
def server_macs(request, server_id):
    s = IntakeServer.objects.select_related('rack').get(id=server_id)
    macs = sv.replace_macs(s, body(request).get('macs'))
    return _rack_response(s.rack, selected=s.id, warnings=sv.mac_warnings(macs, s.id))


@api('PUT')
def server_memory(request, server_id):
    from .memory import save
    s = IntakeServer.objects.select_related('rack').get(id=server_id)
    save(s, body(request).get('rows'), user=request.user)
    return _rack_response(s.rack, selected=s.id)


@api('POST')
def mac_paste(request, rack_id):
    rack = IntakeRack.objects.get(id=rack_id)
    data = body(request)
    if not data.get('apply'):
        return JsonResponse({'rows': sv.parse_mac_paste(rack, data.get('text'))})
    result = sv.apply_mac_paste(rack, data.get('text'), replace=bool(data.get('replace')))
    return _rack_response(rack, result=result)


@api('POST')
def parts(request, rack_id):
    """Parts 정보 파일을 랙에 올림: 읽기 → 미리 보기(장비 짝짓기) → apply=1 이면 저장"""
    import json
    rack = IntakeRack.objects.get(id=rack_id)
    f = request.FILES.get('file')
    if request.POST.get('apply') != '1':
        return JsonResponse(sv.preview_parts(rack, f) if f else sv.check_upload(None))
    mapping = json.loads(request.POST.get('mapping') or '{}')
    res = sv.apply_parts(rack, f, mapping, fill_blank=request.POST.get('fill', '1') == '1', user=request.user)
    return _rack_response(rack, result={'servers': res['servers'], 'parts': res['parts'], 'rear_cards': res['rear_cards']},
                          warnings=res['warnings'])


@api('POST')
def files(request):
    kind = request.POST.get('kind', '')
    target = request.POST.get('target', '')
    where = IntakeFile.KIND_TARGET.get(kind)
    if where == 'rack':
        target = IntakeRack.objects.get(id=int(target))
    elif where == 'server':
        target = IntakeServer.objects.select_related('rack').get(id=int(target))
    f = sv.add_file(kind, target, request.FILES.get('file'), user=request.user, note=request.POST.get('note', ''))
    rack = f.rack or (f.server.rack if f.server_id else None)
    if rack is None:
        rack_id = request.POST.get('rack')
        rack = IntakeRack.objects.filter(id=int(rack_id)).first() if rack_id else None
    if rack is None:
        return JsonResponse({'file': sv.file_dict(f)})
    return _rack_response(rack, file=sv.file_dict(f))


@api('GET', 'DELETE')
def file_detail(request, file_id):
    f = IntakeFile.objects.select_related('rack', 'server__rack').get(id=file_id)
    if request.method == 'GET':
        try:
            return FileResponse(f.file.open('rb'), as_attachment=True, filename=f.file_name)
        except FileNotFoundError:
            raise Http404
    sv.delete_file(f)
    rack_id = request.GET.get('rack')
    rack = IntakeRack.objects.filter(id=int(rack_id)).first() if rack_id else None
    return _rack_response(rack) if rack else JsonResponse({'ok': True})


@api('GET')
def file_preview(request, file_id):
    f = IntakeFile.objects.get(id=file_id)
    if not f.file_name.lower().endswith(('.xlsx', '.xlsm')):
        raise ValidationError('엑셀(.xlsx) 파일만 화면에서 볼 수 있습니다.')
    try:
        with f.file.open('rb') as fh:
            data = sv.xlsx_preview(fh)
    except FileNotFoundError:
        raise Http404
    return JsonResponse({'file_name': f.file_name, **data})


@api('POST')
def setup_import(request, rack_id):
    rack = IntakeRack.objects.get(id=rack_id)
    data = body(request)
    f = IntakeFile.objects.get(id=int(data.get('file_id') or 0), rack=rack, kind='RACK_SETUP')
    if not data.get('apply'):
        return JsonResponse(sv.setup_plan(rack, f))
    res = sv.setup_apply(rack, f, skip=data.get('skip') or [])
    return _rack_response(rack, result={'made': res['made'], 'updated': res['updated']}, warnings=res['warnings'])


@api('GET')
def receiving_doc_file(request, doc_id):
    from receiving.models import SourceDoc
    d = SourceDoc.objects.get(id=doc_id, kind='DELIVERY')
    if not d.file:
        raise Http404
    try:
        return FileResponse(d.file.open('rb'), as_attachment=True, filename=d.file_name or None)
    except FileNotFoundError:
        raise Http404

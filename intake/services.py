"""사내 입고: 값 검사·MAC 붙여넣기 해석·화면용 데이터 (2026-12-15 박동인)"""
import re

from django.db import transaction
from django.db.models import Count
from django.utils import timezone

from assets.services import ValidationError

from .models import MAC_FIND, IntakeFile, IntakeMac, IntakePart, IntakeRack, IntakeServer, normalize_mac
from .memory import memory_dict

MAX_UPLOAD = 20 * 1024 * 1024   # nginx client_max_body_size 20m 과 맞춤
ALLOWED_EXT = {'.xlsx', '.xlsm', '.xls', '.csv', '.pdf', '.txt', '.docx', '.zip', '.png', '.jpg', '.jpeg'}


# ---------- 화면용 데이터 ----------

def file_dict(f):
    from django.utils import timezone
    return {'id': f.id, 'kind': f.kind, 'kind_label': f.get_kind_display(), 'file_name': f.file_name,
            'size': f.size, 'note': f.note, 'uploaded_at': timezone.localtime(f.uploaded_at).isoformat(),
            'uploaded_by': f.uploaded_by.username if f.uploaded_by_id else '',
            'url': f'/api/intake/files/{f.id}/'}


def mac_dict(m):
    return {'id': m.id, 'port': m.port, 'mac': m.mac, 'note': m.note}


def part_dict(p):
    return {'id': p.id, 'category': p.category, 'maker': p.maker, 'part_no': p.part_no, 'model': p.model,
            'qty': p.qty, 'serials': p.serials, 'source': p.source_id}


def server_dict(s, macs=None, files=None, parts=None, matched=None):
    """files = 이 장비의 Parts 파일 (예전 장비별로 올린 것 + 랙에 올려 짝지어진 것)"""
    files = list(files if files is not None else s.files.select_related('uploaded_by'))
    matched = list(matched if matched is not None else s.matched_files.select_related('uploaded_by'))
    seen, all_files = set(), []
    for f in files + matched:
        if f.id not in seen:
            seen.add(f.id)
            all_files.append(file_dict(f))
    return {'id': s.id, 'rack': s.rack_id, 'start_u': s.start_u, 'size_u': s.size_u, 'asset_type': s.asset_type,
            'hostname': s.hostname, 'maker': s.maker, 'model_name': s.model_name,
            'serial_number': s.serial_number or '', 'note': s.note,
            'macs': [mac_dict(m) for m in (macs if macs is not None else s.macs.all())],
            'parts': [part_dict(p) for p in (parts if parts is not None else s.parts.all())],
            'setup': s.setup or {},
            'memory': memory_dict(s),
            'receiving_unit': s.receiving_unit_id,
            'transferred_where': s.transferred_where,
            'transferred_at': timezone.localtime(s.transferred_at).isoformat() if s.transferred_at else '',
            'files': all_files}


def rack_summary(r):
    return {'id': r.id, 'name': r.name, 'purpose': r.purpose, 'pjt_code': r.pjt_code, 'location': r.location,
            'total_u': r.total_u, 'note': r.note, 'server_count': getattr(r, 'n_servers', None),
            'updated_at': timezone.localtime(r.updated_at).isoformat()}


def pjt_info(code):
    """프로젝트 쪽 정보: 기준정보 PJT(고객사·라인·제품), 표준 셋업 구성·납품확인서 파일,
    발주·납품 비교에 같은 PJT로 올린 납품확인서 (끌어오기)"""
    if not code:
        return None
    from django.utils import timezone
    from core.models import PjtCode
    from receiving.models import Project, SourceDoc
    p = PjtCode.objects.filter(code__iexact=code).order_by('-is_active', '-sales_year').first()
    files = IntakeFile.objects.filter(pjt_code__iexact=code, kind__in=('STD_SETUP', 'DELIVERY')).select_related('uploaded_by')
    recv = Project.objects.filter(project_code__iexact=code).first()
    linked = []
    if recv:
        for d in SourceDoc.objects.filter(project=recv, kind='DELIVERY').order_by('-created_at'):
            linked.append({'id': d.id, 'doc_no': d.doc_no, 'vendor': d.vendor, 'file_name': d.file_name,
                           'has_file': bool(d.file), 'created_at': timezone.localtime(d.created_at).isoformat(),
                           'url': f'/api/intake/receiving-docs/{d.id}/file/' if d.file else ''})
    return {'code': p.code if p else code, 'known': bool(p),
            'customer': p.customer if p else '', 'line': p.line if p else '', 'product': p.product if p else '',
            'name': p.raw_name if p else '',
            'files': [file_dict(f) for f in files],
            'receiving_project': recv.project_code if recv else '',
            'receiving_docs': linked,
            'reviews': linked_reviews(p.code if p else code)}


def rack_detail(r):
    servers = list(r.servers.select_related('receiving_unit__source_item', 'receiving_unit__spec_item').prefetch_related('macs', 'memories__confirmed_by', 'files__uploaded_by', 'parts', 'matched_files__uploaded_by'))
    rack_files = list(r.files.select_related('uploaded_by').prefetch_related('matched_servers'))
    parts_files = [{**file_dict(f), 'matched': [m.id for m in f.matched_servers.all()]}
                   for f in rack_files if f.kind == 'PARTS']
    return {**rack_summary(r), 'server_count': len(servers),
            'servers': [server_dict(s, list(s.macs.all()), list(s.files.all()), list(s.parts.all()),
                                    list(s.matched_files.all())) for s in servers],
            'files': [file_dict(f) for f in rack_files if f.kind == 'RACK_SETUP'],
            'parts_files': parts_files,
            'transferred': [{'id': s.id, 'hostname': s.hostname, 'model_name': s.model_name, 'asset_type': s.asset_type,
                             'serial_number': s.serial_number or '', 'where': s.transferred_where,
                             'at': timezone.localtime(s.transferred_at).isoformat() if s.transferred_at else ''}
                            for s in r.transferred_servers.order_by('-transferred_at', 'id')],
            'receiving': receiving_status(r),
            'project': pjt_info(r.pjt_code)}


def receiving_status(r):
    from .flow import receiving_status as rs
    return rs(r)


def rack_list():
    return [rack_summary(r) for r in IntakeRack.objects.annotate(n_servers=Count('servers'))]


# ---------- 값 검사 ----------

def _text(data, key, n):
    return str(data.get(key) or '').strip()[:n]


def clean_pjt(code):
    code = str(code or '').strip()
    if not code:
        return ''
    from core.models import PjtCode
    p = PjtCode.objects.filter(code__iexact=code).order_by('-is_active').first()
    if not p:
        raise ValidationError(f'기준정보 PJT 코드에 없는 코드입니다: {code}')
    return p.code


def save_rack(data, rack=None, user=None):
    name = _text(data, 'name', 50)
    if not name:
        raise ValidationError('랙 이름을 입력해 주세요.')
    if IntakeRack.objects.filter(name__iexact=name).exclude(id=rack.id if rack else None).exists():
        raise ValidationError(f"같은 이름의 사내 입고 랙이 있습니다: {name}")
    try:
        total_u = int(data.get('total_u') or (rack.total_u if rack else 42))
    except (TypeError, ValueError):
        raise ValidationError('총 U 높이는 숫자로 입력해 주세요.')
    if not 1 <= total_u <= 60:
        raise ValidationError('총 U 높이는 1~60 사이로 입력해 주세요.')
    if rack:
        top = max((s.start_u + s.size_u - 1 for s in rack.servers.all()), default=0)
        if top > total_u:
            raise ValidationError(f'U{top}까지 장비가 있어 {total_u}U로 줄일 수 없습니다.')
    rack = rack or IntakeRack(created_by=user)
    rack.name, rack.total_u = name, total_u
    rack.purpose = _text(data, 'purpose', 200)
    rack.location = _text(data, 'location', 100)
    rack.note = str(data.get('note') or '').strip()
    rack.pjt_code = clean_pjt(data.get('pjt_code'))
    rack.save()
    if rack.pjt_code:   # 같은 PJT 의 납품 확정 장비 중 아직 안 올린 것을 빈 자리에 자동 등록 (2026-12-18)
        from .flow import register_receiving
        rack._registered = register_receiving(code=rack.pjt_code)
    return rack


def save_server(rack, data, server=None):
    try:
        start_u = int(data.get('start_u') or 0)
        size_u = int(data.get('size_u') or 1)
    except (TypeError, ValueError):
        raise ValidationError('U 위치와 크기는 숫자로 입력해 주세요.')
    if start_u < 1 or size_u < 1 or start_u + size_u - 1 > rack.total_u:
        raise ValidationError(f'U 위치가 랙 범위(1~{rack.total_u}U)를 벗어납니다.')
    end_u = start_u + size_u - 1
    for o in rack.servers.exclude(id=server.id if server else None):
        if start_u <= o.start_u + o.size_u - 1 and o.start_u <= end_u:
            raise ValidationError(f"U{start_u}~U{end_u} 자리에 이미 '{o}'이(가) 있습니다.")
    asset_type = data.get('asset_type') or 'server'
    if asset_type not in dict(IntakeServer.TYPE_CHOICES):
        raise ValidationError('장비 종류가 올바르지 않습니다.')
    sn = _text(data, 'serial_number', 100)
    if sn:
        other = IntakeServer.objects.filter(serial_number__iexact=sn).exclude(id=server.id if server else None).first()
        if other:
            raise ValidationError(f"S/N {sn}은(는) 이미 '{other}'({_where(other)})에 있습니다.")
    server = server or IntakeServer(rack=rack)
    server.start_u, server.size_u, server.asset_type = start_u, size_u, asset_type
    server.hostname = _text(data, 'hostname', 150)
    server.maker = _text(data, 'maker', 50)
    server.model_name = _text(data, 'model_name', 150)
    server.serial_number = sn
    server.note = str(data.get('note') or '').strip()
    server.save()
    return server


def _where(s):
    """사내 입고 장비가 있는 곳 (넘긴 장비는 넘긴 곳)"""
    if s.rack_id:
        return f"{s.rack.name} U{s.start_u}"
    return f"사이트 현황으로 넘김: {s.transferred_where}" if s.transferred_at else '랙 없음'


def server_warnings(server):
    """막지는 않고 알려 줄 것: 호스트명이 다른 사내 입고 장비와 같음"""
    out = []
    if server.hostname:
        dup = (IntakeServer.objects.filter(hostname__iexact=server.hostname, rack__isnull=False)
               .exclude(id=server.id).select_related('rack'))
        for o in dup[:3]:
            out.append(f"호스트명 {server.hostname}이(가) {_where(o)}에도 있습니다.")
    return out


def mac_warnings(macs, server_id):
    """다른 장비에 같은 MAC이 있으면 알려 준다 (저장은 됨)"""
    values = {m['mac'] for m in macs}
    out = []
    for m in IntakeMac.objects.filter(mac__in=values).exclude(server_id=server_id).select_related('server__rack'):
        out.append(f"MAC {m.mac}이(가) {_where(m.server)} '{m.server}'에도 있습니다.")
    return out


def clean_macs(rows):
    out, errors, seen = [], [], set()
    for i, r in enumerate(rows or [], 1):
        raw = str(r.get('mac') or '').strip()
        port = str(r.get('port') or '').strip()[:60]
        if not raw and not port:
            continue
        mac = normalize_mac(raw)
        if not mac:
            errors.append(f"{i}번째 줄: MAC 주소 모양이 아닙니다 ({raw or '빈칸'})")
            continue
        if mac in seen:
            errors.append(f"{i}번째 줄: 같은 MAC이 두 번 있습니다 ({mac})")
            continue
        seen.add(mac)
        out.append({'port': port, 'mac': mac, 'note': str(r.get('note') or '').strip()[:200]})
    if errors:
        raise ValidationError(' / '.join(errors[:5]) + (f' 외 {len(errors) - 5}건' if len(errors) > 5 else ''))
    return out


@transaction.atomic
def replace_macs(server, rows):
    macs = clean_macs(rows)
    server.macs.all().delete()
    IntakeMac.objects.bulk_create([IntakeMac(server=server, order=i, **m) for i, m in enumerate(macs)])
    return macs


# ---------- MAC 붙여넣기 ----------

SPLIT = re.compile(r'\t|,|;|\s{2,}|\s*\|\s*')


def parse_mac_paste(rack, text):
    """엑셀·표를 붙여 넣은 글자를 줄마다 [장비, 포트, MAC]으로 나눈다.

    - 장비 칸: 이 랙 장비의 호스트명 또는 S/N (대소문자 무시). 비어 있으면 위 줄 장비를 이어 씀(엑셀 병합 칸).
    - MAC 칸: MAC 모양인 칸 (AA:BB.., AA-BB.., aabb.ccdd.eeff, AABBCCDDEEFF).
    - 포트 칸: 나머지 칸 중 첫 번째 (없으면 빈칸).
    MAC이 없는 줄(머리글 등)은 건너뛴다.
    """
    servers = list(rack.servers.all())
    by_key = {}
    for s in servers:
        for k in (s.hostname, s.serial_number):
            if k:
                by_key.setdefault(k.strip().lower(), s)
    rows, current = [], None
    for no, line in enumerate(str(text or '').splitlines(), 1):
        if not line.strip():
            continue
        cells = [c.strip() for c in SPLIT.split(line)]
        if len([c for c in cells if c]) < 2 and ' ' in line.strip():
            cells = [c.strip() for c in line.split()]   # 칸이 공백 한 칸으로만 나뉜 경우
        mac_i = next((i for i, c in enumerate(cells) if c and MAC_FIND.fullmatch(c)), None)
        if mac_i is None:
            continue
        srv_i = next((i for i, c in enumerate(cells) if i != mac_i and c.lower() in by_key), None)
        row = {'line': no, 'mac': normalize_mac(cells[mac_i]), 'port': '', 'server_id': None, 'server': '', 'error': ''}
        if srv_i is not None:
            current = by_key[cells[srv_i].lower()]
        elif cells and cells[0] and not MAC_FIND.fullmatch(cells[0]) and mac_i != 0:
            # 첫 칸에 무엇이 있는데 이 랙 장비가 아님 → 위 줄 장비로 잇지 않는다
            first = cells[0]
            rest = [c for i, c in enumerate(cells) if i not in (0, mac_i) and c]
            if rest:   # [모르는 장비, 포트, MAC]
                row['error'] = f"이 랙에 '{first}' 장비가 없습니다 (호스트명 또는 S/N)"
                rows.append(row)
                continue
        if current is None:
            row['error'] = '어느 장비의 MAC인지 알 수 없습니다 (줄에 호스트명이나 S/N을 넣어 주세요)'
            rows.append(row)
            continue
        others = [c for i, c in enumerate(cells) if i not in (mac_i, srv_i) and c]
        row.update(port=others[0][:60] if others else '', server_id=current.id, server=str(current))
        rows.append(row)
    return rows


@transaction.atomic
def apply_mac_paste(rack, text, replace=False):
    """해석한 줄을 장비별로 저장. replace=True면 붙여 넣은 장비의 기존 MAC을 지우고 새로, 아니면 뒤에 덧붙임(같은 MAC은 건너뜀)."""
    rows = parse_mac_paste(rack, text)
    bad = [r for r in rows if r['error']]
    if bad:
        raise ValidationError(f"{bad[0]['line']}번째 줄: {bad[0]['error']}" + (f' 외 {len(bad) - 1}줄' if len(bad) > 1 else ''))
    if not rows:
        raise ValidationError('MAC 주소가 있는 줄을 찾지 못했습니다.')
    by_server = {}
    for r in rows:
        by_server.setdefault(r['server_id'], []).append(r)
    added = skipped = 0
    for sid, items in by_server.items():
        server = IntakeServer.objects.get(id=sid, rack=rack)
        if replace:
            server.macs.all().delete()
        have = set(server.macs.values_list('mac', flat=True))
        order = server.macs.count()
        for r in items:
            if r['mac'] in have:
                skipped += 1
                continue
            IntakeMac.objects.create(server=server, order=order, port=r['port'], mac=r['mac'])
            have.add(r['mac'])
            order += 1
            added += 1
    return {'added': added, 'skipped': skipped, 'servers': len(by_server)}


# ---------- 파일 ----------

def check_upload(f):
    import os
    if f is None:
        raise ValidationError('파일을 골라 주세요.')
    if f.size > MAX_UPLOAD:
        raise ValidationError('파일이 너무 큽니다. (최대 20MB)')
    ext = os.path.splitext(f.name)[1].lower()
    if ext not in ALLOWED_EXT:
        raise ValidationError(f"올릴 수 없는 파일 형식입니다: {ext or '확장자 없음'} (엑셀·PDF·CSV·워드·ZIP·그림)")


def add_file(kind, target, f, user=None, note=''):
    """kind 에 맞는 곳(target: PJT 코드 / 랙 / 장비)에 파일을 붙인다."""
    if kind not in IntakeFile.KIND_TARGET:
        raise ValidationError('파일 종류가 올바르지 않습니다.')
    if kind == 'PARTS':
        raise ValidationError("Parts 정보는 랙 탭의 'Parts 정보 올리기'에서 읽어 장비와 짝지은 뒤 저장합니다.")
    check_upload(f)
    obj = IntakeFile(kind=kind, file_name=f.name[:255], size=f.size, uploaded_by=user, note=str(note or '')[:200])
    where = IntakeFile.KIND_TARGET[kind]
    if where == 'pjt':
        obj.pjt_code = clean_pjt(target)
        if not obj.pjt_code:
            raise ValidationError('먼저 랙에 프로젝트(PJT) 코드를 정해 주세요.')
    elif where == 'rack':
        obj.rack = target
        obj.pjt_code = target.pjt_code
    else:
        obj.server = target
        obj.pjt_code = target.rack.pjt_code
    obj.file.save(f.name, f, save=False)
    obj.save()
    return obj


def delete_file(obj):
    name = obj.file.name
    storage = obj.file.storage
    obj.delete()
    if name and storage.exists(name):
        storage.delete(name)


# ---------- Parts 정보 (랙에 올려 읽고 장비와 짝짓기, 2026-12-15) ----------

def _ext(name):
    import os
    return os.path.splitext(name or '')[1].lower()


def _server_label(s):
    return f"U{s.start_u} {s.hostname or s.model_name or '(이름 없음)'}" + (f" · {s.serial_number}" if s.serial_number else '')


def preview_parts(rack, f):
    """파일을 읽어 장비별 부품과 짝지을 랙 장비를 돌려준다 (저장 안 함).
    엑셀은 표로 읽고, PDF·CSV·TXT는 글자 안에 호스트명·S/N이 나오는 장비만 짝짓는다."""
    from . import parts_read
    check_upload(f)
    servers = list(rack.servers.all())
    data = f.read()
    ext = _ext(f.name)
    base = {'file_name': f.name,
            'servers': [{'id': s.id, 'label': _server_label(s), 'type': s.asset_type} for s in servers]}
    if ext in ('.xlsx', '.xlsm'):
        read = parts_read.read_parts_xlsx(data)
        devices = parts_read.match_devices(read['devices'], servers)
        for i, d in enumerate(devices):
            d['idx'] = i
            d['is_rack'] = d['name'].strip().lower() in ('rack', '랙')
        return {**base, 'kind': 'table', 'meta': read['meta'], 'devices': devices}
    text = parts_read.text_of(data, ext)
    return {**base, 'kind': 'text', 'matched': parts_read.match_by_text(text, servers), 'has_text': bool(text.strip())}


@transaction.atomic
def apply_parts(rack, f, mapping, fill_blank=True, user=None):
    """mapping: 표 = {장비 순번: 랙 장비 id 또는 None}, 글자 = [랙 장비 id …].
    짝지은 장비의 부품 목록을 이 파일 것으로 통째로 바꾸고, 비어 있는 S/N·제조사·모델은 파일 값으로 채운다."""
    preview = preview_parts(rack, f)
    f.seek(0)
    servers = {s.id: s for s in rack.servers.all()}
    obj = IntakeFile(kind='PARTS', rack=rack, pjt_code=rack.pjt_code, file_name=f.name[:255], size=f.size,
                     uploaded_by=user)
    obj.file.save(f.name, f, save=False)
    obj.save()
    warnings = []
    if preview['kind'] == 'text':
        ids = [int(x) for x in (mapping or []) if int(x) in servers]
        if not ids:
            raise ValidationError('짝지을 장비를 하나 이상 골라 주세요.')
        obj.matched_servers.set(ids)
        return {'file': obj, 'servers': len(ids), 'parts': 0, 'rear_cards': 0, 'warnings': warnings}
    mapping = mapping if isinstance(mapping, dict) else {}
    used, n_parts, n_rear, rear_kept = set(), 0, 0, []
    for d in preview['devices']:
        sid = mapping.get(str(d['idx']), d['server_id'])
        if not sid:
            continue
        sid = int(sid)
        if sid not in servers:
            raise ValidationError(f"'{d['name']}'을(를) 짝지을 장비가 이 랙에 없습니다.")
        if sid in used:
            raise ValidationError(f"'{servers[sid]}' 장비에 파일 장비가 두 개 짝지어졌습니다. 하나만 골라 주세요.")
        used.add(sid)
        s = servers[sid]
        s.parts.all().delete()
        IntakePart.objects.bulk_create([
            IntakePart(server=s, source=obj, order=i, category=p['category'][:50], maker=p['maker'][:60],
                       part_no=p['part_no'][:100], model=p['model'][:255], qty=p['qty'], serials=p['serials'])
            for i, p in enumerate(d['parts'])])
        n_parts += len(d['parts'])
        obj.matched_servers.add(s)
        if fill_blank:
            changed = False
            sn = d['serials'][0] if len(d['serials']) == 1 else ''
            if sn and not s.serial_number:
                other = IntakeServer.objects.filter(serial_number__iexact=sn).exclude(id=s.id).first()
                if other:
                    warnings.append(f"S/N {sn}은(는) 이미 '{other}'에 있어 '{s}'에 넣지 않았습니다.")
                else:
                    s.serial_number, changed = sn, True
            if d['maker'] and not s.maker:
                s.maker, changed = d['maker'][:50], True
            if d['model'] and not s.model_name:
                s.model_name, changed = d['model'][:150], True
            if changed:
                s.save()
        # 2026-12-21: NIC·HBA 부품 → 후면 카드 (후면이 비어 있을 때만). 위 저장보다 뒤에 (후면을 덮어쓰지 않게)
        from assets import rear_parts
        rp = rear_parts.fill_intake_server(s, d['parts'])
        n_rear += rp['made']
        if rp['left']:
            warnings.append(f"'{s}' 후면 슬롯이 모자라 카드 {len(rp['left'])}장을 넣지 못했습니다: {', '.join(rp['left'])}")
        if rp['skipped'] == 'already':
            rear_kept.append(str(s))
    if not used:
        raise ValidationError('짝지은 장비가 없습니다. 파일 장비마다 랙 장비를 골라 주세요.')
    if rear_kept:
        warnings.append(f"후면 구성이 이미 있는 장비는 그대로 두었습니다: {', '.join(rear_kept[:5])}{' 외' if len(rear_kept) > 5 else ''} "
                        "(후면 포트 칸의 「Parts에서 카드 넣기」로 다시 넣을 수 있습니다)")
    return {'file': obj, 'servers': len(used), 'parts': n_parts, 'rear_cards': n_rear, 'warnings': warnings}


# ---------- 엑셀 미리 보기 (팝업, 2026-12-15) ----------

MAX_PREVIEW_ROWS, MAX_PREVIEW_COLS = 400, 50


def _theme_colors(wb):
    """테마 색 표 (엑셀 순서: 0 밝은1, 1 어두운1, 2 밝은2, 3 어두운2, 4~9 강조1~6)."""
    import re
    xml = wb.loaded_theme.decode('utf-8', 'ignore') if wb.loaded_theme else ''
    m = re.search(r'<a:clrScheme.*?</a:clrScheme>', xml, re.S)
    out = []
    if m:
        for tag in ('dk1', 'lt1', 'dk2', 'lt2', 'accent1', 'accent2', 'accent3', 'accent4', 'accent5', 'accent6', 'hlink', 'folHlink'):
            t = re.search(rf'<a:{tag}>.*?(?:srgbClr val|lastClr)="([0-9A-Fa-f]{{6}})"', m.group(0), re.S)
            out.append(t.group(1).upper() if t else None)
    if len(out) < 4:
        out = ['000000', 'FFFFFF', '44546A', 'E7E6E6', '4472C4', 'ED7D31', 'A5A5A5', 'FFC000', '5B9BD5', '70AD47', '0563C1', '954F72']
    out[0], out[1], out[2], out[3] = out[1], out[0], out[3], out[2]
    return out


def _color(c, theme):
    """openpyxl 색 → '#RRGGBB' (테마 색·밝기 반영). 알 수 없으면 None."""
    import colorsys
    if c is None:
        return None
    try:
        if c.type == 'rgb' and isinstance(c.rgb, str) and len(c.rgb) >= 6:
            rgb = c.rgb[-6:]
        elif c.type == 'theme' and c.theme is not None and c.theme < len(theme) and theme[c.theme]:
            rgb = theme[c.theme]
        else:
            return None
        tint = c.tint or 0
        if tint:
            r, g, b = (int(rgb[i:i + 2], 16) / 255 for i in (0, 2, 4))
            h, l, s = colorsys.rgb_to_hls(r, g, b)
            l = l * (1 + tint) if tint < 0 else l + (1 - l) * tint
            r, g, b = colorsys.hls_to_rgb(h, max(0, min(1, l)), s)
            rgb = '%02X%02X%02X' % (round(r * 255), round(g * 255), round(b * 255))
        return '#' + rgb
    except Exception:
        return None


_BORDER_W = {'thin': 1, 'hair': 1, 'dotted': 1, 'dashed': 1, 'medium': 2, 'mediumDashed': 2, 'double': 3, 'thick': 3}


def _cell_style(x, theme):
    """화면에 쓸 칸 모양: 배경·글자색·굵게·정렬·테두리(위·오른·아래·왼 두께)."""
    st = {}
    if x.fill is not None and x.fill.fill_type == 'solid':
        bg = _color(x.fill.fgColor, theme)
        if bg and bg != '#FFFFFF':
            st['bg'] = bg
    f = x.font
    if f is not None:
        if f.b:
            st['b'] = 1
        if f.i:
            st['i'] = 1
        fc = _color(f.color, theme)
        if fc and fc != '#000000':
            st['fc'] = fc
    a = x.alignment
    if a is not None:
        if a.horizontal in ('center', 'centerContinuous', 'right', 'left'):
            st['h'] = 'center' if a.horizontal.startswith('center') else a.horizontal
        if a.vertical in ('top', 'bottom'):
            st['va'] = a.vertical
    bd = x.border
    if bd is not None:
        w = [_BORDER_W.get(getattr(bd, side).style, 0) if getattr(bd, side) is not None else 0
             for side in ('top', 'right', 'bottom', 'left')]
        if any(w):
            st['bd'] = w
    return st


def xlsx_preview(path_or_file):
    """엑셀을 화면 표로: 시트마다 [[{v, rs, cs, s}|None]] (None = 병합에 덮인 칸). 값은 계산된 값.
    s = styles 목록 번호 (배경·글자색·굵게·정렬·테두리, 2026-12-15 원본 모양 그대로)."""
    import datetime

    import openpyxl
    from openpyxl.utils import get_column_letter
    try:
        wb = openpyxl.load_workbook(path_or_file, data_only=True)
    except Exception:
        raise ValidationError('엑셀 파일을 열 수 없습니다.')
    sheets = []
    theme = _theme_colors(wb)
    for ws in wb.worksheets:
        if ws.sheet_state != 'visible':
            continue
        max_r, max_c = 0, 0
        for row in ws.iter_rows():
            for c in row:
                if c.value not in (None, ''):
                    max_r, max_c = max(max_r, c.row), max(max_c, c.column)
        for rng in ws.merged_cells.ranges:   # 값이 있는 병합 칸은 끝까지 보이게
            if ws.cell(rng.min_row, rng.min_col).value not in (None, ''):
                max_r, max_c = max(max_r, rng.max_row), max(max_c, rng.max_col)
        nr, nc = min(max_r, MAX_PREVIEW_ROWS), min(max_c, MAX_PREVIEW_COLS)
        span, covered = {}, set()
        for rng in ws.merged_cells.ranges:
            if rng.min_row > nr or rng.min_col > nc:
                continue
            span[(rng.min_row, rng.min_col)] = (min(rng.max_row, nr) - rng.min_row + 1, min(rng.max_col, nc) - rng.min_col + 1)
            for r in range(rng.min_row, min(rng.max_row, nr) + 1):
                for c in range(rng.min_col, min(rng.max_col, nc) + 1):
                    if (r, c) != (rng.min_row, rng.min_col):
                        covered.add((r, c))
        rows, styles, style_ix = [], [], {}

        def style_of(x, rs=1, cs=1):
            st = _cell_style(x, theme)
            if rs > 1 or cs > 1:   # 병합 칸 테두리: 오른쪽·아래는 끝 칸 기준
                end = _cell_style(ws.cell(x.row + rs - 1, x.column + cs - 1), theme).get('bd', [0, 0, 0, 0])
                bd = st.get('bd', [0, 0, 0, 0])
                bd = [bd[0], max(bd[1], end[1]), max(bd[2], end[2]), bd[3]]
                if any(bd):
                    st['bd'] = bd
            if not st:
                return None
            key = repr(sorted(st.items()))
            if key not in style_ix:
                style_ix[key] = len(styles)
                styles.append(st)
            return style_ix[key]

        for r in range(1, nr + 1):
            line = []
            for c in range(1, nc + 1):
                if (r, c) in covered:
                    line.append(None)
                    continue
                v = ws.cell(r, c).value
                if isinstance(v, datetime.datetime):
                    v = v.strftime('%Y-%m-%d %H:%M') if (v.hour or v.minute) else v.strftime('%Y-%m-%d')
                elif isinstance(v, datetime.date):
                    v = v.isoformat()
                elif isinstance(v, float):
                    v = f'{v:g}' if abs(v) < 1e15 else str(v)
                cell = {'v': '' if v is None else str(v)}
                if (r, c) in span:
                    cell['rs'], cell['cs'] = span[(r, c)]
                si = style_of(ws.cell(r, c), cell.get('rs', 1), cell.get('cs', 1))
                if si is not None:
                    cell['s'] = si
                if isinstance(ws.cell(r, c).value, (int, float)) and not isinstance(ws.cell(r, c).value, bool):
                    cell['n'] = 1   # 숫자: 정렬 지정이 없으면 오른쪽
                line.append(cell)
            rows.append(line)
        widths = [round((ws.column_dimensions[get_column_letter(c)].width or 9) * 7) for c in range(1, nc + 1)]
        sheets.append({'name': ws.title, 'rows': rows, 'widths': widths, 'styles': styles,
                       'cut': max_r > nr or max_c > nc})
    return {'sheets': sheets}


# ---------- 셋업 자료로 랙 채우기 (2026-12-15) ----------

def setup_plan(rack, file_obj):
    """랙 셋업 정보 엑셀을 읽어 장비마다: 같은 호스트명 장비가 있으면 '고침'(위치 그대로), 없으면 '새로'(자동 배치 U)."""
    from . import setup_read
    if not file_obj.file_name.lower().endswith(('.xlsx', '.xlsm')):
        raise ValidationError('셋업 자료는 엑셀(.xlsx)만 읽을 수 있습니다.')
    with file_obj.file.open('rb') as fh:
        read = setup_read.read_setup_xlsx(fh.read())
    devices = read['devices']
    existing = {s.hostname.strip().lower(): s for s in rack.servers.all() if s.hostname}
    occupied = set()
    for s in rack.servers.all():
        occupied.update(range(s.start_u, s.start_u + s.size_u))
    new = [d for d in devices if d['hostname'].strip().lower() not in existing]
    spots = setup_read.place(new, rack.total_u, occupied)
    out, k = [], 0
    for i, d in enumerate(devices):
        hit = existing.get(d['hostname'].strip().lower())
        row = {'idx': i, **d}
        if hit:
            row.update(action='update', server_id=hit.id, start_u=hit.start_u, size_u=hit.size_u)
        else:
            row.update(action='new', server_id=None, start_u=spots.get(k))
            k += 1
        out.append(row)
    return {'sheet': read['sheet'], 'file_id': file_obj.id, 'file_name': file_obj.file_name, 'devices': out}


def _setup_of(d, file_obj):
    return {'ip': d['ip'], 'bmc': d['bmc'], 'gpu': d['gpu'], 'note': d['note'], 'pjt': d['pjt'], 'vms': d['vms'],
            'file': file_obj.id, 'file_name': file_obj.file_name}


@transaction.atomic
def setup_apply(rack, file_obj, skip=()):
    plan = setup_plan(rack, file_obj)
    skip = {int(x) for x in skip or ()}
    made = updated = 0
    warnings = []
    for d in plan['devices']:
        if d['idx'] in skip:
            continue
        sn = d['sn'].strip()
        if sn and IntakeServer.objects.filter(serial_number__iexact=sn).exclude(id=d['server_id']).exists():
            warnings.append(f"S/N {sn}은(는) 이미 다른 장비에 있어 {d['hostname']}에 넣지 않았습니다.")
            sn = ''
        if d['action'] == 'update':
            s = IntakeServer.objects.get(id=d['server_id'])
            s.setup = _setup_of(d, file_obj)
            if sn and not s.serial_number:
                s.serial_number = sn
            s.save()
            updated += 1
            continue
        if d['start_u'] is None:
            warnings.append(f"{d['hostname']}: 랙에 빈자리가 없어 올리지 못했습니다.")
            continue
        IntakeServer.objects.create(rack=rack, start_u=d['start_u'], size_u=d['size_u'], asset_type=d['asset_type'],
                                    hostname=d['hostname'][:150], serial_number=sn or None,
                                    note=d['note'][:500], setup=_setup_of(d, file_obj))
        made += 1
    return {'made': made, 'updated': updated, 'warnings': warnings}


# ---------- 심의 연계 (같은 PJT 코드의 심의건, 2026-12-15) ----------

def linked_reviews(code):
    if not code:
        return []
    from django.db.models import Count, Q

    from reviews.models import ReviewCase
    qs = (ReviewCase.objects.reviews().filter(pjts__code__iexact=code).distinct()
          .annotate(n_server=Count('spec_items', filter=Q(spec_items__block='server'), distinct=True),
                    n_storage=Count('spec_items', filter=Q(spec_items__block='storage'), distinct=True),
                    n_nw=Count('spec_items', filter=Q(spec_items__block='nw'), distinct=True))
          .order_by('-updated_at'))
    return [{'id': c.id, 'title': c.title, 'product': c.product, 'line': c.line, 'year': c.year,
             'status': c.status, 'status_label': c.get_status_display(),
             'updated_at': timezone.localtime(c.updated_at).isoformat(),
             'counts': {'server': c.n_server, 'storage': c.n_storage, 'nw': c.n_nw}} for c in qs[:20]]

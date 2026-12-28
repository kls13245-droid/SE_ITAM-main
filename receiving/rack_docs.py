"""랙 화면에서 납품확인서 보기·첨부 (2026-12-28 강민수, 시안 1: 화면 위에 크게 뜨는 창)

찾는 순서
  1) 이 랙 장비 → 입고 장비(ReceivingUnit) → 프로젝트 : 그 프로젝트의 납품확인서(비교 자료 DELIVERY, 원본 파일 있는 것)
  2) 첨부 파일(DeliveryAttachment) : 이 랙에 첨부한 것 + 1)의 프로젝트에 첨부한 것
보기: PDF·그림은 그대로, 엑셀은 LibreOffice 로 PDF 로 바꿔(한 번 바꾸면 media/receiving/pdfcache 에 남김) 창 안에서 보여 준다.
파일은 서버 데이터 폴더(media)에만 있다 (고객 문서라 Git 에 넣지 않음).
"""
import mimetypes
import shutil
import tempfile
from pathlib import Path

from django.conf import settings

from assets.services import ValidationError

from .models import DeliveryAttachment, Project, SourceDoc

MAX_ATTACH = 30 * 1024 * 1024          # 스캔 PDF 는 커서 비교 자료(10MB)보다 넉넉히
ALLOWED_EXT = ('.pdf', '.xlsx', '.xlsm', '.xls', '.png', '.jpg', '.jpeg')
EXCEL_EXT = ('.xlsx', '.xlsm', '.xls')


def _ext(name):
    return Path(name or '').suffix.lower()


def rack_projects(rack):
    """이 랙 장비와 연결된 프로젝트 → 랙 안 장비 수 (입고 장비가 연결된 것만)"""
    from assets.models import ServerAsset
    counts = {}
    for code in ServerAsset.objects.filter(rack=rack, receiving_unit__isnull=False).values_list('receiving_unit__project_id', flat=True):
        counts[code] = counts.get(code, 0) + 1
    projects = {p.project_code: p for p in Project.objects.filter(project_code__in=counts)}
    return [(projects[c], n) for c, n in sorted(counts.items(), key=lambda x: (-x[1], x[0])) if c in projects]


def _doc_item(d):
    return {'key': f'doc-{d.id}', 'kind': 'doc', 'id': d.id, 'project_code': d.project_id, 'project_name': d.project.name,
            'title': f"납품확인서{' · ' + d.doc_no if d.doc_no else ''}", 'file_name': d.file_name or Path(d.file.name).name,
            'date': d.received_on.isoformat() if d.received_on else d.created_at.date().isoformat(),
            'by': d.created_by.username if d.created_by_id else '', 'ext': _ext(d.file_name or d.file.name),
            'source': '발주·납품 비교', 'deletable': False}


def _att_item(a, rack):
    return {'key': f'att-{a.id}', 'kind': 'att', 'id': a.id, 'project_code': a.project_id or '',
            'project_name': a.project.name if a.project_id else '', 'title': a.note or a.file_name, 'file_name': a.file_name,
            'date': a.uploaded_at.date().isoformat(), 'by': a.uploaded_by.username if a.uploaded_by_id else '',
            'ext': _ext(a.file_name), 'source': '이 랙에 첨부' if a.rack_id == rack.id else '같은 프로젝트의 다른 랙에 첨부',
            'deletable': True}


def rack_docs(rack):
    linked = rack_projects(rack)
    codes = [p.project_code for p, _ in linked]
    docs = (SourceDoc.objects.select_related('project', 'created_by')
            .filter(project_id__in=codes, kind='DELIVERY').exclude(file='').order_by('-received_on', '-id'))
    from django.db.models import Q
    atts = (DeliveryAttachment.objects.select_related('project', 'uploaded_by')
            .filter(Q(rack=rack) | Q(project_id__in=codes)).order_by('-uploaded_at'))
    return {'projects': [{'project_code': p.project_code, 'name': p.name, 'customer': p.customer, 'units_in_rack': n}
                         for p, n in linked],
            'files': [_doc_item(d) for d in docs] + [_att_item(a, rack) for a in atts]}


def attach(rack, f, project_code, note, user):
    if f is None:
        raise ValidationError('첨부할 파일을 골라 주세요.')
    if _ext(f.name) not in ALLOWED_EXT:
        raise ValidationError('PDF·엑셀·그림(PNG·JPG) 파일만 첨부할 수 있습니다.')
    if f.size > MAX_ATTACH:
        raise ValidationError('파일이 너무 큽니다. (최대 30MB)')
    project = Project.objects.get(project_code=project_code) if project_code else None
    a = DeliveryAttachment(rack=rack, project=project, file_name=f.name[:255], note=(note or '').strip()[:200], uploaded_by=user)
    a.file.save(f.name, f, save=False)
    a.save()
    return a


def file_of(kind, obj_id):
    """(FieldFile, 보여 줄 이름)"""
    if kind == 'doc':
        d = SourceDoc.objects.get(id=obj_id, kind='DELIVERY')
        if not d.file:
            raise ValidationError('이 납품확인서에는 원본 파일이 없습니다.')
        return d.file, d.file_name or Path(d.file.name).name
    if kind == 'att':
        a = DeliveryAttachment.objects.get(id=obj_id)
        return a.file, a.file_name
    raise ValidationError('알 수 없는 파일입니다.')


def view_bytes(kind, obj_id):
    """창에서 볼 내용 (bytes, content_type, 이름). 엑셀은 PDF 로 바꿔서."""
    f, name = file_of(kind, obj_id)
    path = Path(f.path)
    if not path.exists():
        raise ValidationError('서버에서 파일을 찾을 수 없습니다. 다시 첨부해 주세요.')
    if _ext(name) not in EXCEL_EXT:
        ctype = mimetypes.guess_type(name)[0] or 'application/octet-stream'
        return path.read_bytes(), ctype, name
    cache = Path(settings.MEDIA_ROOT) / 'receiving' / 'pdfcache' / f"{kind}-{obj_id}-{int(path.stat().st_mtime)}.pdf"
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(_excel_to_pdf(path))
    return cache.read_bytes(), 'application/pdf', f"{Path(name).stem}.pdf"


def _excel_to_pdf(path):
    from reviews.services import run_soffice, soffice_lock, soffice_path
    exe = soffice_path()
    if not exe:
        raise ValidationError('서버에 LibreOffice 가 없어 엑셀을 PDF로 바꿀 수 없습니다. 「내려받기」로 열어 주세요.')
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"src{path.suffix.lower()}"
        shutil.copy(path, src)
        with soffice_lock():
            run_soffice([exe, '--headless', '--convert-to', 'pdf', '--outdir', tmp, str(src)], tmp)
        out = Path(tmp) / 'src.pdf'
        if not out.exists():
            raise ValidationError('엑셀을 PDF로 바꾸지 못했습니다. 「내려받기」로 열어 주세요.')
        return out.read_bytes()


def delete_attachment(a):
    a.file.delete(save=False)
    a.delete()

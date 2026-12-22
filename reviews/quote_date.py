"""견적 단가의 기준일 (2026-12-22 강재규)

파츠별 최신 단가의 '최신'은 MiSM 등록일이 아니라 견적 파일의 날짜로 정한다.
  1) 파일 이름의 날짜 (예: 260807_…, TNI26_0616_…, 2026-08-07, 20260807)
  2) 파일이 만들어진 날짜 (엑셀 문서 속성 created. 서버에 올리면 OS 날짜는 사라지므로 문서 안 값을 씀)
  3) 견적서 안의 견적일 → 4) 등록일 (앞의 것이 없을 때만)
사람이 고친 날짜(manual)는 다시 계산하지 않는다.
"""
import re
import zipfile
from datetime import date, datetime, timedelta

from django.utils import timezone

_SEP = r'[-_. ]?'
_PATTERNS = (
    re.compile(rf'(?<!\d)(20\d\d){_SEP}(\d\d){_SEP}(\d\d)(?!\d)'),
    re.compile(r'(?<!\d)(20\d\d)\s*[년.\-_/]\s*(\d{1,2})\s*[월.\-_/]\s*(\d{1,2})(?!\d)'),
    re.compile(rf'(?<!\d)(\d\d){_SEP}(\d\d){_SEP}(\d\d)(?!\d)'),
)
MIN_YEAR = 2015


def _valid(y, m, d, limit):
    y = int(y)
    try:
        v = date(y if y > 99 else 2000 + y, int(m), int(d))
    except ValueError:
        return None
    return v if v.year >= MIN_YEAR and v <= limit else None


def date_from_name(name, limit=None):
    """파일 이름의 날짜. 여러 개면 가장 늦은 날짜 (예: 260807_…_수정260810). 올린 날보다 뒤인 값은 날짜로 보지 않음"""
    limit = (limit or timezone.localdate()) + timedelta(days=1)
    text = re.sub(r'\.[A-Za-z]{3,4}$', '', str(name or ''))
    found = []
    for pat in _PATTERNS:
        for m in pat.finditer(text):
            v = _valid(*m.groups(), limit)
            if v:
                found.append(v)
        text = pat.sub(' ', text)   # 네 자리 연도로 읽은 글자를 두 자리로 다시 읽지 않게
    return max(found) if found else None


def date_from_file(fileobj, limit=None):
    """엑셀 문서 속성의 만든 날짜 (한국 시각). 없거나 못 읽으면 None"""
    limit = (limit or timezone.localdate()) + timedelta(days=1)
    try:
        fileobj.seek(0)
        with zipfile.ZipFile(fileobj) as z:
            xml = z.read('docProps/core.xml').decode('utf-8', 'replace')
        m = re.search(r'<dcterms:created[^>]*>\s*([^<]+?)\s*</dcterms:created>', xml)
        t = datetime.fromisoformat(m.group(1).replace('Z', '+00:00'))
        v = timezone.localdate(t) if t.tzinfo else t.date()
        return v if v.year >= MIN_YEAR and v <= limit else None
    except Exception:
        return None
    finally:
        try:
            fileobj.seek(0)
        except Exception:
            pass


def price_date(file_name, fileobj=None, quote_date=None, uploaded=None):
    """(기준일, 출처). 출처: name·file·quote·upload"""
    uploaded = uploaded or timezone.localdate()
    v = date_from_name(file_name, uploaded)
    if v:
        return v, 'name'
    v = date_from_file(fileobj, uploaded) if fileobj is not None else None
    if v:
        return v, 'file'
    return (quote_date, 'quote') if quote_date else (uploaded, 'upload')

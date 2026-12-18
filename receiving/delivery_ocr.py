"""스캔본(이미지) 납품확인서 읽기 — OCR (2026-12-18 강민수: 투비던아이티 「물품납품(설치) 인수 확인서」 스캔 PDF)

글자가 없는 PDF(스캔본)를 쪽마다 300dpi 그림으로 바꿔 tesseract 로 읽는다.
- 표 머리(PRODUCT ID / MODEL NAME / Q'TY / REMARK)에서 열 위치를 잡고, 글자 줄(행)을 찾아 행마다 읽는다
- 회색 망점 바탕 줄(묶음 머리: 'H-IRIS-MST-A, S  DL340gen12 …', '기존 장비 GPU추가', 'HA 소프트웨어' …)은
  망점을 지운 뒤 한글+영어로 읽고, 보통 줄은 원본 그대로 영어로 읽는다 (그래야 품번·모델이 정확)
- 수량은 Q'TY 칸의 숫자만 잘라 따로 읽는다 ('1' 을 '4' 로 잘못 읽는 일을 줄이려고)
- REMARK 칸의 S/N 은 손글씨라 읽지 않는다 → 입고 장비에서 직접 넣음 (warnings 로 알림)
결과는 delivery_pdf.parse_lines 가 읽는 글자 줄 목록 (투비던아이티형 글자 PDF 와 같은 모양).

서버 준비 (스캔본을 읽을 때만 필요):
  dnf install tesseract tesseract-langpack-kor   (또는 apt install tesseract-ocr tesseract-ocr-kor)
  pip install opencv-python-headless
없으면 OcrUnavailable — 화면에 설치 안내를 보여 주고, 글자 PDF·엑셀·붙여넣기는 그대로 된다.
"""
import io
import os
import re
import shutil
import subprocess

from assets.services import ValidationError

DPI = 300
INSTALL_HINT = ('스캔본(그림) PDF 입니다. 서버에 글자 읽기(OCR) 프로그램이 없어 읽지 못했습니다. '
                '관리자가 서버에 tesseract(한글 포함)와 opencv 를 설치하면 읽을 수 있습니다 '
                '(dnf install tesseract tesseract-langpack-kor, pip install opencv-python-headless). '
                '지금은 PDF 내용을 「붙여넣기」로 넣어 주세요.')


class OcrUnavailable(ValidationError):
    def __init__(self, msg=INSTALL_HINT):
        super().__init__(msg)


def available():
    """(사용 가능, 한글 가능)"""
    if not shutil.which('tesseract'):
        return False, False
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
    except ImportError:
        return False, False
    try:
        langs = subprocess.run(['tesseract', '--list-langs'], capture_output=True, text=True, timeout=20).stdout
    except Exception:
        return False, False
    return 'eng' in langs, 'kor' in langs


def _tess(img, psm=7, lang='eng', extra=()):
    import cv2
    ok, buf = cv2.imencode('.png', img)
    r = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', str(psm), '-l', lang, *extra],
                       input=buf.tobytes(), capture_output=True, timeout=60, env=os.environ.copy())
    return r.stdout.decode('utf-8', 'ignore').strip()


def _row_words(img):
    """한 행 → [(왼쪽 x, 낱말)] (tesseract tsv, 한 줄로 읽기)"""
    import csv
    import cv2
    ok, buf = cv2.imencode('.png', img)
    r = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', '7', '-l', 'eng', 'tsv'],
                       input=buf.tobytes(), capture_output=True, timeout=60)
    rows = csv.DictReader(io.StringIO(r.stdout.decode('utf-8', 'ignore')), delimiter='\t', quoting=csv.QUOTE_NONE)
    return [(int(w['left']), w['text'].strip()) for w in rows if (w.get('text') or '').strip()]


def _tsv_words(gray):
    import csv
    import cv2
    ok, buf = cv2.imencode('.png', gray)
    r = subprocess.run(['tesseract', 'stdin', 'stdout', '--psm', '6', '-l', 'eng', 'tsv'],
                       input=buf.tobytes(), capture_output=True, timeout=120)
    rows = csv.DictReader(io.StringIO(r.stdout.decode('utf-8', 'ignore')), delimiter='\t', quoting=csv.QUOTE_NONE)
    return [w for w in rows if (w.get('text') or '').strip()]


def _columns(gray):
    """표 머리 글자 위치 → {'p','m','q','r': (왼쪽, 위, 오른쪽)}. 머리가 없으면 None"""
    found = {}
    for w in _tsv_words(gray):
        u = w['text'].upper().replace('’', "'").replace('‘', "'")
        key = ('p' if u == 'PRODUCT' else 'm' if u == 'MODEL' else 'r' if u == 'REMARK'
               else 'q' if re.fullmatch(r"Q.?T[YV]", u) else None)
        if key and key not in found:
            left, top = int(w['left']), int(w['top'])
            found[key] = (left, top, left + int(w['width']))
    if 'm' not in found or ('q' not in found and 'r' not in found):
        return None
    if 'q' not in found:   # Q'TY 를 못 읽으면 쪽 너비 비율로
        c = int(gray.shape[1] * 0.69)
        found['q'] = (c - 35, found['m'][1], c + 35)
    return found


def _clean(gray):
    """회색 망점 바탕을 지운 흑백 그림 (글자는 남김)"""
    import cv2
    import numpy as np
    bl = cv2.bilateralFilter(gray, 9, 75, 75)
    b = np.where(bl < 140, 0, 255).astype('uint8')
    inv = 255 - b
    lines = cv2.morphologyEx(inv, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (120, 1)))
    return 255 - cv2.subtract(inv, lines)


def _text_rows(gray, x0, x1, y0):
    """글자 줄(행) 위치 [(위, 아래)]: 진한 점에서 긴 가로줄(밑줄·표 선)을 빼고 세로로 모은다"""
    import cv2
    import numpy as np
    raw = np.where(gray < 170, 255, 0).astype('uint8')
    raw = cv2.morphologyEx(raw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (2, 2)))
    lines = cv2.morphologyEx(raw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (120, 1)))
    ink = (cv2.subtract(raw, lines)[:, x0:x1] > 0).sum(axis=1)
    out, y, h = [], y0, len(ink)
    while y < h:
        if ink[y] > 3:
            s = y
            while y < h and ink[y] > 3:
                y += 1
            if y - s >= 14:
                out.append((s, y))
        y += 1
    return out


def _shaded(region):
    return float(((region > 175) & (region < 240)).mean()) > 0.35


def _qty(gray, s, e, x0, x1):
    """Q'TY 칸 숫자만 잘라 크게 키워 읽는다"""
    import cv2
    import numpy as np
    c = gray[max(0, s - 6):e + 6, x0:x1]
    if _shaded(c) or float(((c > 175) & (c < 245)).mean()) > 0.25:   # 노란 칠·회색 바탕
        c = _clean(c)
    bw = np.where(c < 175, 255, 0).astype('uint8')
    lines = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (30, 1)))
    bw = cv2.subtract(bw, lines)
    n, _, st, _ = cv2.connectedComponentsWithStats(bw)
    boxes = [st[i] for i in range(1, n) if st[i][4] > 12 and st[i][3] > 10 and st[i][2] < 60]
    if not boxes:
        return ''
    xa, ya = min(b[0] for b in boxes), min(b[1] for b in boxes)
    xb, yb = max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)
    if len(boxes) == 1 and boxes[0][2] / max(1, boxes[0][3]) < 0.42:
        return '1'   # 숫자 하나가 가늘고 길면 1 (이 글꼴의 1 을 4·7 로 읽는 일이 잦아서)
    d = c[max(0, ya - 3):yb + 3, max(0, xa - 3):xb + 3]
    d = cv2.copyMakeBorder(cv2.resize(d, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC), 40, 40, 40, 40,
                           cv2.BORDER_CONSTANT, value=255)
    t = _tess(d, psm=8, extra=('-c', 'tessedit_char_whitelist=0123456789'))
    return t if re.fullmatch(r'\d{1,4}', t) else ''


# OCR 이 자주 틀리는 글자 바로잡기 (품번·모델)
_FIXES = [
    (re.compile(r'^P[S$](?=\d)'), 'P5'),        # PS0400-B21 → P50400-B21
    (re.compile(r'^\$(?=\d)'), '5'),             # $12485-B21 → 512485-B21
    (re.compile(r'(?<=\d)\$(?=\d)'), ''),        # 5$12485 → 512485
    (re.compile(r'^(P\d)\$(?=\d)'), r'\1'),      # P5$2341 → P52341
    (re.compile(r'\bPCle\b'), 'PCIe'),
    (re.compile(r'\bBCM[S5]7414\b'), 'BCM57414'), (re.compile(r'\b8CM57414\b'), 'BCM57414'),
    (re.compile(r'\bBCM5S7414\b'), 'BCM57414'),
    (re.compile(r'\bGen(\d+)\s*\)'), r'Gen\1'),
]
_PN = re.compile(r'(?:^|(?<=\s))[A-Z0-9$]{5,7}-[A-Z0-9]{3}\b')
_LEAD_NOISE = re.compile(r'^[\s.,:;\'"`’‘“”_*|~\-—–]+(?=[A-Z0-9가-힣])')


_HEAD_FIXES = [(re.compile(r'^(\d{2})[6G]\s*Switch', re.I), r'\1G Switch'),   # '256 Switch' → '25G Switch'
               (re.compile(r'^(?:05|0S|O5)$'), 'OS')]


def _fix(text):
    text = text.strip()
    dash = re.match(r'^[\-—–~]\s*_?\s*', text)
    if dash and re.match(r'^[\-—–~]\s*_?\s*[A-Za-z0-9가-힣]', text) and not _PN.match(text[dash.end():]):
        return '- ' + text[dash.end():].strip()   # '- 32G FC x 8port' 같은 설명 줄 (품번 줄 앞 밑줄 조각은 아님)
    pn = _PN.search(text)
    if pn and 0 < pn.start() <= 4:   # '7 P76451-B21 …', 'ie P72203-B21 …' 앞의 얼룩 글자
        text = text[pn.start():]
    text = _LEAD_NOISE.sub('', text)
    for rx, rep in _HEAD_FIXES:
        text = rx.sub(rep, text)
    first, _, rest = text.partition(' ')
    for rx, rep in _FIXES[:4]:
        first = rx.sub(rep, first)
    text = f'{first} {rest}'.strip()
    for rx, rep in _FIXES[4:]:
        text = rx.sub(rep, text)
    return re.sub(r'\s+', ' ', text)


def page_lines(gray, kor=True):
    """한 쪽 그림(흑백 배열) → 글자 줄 목록 (표 머리 줄 포함, 머리 위 줄은 뺌)"""
    cols = _columns(gray)
    if not cols:
        return []
    clean = _clean(gray)
    W = gray.shape[1]
    qx0, qx1 = cols['q'][0] - 60, cols['q'][2] + 60
    out = ["PRODUCT ID MODEL NAME Q'TY REMARK"]
    for s, e in _text_rows(gray, 60, qx1, cols['q'][1] + 45):
        reg = gray[max(0, s - 5):e + 5, cols['m'][0] - 400:qx0]
        if _shaded(reg):   # 묶음 머리 줄: 망점 지우고 한글+영어, 줄 끝까지
            text = _tess(clean[max(0, s - 5):e + 5, 60:W - 60], lang='kor+eng' if kor else 'eng')
            text = re.sub(r'\s+\d{3,}\s*$', '', text)   # 바탕 망점이 숫자로 읽힌 꼬리
            if text:
                out.append(_fix(text))
            continue
        words = _row_words(gray[max(0, s - 5):e + 5, 60:qx1])
        split = int(W * 0.178) - 60   # PRODUCT ID 칸 | MODEL NAME 칸 경계
        pid = ' '.join(t for x, t in words if x < split)
        text = ' '.join(t for x, t in words if x >= split)
        if pid and _PN.match(_fix(pid) + ' '):   # 품번이면 앞에 붙이고, 'SAN(set)'·'HP OEM' 같은 글은 뺀다
            text = f'{_fix(pid)} {text}'
        elif pid and not text:
            text = pid
        m = re.search(r'\s(\d{1,3})\s*$', text)
        body = text[:m.start()] if m else text
        q = _qty(gray, s, e, qx0, qx1)
        q = q or (m.group(1) if m else '')
        body = _fix(body)
        if re.match(r'^(Delivered|Customer|Signature|Accepted)', body, re.I):
            break   # 표 끝 (서명 칸)
        if not body or re.fullmatch(r'\d+\s*/\s*\d+', body):
            continue
        out.append(f'{body} {q}' if q and not body.startswith('- ') else body)
    return out


def pdf_lines(data):
    """스캔본 PDF 바이트 → 글자 줄 목록 + 머리 글(회사·납품일·건명)"""
    ok, kor = available()
    if not ok:
        raise OcrUnavailable()
    import cv2
    import numpy as np
    import pdfplumber
    lines, top_text = [], []
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        if len(pdf.pages) > 20:
            raise ValidationError('스캔본은 20쪽까지 읽습니다.')
        for i, page in enumerate(pdf.pages):
            img = page.to_image(resolution=DPI).original.convert('L')
            gray = np.array(img)
            got = page_lines(gray, kor=kor)
            if i == 0:   # 머리 글: 표 위쪽만 한글+영어로
                cols = _columns(gray)
                cut = cols['m'][1] - 10 if cols else gray.shape[0] // 4
                top_text = _tess(gray[:cut, :], psm=6, lang='kor+eng' if kor else 'eng').splitlines()
            lines += got[1:] if lines else got
    return lines, top_text, kor

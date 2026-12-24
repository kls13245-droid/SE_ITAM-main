"""랙 장비 앞면 그림 (2026-12-18 강민수)

Visio 스텐실에서 뽑은 장비 앞면 그림을 랙 실장도에 쓴다.
그림은 제조사 저작물이라 Git에 넣지 않고 서버 데이터 폴더에만 둔다:

    <DATA_DIR>/rack_faces/index.json        그림 목록 (tools/visio_faces.py 가 만든다)
    <DATA_DIR>/rack_faces/<제조사>/<이름>.webp
    <DATA_DIR>/rack_faces/overrides.json     (선택) {"모델명": "제조사/파일.webp" 또는 ""} 수동 지정
    <DATA_DIR>/rack_faces/index-*.json       (선택) 덧붙인 그림 목록 — index.json 뒤에 이어 붙여 읽음 (2026-12-24)

폴더가 없으면 기능이 꺼진 것처럼 동작한다 (지금처럼 기본 그림).
"""
import json
import re
from pathlib import Path

from django.conf import settings

GENERIC = {
    'FRONT', 'VIEW', 'OPEN', 'BEZEL', 'W', 'LCD', 'OEM', 'TELCO', 'FULL', 'MINIMUM', 'BASE', 'CHASSIS', 'STORAGE',
    'SYSTEM', 'SWITCH', 'SERVER', 'ARRAY', 'THE', 'AND', 'WITH', 'NB', 'SF', 'NHP', 'F', 'SFF', 'LFF', 'DRIVE',
    'DELL', 'EMC', 'POWEREDGE', 'HPE', 'HP', 'PROLIANT', 'NETAPP', 'PURE', 'INC', 'SUPERMICRO', 'MELLANOX', 'NVIDIA',
    'CISCO', 'FORTINET', 'NIMBLE', 'PRIMERGY', 'ARUBA', 'FLEXNETWORK', 'PORT', 'PORTS', 'HI', 'EI', 'SI', 'G',
}
# 드라이브 수·크기 같은 구성 표시 (8D, 24SFF, 2.5 …) — 모델을 가르는 글자가 아니다
DESCRIPTOR = re.compile(r'^(\d+(D|SFF|LFF|X|XPCI|PCI|P|G|GB|GBE|T|TB|U|W)|\d{1,2})$')
# 모델명만으로는 이어지지 않는 것들: (모델명 정규식, 그림 이름 정규식)
ALIASES = [
    (r'UNITY', r'^25x 2\.5"* DPE Front$'),
    (r'\bFA-?\s?M\d{2}', r'^FA M70 front$'),            # FlashArray//M10·M20 → 같은 섀시 M70
    (r'\bM(10|20|50|70)R\d\b', r'^FA M70 front$'),       # 'M10R2'처럼 제조사 없이 적은 것
    (r'\bAFF[ -]?400\b', r'^AFF A400 front(\.\d+)?$'),   # 'AFF-400' (A 빠짐)
    (r'\bJL814A\b', r'Instant On 1830 48G 4SFP Switch$'),   # 품번으로 (InstantON·InstantOn 붙여 쓴 표기)
    (r'\bJL815A\b', r'Instant On 1830 48G 24p Class 4 ?PoE 4SFP 370W Switch$'),
    (r'\bJL815A\b', r'Instant On 1830 48G 4SFP Switch$'),
    (r'^PURE( STORAGE)?$', r'^FlashArray//X front$'),
    (r'\bMSA\s?20[56]\d', r'^MSA 2050 SFF front$'),       # MSA 2060 은 스텐실 없음 → 2050 (같은 2U 24SFF)
    (r'\bDS212', r'^DS212C front$'),
    (r'\bNS224', r'^DS224C front$'),
    (r'(\bMDS[\s-]*|\bC)9148T', r'^DS-C9148T.*Front'),       # 9148T 그림이 생기면 그것부터
    (r'(\bMDS[\s-]*|\bC)9148T', r'^DS-C9148S Front$'),      # 9148T 스텐실 없음 → 9148S (같은 1U 48포트)
    (r'INSTANT ON 1830 48G', r'Instant On 1830 48G 4SFP Switch$'),
]
# 스텐실이 없는 신모델 → 모양이 비슷한 다른 모델 그림 (2026-12-23 '그림 점검' 목록 기준, 화면에 '비슷한 그림'으로 표시).
#   그 모델의 그림이 생기면 그것부터 쓰고, 크기(U)가 다르면 쓰지 않는다 (→ 기본 베젤)
SIMILAR = [
    (r'\bDL20 GEN11\b', r'^DL20 Gen10 Plus 6SFF front$'),  # (2026-12-24 ALIASES→SIMILAR) DL20 Gen11 그림이 들어오면 그것부터
    (r'\bDL320 GEN12\b', r'^DL320 Gen11 8SFF Front$'),
    (r'\bDL360 GEN12\b', r'^DL360 Gen11 8SFF Front$'),
    (r'\bDL380 GEN12\b', r'^DL380 Gen11 8SFF Front$'),
    (r'\bDL340 GEN12\b', r'^DL345 Gen11 8SFF Front$'),       # 둘 다 2U 1소켓
    (r'\bR3[56]0(XE)?\b', r'^R350 8D 2\.5 Front$'),
    (r'\bR470\b', r'^R660 10D 2\.5 Front$'),
    (r'\bS4148F\b', r'^S4048-ON Front View$'),              # 10G 48포트
    (r'\bS5224F\b', r'^N4032F Front View$'),                # SFP 24포트
]
VENDOR_HINTS = [
    ('Dell', r'\bDELL\b|POWEREDGE|^R\d{3}|\bR\d{3}[A-Z]{0,2}\b'),
    ('HPE', r'\bHPE?\b|PROLIANT|\bDL\d{2,3}\b'),
]


def root():
    base = Path(settings.DATA_DIR or settings.BASE_DIR)
    return base / 'rack_faces'


_cache = {'mtime': None, 'faces': []}


def index_files(folder):
    """index.json + 덧붙인 목록 index-*.json (2026-12-24: 새 스텐실 그림을 기존 목록을 건드리지 않고 추가)"""
    main = folder / 'index.json'
    extra = sorted(folder.glob('index-*.json')) if folder.is_dir() else []
    return ([main] if main.is_file() else []) + extra


def read_index(files):
    data = []
    for f in files:
        try:
            part = json.loads(f.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if isinstance(part, list):
            data.extend(e for e in part if isinstance(e, dict))
    return data


def faces():
    """index.json (+ index-*.json) 을 읽어 둔다 (파일이 바뀌면 다시 읽음)"""
    files = index_files(root())
    try:
        mtime = tuple((f.name, f.stat().st_mtime) for f in files)
    except OSError:
        mtime = None
    if not files or mtime is None:
        _cache.update(mtime=None, faces=[])
        return []
    if _cache['mtime'] != mtime:
        data = read_index(files)
        for e in data:
            e['_primary'], e['_words'] = face_keys(e.get('name', ''), e.get('family', ''))
        _cache.update(mtime=mtime, faces=data)
    return _cache['faces']


def overrides():
    f = root() / 'overrides.json'
    try:
        return {k.strip().upper(): v for k, v in json.loads(f.read_text(encoding='utf-8')).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def std_gen(text):
    """HPE 세대 표기 맞춤 (대문자 글): G11·GEN 11·GEN11 → GEN11, GEN10+·GEN10PLUS → GEN10 PLUS
    (2026-12-23: 저장 표기는 'DL360 Gen10+'인데 그림 이름은 'Gen10 Plus'라 일반 Gen10 그림이 나오던 것)"""
    t = re.sub(r'(?<![A-Z])G(?:EN)?[ -]?([5-9]|1\d)(?=\+|PLUS|[^0-9A-Z]|$)', r' GEN\1', text)
    return re.sub(r'(GEN\d+) ?(?:\+(?!\d)|PLUS)', r'\1 PLUS', t)


def tokens(text):
    t = std_gen((text or '').upper().replace('//', ' '))
    t = re.sub(r'\.\d+$', '', t)  # "AFF A400 front.20" 같은 스텐실 일련번호
    t = re.sub(r'(?<=\d)(?=GEN\d)', ' ', t)  # DL380GEN9 → DL380 GEN9
    return [x for x in re.split(r'[^A-Z0-9]+', t) if x]


def face_keys(name, family=''):
    """그림 이름 → (꼭 맞아야 하는 모델 글자, 같이 맞으면 좋은 단어)"""
    toks = tokens(name)
    primary = {t for t in toks if re.search(r'\d', t) and not DESCRIPTOR.match(t)}
    if 'PLUS' in toks:
        primary.add('PLUS')
    words = {t for t in toks if t not in GENERIC and not re.search(r'\d', t) and len(t) >= 1}
    words |= set(tokens(family))
    if not primary:
        primary = {t for t in words if t not in set(tokens(family))} or words
    return primary, words


def _model_tokens(model, maker=''):
    toks = set(tokens(f'{maker} {model}'))
    # Pure FlashArray X20/X50/C60 → 그림은 'FlashArray//X', '//C'
    lst = tokens(f'{maker} {model}')
    for a, b in zip(lst, lst[1:]):  # FA-420 → FA420 (그림 이름은 붙여 씀)
        if a == 'FA' and b.isdigit():
            toks.add('FA' + b)
    if 'PURESTORAGE' in toks:  # 심의 제조사 칸은 붙여 쓰기도 함 (2026-12-23)
        toks |= {'PURE', 'STORAGE'}
    for t in list(toks):
        m = re.match(r'^([XC])\d{2,3}(R\d)?$', t)
        if m and (({'PURE', 'FLASHARRAY', 'FA'} & toks) or m.group(2)):
            toks.add(m.group(1))
            toks.add('FLASHARRAY')
        m = re.match(r'^MDS(9\d{3}[A-Z]?)$', t)   # Cisco MDS9148S → C9148S (그림 이름은 DS-C9148S)
        if m:
            toks.add('C' + m.group(1))
        if 'MDS' in toks and re.match(r'^9\d{3}[A-Z]?$', t):   # 'MDS 9148S' (띄어 씀)
            toks.add('C' + t)
        # MSN2410-CB2F → SN2410 (Mellanox 주문 코드 앞 M)
        m = re.match(r'^M(S[NBX]\d{4})', t)
        if m:
            toks.add(m.group(1))
    return toks


def _token_hit(p, toks):
    return p in toks


def _kind_rank(e):
    return {'front': 3, 'open': 2, 'bezel': 0}.get(e.get('kind'), 1)


def match(model, maker='', size_u=None, asset_type='', pool=None):
    """모델명 → 그림 한 장 (dict) 또는 None. pool: 다른 그림 목록(후면 그림 등, 각 항목에 _primary·_words)"""
    model = (model or '').strip()
    if not model:
        return None
    all_faces = faces() if pool is None else pool
    if not all_faces:
        return None
    if asset_type == 'storage' and not (maker or '').strip() and re.fullmatch(r'(?i)[XC]\d{2}(R\d)?', model):
        maker = 'PURE'   # 제조사 없이 'X20'만 적은 스토리지 = FlashArray
    ov = overrides().get(model.upper()) if pool is None else None
    if ov is not None:
        if not ov:
            return None
        return next((e for e in all_faces if e.get('file') == ov), None)

    text = re.sub(r'\s+', ' ', std_gen(f'{maker} {model}'.upper())).strip()
    for model_re, face_re in ALIASES:
        if re.search(model_re, text):
            hit = [e for e in all_faces if re.search(face_re, e.get('name', ''), re.I)]
            if hit:
                return hit[0]

    toks = _model_tokens(model, maker)
    best, best_score = None, 0
    for i, e in enumerate(all_faces):
        primary, words = e['_primary'], e['_words']
        if not primary or not all(_token_hit(p, toks) for p in primary):
            continue
        if all(re.match(r'^GEN\d+$', p) for p in primary):
            continue  # 'Gen10 1U bezel' 처럼 세대만 있는 그림은 아무 모델에나 붙지 않게 (아래 베젤 대체에서만)
        # 숫자만으로 된 모델 글자(예: Brocade '300')는 제조사·제품 단어도 같이 맞아야 한다
        if all(p.isdigit() for p in primary) and not (words & toks):
            continue
        desc = set(tokens(e.get('name', ''))) - primary - words
        score = 100 * len(primary) + 10 * len(words & toks) + 5 * len(desc & toks) + _kind_rank(e)
        if re.search(r'SFF|2\.5', e.get('name', ''), re.I):
            score += 1  # 구성을 모르면 2.5인치(SFF) 앞면을 기본으로
        if size_u and e.get('u') == size_u:
            score += 20
        score -= i * 1e-6  # 같은 점수면 스텐실 앞쪽(보통 기본 구성)
        if score > best_score:
            best, best_score = e, score
    if best:
        return best

    if pool is None:   # 후면 그림에는 쓰지 않음
        for model_re, face_re in SIMILAR:
            if re.search(model_re, text):
                hit = [e for e in all_faces if re.search(face_re, e.get('name', ''), re.I) and (not size_u or e.get('u') == size_u)]
                if hit:
                    return dict(hit[0], similar=True)

    # 모르는 신모델: 같은 제조사·같은 높이의 베젤 그림
    if (asset_type or 'server') == 'server' and size_u:
        for vendor, pat in VENDOR_HINTS:
            if re.search(pat, text):
                bezels = [e for e in all_faces if e.get('vendor') == vendor and e.get('kind') == 'bezel'
                          and e.get('u') == size_u and e.get('group') == 'server']
                gen = lambda e: max([int(x) for x in re.findall(r'(\d+)G\b|GEN(\d+)', e['name'].upper()) for x in x if x] or [0])
                bezels.sort(key=lambda e: (-gen(e), 'OEM' in e['name'].upper() or 'TELCO' in e['name'].upper(),
                                           'LCD' not in e['name'].upper()))
                if bezels:
                    return dict(bezels[0], generic=True)
    return None


_STOP = re.compile(r'^(FRONT|REAR|VIEW|OPEN|BEZEL|W/LCD|LCD|WITH|W/|RACK|TOWER|SWITCH|SERVER|STORAGE|CHASSIS|\(.*|-)$')


def face_model_name(name):
    """그림 이름 → 모델 이름 (검색 목록용, 2026-12-24): 'DL360 Gen11 8SFF Front' → 'DL360 Gen11',
    'R660 8D 2.5 SF Front' → 'R660', 'MSA 2050 SFF front' → 'MSA 2050'. 모델로 볼 수 없으면 ''."""
    words = re.sub(r'\.\d+$', '', (name or '').strip()).split()
    while words and words[0].upper() in ('POWEREDGE', 'PROLIANT', 'DELL', 'HPE', 'HP', 'EMC'):
        words = words[1:]          # 'PowerEdge R7715' → 'R7715' (지금 쓰는 표기와 같게)
    out = []
    for w in words:
        u = w.upper()
        if _STOP.match(u) or (out and u in ('SFF', 'LFF', 'SF', 'LP')):
            break
        has_model = any(re.search(r'[A-Z]', x.upper()) and re.search(r'\d', x) for x in out)
        if (DESCRIPTOR.match(u) or re.fullmatch(r'\d+(\.\d+)?"?|SFF|LFF|SF|LP|\d+X\w*', u)) and (has_model or not out):
            if not out:
                return ''          # '25x 2.5" DPE Front' 처럼 구성부터 시작하면 모델 이름이 아님
            if has_model or u in ('SFF', 'LFF', 'SF', 'LP'):
                break
        out.append(w)
    name = ' '.join(out).strip()
    if all(re.fullmatch(r'GEN\d+|\d+U', x.upper()) for x in out):
        return ''                  # 'Gen11 1U Bezel' 처럼 세대·높이만 있는 이름
    if not re.search(r'\d', name) and '//' not in name:
        return ''                  # 'Gen11 1U Bezel', 'Storage' 처럼 숫자 없는 이름은 빼고 (FlashArray//X 는 둠)
    return name


GROUP_OF = {'switch': 'network'}   # 그림 목록의 group 이름 (스위치는 network)


def catalog_models(kind=''):
    """랙 앞면 그림(스텐실)에 있는 모델 이름 → [{name, vendor, face}] (그림 이름 순서 유지, 같은 이름은 한 번)"""
    seen, out = set(), []
    for e in faces():
        if e.get('kind') == 'bezel' or e.get('generic'):
            continue
        if kind and e.get('group') and e.get('group') != GROUP_OF.get(kind, kind):
            continue
        n = face_model_name(e.get('name', ''))
        key = re.sub(r'\s+', ' ', std_gen(n.upper())).strip()
        if not n or key in seen:
            continue
        seen.add(key)
        out.append({'name': n, 'vendor': e.get('vendor', ''), 'face': e.get('name', '')})
    return out


def public(e):
    if not e:
        return None
    return {k: e[k] for k in ('file', 'name', 'vendor', 'kind', 'u', 'ratio', 'generic', 'similar') if k in e}


def image_path(rel):
    """'Dell/R760-8D-2-5-Front.webp' → 실제 파일 (폴더 밖으로 못 나가게)"""
    base = root().resolve()
    p = (base / rel).resolve()
    if base not in p.parents or p.suffix.lower() not in ('.webp', '.png', '.jpg'):
        return None
    return p if p.is_file() else None


# ---------------------------------------------------------------------------
# 심의 PPT·셋업 문서 랙 실장도도 같은 그림을 쓴다 (2026-12-21: 심의 파트도 유지보수 쪽을 따라감)
#   그림이 없는 모델만 벤더 도형(reviews.engine.make_ppt VENDORS)으로 그린다
# ---------------------------------------------------------------------------
RACK_KIND_TYPE = {'server': 'server', 'gpu': 'server', 'ctr': 'server', 'storage': 'storage', 'switch': 'switch',
                  'kvm': 'kvm'}   # 디스크 선반(shelf)은 본체 그림과 달라 그림 없이 도형으로


def for_rack_device(model, maker='', size_u=None, kind='server'):
    """심의 랙 장비(종류 server·gpu·ctr·storage·shelf·switch·kvm) → 그림 dict 또는 None"""
    t = RACK_KIND_TYPE.get(kind)
    if not t or not model:
        return None
    try:
        return match(model, maker, size_u, t)
    except Exception:   # 그림 목록이 깨져도 PPT·셋업 문서는 만든다
        return None


_png_cache = {}


def png_bytes(rel, max_w=900):
    """그림 파일 → PNG 바이트 (PPT·엑셀은 webp를 못 넣음). 실패하면 None. 파일·수정 시각별로 기억"""
    p = image_path(rel) if rel else None
    if not p:
        return None
    key = (rel, p.stat().st_mtime, max_w)
    if key not in _png_cache:
        try:
            import io
            from PIL import Image
            with Image.open(p) as im:
                im = im.convert('RGBA')
                if im.width > max_w:
                    im = im.resize((max_w, max(1, round(im.height * max_w / im.width))))
                buf = io.BytesIO()
                im.save(buf, 'PNG')
                _png_cache[key] = buf.getvalue()
        except Exception:
            _png_cache[key] = None
        if len(_png_cache) > 300:
            _png_cache.pop(next(iter(_png_cache)))
    return _png_cache[key]

"""서버 후면 사진 (2026-12-21 박동인)

모든 서버의 후면 포트 편집기에 같은 2U 서버 후면 사진(Riser 2개 · 아래 슬롯 2개)을 깔고,
막힌 슬롯 덮개 자리에 NIC·HBA 카드를 끌어 넣는다.

사진은 제조사 저작물이라 Git(공개 저장소)에 넣지 않고 서버 데이터 폴더에만 둔다 (rack_faces.py 와 같은 방식):

    <DATA_DIR>/rear_faces/server.png|jpg|webp     화면의 「후면 사진 올리기」로 올림
    <DATA_DIR>/rear_faces/server.json             (선택) 슬롯 위치를 다른 사진에 맞출 때 SLOTS 대신

사진이 없으면 지금까지처럼 그림(섀시 그리기)으로 보인다.

(2026-12-22 강민수) 모델별 후면 그림 — Visio 스텐실에서 뽑은 그림과 모델마다 잰 슬롯 위치:
    <DATA_DIR>/rear_faces/models/index.json     [{name: 'DL360 Gen10', file: 'HPE/…webp', stencil, layout: {risers, mgmt}}]
    <DATA_DIR>/rear_faces/models/<제조사>/<파일>.webp
    <DATA_DIR>/rear_faces/models/index-*.json   (선택) 덧붙인 목록 (2026-12-24). 같은 그림 파일을 다른 모델 이름으로 다시 써도 됨
장비 모델명으로 맞는 그림이 있으면 그 그림·슬롯 위치를, 없으면 위의 공용 사진을 쓴다 (매칭 규칙은 rack_faces.match 와 같음).

(2026-12-28 강민수) 카드 실물 그림 — Visio 스텐실의 보드 카드(FlexLOM·OCP3·NDC)와 포트 그림:
    <DATA_DIR>/rear_faces/cards/index.json     [{vendor: 'HPE', form: 'flr|ocp3|ndc', card: 'nic1g4', name: '366FLR', file, ports: [[x,y,w,h]%…]}]
    <DATA_DIR>/rear_faces/cards/<제조사>/<파일>.webp
    <DATA_DIR>/rear_faces/cards/ports/rj45.webp, sfp.webp   PCIe 카드(Riser) 포트 칸에 쓰는 실제 포트 그림
  보드 카드 슬롯(이름이 FLOM·OCP·NDC)에 맞는 카드가 들어가면 그 그림을, Riser 카드는 몸체를 그리고 포트만 이 그림으로.
  없으면 지금처럼 그린 그림.
  (같은 날) Riser 카드도 IO-Cards 스텐실(HP·Dell·Generic) 실물 그림: form 'pcie', ratio = 그림 가로÷세로.
  같은 카드의 전체 높이·LP 그림 중 슬롯 모양(가로÷세로)에 가까운 것을 쓰고, 제조사 그림이 없으면 Generic.
SLOTS: 사진 크기에 대한 % (x, y, 너비, 높이). 기본값은 올린 사진(850×162, HPE DL380 계열 2U)을 재서 정함.
Riser 아이디·슬롯은 후면 구성(rear.py)과 같다: r1 = 왼쪽 Riser(3슬롯), r2 = 가운데 Riser(3슬롯), r3 = 아래 슬롯 2개.
"""
import json
from pathlib import Path

from django.conf import settings

EXTS = ('.png', '.jpg', '.webp')
MAX_BYTES = 5 * 1024 * 1024
MAGIC = {b'\x89PNG': '.png', b'\xff\xd8\xff': '.jpg', b'RIFF': '.webp'}


def _px(x0, y0, x1, y1, w=850, h=162):
    return [round(x0 / w * 100, 2), round(y0 / h * 100, 2), round((x1 - x0) / w * 100, 2), round((y1 - y0) / h * 100, 2)]


DEFAULT = {
    'risers': [
        {'id': 'r1', 'kind': 'riser3', 'label': 'Riser 1', 'slots': [_px(57, 6, 248, 41), _px(57, 46, 248, 81), _px(57, 85, 248, 119)]},
        {'id': 'r2', 'kind': 'riser3', 'label': 'Riser 2', 'slots': [_px(333, 6, 525, 41), _px(333, 46, 525, 81), _px(333, 85, 525, 119)]},
        {'id': 'r3', 'kind': 'riser2', 'label': '아래 슬롯', 'slots': [_px(56, 129, 192, 159), _px(352, 129, 472, 159)]},
    ],
    'mgmt': _px(311, 131, 347, 157),
}


def folder():
    return Path(settings.DATA_DIR or settings.BASE_DIR) / 'rear_faces'


def photo_path():
    for ext in EXTS:
        p = folder() / f'server{ext}'
        if p.is_file():
            return p
    return None


def slots():
    p = folder() / 'server.json'
    if p.is_file():
        try:
            data = json.loads(p.read_text(encoding='utf-8'))
            if isinstance(data, dict) and isinstance(data.get('risers'), list):
                return data
        except ValueError:
            pass
    return DEFAULT


_models = {'mtime': None, 'items': []}


def model_faces():
    from .rack_faces import face_keys, index_files, read_index
    files = index_files(folder() / 'models')   # index.json + 덧붙인 index-*.json (2026-12-24)
    try:
        mtime = tuple((f.name, f.stat().st_mtime) for f in files)
    except OSError:
        mtime = None
    if not files or mtime is None:
        _models.update(mtime=None, items=[])
        return []
    if _models['mtime'] != mtime:
        items = [e for e in read_index(files) if e.get('file')]
        for e in items:
            e['_primary'], e['_words'] = face_keys(e.get('name', ''))
        _models.update(mtime=mtime, items=items)
    return _models['items']


def model_face(model):
    from .rack_faces import match
    items = model_faces()
    if not items or not (model or '').strip():
        return None
    e = match(model, '', None, 'server', pool=items)
    if e and isinstance(e.get('layout'), dict) and model_image_path(e['file']):
        return e
    return None


def model_image_path(rel):
    base = (folder() / 'models').resolve()
    p = (base / (rel or '')).resolve()
    if base not in p.parents or p.suffix.lower() not in EXTS or not p.is_file():
        return None
    return p


def meta(model=''):
    e = model_face(model)
    if e:
        p = model_image_path(e['file'])
        return {'photo': True, 'version': int(p.stat().st_mtime), 'layout': e['layout'],
                'model_face': e['name'], 'stencil': e.get('stencil', ''), 'file': e['file']}
    p = photo_path()
    return {'photo': bool(p), 'version': int(p.stat().st_mtime) if p else 0, 'layout': slots()}


def save_photo(upload):
    from .services import ValidationError
    data = upload.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValidationError('사진은 5MB까지 올릴 수 있습니다.')
    ext = next((e for m, e in MAGIC.items() if data.startswith(m)), None)
    if ext == '.webp' and data[8:12] != b'WEBP':
        ext = None
    if not ext:
        raise ValidationError('PNG·JPG·WEBP 사진만 올릴 수 있습니다.')
    folder().mkdir(parents=True, exist_ok=True)
    for e in EXTS:
        (folder() / f'server{e}').unlink(missing_ok=True)
    (folder() / f'server{ext}').write_bytes(data)
    return meta()


# ---------------------------------------------------------------------------
# 카드 실물 그림 (2026-12-28 강민수)
# ---------------------------------------------------------------------------
_cards = {'mtime': None, 'items': []}
CARD_FORMS = ('flr', 'ocp3', 'ndc', 'pcie')   # pcie = Riser 카드 (IO-Cards 스텐실, 2026-12-28)


def card_folder():
    return folder() / 'cards'


def card_items():
    """보드 카드 그림 목록 (그림 파일이 있는 것만)"""
    from .rack_faces import index_files, read_index
    files = index_files(card_folder())
    try:
        mtime = tuple((f.name, f.stat().st_mtime) for f in files)
    except OSError:
        mtime = None
    if not files or mtime is None:
        _cards.update(mtime=None, items=[])
        return []
    if _cards['mtime'] != mtime:
        items = []
        for e in read_index(files):
            ports = e.get('ports')
            if (e.get('form') in CARD_FORMS and e.get('card') and isinstance(ports, list) and ports
                    and all(isinstance(p, list) and len(p) == 4 for p in ports) and card_image_path(e.get('file'))):
                items.append({k: e.get(k) for k in ('vendor', 'form', 'card', 'name', 'file', 'ports', 'stencil', 'ratio')})
        _cards.update(mtime=mtime, items=items)
    return _cards['items']


def card_image_path(rel):
    base = card_folder().resolve()
    p = (base / (rel or '')).resolve()
    if base not in p.parents or p.suffix.lower() not in EXTS or not p.is_file():
        return None
    return p


def cards_meta():
    """화면에 보낼 카드 그림 목록 + 포트 그림 (없으면 빈 목록 → 그린 그림)"""
    items = card_items()
    ports = {k: f'ports/{k}.webp' for k in ('rj45', 'sfp') if card_image_path(f'ports/{k}.webp')}
    files = [card_image_path(e['file']) for e in items] + [card_image_path(v) for v in ports.values()]
    version = int(max((f.stat().st_mtime for f in files if f), default=0))
    return {'items': items, 'ports': ports, 'version': version}

"""서버 후면 사진 (2026-12-21 박동인)

모든 서버의 후면 포트 편집기에 같은 2U 서버 후면 사진(Riser 2개 · 아래 슬롯 2개)을 깔고,
막힌 슬롯 덮개 자리에 NIC·HBA 카드를 끌어 넣는다.

사진은 제조사 저작물이라 Git(공개 저장소)에 넣지 않고 서버 데이터 폴더에만 둔다 (rack_faces.py 와 같은 방식):

    <DATA_DIR>/rear_faces/server.png|jpg|webp     화면의 「후면 사진 올리기」로 올림
    <DATA_DIR>/rear_faces/server.json             (선택) 슬롯 위치를 다른 사진에 맞출 때 SLOTS 대신

사진이 없으면 지금까지처럼 그림(섀시 그리기)으로 보인다.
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


def meta():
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

"""디스크 분류 기준 (2026-12-22 강재규)

심의·견적·납품이 같은 기준으로 디스크 종류를 나눈다. 위에서부터 먼저 맞는 것 하나.
  1) M.2  : M.2 · BOSS(DELL) · NS204i(HPE). NVMe 방식이든 SATA 방식이든 M.2
  2) NVMe : NVMe · U.2 · U.3
  3) SSD  : SSD · FLASH (SATA SSD, SAS SSD 포함)
  4) HDD  : HDD · NL-SAS · 7.2K/10K/15K
SAS·SATA 글자만 있으면 SSD인지 HDD인지 알 수 없어 '' (예전 표기는 legacy_hdd로 따로 본다).
OS 영역인지 데이터 영역인지는 기준으로 쓰지 않는다 (M.2·SSD·NVMe 모두 OS 영역에 쓴다).
"""
import re

DISK_TYPES = ('M.2', 'NVMe', 'SSD', 'HDD')

_RULES = (
    ('M.2', re.compile(r'(?<![A-Z0-9])M\.?2(?![0-9A-Z])|\bBOSS\b|\bNS204', re.I)),
    ('NVMe', re.compile(r'NVME|\bU\.[23]\b', re.I)),
    ('SSD', re.compile(r'SSD|FLASH', re.I)),
    ('HDD', re.compile(r'HDD|HARD ?DRIVE|NL-?SAS|\b(?:7\.2|10|15)K\b|RPM', re.I)),
)
# 예전 심의에서 HDD를 적던 이름
LEGACY_HDD = ('SATA', 'SAS', 'NLSAS', 'NL-SAS')


def classify(text):
    """품명·종류 글자 → 'M.2' | 'NVMe' | 'SSD' | 'HDD' | '' (알 수 없음)"""
    s = str(text or '')
    return next((name for name, rx in _RULES if rx.search(s)), '')


def legacy_hdd(dtype):
    return str(dtype or '').strip().upper() in LEGACY_HDD


def size_gb(size, unit=''):
    """크기 → GB. 단위가 없으면 소수점이 있거나 100 미만일 때 TB로 본다 (master_edit.unit_name과 같은 추측)"""
    m = re.search(r'(\d+(?:\.\d+)?)\s*(TB|GB)?', str(size or ''), re.I)
    if not m:
        return None
    n = float(m.group(1))
    u = (m.group(2) or str(unit or '')).upper()
    if not u:
        u = 'TB' if n < 100 else 'GB'
    return round(n * 1000 if u == 'TB' else n, 3)


def part_type_size(name):
    """품목 이름 'NVMe 1.92' · 'M.2 480' · 'SATA 4' → (종류 글자, GB). 디스크 이름이 아니면 None"""
    m = re.match(r'^\s*(.*?)[ _]*(\d+(?:\.\d+)?)\s*(TB|GB)?\s*$', str(name or ''), re.I)
    if not m or not m.group(1).strip():
        return None
    return m.group(1).strip(), size_gb(m.group(2), m.group(3) or '')


# 삼성 서버용 SSD 모델 이름 (PM1753 · PM1645a · PM893, 품번 MZ…)
_SAMSUNG = re.compile(r'\bSAMSUNG\b|삼성|\b[PS]M\d{3,4}[A-Z]?\b|\bMZ[A-Z0-9]{5,}', re.I)


def samsung_mark(text):
    """견적 품명에서 삼성 제조 근거가 되는 글자. 없으면 '' → 업체에 확인"""
    m = _SAMSUNG.search(str(text or ''))
    return m.group(0) if m else ''


_RANK = {'HDD': 1, 'SSD': 2, 'NVMe': 3}   # M.2는 모양이 달라 바꿔 끼울 수 없어 상위·하위로 보지 않음


def is_upgrade(base_type, target_type):
    a, b = _RANK.get(base_type), _RANK.get(target_type)
    return bool(a and b and b > a)

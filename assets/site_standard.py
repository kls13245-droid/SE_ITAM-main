"""사이트·건물 기준표와 이름 → 사이트/건물 맞추기 (2026-12-16 강민수, 사이트 현황 리뉴얼).

화면(frontend/src/components/siteStandard.js)과 같은 표를 쓴다. 표를 바꾸면 두 곳을 같이 바꾼다
(assets.tests.SiteStandardTest 가 두 표가 같은지 확인).

건물 표기: 라인이면 코드 뒤에 L (16L, P2L), D/C 는 건물까지 (16, P1) 또는 D 를 붙인 이름 (P1D).
코드 뒤에 다른 글자 하나가 붙은 이름(P2F 등)도 그 건물로 본다.
"""
import re

SITE_STANDARD = [
    {"code": "H", "name": "화성", "region": "국내", "buildings": ["15", "16", "17", "V1", "SRD"], "aliases": ["HWASEONG"]},
    {"code": "P", "name": "평택", "region": "국내", "buildings": ["P1", "P2", "P3", "P4", "P5"], "aliases": ["PYEONGTAEK"]},
    {"code": "K", "name": "기흥", "region": "국내", "buildings": ["5", "6", "S1"], "aliases": ["GIHEUNG"]},
    {"code": "C", "name": "천안", "region": "국내", "buildings": ["C1", "C3"], "aliases": ["CHEONAN"]},
    {"code": "O", "name": "온양", "region": "국내", "buildings": ["OY"], "aliases": ["ONYANG"]},
    {"code": "T", "name": "테일러", "region": "미국", "buildings": ["T1", "T2"], "aliases": ["TAYLOR"]},
    {"code": "S", "name": "오스틴", "region": "미국", "buildings": ["S2"], "aliases": ["AUSTIN"]},
    {"code": "X", "name": "중국", "region": "중국", "buildings": ["X1", "X2", "XM"], "aliases": ["CHINA", "XIAN", "시안"]},
]


def norm(s):
    return re.sub(r"\s+", "", str(s or "")).upper()


def match_site(campus_name):
    """캠퍼스 이름이 사이트 이름 또는 코드와 같으면 그 사이트 (화면과 같은 규칙)."""
    n = norm(campus_name)
    return next((s for s in SITE_STANDARD if n in (norm(s["name"]), s["code"])), None)


def site_from_text(text):
    """글 안에 사이트 이름·영문 이름이 들어 있으면 그 사이트 ('평택 IDC' → 평택). 코드 한 글자는 보지 않음."""
    n = norm(text)
    for s in SITE_STANDARD:
        if any(norm(k) in n for k in [s["name"], *s["aliases"]]):
            return s
    return None


# 건물 이름 끝에 붙는 구분 (긴 것부터): 'P1 D/C'·'P1DC'·'P1D' → D/C, 'P1 라인'·'P1L' → 라인
SUFFIXES = [("LINE", "line"), ("라인", "line"), ("DC", "dc"), ("L", "line"), ("D", "dc")]


def bnorm(s):
    """건물 이름 맞추기용: 띄어쓰기·/·-·_·. 를 빼고 대문자 ('P1 D/C' → 'P1DC')"""
    return re.sub(r"[\s/\-_.]+", "", str(s or "")).upper()


def match_building(site, name):
    """건물 이름 → (기준 건물 코드, 'line'|'dc'|'wing') 또는 None. 화면의 matchBuilding 과 같은 규칙.
    16L·16 라인 → (16, line), 16·P1D·P1 D/C·P1DC → (…, dc), P2F → (P2, wing), H16L → 사이트 코드를 떼고 다시 봄."""
    codes = [bnorm(b) for b in site["buildings"]]

    def try_name(x):
        if x in codes:
            return site["buildings"][codes.index(x)], "dc"
        for suf, kind in SUFFIXES:
            if x.endswith(suf) and x[: -len(suf)] in codes:
                return site["buildings"][codes.index(x[: -len(suf)])], kind
        if len(x) > 1 and x[:-1] in codes and x[-1].isalpha() and x[-1].isascii():
            return site["buildings"][codes.index(x[:-1])], "wing"
        return None

    n = bnorm(name)
    hit = try_name(n)
    if not hit and n.startswith(site["code"]) and len(n) > len(site["code"]):
        hit = try_name(n[len(site["code"]):])
    return hit


def find_building(token, numbers_ok=True):
    """낱말 하나('16L', 'P1D', 'V1') → (사이트, 기준 건물 코드, 종류). 기준 건물 코드는 사이트끼리 겹치지 않는다.
    numbers_ok=False 면 숫자만 있는 건물(15·16·17·5·6)은 라인 표기(…L)일 때만 맞춘다 (위치 글의 '5층'·'Row 6' 오인 방지)."""
    for s in SITE_STANDARD:
        hit = match_building(s, token)
        if hit:
            code, kind = hit
            if not numbers_ok and code.isdigit() and kind != "line":
                continue
            return s, code, kind
    return None


def tokens(text):
    """'16L, 17L' → ['16L', '17L'], 'P1D MiDEWS' → ['P1D', 'MIDEWS'], '16L 전산실 A열' → ['16L', '전산실', 'A열']"""
    return [t for t in re.split(r"[\s,/·|()\[\]]+", str(text or "").upper()) if t]


def guess_place(texts):
    """글 여러 개(앞쪽이 우선)를 보고 (사이트, 건물 이름, 근거) 를 추정. 건물 이름은 찾은 낱말 그대로 (16L, P1D).
    texts: [(근거 이름, 글, 숫자만 건물 허용 여부)]"""
    for label, text, numbers_ok in texts:
        for t in tokens(text):
            hit = find_building(t, numbers_ok)
            if hit:
                return hit[0], t, label
    return None

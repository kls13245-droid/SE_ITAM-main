"""장비 배치/입력값 검증과 CSV 가져오기 로직.

뷰(views.py)는 요청/응답만 다루고, 실제 규칙은 여기에 모아 둔다.
화면 입력, API 호출, CSV 가져오기가 모두 같은 규칙을 거치게 하기 위함.
"""
import csv
import io
import ipaddress
import re
from types import SimpleNamespace

from .models import ServerAsset

# ---------------------------------------------------------------------------
# 모델 → U 크기 추정 (모델명이 이 키워드를 포함하면 해당 U로 판단)
# ---------------------------------------------------------------------------
MODEL_SIZE_MAP = [
    ("R760XA", 2), ("R760", 2), ("R660XS", 1), ("R660", 1), ("R7715", 2), ("R470", 1), ("R360", 1),
    ("DL380", 2), ("DL340", 2), ("DL345", 2), ("DL360", 1), ("DL320", 1), ("DL20", 1),
    ("A400", 4), ("A250", 2), ("FAS2820", 2), ("FAS7200", 6),
    ("UNITY380", 2), ("POWERSCALE", 4), ("H700", 4), ("X20", 3),
    ("MDS9148", 1), ("MDS9132", 1), ("S5148", 1), ("S4148", 1), ("S5248", 1), ("S3248", 1),
    ("JL814A", 1), ("7010TX", 1), ("7050SX", 1), ("THUNDER", 1), ("CL5716", 1),
    ("R650", 1), ("R750", 2), ("R2500", 1), ("EF300", 2), ("KVM", 1),
    # 2026-12-24 강민수: 쓰는 모델 중 1U 로 잘못 잡히던 것
    ("FAX10", 3), ("FAM10", 3), ("FAM20", 3), ("PURESTORAGE", 3),
    ("MSA2050", 2), ("MSA2060", 2), ("MSASTORAGE", 2), ("DS212", 2), ("NS224", 2),
    ("ME5084", 5), ("ME5012", 2), ("ME5024", 2),   # Dell PowerVault (2026-12-28)
]


def known_size_u(model_name):
    """모델명으로 알 수 있는 높이(U). 모르는 모델이면 None."""
    name = (model_name or "").upper().replace(" ", "").replace("-", "").replace("_", "")
    if not name:
        return None
    for key, size in MODEL_SIZE_MAP:
        if key in name:
            return size
    return None


def guess_size_u(model_name):
    return known_size_u(model_name) or 1


STATUS_CODES = {code for code, _ in ServerAsset.STATUS_CHOICES}
# CSV에 한글 상태명으로 적어도 인식되도록
STATUS_ALIASES = {label.replace(" ", ""): code for code, label in ServerAsset.STATUS_CHOICES}
STATUS_ALIASES.update({"입고대기": "WAIT", "셋업": "SETUP", "운영": "OPER", "장애": "MAINT", "수리": "MAINT", "유휴": "IDLE", "폐기": "IDLE", "보류": "HOLD"})

ASSET_TYPES = {"server", "storage", "switch"}
IP_FIELDS = ("public_ip", "virtual_ip", "private_ip", "mgmt_ip")


class ValidationError(Exception):
    pass


# ---------------------------------------------------------------------------
# 공통 검증
# ---------------------------------------------------------------------------
def to_int(value, field_label, required=False, minimum=None):
    if value is None or str(value).strip() == "":
        if required:
            raise ValidationError(f"{field_label} 값이 필요합니다.")
        return None
    text = re.sub(r"(?i)\s*(u|w|ea)$", "", str(value).strip())
    try:
        number = int(float(text))
    except ValueError:
        raise ValidationError(f"{field_label}은(는) 숫자여야 합니다: '{value}'")
    if minimum is not None and number < minimum:
        raise ValidationError(f"{field_label}은(는) {minimum} 이상이어야 합니다.")
    return number


def placement_error(rack, start_u, size_u, exclude_id=None, extra=()):
    """랙 높이 초과 / 다른 장비와 겹침을 검사. 문제가 없으면 None.

    extra: 아직 저장되지 않은 (이름, start, size) 목록 (CSV 안의 앞 행들)
    """
    end_u = start_u + size_u - 1
    total = rack.total_u_space or 42
    if start_u < 1:
        return "시작 U는 1 이상이어야 합니다."
    if end_u > total:
        return f"랙 높이({total}U)를 벗어납니다. (U{start_u}~U{end_u})"

    others = [
        (s.hostname or s.model_name or "이름 없음", s.start_u, s.size_u or 1)
        for s in rack.servers.exclude(id=exclude_id)
        if s.start_u is not None
    ]
    for name, s_start, s_size in list(others) + list(extra):
        s_end = s_start + s_size - 1
        if start_u <= s_end and end_u >= s_start:
            return f"[{name}] 장비(U{s_start}~U{s_end})와 위치가 겹칩니다."
    return None


def hostname_taken(hostname, exclude_id=None, building=None):
    """같은 건물(현장) 안에서 호스트명이 겹치는지 확인. 현장이 다르면 같은 이름(예: ControlPC)도 허용."""
    qs = ServerAsset.objects.filter(hostname__iexact=hostname.strip())
    if building is not None:
        qs = qs.filter(rack__building=building)
    if exclude_id:
        qs = qs.exclude(id=exclude_id)
    return qs.exists()


def serial_owner(serial, exclude_id=None):
    """S/N이 이미 다른 랙 장비에 있으면 그 장비 (대소문자 무시). 없으면 None."""
    serial = (serial or "").strip()
    if not serial:
        return None
    qs = ServerAsset.objects.filter(serial_number__iexact=serial)
    if exclude_id:
        qs = qs.exclude(id=exclude_id)
    return qs.first()


def ip_warnings(specs, exclude_id=None):
    """다른 랙 장비가 이미 쓰는 IP 목록을 경고 문장으로. 저장은 막지 않는다 (기획: 중복 경고)."""
    warnings = []
    mine = {f: split_ips((specs or {}).get(f, "")) for f in ("public_ip", "private_ip", "mgmt_ip")}
    wanted = {ip for ips in mine.values() for ip in ips}
    if not wanted:
        return warnings
    owners = _existing_ip_owners(exclude_id)
    for ip in sorted(wanted):
        if ip in owners:
            warnings.append(f"IP {ip}을(를) 다른 장비({owners[ip]})도 쓰고 있습니다.")
    return warnings


def normalize_ip_list(value):
    """'1.1.1.1; 2.2.2.2' / 줄바꿈 / 쉼표 → '1.1.1.1, 2.2.2.2'. 잘못된 IP는 ValidationError."""
    parts = [p.strip() for p in re.split(r"[,;\s]+", value or "") if p.strip()]
    for p in parts:
        try:
            ipaddress.ip_interface(p)  # 10.0.0.1 과 10.0.0.1/24 모두 허용
        except ValueError:
            raise ValidationError(f"IP 형식이 올바르지 않습니다: '{p}'")
    return ", ".join(parts)


def split_ips(value):
    return [p.strip().split("/")[0] for p in re.split(r"[,;\s]+", value or "") if p.strip()]


def normalize_os(data, specs):
    """OS 버전은 모델 필드(os_version)가 기준. 화면 호환을 위해 specs에도 같은 값을 둔다."""
    os_version = (data.get("os_version") or specs.get("os_version") or "").strip()
    specs["os_version"] = os_version
    return os_version


def validate_server_payload(rack, data, exclude_id=None):
    """화면/API에서 장비를 저장할 때 쓰는 검증. 정리된 값 dict를 돌려준다."""
    hostname = (data.get("hostname") or "").strip()
    # KVM 은 위치와 상태(가동 중 / 사용 불가)만 관리 → 호스트명 없어도 됨, 크기 없으면 1U (2026-12-22 강민수)
    is_kvm = (data.get("specs") or {}).get("asset_type") == "kvm"
    if not hostname and not is_kvm:
        raise ValidationError("Hostname은 필수입니다.")
    from .models import ServerAsset
    if hostname:
        check_text(ServerAsset, {"hostname": hostname})
        if hostname_taken(hostname, exclude_id, building=rack.building):
            raise ValidationError(f"같은 건물에 같은 호스트명의 장비가 이미 있습니다: {hostname}")

    start_u = to_int(data.get("start_u"), "시작 U", required=True, minimum=1)
    size_u = to_int(data.get("size_u"), "크기(U)", minimum=1) or (1 if is_kvm else guess_size_u(data.get("model_name")))
    err = placement_error(rack, start_u, size_u, exclude_id=exclude_id)
    if err:
        raise ValidationError(err)

    status = data.get("status") or ("OPER" if is_kvm else "WAIT")
    if status not in STATUS_CODES:
        raise ValidationError(f"알 수 없는 상태값입니다: {status}")

    specs = dict(data.get("specs") or {})
    for field in IP_FIELDS:
        if specs.get(field):
            specs[field] = normalize_ip_list(specs[field])
    os_version = normalize_os(data, specs)
    serial = (specs.get("serial_number") or "").strip()
    owner = serial_owner(serial, exclude_id)
    if owner:
        raise ValidationError(f"S/N {serial}은(는) 이미 다른 장비({owner.hostname or owner.model_name})에 등록되어 있습니다.")

    return {
        "hostname": hostname,
        "start_u": start_u,
        "size_u": size_u,
        "status": status,
        "specs": specs,
        "os_version": os_version,
    }


# ---------------------------------------------------------------------------
# CSV 가져오기
# ---------------------------------------------------------------------------
# (내부 키, 한글 설명, 예시값, 인식할 열 이름들)
CSV_COLUMNS = [
    ("hostname", "호스트명 (필수)", "kr-gh-web01", ["호스트명", "호스트", "host"]),
    ("model_name", "모델명", "PowerEdge R660", ["model", "모델", "모델명", "product"]),
    ("asset_type", "장비 종류 server/storage/switch", "server", ["type", "종류", "장비종류"]),
    ("status", "상태 WAIT/SETUP/HOLD/OPER/MAINT/IDLE", "OPER", ["상태"]),
    ("start_u", "시작 U (장비의 가장 아래 U, 필수)", "40", ["start", "시작u", "u", "위치"]),
    ("size_u", "크기 U (비우면 모델명으로 추정)", "1", ["size", "크기", "높이"]),
    ("setup_year", "도입년도", "2025", ["year", "도입년도"]),
    ("os_version", "OS 버전", "Ubuntu 22.04 LTS", ["os", "운영체제"]),
    ("serial_number", "시리얼 번호", "ABC1234", ["serial", "시리얼", "s/n", "sn"]),
    ("cpu", "CPU", "Xeon Gold 6430 x2", []),
    ("ram", "메모리", "512GB", ["memory", "메모리"]),
    ("storage", "스토리지/디스크", "1.92TB SSD x4", ["disk", "디스크"]),
    ("gpu", "GPU", "", []),
    ("power_w", "소비전력 W (숫자)", "800", ["power", "전력", "전기"]),
    ("public_lan", "Public LAN 포트 수", "2", ["lan", "publiclan", "pub_lan"]),
    ("private_lan", "Private LAN 포트 수", "2", ["privatelan", "priv_lan", "private"]),
    ("public_ip", "Public IP (여러 개면 ; 로 구분)", "203.0.113.11", ["publicip", "p.ip", "pip"]),
    ("virtual_ip", "Virtual IP (여러 개면 ; 로 구분)", "", ["virtualip", "vip", "v.ip"]),
    ("private_ip", "Private IP", "10.10.1.11", ["privateip"]),
    ("mgmt_ip", "관리 IP (iDRAC/iLO)", "10.99.1.11", ["mgmt", "mgmtip", "관리ip", "idrac", "ilo"]),
    ("description", "용도/설명", "웹 서버", ["desc", "설명", "용도", "비고"]),
]
SPEC_KEYS = ["asset_type", "serial_number", "cpu", "ram", "storage", "gpu",
             "power_w", "public_lan", "private_lan", *IP_FIELDS]


def _norm_header(h):
    return re.sub(r"[\s_\-()]", "", (h or "").strip().lstrip("﻿").lower())


HEADER_MAP = {}
for key, _label, _ex, aliases in CSV_COLUMNS:
    for name in [key, *aliases]:
        HEADER_MAP.setdefault(_norm_header(name), key)


def template_csv():
    """BOM 포함 UTF-8 (엑셀에서 바로 열어도 한글이 깨지지 않음)."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([c[0] for c in CSV_COLUMNS])
    writer.writerow([c[2] for c in CSV_COLUMNS])
    return "﻿" + out.getvalue()


# CSV가 아닌 파일의 첫 바이트 (엑셀 .xlsx/.zip, 옛 엑셀 .xls, PDF)
BINARY_SIGNATURES = (
    (b"PK\x03\x04", "엑셀(.xlsx) 또는 압축 파일"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "옛 엑셀(.xls) 파일"),
    (b"%PDF", "PDF 파일"),
)
SAVE_AS_CSV = "엑셀에서 '다른 이름으로 저장 → CSV UTF-8(쉼표로 분리)'로 저장한 파일을 올려 주세요."


def decode_csv(raw: bytes) -> str:
    """올린 파일을 글자로 읽는다. CSV가 아닌 파일(엑셀 원본 등)은 막는다."""
    for sig, what in BINARY_SIGNATURES:
        if raw.startswith(sig):
            raise ValidationError(f"{what}은 그대로 올릴 수 없습니다. {SAVE_AS_CSV}")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):  # 엑셀 '유니코드 텍스트'(UTF-16)
        encodings = ("utf-16",)
    else:
        encodings = ("utf-8-sig", "cp949")
    for enc in encodings:
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError:
            continue
        if "\x00" in text:
            break
        return text
    raise ValidationError(f"CSV 파일로 읽을 수 없습니다. {SAVE_AS_CSV}")


def text_problems(model, values):
    """저장할 글자 값을 모델 칸 기준으로 점검해 문제 목록을 돌려준다.
    - 칸 길이 초과 (PostgreSQL은 넘으면 저장 자체가 실패)
    - 보이지 않는 제어 문자(NUL 등)나 깨진 글자(\ufffd): 바이너리 파일이 글자로 읽혔을 때 생김"""
    problems = []
    for name, value in values.items():
        if not isinstance(value, str) or not value:
            continue
        try:
            field = model._meta.get_field(name)
        except Exception:
            field = None
        label = str(getattr(field, "verbose_name", "") or name)
        if "\ufffd" in value or any(ord(c) < 32 and c not in "\t\n\r" or ord(c) == 127 for c in value):
            problems.append(f"{label}에 깨진 글자나 보이지 않는 문자가 있습니다.")
        elif getattr(field, "max_length", None) and len(value) > field.max_length:
            problems.append(f"{label}이(가) 너무 깁니다 ({len(value)}자, 최대 {field.max_length}자).")
    return problems


def check_text(model, values):
    problems = text_problems(model, values)
    if problems:
        raise ValidationError(" ".join(problems))


def parse_csv(raw: bytes):
    """CSV를 읽어 (행 dict 목록, 인식 못한 열 목록) 반환."""
    text = decode_csv(raw)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    reader = csv.reader(io.StringIO(text), dialect)
    rows = [r for r in reader if any(c.strip() for c in r)]
    if not rows:
        raise ValidationError("CSV 파일이 비어 있습니다.")

    header = rows[0]
    keys = [HEADER_MAP.get(_norm_header(h)) for h in header]
    if "hostname" not in keys:
        raise ValidationError("첫 줄에 hostname 열이 없습니다. 양식을 내려받아 열 이름을 확인해 주세요.")
    unknown = [h for h, k in zip(header, keys) if k is None and h.strip()]

    parsed = []
    for line_no, cols in enumerate(rows[1:], start=2):
        item = {}
        for k, v in zip(keys, cols):
            if k and k not in item:
                item[k] = v.strip()
        parsed.append((line_no, item))
    return parsed, unknown


def _existing_ip_owners(exclude_id=None):
    owners = {}
    qs = ServerAsset.objects.only("id", "hostname", "public_ip", "private_ip", "mgmt_ip")
    if exclude_id:
        qs = qs.exclude(id=exclude_id)
    for s in qs:
        for field in ("public_ip", "private_ip", "mgmt_ip"):
            for ip in split_ips(getattr(s, field) or ""):
                owners.setdefault(ip, s.hostname or f"#{s.id}")
    return owners


def validate_import(rack, parsed_rows):
    """각 행을 검증해 저장할 값(data)과 오류/경고를 붙여 돌려준다. 저장은 하지 않음."""
    results = []
    seen_hosts = {}
    seen_serials = {}
    placed = []  # 이 파일 안에서 앞서 배치된 (이름, start, size)
    ip_owners = _existing_ip_owners()

    for line_no, row in parsed_rows:
        errors, warnings = [], []
        hostname = row.get("hostname", "")
        data = None
        try:
            if not hostname:
                raise ValidationError("hostname이 비어 있습니다.")
            if hostname.lower() in seen_hosts:
                raise ValidationError(f"파일 안에서 {seen_hosts[hostname.lower()]}행과 호스트명이 중복됩니다.")
            if hostname_taken(hostname, building=rack.building):
                raise ValidationError("같은 건물에 같은 호스트명의 장비가 이미 등록되어 있습니다.")

            start_u = to_int(row.get("start_u"), "start_u", required=True, minimum=1)
            size_u = to_int(row.get("size_u"), "size_u", minimum=1)
            if size_u is None:
                size_u = guess_size_u(row.get("model_name"))
                warnings.append(f"size_u가 비어 있어 모델명으로 {size_u}U로 추정했습니다.")
            err = placement_error(rack, start_u, size_u, extra=placed)
            if err:
                raise ValidationError(err)

            raw_status = (row.get("status") or "WAIT").strip()
            status = raw_status.upper() if raw_status.upper() in STATUS_CODES else STATUS_ALIASES.get(raw_status.replace(" ", ""))
            if not status:
                raise ValidationError(f"알 수 없는 상태값: '{raw_status}' (WAIT/SETUP/HOLD/OPER/MAINT/IDLE 중 하나)")

            asset_type = (row.get("asset_type") or "server").strip().lower()
            if asset_type not in ASSET_TYPES:
                raise ValidationError(f"알 수 없는 장비 종류: '{asset_type}' (server/storage/switch 중 하나)")

            for f, label in (("power_w", "power_w"), ("public_lan", "public_lan"), ("private_lan", "private_lan")):
                n = to_int(row.get(f), label, minimum=0)
                row[f] = "" if n is None else str(n)

            setup_year = (row.get("setup_year") or "").strip()
            if setup_year and not re.fullmatch(r"\d{4}", setup_year):
                raise ValidationError(f"setup_year는 4자리 연도여야 합니다: '{setup_year}'")

            serial = (row.get("serial_number") or "").strip()
            if serial:
                if serial.upper() in seen_serials:
                    raise ValidationError(f"파일 안에서 {seen_serials[serial.upper()]}행과 S/N이 중복됩니다: {serial}")
                owner = serial_owner(serial)
                if owner:
                    raise ValidationError(f"S/N {serial}은(는) 이미 다른 장비({owner.hostname or owner.model_name})에 등록되어 있습니다.")

            for f in IP_FIELDS:
                row[f] = normalize_ip_list(row.get(f, ""))
                if f == "virtual_ip":
                    continue  # VIP는 이중화 장비끼리 공유할 수 있어 중복 검사 제외
                for ip in split_ips(row[f]):
                    if ip in ip_owners:
                        warnings.append(f"{f} {ip}는 [{ip_owners[ip]}]에서 이미 사용 중입니다.")

            specs = {k: row.get(k, "") for k in SPEC_KEYS}
            specs["asset_type"] = asset_type
            specs["os_version"] = row.get("os_version", "")
            data = {
                "hostname": hostname,
                "model_name": row.get("model_name", ""),
                "status": status,
                "start_u": start_u,
                "size_u": size_u,
                "setup_year": setup_year,
                "description": row.get("description", ""),
                "os_version": row.get("os_version", ""),
                "specs": specs,
            }
            from .models import ServerAsset
            check_text(ServerAsset, {**{k: v for k, v in data.items() if k != "specs"},
                                     **{k: specs.get(k, "") for k in ServerAsset.SPEC_COLUMNS}})
            seen_hosts[hostname.lower()] = line_no
            if serial:
                seen_serials[serial.upper()] = line_no
            placed.append((hostname, start_u, size_u))
            for f in ("public_ip", "private_ip", "mgmt_ip"):
                for ip in split_ips(row[f]):
                    ip_owners.setdefault(ip, hostname)
        except ValidationError as e:
            errors.append(str(e))

        results.append({
            "line": line_no,
            "hostname": hostname,
            "model_name": row.get("model_name", ""),
            "start_u": row.get("start_u", ""),
            "size_u": data["size_u"] if data else row.get("size_u", ""),
            "status": data["status"] if data else row.get("status", ""),
            "errors": errors,
            "warnings": warnings,
            "data": data,
        })
    return results


# ---------------------------------------------------------------------------
# 현장 장비 (monday PM 현황 스냅샷) 가져오기
# ---------------------------------------------------------------------------
FIELD_COLUMNS = {
    # 내부 키: 인식할 열 이름들 (영문 키 / monday 열 제목)
    "monday_item_id": ["monday_item_id", "monday ID", "item id", "id"],
    "hostname": ["hostname", "name", "호스트명"],
    "site_group": ["group", "그룹", "그룹(현장/제품)", "site_group"],
    "complex": ["complex", "단지"],
    "product": ["product", "제품명", "제품"],
    "status": ["status", "상태"],
    "model_name": ["model", "model_name", "모델"],
    "serial_number": ["serial_number", "s/n", "sn", "시리얼"],
    "ipmi_ip": ["ipmi_ip", "ipmi ip"],
    "public_ip": ["public_ip", "public ip"],
    "private_ip": ["private_ip", "private ip"],
    "ipmi_status": ["ipmi_status", "ipmi 상태"],
    "pm_date": ["pm_date", "pm 날짜"],
    "pm_status": ["pm_status", "pm 상태"],
    "warranty_end": ["warranty_end", "워런티 종료", "워런티종료"],
    "cpu": ["cpu"], "memory": ["memory"], "network": ["network"], "disk": ["disk"],
    "fans": ["fans"], "cache_battery": ["cache_battery", "cache battery"],
    "note": ["note", "비고"],
    "hw_type": ["hw_type", "종류", "구분", "type"],
}
FIELD_HEADER_MAP = {_norm_header(a): k for k, aliases in FIELD_COLUMNS.items() for a in aliases}


def _parse_date(value, label):
    from datetime import date
    v = (value or "").strip()
    if not v:
        return None
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        raise ValidationError(f"{label} 날짜 형식이 올바르지 않습니다: '{v}' (YYYY-MM-DD)")


def import_field_assets(raw: bytes, dry_run=False):
    """PM 현황 양식(monday와 같은 열)의 CSV를 현장 장비로 반영한다.

    - monday ID가 있는 행: 같은 ID의 장비를 갱신, 없으면 새로 만든다.
      ITAM에서 직접 고친 장비(locally_modified)는 덮어쓰지 않는다.
    - monday ID가 없는 행(직접 작성한 파일): 새 장비로 추가한다.
      같은 현장에 같은 호스트명이 이미 있거나 파일 안에서 겹치면 '중복'으로 건너뛴다.
    - 파일에 없는 기존 장비는 지우지 않는다.
    """
    from django.db import transaction
    from django.utils import timezone
    from .models import FieldAsset

    text = decode_csv(raw)
    rows = [r for r in csv.reader(io.StringIO(text)) if any(c.strip() for c in r)]
    if not rows:
        raise ValidationError("CSV 파일이 비어 있습니다.")
    keys = [FIELD_HEADER_MAP.get(_norm_header(h)) for h in rows[0]]
    if "hostname" not in keys:
        raise ValidationError("첫 줄에 Hostname 열이 없습니다. '양식 내려받기'로 받은 파일의 열 이름을 확인해 주세요.")

    def dup_key(hostname, site):
        return (hostname.strip().lower(), re.sub(r"\s+", " ", (site or "").strip().lower()))

    now = timezone.now()
    created = updated = kept = 0
    errors, duplicates = [], []
    seen = {}  # 이 파일에서 이미 나온 (호스트명, 현장) → 행 번호
    # 줄마다 조회하지 않도록 처음에 한 번 읽어 둔다 (가져오는 동안 만들거나 바꾼 장비도 아래에서 같이 고쳐 둠)
    by_mid, by_host = {}, {}  # monday ID → 장비, 호스트명(소문자) → 장비 목록

    def index(a):
        if a.monday_item_id:
            by_mid[a.monday_item_id] = a
        by_host.setdefault(a.hostname.lower(), []).append(a)

    def unindex_host(a):
        same = by_host.get(a.hostname.lower(), [])
        if a in same:
            same.remove(a)

    for a in FieldAsset.objects.all():
        index(a)
    placed = rack_servers_by_field_asset()
    with transaction.atomic():
        for line_no, cols in enumerate(rows[1:], start=2):
            item = {}
            for k, v in zip(keys, cols):
                if k and k not in item:
                    item[k] = v.strip()
            try:
                if not item.get("hostname"):
                    raise ValidationError("Hostname이 비어 있습니다.")
                values = {
                    k: item.get(k, "") for k in (
                        "hostname", "site_group", "complex", "product", "status", "model_name",
                        "serial_number", "ipmi_ip", "public_ip", "private_ip", "ipmi_status", "pm_status", "note")
                }
                values["status"] = _choice(values["status"], FIELD_STATUSES, "상태")
                values["ipmi_status"] = _choice(values["ipmi_status"], IPMI_STATUSES, "IPMI 상태")
                values["pm_status"] = _choice(values["pm_status"], ("완료", "확인 필요", "미사용"), "PM 상태")
                values["pm_date"] = _parse_date(item.get("pm_date"), "PM 날짜")
                values["warranty_end"] = _parse_date(item.get("warranty_end"), "워런티 종료")
                values["health"] = clean_health(item, FieldAsset.HEALTH_PARTS)
                hw = _hw_type(item.get("hw_type"))   # 종류 열이 있으면 그 값, 없으면 새 장비만 모델명으로 추정
                if hw:
                    values["hw_type"] = hw
                check_text(FieldAsset, {**values, "monday_item_id": item.get("monday_item_id") or ""})
                values["imported_at"] = now

                mid = item.get("monday_item_id") or None
                existing = by_mid.get(mid) if mid else None
                if existing:
                    if existing.locally_modified:
                        kept += 1  # ITAM에서 고친 장비는 그대로 둔다
                    else:
                        unindex_host(existing)
                        for k, v in values.items():
                            setattr(existing, k, v)
                        existing.save()
                        by_host.setdefault(existing.hostname.lower(), []).append(existing)
                        sync_rack_server(existing, placed)
                        updated += 1
                    continue

                if not mid:
                    key = dup_key(values["hostname"], values["site_group"])
                    where = values["site_group"] or "현장 미지정"
                    if key in seen:
                        duplicates.append({"line": line_no, "hostname": values["hostname"], "site_group": where,
                                           "reason": f"파일 안 {seen[key]}행과 같은 현장·호스트명"})
                        continue
                    seen[key] = line_no
                    same = [a for a in by_host.get(values["hostname"].strip().lower(), [])
                            if dup_key(a.hostname, a.site_group) == key]
                    if same:
                        duplicates.append({"line": line_no, "hostname": values["hostname"], "site_group": where,
                                           "reason": "같은 현장에 같은 호스트명의 장비가 이미 있음"})
                        continue
                    values["locally_modified"] = True  # monday와 무관하게 ITAM에서 등록한 장비

                values.setdefault("hw_type", guess_hw_type(values["model_name"], values["product"], values["hostname"]))
                index(FieldAsset.objects.create(monday_item_id=mid, **values))
                created += 1
            except ValidationError as e:
                errors.append({"line": line_no, "hostname": item.get("hostname", ""), "error": str(e)})
        if dry_run:
            transaction.set_rollback(True)
    return {"created": created, "updated": updated, "kept": kept, "duplicates": duplicates,
            "errors": errors, "total": len(rows) - 1}


# 직접 작성용 양식 (monday PM 현황과 같은 열 + 맨 끝에 선택 항목 monday ID)
FIELD_TEMPLATE_COLUMNS = [
    ("Hostname", "P1D-DB-A"), ("종류", "서버"), ("그룹(현장/제품)", "P1D DM"), ("단지", "Memory"), ("제품명", "DM"),
    ("상태", "가동"), ("Model", "DL360 Gen10"), ("S/N", "SGH123ABCD"), ("IPMI IP", "100.100.110.1"),
    ("Public IP", "10.120.13.10"), ("Private IP", "100.100.100.1"), ("IPMI 상태", "접속 가능"),
    ("PM 날짜", "2026-11-09"), ("PM 상태", "완료"), ("워런티 종료", "2028-12-31"),
    ("CPU", "정상"), ("Memory", "정상"), ("Network", "정상"), ("DISK", "정상"), ("Fans", "정상"),
    ("Cache Battery", "정상"), ("비고", "신규 설치"), ("monday ID", ""),
]


def field_template_csv():
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow([c for c, _ in FIELD_TEMPLATE_COLUMNS])
    w.writerow([e for _, e in FIELD_TEMPLATE_COLUMNS])
    return "\ufeff" + out.getvalue()


# ---------------------------------------------------------------------------
# 현장 장비 직접 등록/수정, PM 점검 기록
# ---------------------------------------------------------------------------
FIELD_STATUSES = ("가동", "Setup 전", "운영 전환", "확인 필요", "Parts 교체 필요", "유휴 서버 전환", "사용불가", "폐기")
IPMI_STATUSES = ("접속 가능", "접속 불가", "확인 필요", "IP 없음")
HEALTH_VALUES = ("정상", "Fault", "Disable", "")
# 스토리지로 볼 모델명·제품명·호스트명 낱말 (2026-12-16). intake/setup_read.py STORAGE_RE 에 흔한 스토리지 제품군을 더함
#  (2026-12-16 2차) 실제 데이터: 호스트명에 장비 이름이 붙어 있음(PURESTORAGE, MSASTORAGE, UNITY, SRD-PURE-AGS) → 호스트명에도 같은 낱말을 봄,
#  Pure 모델명 'FA X20 R4'·'X20R3' 추가
STORAGE_MODEL_RE = re.compile(
    r"UNITY|STORAGE|스토리지|PURE|FLASH\s*ARRAY|FLASHBLADE|NETAPP|\bFAS\s?\d|\bAFF\b|POWER\s*STORE|POWER\s*VAULT|POWER\s*SCALE|"
    r"ISILON|\bME[45]\d*\b|\bNAS\b|\bSAN\b|\bVNX|\bVMAX|POWERMAX|NIMBLE|ALLETRA|3PAR|PRIMERA|\bMSA\s?\d|\bEVA\b|"
    r"\bVSP\b|OCEANSTOR|COMPELLENT|EQUALLOGIC|DATA\s*DOMAIN|STOREONCE|STORWIZE|FLASHSYSTEM|SYNOLOGY|QNAP|"
    r"\bFA\s?-?X\d|\bX\d{2,3}\s?R\d\b", re.I)
# 호스트명에서 따로 떨어진 STG·NAS (예: P1D-STG-01) — STORAGE·UNITY·PURE 등은 STORAGE_MODEL_RE 로 붙여 써도 찾음
STORAGE_HOST_RE = re.compile(r"(^|[^A-Z0-9])(STG|NAS)([^A-Z0-9]|$)", re.I)


def guess_hw_type(model_name="", product="", hostname=""):
    """모델명·제품명·호스트명으로 서버/스토리지를 추정 ('server' | 'storage')"""
    text = f"{model_name or ''} {product or ''} {hostname or ''}"
    if STORAGE_MODEL_RE.search(text) or STORAGE_HOST_RE.search(hostname or ""):
        return "storage"
    return "server"


def _hw_type(value, current=None):
    """화면·CSV 의 종류 값 → 'server'|'storage'. 한글·영문 모두 받음, 빈 값이면 None"""
    v = (value or "").strip().lower()
    if not v:
        return None
    if v in ("server", "서버", "svr"):
        return "server"
    if v in ("storage", "스토리지", "stg"):
        return "storage"
    raise ValidationError(f"종류는 '서버' 또는 '스토리지'만 됩니다: '{value}'")


FIELD_TEXT_KEYS = ("hostname", "site_group", "complex", "product", "status", "model_name", "serial_number",
                   "ipmi_ip", "public_ip", "private_ip", "ipmi_status", "pm_status", "note")


def _choice(value, allowed, label, current=None):
    v = (value or "").strip()
    if v and v not in allowed and v != current:
        raise ValidationError(f"{label} 값이 올바르지 않습니다: '{v}' ({' / '.join(a for a in allowed if a)})")
    return v


def clean_health(data, parts):
    health = {}
    for p in parts:
        v = (data or {}).get(p, "") or ""
        health[p] = _choice(v, HEALTH_VALUES, f"부품 상태({p})")
    return health


def clean_field_asset(data, asset=None):
    """화면에서 장비를 추가/수정할 때의 검증. asset이 있으면 보낸 값만 바꾼다."""
    from .models import FieldAsset
    cur = (lambda k: getattr(asset, k)) if asset else (lambda k: "")
    out = {}
    for k in FIELD_TEXT_KEYS:
        if k in data or not asset:
            out[k] = (data.get(k) or "").strip()
    if "hostname" in out and not out["hostname"]:
        raise ValidationError("Hostname은 필수입니다.")
    if "status" in out:
        out["status"] = _choice(out["status"], FIELD_STATUSES, "상태", cur("status"))
    if "ipmi_status" in out:
        out["ipmi_status"] = _choice(out["ipmi_status"], IPMI_STATUSES, "IPMI 상태", cur("ipmi_status"))
    if "pm_status" in out:
        out["pm_status"] = _choice(out["pm_status"], ("완료", "확인 필요", "미사용"), "PM 상태", cur("pm_status"))
    for k in ("ipmi_ip", "public_ip", "private_ip"):
        # monday에서 온 값은 형식이 제각각이라, 바뀐 경우에만 IP 형식을 검사한다
        if k in out and out[k] and out[k] != cur(k):
            out[k] = normalize_ip_list(out[k])
    for k, label in (("pm_date", "PM 날짜"), ("warranty_end", "워런티 종료")):
        if k in data or not asset:
            out[k] = _parse_date(data.get(k), label)
    if "health" in data or not asset:
        out["health"] = clean_health(data.get("health"), FieldAsset.HEALTH_PARTS)
    if "hw_type" in data:
        t = _hw_type(data.get("hw_type"))
        if t:
            out["hw_type"] = t
    if not asset and "hw_type" not in out:   # 새 장비: 고르지 않았으면 모델명으로 추정
        out["hw_type"] = guess_hw_type(out.get("model_name"), out.get("product"), out.get("hostname"))
    out["locally_modified"] = True
    return out


def undo_asset_pm(asset, record):
    """지울 PM 기록이 하나뿐이면 장비의 PM 날짜·결과를 그 기록을 넣기 전 값으로 되돌린다 (2026-12-29).

    되돌리지 않으면 잘못 넣은 기록을 지워도 PM 현황에 '완료'로 남는다. 이전 값은 변경 이력에서 찾는다(monday에서 온 날짜 등).
    """
    if asset.pm_records.exclude(id=record.id).exists() or asset.pm_date != record.pm_date:
        return
    old = asset.history.filter(history_date__lt=record.created_at).order_by("-history_date", "-history_id").first()
    asset.pm_date, asset.pm_status = (old.pm_date, old.pm_status) if old else (None, "")
    asset.save()


def refresh_asset_pm(asset):
    """가장 최근 PM 기록을 장비의 PM 날짜/상태/부품 상태로 반영한다."""
    latest = asset.pm_records.order_by("-pm_date", "-id").first()
    if latest:
        asset.pm_date = latest.pm_date
        asset.pm_status = latest.pm_status
        asset.health = latest.health
        asset.locally_modified = True
        asset.save()


# ---------------------------------------------------------------------------
# 현장 장비 → 랙 자동(임시) 배치
# ---------------------------------------------------------------------------
# monday 그룹 이름 끝에 붙은 제품명 (그룹 = '현장 + 제품')
PRODUCT_SUFFIXES = ["DMM 25", "MI-MCA", "MiDEWS", "BlueCats", "OPTICA", "AEGIS", "SSAT", "IRIS",
                    "MiOS", "MMS", "DAQ", "ADC", "DM"]
FIELD_STATUS_MAP = {
    "가동": "OPER", "Setup 전": "SETUP", "운영 전환": "SETUP",
    "확인 필요": "MAINT", "Parts 교체 필요": "MAINT", "사용불가": "MAINT",
    "유휴 서버 전환": "IDLE", "폐기": "IDLE",
}
AUTO_RACK_LOCATION = "자동 배치 (임시) - 실제 위치로 옮겨 주세요"
AUTO_RACK_HEIGHT = 42
AUTO_RACK_USABLE = 40  # 맨 위 2U는 스위치 등을 위해 비워 둔다


def site_from_group(group):
    """'P1D MiDEWS' → 'P1D', '1L , 2L ,6L DM' → '1L, 2L, 6L', 'P4  DMM 25' → 'P4'"""
    g = re.sub(r"\s+", " ", (group or "").strip())
    for suffix in PRODUCT_SUFFIXES:
        if g.lower().endswith(" " + suffix.lower()):
            g = g[: -len(suffix)].strip()
            break
    g = re.sub(r"\s*,\s*", ", ", g)
    return g or "현장 미지정"


def guess_asset_type(asset):
    text = f"{asset.hostname} {asset.model_name}".lower()
    if any(k in text for k in ("storage", "unity", "pure", "netapp", "powerscale", "x20", "fas")):
        return "storage"
    if "switch" in text:
        return "switch"
    return "server"


def _clean_ip_for_rack(value):
    """랙 장비의 IP 칸에 넣을 수 있는 값이면 정리해서, 아니면 None."""
    try:
        return normalize_ip_list(value)
    except ValidationError:
        return None


def place_field_assets(dry_run=False):
    """아직 랙에 배치되지 않은 현장 장비를 단지/현장/제품별 랙에 아래(U1)부터 차례로 넣는다.

    캠퍼스=단지, 건물=현장, 랙='{제품}-RACK-NN'. 랙이 차면 다음 번호 랙을 만든다.
    이미 배치한 장비(specs.field_asset_id)는 건너뛰므로 여러 번 실행해도 된다.
    """
    from collections import defaultdict
    from django.db import transaction
    from .models import Building, Campus, FieldAsset, Rack

    placed_ids = {str(fid) for fid in ServerAsset.objects.filter(field_asset__isnull=False)
                  .values_list("field_asset_id", flat=True)}
    todo = [a for a in FieldAsset.objects.order_by("complex", "site_group", "hostname") if str(a.id) not in placed_ids]

    groups = defaultdict(list)
    for a in todo:
        groups[(a.complex or "단지 미지정", site_from_group(a.site_group), a.product or "기타")].append(a)

    placed_serials = set()
    summary = {"placed": 0, "skipped_already": len(placed_ids), "racks_created": 0,
               "renamed": [], "ip_fixed": [], "racks": []}
    with transaction.atomic():
        for (complex_name, site, product), assets in sorted(groups.items()):
            campus, _ = Campus.objects.get_or_create(name=complex_name)
            building, _ = Building.objects.get_or_create(campus=campus, name=site)
            rack_no, rack, cursor = 0, None, 1
            for a in sorted(assets, key=lambda x: x.hostname.lower()):
                size = guess_size_u(a.model_name)
                # 현재 랙에 자리가 없으면 다음 랙
                while rack is None or cursor + size - 1 > AUTO_RACK_USABLE:
                    rack_no += 1
                    name = f"{product}-RACK-{rack_no:02d}"
                    rack, created = Rack.objects.get_or_create(
                        building=building, name=name,
                        defaults={"location": AUTO_RACK_LOCATION, "total_u_space": AUTO_RACK_HEIGHT})
                    summary["racks_created"] += created
                    used = [s.start_u + (s.size_u or 1) - 1 for s in rack.servers.all() if s.start_u]
                    cursor = max(used, default=0) + 1
                    summary["racks"].append(f"{complex_name} > {site} > {name}")

                rack_server_from_field(a, rack, cursor, size, placed_serials, summary, "현장 장비에서 자동 배치")
                cursor += size
                summary["placed"] += 1
        if dry_run:
            transaction.set_rollback(True)
    summary["racks"] = sorted(set(summary["racks"]))
    return summary


def rack_server_from_field(a, rack, start_u, size, placed_serials=None, summary=None, how="현장 장비에서 배치", save=True):
    """현장 장비(FieldAsset) 한 대 → 랙 장비(ServerAsset). 자동 배치·직접 배치 공통 (2026-12-16 공통으로 뺌)
    - 같은 건물에 같은 호스트명이 있으면 ' (2)' 처럼 붙이고 메모에 원래 이름
    - S/N 이 다른 랙 장비와 겹치면 비움, IP 형식이 랙 칸에 안 맞으면 비우고 메모
    돌려주는 값: (ServerAsset, notes)  — save=False 면 저장하지 않은 객체"""
    building = rack.building
    hostname, notes = a.hostname.strip(), []
    if hostname_taken(hostname, building=building):
        n = 2
        while hostname_taken(f"{hostname} ({n})", building=building):
            n += 1
        notes.append(f"monday 원래 이름: {hostname} (같은 현장에 같은 이름이 있어 ({n})을 붙임)")
        if summary is not None:
            summary["renamed"].append(f"{building.name}: {hostname} → {hostname} ({n})")
        hostname = f"{hostname} ({n})"

    placed_serials = placed_serials if placed_serials is not None else set()
    serial = (a.serial_number or "").strip()
    if serial and (serial_owner(serial) or serial.upper() in placed_serials):
        notes.append(f"S/N {serial}: 다른 랙 장비와 겹쳐 비워 둠")
        serial = ""
    if serial:
        placed_serials.add(serial.upper())
    specs = {"asset_type": guess_asset_type(a), "serial_number": serial,
             "field_asset_id": a.id, "monday_item_id": a.monday_item_id or "",
             "power_w": "", "public_lan": "", "private_lan": "", "virtual_ip": "", "os_version": ""}
    for src, dst in (("ipmi_ip", "mgmt_ip"), ("public_ip", "public_ip"), ("private_ip", "private_ip")):
        raw = getattr(a, src) or ""
        clean = _clean_ip_for_rack(raw) if raw else ""
        if clean is None:
            notes.append(f"{src} 원래 값: {raw}")
            if summary is not None:
                summary["ip_fixed"].append(f"{a.hostname} {src}={raw}")
            clean = ""
        specs[dst] = clean

    desc = "\n".join([f"[{how}] {a.site_group}"] + notes + ([a.note] if a.note else []))
    sv = ServerAsset(rack=rack, hostname=hostname, model_name=a.model_name, start_u=start_u, size_u=size,
                     status=FIELD_STATUS_MAP.get(a.status, "WAIT"), description=desc, specs=specs)
    if save:
        sv.save()
        fill_location_from_rack(a, sv)  # H/W 장비의 빈 단지·현장·제품을 랙 위치로 (2026-12-24)
    return sv, notes


def place_field_assets_manual(items, dry_run=False):
    """H/W 현황 장비를 고른 랙·U 에 직접 배치 (2026-12-16 강민수: 자동 말고 내가 고른 곳으로).
    items: [{id, rack_id, start_u, size_u(없으면 모델명으로 추정)}]
    전부 되거나 전부 취소. 문제: 이미 배치됨 / 같은 장비 두 번 / 랙 높이 초과 / 겹침(이번에 넣는 장비끼리도)
    돌려주는 값: {problems: [...], items: [{id, hostname, rack, start_u, size_u, end_u, notes}], placed}"""
    from django.db import transaction
    from .models import FieldAsset, Rack
    if not items:
        raise ValidationError("배치할 장비를 하나 이상 골라 주세요.")
    if len(items) > 200:
        raise ValidationError("한 번에 200대까지 배치할 수 있습니다.")
    ids = [int(x.get("id") or 0) for x in items]
    assets = {a.id: a for a in FieldAsset.objects.filter(id__in=ids)}
    racks = {r.id: r for r in Rack.objects.select_related("building__campus").filter(id__in={int(x.get("rack_id") or 0) for x in items})}
    placed = {s.field_asset_id: s for s in ServerAsset.objects.select_related("rack__building").filter(field_asset_id__in=ids, rack__isnull=False)}
    problems, out, pending, seen = [], [], {}, set()
    with transaction.atomic():
        placed_serials = set()
        for x in items:
            a = assets.get(int(x.get("id") or 0))
            rack = racks.get(int(x.get("rack_id") or 0))
            if not a:
                problems.append(f"장비 id {x.get('id')} 를 찾을 수 없습니다. 새로고침 후 다시 해 주세요.")
                continue
            if not rack:
                problems.append(f"{a.hostname}: 랙을 찾을 수 없습니다.")
                continue
            if a.id in seen:
                problems.append(f"{a.hostname}: 같은 장비를 두 번 넣었습니다.")
                continue
            seen.add(a.id)
            if a.id in placed:
                p = placed[a.id]
                problems.append(f"{a.hostname}: 이미 {p.rack.building.name} › {p.rack.name} 에 배치돼 있습니다.")
                continue
            try:
                start = int(x.get("start_u"))
                size = int(x.get("size_u") or guess_size_u(a.model_name))
            except (TypeError, ValueError):
                problems.append(f"{a.hostname}: U 위치가 올바르지 않습니다.")
                continue
            err = placement_error(rack, start, size, extra=pending.get(rack.id, []))
            if err:
                problems.append(f"{a.hostname} → {rack.name} U{start}: {err}")
                continue
            pending.setdefault(rack.id, []).append((a.hostname, start, size))
            sv, notes = rack_server_from_field(a, rack, start, size, placed_serials, how="H/W 현황에서 직접 배치")
            out.append({"id": a.id, "hostname": sv.hostname, "rack_id": rack.id,
                        "rack": f"{rack.building.campus.name} › {rack.building.name} › {rack.name}",
                        "start_u": start, "size_u": size, "end_u": start + size - 1, "notes": notes})
        if dry_run or problems:
            transaction.set_rollback(True)
    return {"problems": problems, "items": out, "placed": 0 if (dry_run or problems) else len(out)}


# ---------------------------------------------------------------------------
# 현장 장비 ↔ 랙 장비 연결 (배치 후 현장 장비 수정 내용을 랙 장비에 반영)
# ---------------------------------------------------------------------------
def rack_servers_by_field_asset(asset_ids=None):
    """현장 장비 id → 배치된 랙 장비. (랙 장비 specs.field_asset_id 로 연결)"""
    qs = ServerAsset.objects.select_related("rack__building__campus").filter(rack__isnull=False, field_asset__isnull=False)
    if asset_ids is not None:
        qs = qs.filter(field_asset_id__in=asset_ids)
    return {s.field_asset_id: s for s in qs}


def rack_link(server):
    if not server:
        return None
    r = server.rack
    end = server.start_u + (server.size_u or 1) - 1 if server.start_u else None
    return {
        "server_id": server.id, "rack_id": r.id, "building_id": r.building_id, "campus_id": r.building.campus_id,
        "path": f"{r.building.campus.name} > {r.building.name} > {r.name}",
        "u": f"U{server.start_u}" + (f"~U{end}" if end and end != server.start_u else "") if server.start_u else "",
        "hostname": server.hostname,
    }


def sync_rack_server(asset, placed=None):
    """현장 장비의 호스트명·모델·상태·S/N·IP를 연결된 랙 장비에 반영. 연결된 랙 장비가 없으면 아무것도 안 함.

    랙 위치·크기·전력·LAN 등 랙에서만 관리하는 값은 건드리지 않는다.
    호스트명은 같은 건물에 이미 같은 이름이 있으면 바꾸지 않는다.
    placed: 미리 읽어 둔 rack_servers_by_field_asset() 결과 (CSV 가져오기처럼 여러 장비를 한꺼번에 반영할 때 줄마다 조회하지 않도록).
    """
    if placed is None:
        placed = rack_servers_by_field_asset({asset.id})
    server = placed.get(asset.id)
    if not server:
        return None
    specs = dict(server.specs or {})
    serial = (asset.serial_number or "").strip()
    # 다른 랙 장비가 같은 S/N을 쓰고 있으면 S/N은 바꾸지 않는다 (고유)
    if not serial_owner(serial, exclude_id=server.id):
        specs["serial_number"] = serial
    for src, dst in (("ipmi_ip", "mgmt_ip"), ("public_ip", "public_ip"), ("private_ip", "private_ip")):
        raw = getattr(asset, src) or ""
        specs[dst] = (_clean_ip_for_rack(raw) or "") if raw else ""
    server.specs = specs
    server.model_name = asset.model_name
    server.status = FIELD_STATUS_MAP.get(asset.status, server.status)
    if (asset.status or "").strip() == "폐기":
        # H/W 현황에서 폐기 → 사이트 현황 랙에서 뺀다 (기록은 남김) (2026-12-21)
        before = f"{server.rack.name} · {server.start_u}U"
        server.rack, server.start_u = None, None
        server._change_reason = f"H/W 현황에서 폐기 → 랙에서 뺌 ({before})"
        server.save()
        return server
    new_name = asset.hostname.strip()
    if new_name and new_name.lower() != server.hostname.lower().split(" (")[0] \
            and not hostname_taken(new_name, exclude_id=server.id, building=server.rack.building):
        server.hostname = new_name
    server.save()
    return server


# ---------------------------------------------------------------------------
# 서버 옮기기 (랙 현황판 끌어 놓기 · 다른 곳으로 옮기기, 2026-12-09)
# ---------------------------------------------------------------------------
def rack_label(rack):
    b = rack.building
    return f"{b.campus.name} › {b.name} › {rack.name}"


def _product_of(site_group):
    """'S1 MMS' → 'MMS', 'P1D MiDEWS' → 'MiDEWS', 'S1' → '' (site_from_group이 떼어 내는 제품 부분)"""
    g = re.sub(r"\s+", " ", (site_group or "").strip())
    for suffix in PRODUCT_SUFFIXES:
        if g.lower().endswith(" " + suffix.lower()):
            return g[-len(suffix):]
    return ""


def field_location_after(asset, rack):
    """랙을 옮긴 뒤 서버 현황(현장 장비)의 단지·현장: 단지 = 캠퍼스 이름, 현장 = 건물 이름 + 원래 제품 부분
    (자동 배치가 단지→캠퍼스, 현장에서 제품을 뗀 것→건물로 만드는 것의 반대)"""
    product = _product_of(asset.site_group)
    return rack.building.campus.name, f"{rack.building.name} {product}".strip()


def swap_plan(server, rack, start_u):
    """옮길 자리에 다른 장비가 있으면 자리 바꾸기 계획을 세운다 (2026-12-21 강민수: 겹친다고 막지 말고 자동으로 맞바꿈).

    옮길 자리와 겹치는 장비들(묶음)을 끌어 온 장비가 비운 자리로 보낸다. 묶음 안의 간격은 그대로,
    크기가 다르면 비운 자리 근처에서 맞는 곳(원래 시작 U에 가까운 순)을 찾는다.
    반환: (계획 [(장비, 새 시작 U)], 문제 문구). 겹치는 장비가 없으면 ([], None).
    같은 건물 안(같은 랙·다른 랙)에서만 바꾼다 — 다른 건물은 호스트명·H/W 현황 현장이 함께 바뀌어야 해서 막는다.
    """
    size = server.size_u or 1
    end = start_u + size - 1
    if start_u < 1 or end > (rack.total_u_space or 42):
        return [], None  # 랙 높이 문제는 placement_error 가 알린다
    occ = [o for o in rack.servers.exclude(id=server.id)
           if o.start_u is not None and start_u <= o.start_u + (o.size_u or 1) - 1 and end >= o.start_u]
    if not occ:
        return [], None
    names = ", ".join(o.hostname or o.model_name or "이름 없음" for o in occ)
    if server.rack_id is None or server.start_u is None:
        return [], f"[{names}] 장비가 그 자리에 있습니다."
    home = server.rack
    if home.building_id != rack.building_id:
        return [], f"[{names}] 장비가 그 자리에 있습니다. 다른 건물의 장비와는 자리를 바꿀 수 없으니 빈 자리로 옮겨 주세요."
    s1 = server.start_u
    omin = min(o.start_u for o in occ)
    omax = max(o.start_u + (o.size_u or 1) - 1 for o in occ)
    span = omax - omin + 1
    total = home.total_u_space or 42
    skip = {o.id for o in occ} | {server.id}
    taken = [(x.start_u, x.start_u + (x.size_u or 1) - 1)
             for x in home.servers.exclude(id__in=skip) if x.start_u is not None]
    if home.id == rack.id:
        taken.append((start_u, end))  # 끌어 온 장비의 새 자리
    lo, hi = sorted((s1, s1 + size - span))
    for c in sorted(range(lo, hi + 1), key=lambda c: (abs(c - s1), c)):
        if c < 1 or c + span - 1 > total:
            continue
        moved = [(o, o.start_u - omin + c) for o in occ]
        if any(n <= te and n + (o.size_u or 1) - 1 >= ts for o, n in moved for ts, te in taken):
            continue
        return moved, None
    return [], (f"[{names}] 장비({span}U)를 {server.hostname or '옮기는 장비'}의 원래 자리(U{s1}~U{s1 + size - 1}) 쪽으로 "
                f"바꿔 넣을 공간이 없습니다.")


def move_check(server, rack, start_u, new_hostname=None):
    """옮기기 전 검사. 문제 문구 목록, 건물이 바뀌는지, 호스트명 중복인지(→ 화면이 「새 호스트명」 칸을 띄움),
    연결된 서버 현황 기록의 지금·바뀔 단지·현장. new_hostname을 주면 그 이름으로 검사한다.
    다른 건물로 옮기면 서버 현황의 단지·현장도 바뀐다 (2026-12-09 사용자 결정)."""
    from .models import FieldAsset, ServerAsset
    problems, clash = [], False
    renaming = new_hostname is not None
    name = (new_hostname if renaming else server.hostname or "").strip()
    if renaming:
        if not name:
            problems.append("새 호스트명을 입력해 주세요.")
        else:
            problems += text_problems(ServerAsset, {"hostname": name})
    plan, swap_err = swap_plan(server, rack, start_u)
    err = swap_err or (None if plan else placement_error(rack, start_u, server.size_u or 1, exclude_id=server.id))
    if err:
        problems.append(err)
    swap = [{"id": o.id, "hostname": o.hostname, "size_u": o.size_u or 1,
             "from_u": o.start_u, "to_u": n, "to_rack": server.rack.name} for o, n in plan]
    cross = rack.building_id != server.rack.building_id
    if name and (cross or renaming) and hostname_taken(name, exclude_id=server.id, building=rack.building):
        clash = True
        problems.append(f"옮길 건물({rack.building.name})에 같은 호스트명의 장비가 이미 있습니다: {name}")
    fa = None
    if server.field_asset_id:
        f = server.field_asset
        new_complex = new_site = None
        if cross:
            new_complex, new_site = field_location_after(f, rack)
        site = new_site if cross else f.site_group
        if name and (cross or renaming):
            norm = re.sub(r"\s+", " ", (site or "").strip()).lower()
            dup = [o for o in FieldAsset.objects.filter(hostname__iexact=name).exclude(id=f.id)
                   if re.sub(r"\s+", " ", (o.site_group or "").strip()).lower() == norm]
            if dup:
                clash = True
                problems.append(f"H/W 현황에 같은 호스트명·현장({name} · {site})이 이미 있습니다.")
        fa = {"id": f.id, "complex": f.complex, "site_group": f.site_group,
              "new_complex": new_complex, "new_site_group": new_site}
    return {"problems": problems, "cross_building": cross, "hostname_clash": clash, "hostname": name,
            "field_asset": fa, "swap": swap, "_plan": plan}


def move_server(server, rack, start_u, new_hostname=None):
    """서버를 rack의 start_u로 옮긴다. 두 랙을 잠그고 다시 검사한 뒤 저장, 변경 이력에 출발→도착을 남긴다.
    다른 건물로 옮기면 연결된 서버 현황 기록의 단지·현장도 같은 트랜잭션에서 바꾼다."""
    from django.db import transaction
    from .models import Rack
    with transaction.atomic():
        list(Rack.objects.select_for_update().filter(id__in={server.rack_id, rack.id}).order_by("id"))
        server = type(server).objects.select_related("rack__building__campus").get(id=server.id)
        check = move_check(server, rack, start_u, new_hostname)
        if check["problems"]:
            raise ValidationError(check["problems"][0])
        old_name, name = server.hostname, check["hostname"]
        renamed = f"{old_name} → {name}" if name != old_name else ""
        before = f"{rack_label(server.rack)} · {server.start_u}U"
        home = server.rack
        for other, new_u in check["_plan"]:  # 자리 바꾸기: 그 자리에 있던 장비를 비울 자리로 먼저
            o_before = f"{rack_label(other.rack)} · {other.start_u}U"
            other.rack, other.start_u = home, new_u
            other._change_reason = (f"자리 바꾸기: {o_before} → {rack_label(home)} · {new_u}U "
                                    f"({server.hostname}와 맞바꿈)")
            other.save()
        server.rack, server.start_u, server.hostname = rack, start_u, name
        after = f"{rack_label(rack)} · {start_u}U"
        server._change_reason = f"이동: {before} → {after}" + (f" · 이름 {renamed}" if renamed else "")
        server.save()
        changed = ""
        fa = check["field_asset"]
        moved_site = fa and fa["new_complex"] is not None and (fa["new_complex"], fa["new_site_group"]) != (fa["complex"], fa["site_group"])
        if fa and (moved_site or renamed):
            asset = server.field_asset
            notes = []
            if moved_site:
                asset.complex, asset.site_group = fa["new_complex"], fa["new_site_group"]
                notes.append(f"{fa['complex']} › {fa['site_group']} → {fa['new_complex']} › {fa['new_site_group']}")
                changed = (f"단지 {fa['complex']} → {fa['new_complex']} · "
                           f"현장 {fa['site_group']} → {fa['new_site_group']}")
            if renamed:
                notes.append(f"이름 {asset.hostname} → {name}")
                asset.hostname = name
            asset._change_reason = "랙 이동에 따라 위치 변경: " + " · ".join(notes)
            asset.save()
    server._swapped = check["swap"]
    return server, before, after, changed, renamed


# ---------------------------------------------------------------------------
# 랙 통째로 다른 건물로 옮기기 (사이트 현황 '랙 옮기기' 창, 2026-12-16 강민수)
# ---------------------------------------------------------------------------
def building_label(building):
    return f"{building.campus.name} › {building.name}"


def rack_move_check(rack, building, new_name=None):
    """랙을 building 으로 옮기기 전 검사. 장비는 랙 안 자리 그대로 따라간다.
    new_name: 옮기면서 바꿀 랙 이름 (옮길 건물에 같은 이름 랙이 있을 때 화면에서 받음, 2026-12-16)
    문제(막음): 이미 그 건물 / 옮길 건물에 같은 이름의 랙 (→ name_clash, 화면이 「새 랙 이름」 칸을 띄움) / 새 이름이 비었거나 너무 김
    경고(옮김): 랙 안 장비와 같은 호스트명이 옮길 건물에 있음 / 서버 현황에 같은 호스트명·바뀔 현장이 이미 있음
          — 랙이 달라 구분되므로 랙을 통째로 옮길 때는 막지 않는다 (2026-12-16 강민수 결정. 장비 하나 옮길 때는 지금처럼 막음)
    field_changes: 연결된 서버 현황 기록의 단지·현장이 어떻게 바뀌는지 (field_location_after)"""
    from .models import FieldAsset, Rack
    problems, warnings = [], []
    renaming = new_name is not None
    name = (new_name if renaming else rack.name or "").strip()
    name_clash = False
    if renaming:
        if not name:
            problems.append("새 랙 이름을 입력해 주세요.")
        else:
            problems += text_problems(Rack, {"name": name})
    if building.id == rack.building_id:
        problems.append(f"이미 {building.name}에 있는 랙입니다.")
    elif name and Rack.objects.filter(building=building, name__iexact=name).exclude(id=rack.id).exists():
        name_clash = True
        problems.append(f"{building.name}에 같은 이름의 랙({name})이 이미 있습니다. 새 랙 이름을 넣어 주세요.")
    servers = list(rack.servers.select_related("field_asset").order_by("-start_u"))
    changes = []
    if building.id != rack.building_id:
        for sv in servers:
            if sv.hostname and hostname_taken(sv.hostname, exclude_id=sv.id, building=building):
                warnings.append(f"{building.name}에 같은 호스트명의 장비가 이미 있습니다: {sv.hostname} (다른 랙이라 그대로 옮깁니다)")
            f = sv.field_asset if sv.field_asset_id else None
            if not f:
                continue
            new_complex, new_site = field_location_after(f, SimpleNamespace(building=building))  # 옮긴 뒤 랙 자리
            if (new_complex, new_site) == (f.complex, f.site_group):
                continue
            norm = re.sub(r"\s+", " ", new_site.strip()).lower()
            if any(re.sub(r"\s+", " ", (o.site_group or "").strip()).lower() == norm
                   for o in FieldAsset.objects.filter(hostname__iexact=f.hostname).exclude(id=f.id)):
                warnings.append(f"H/W 현황에 같은 호스트명·현장({f.hostname} · {new_site})이 이미 있습니다. (그대로 옮깁니다)")
            changes.append({"asset": f, "hostname": f.hostname, "from": f"{f.complex} › {f.site_group}",
                            "to": f"{new_complex} › {new_site}", "complex": new_complex, "site_group": new_site})
    return {"problems": problems, "warnings": warnings, "name_clash": name_clash, "name": name,
            "servers": len(servers), "from": building_label(rack.building),
            "to": building_label(building), "field_changes": changes}


def move_rack(rack, building, new_name=None):
    """랙(과 안의 장비)을 building 으로 옮긴다. 랙을 잠그고 다시 검사한 뒤 저장.
    장비마다 변경 이력에 '랙 이동: 출발 → 도착', 서버 현황 기록은 단지·현장을 바꾸고 이력을 남긴다.
    new_name 을 주면 랙 이름도 바꾼다 (옮길 건물에 같은 이름 랙이 있을 때)."""
    from django.db import transaction
    from .models import Rack
    with transaction.atomic():
        rack = Rack.objects.select_for_update().select_related("building__campus").get(id=rack.id)
        check = rack_move_check(rack, building, new_name)
        if check["problems"]:
            raise ValidationError(check["problems"][0])
        before = rack_label(rack)
        rack.building = building
        rack.name = check["name"]
        rack.save()
        after = rack_label(rack)
        for sv in rack.servers.all():
            sv._change_reason = f"랙 이동: {before} → {after}"
            sv.save()
        for ch in check["field_changes"]:
            asset = ch["asset"]
            asset.complex, asset.site_group = ch["complex"], ch["site_group"]
            asset._change_reason = f"랙 {rack.name} 이동에 따라 위치 변경: {ch['from']} → {ch['to']}"
            asset.save()
    return rack, before, after, check


# ---------------------------------------------------------------------------
# H/W 현황 ↔ 사이트 현황(랙) 함께 지우기 (2026-12-21 강민수)
#   한쪽에서 삭제·폐기하면 다른 쪽 목록에도 남지 않게 한다.
#   연결: 랙 장비.field_asset. 연결이 비어 있으면 S/N이 정확히 같은 장비 1대만 같은 장비로 본다.
# ---------------------------------------------------------------------------
def _sn(v):
    return re.sub(r"[\s\-_]", "", (v or "")).upper()


def linked_rack_servers(assets):
    """H/W 현황 장비들 → 함께 지울 랙 장비 목록"""
    assets = list(assets)
    ids = [a.id for a in assets]
    found = {s.id: s for s in ServerAsset.objects.filter(field_asset_id__in=ids)}
    sns = {_sn(a.serial_number) for a in assets} - {""}
    if sns:
        loose = [s for s in ServerAsset.objects.filter(field_asset__isnull=True).exclude(serial_number="")
                 if _sn(s.serial_number) in sns]
        for sn in sns:
            hit = [s for s in loose if _sn(s.serial_number) == sn]
            if len(hit) == 1:
                found[hit[0].id] = hit[0]
    return list(found.values())


def linked_field_asset(server):
    """랙 장비 → 함께 지울 H/W 현황 장비 (다른 랙 장비도 같이 쓰고 있으면 지우지 않음 → None)"""
    from .models import FieldAsset
    asset = server.field_asset
    if asset is None:
        sn = _sn(server.serial_number)
        if sn:
            hit = [a for a in FieldAsset.objects.exclude(serial_number="") if _sn(a.serial_number) == sn]
            asset = hit[0] if len(hit) == 1 else None
            if asset and ServerAsset.objects.filter(field_asset=asset).exists():
                asset = None  # 이미 다른 랙 장비와 연결된 H/W 장비
    if asset and ServerAsset.objects.filter(field_asset=asset).exclude(id=server.id).exists():
        return None
    return asset


def delete_with_reason(objs, reason):
    for o in objs:
        o._change_reason = reason
        o.delete()


# ---------------------------------------------------------------------------
# 사이트 현황 랙에 직접 추가한 서버·스토리지 → H/W 현황에도 (2026-12-24 강민수)
#   사내 입고에서 넘길 때와 같은 규칙: 같은 S/N 장비가 있으면 연결, 없으면 새로 만듦. 스위치·KVM 은 안 넣음.
# ---------------------------------------------------------------------------
RACK_TO_FIELD_STATUS = {"OPER": "가동", "SETUP": "Setup 전", "WAIT": "Setup 전", "MAINT": "확인 필요",
                        "HOLD": "확인 필요", "IDLE": "유휴 서버 전환"}


def _site_group_for(server):
    """같은 랙 → 같은 건물의 H/W 장비에서 현장/그룹·제품을 가져오고, 없으면 '건물 제품'(랙 이름 앞부분)"""
    from collections import Counter
    from .models import FieldAsset
    rack = server.rack
    for qs in (FieldAsset.objects.filter(rack_servers__rack=rack),
               FieldAsset.objects.filter(rack_servers__rack__building=rack.building)):
        c = Counter((a.site_group, a.product) for a in qs.exclude(site_group="").distinct())
        if c:
            return c.most_common(1)[0][0]
    product = re.split(r"[-_ ]RACK", rack.name, flags=re.I)[0].strip() if re.search(r"RACK", rack.name, re.I) else ""
    return f"{rack.building.name} {product}".strip(), product


def fill_location_from_rack(fa, server, dry_run=False):
    """랙과 연결된 H/W 장비의 빈 단지·현장/그룹·제품을 랙 위치로 채운다 (값이 있으면 그대로) (2026-12-24 강민수)
    반환: 바꾼(바꿀) 칸 {칸: (전, 후)}"""
    if not fa or not server or server.rack_id is None:
        return {}
    site_group, product = _site_group_for(server)
    b = server.rack.building
    want = {"complex": b.campus.name, "site_group": site_group, "product": product}
    if "미지정" in b.name:   # '현장 미지정' 같은 임시 건물이면 현장·제품은 채우지 않음
        want.update(site_group="", product="")
    if "미지정" in b.campus.name:
        want["complex"] = ""
    diff = {f: ((getattr(fa, f) or ""), v) for f, v in want.items() if v and not (getattr(fa, f) or "").strip()}
    if diff and not dry_run:
        for f, (_, v) in diff.items():
            setattr(fa, f, v)
        fa._change_reason = (f"랙 {rack_label(server.rack)} 위치로 빈 칸 채움: "
                             + ", ".join(f"{ {'complex': '단지', 'site_group': '현장', 'product': '제품'}[f]} {v}" for f, (_, v) in diff.items()))
        fa.save()
    return diff


def ensure_field_asset(server, dry_run=False):
    """랙 장비에 연결된 H/W 현황 장비가 없으면 연결(같은 S/N)하거나 새로 만든다.
    반환: ('linked'|'created'|None, FieldAsset 또는 계획 dict)"""
    from django.utils import timezone
    from .models import FieldAsset
    specs = server.specs or {}
    hw = {"server": "server", "storage": "storage"}.get(specs.get("asset_type") or "server")
    if not hw or server.field_asset_id or server.rack_id is None:
        return None, None
    sn = (server.serial_number or specs.get("serial_number") or "").strip()
    fa = None
    if sn:
        hit = [a for a in FieldAsset.objects.exclude(serial_number="") if _sn(a.serial_number) == _sn(sn)]
        fa = hit[0] if len(hit) == 1 else None
        if fa and ServerAsset.objects.filter(field_asset=fa, rack__isnull=False).exclude(id=server.id).exists():
            fa = None  # 이미 다른 랙 장비와 연결된 H/W 장비 → 새로 만듦
    site_group, product = _site_group_for(server)
    if dry_run:
        return ("linked" if fa else "created"), {
            "hostname": server.hostname, "hw_type": hw, "serial_number": sn,
            "complex": server.rack.building.campus.name, "site_group": (fa.site_group or site_group) if fa else site_group,
            "existing": fa.hostname if fa else ""}
    how = "linked" if fa else "created"
    if fa:
        fill_location_from_rack(fa, server)  # 연결한 기존 H/W 장비의 빈 현장 등 채움
    else:
        fa = FieldAsset(serial_number=sn, hostname=server.hostname, hw_type=hw, model_name=server.model_name or "",
                        complex=server.rack.building.campus.name, site_group=site_group, product=product,
                        status=RACK_TO_FIELD_STATUS.get(server.status, "가동"),
                        ipmi_ip=specs.get("mgmt_ip") or "", public_ip=specs.get("public_ip") or "",
                        private_ip=specs.get("private_ip") or "",
                        note=f"[사이트 현황 랙에서 추가 {timezone.localdate():%Y-%m-%d}] {rack_label(server.rack)} · {server.start_u}U")
        fa.locally_modified = True
        fa._change_reason = f"사이트 현황 랙 {server.rack.name}에 추가 → H/W 현황에 자동 등록"
        fa.save()
    ServerAsset.objects.filter(id=server.id).update(
        field_asset=fa, specs={**specs, "field_asset_id": fa.id})
    server.field_asset = fa
    server.specs = {**specs, "field_asset_id": fa.id}
    return how, fa

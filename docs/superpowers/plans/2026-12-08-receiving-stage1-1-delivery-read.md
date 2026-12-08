# 입고 1-1: 납품확인서 읽기 + 열쇠 대조 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 투비던아이티 납품확인서(글자 PDF·붙여넣은 글자)를 묶음·모델·대수·부품·사양으로 읽고, 심의 발주서와 "비교용 열쇠"로 대조한다 (화면은 1-2).

**Architecture:** `receiving/spec_keys.py`(항목 글자 → 열쇠), `receiving/delivery_pdf.py`(PDF/글자 줄 → 묶음 목록 → add_doc용 줄)를 새로 두고, 기존 `services.compare`·`pair_items`가 열쇠·장비명을 쓰게 고친다. API에 「읽기(저장 안 함)」와 「원본 파일 첨부」를 더한다.

**Tech Stack:** Django 4.2(서버)/5.2(로컬), Python 3.9 문법, pdfplumber, PostgreSQL+SQLite 테스트

**Spec:** `docs/superpowers/specs/2026-12-08-receiving-delivery-compare-design.md`

## Global Constraints
- 파이썬 3.9 문법 (`X | Y` 타입, `match` 금지). 확인: `python3 -c "import ast;ast.parse(open(f).read(),feature_version=(3,9))"`
- 테스트는 SQLite와 PostgreSQL 둘 다 통과 (`ITAM_DB_ENGINE=sqlite` / `postgresql`)
- 새 패키지는 `pdfplumber` 하나 (`requirements.txt`에 `pdfplumber>=0.10`)
- 결과 이름: 일치 same · 다른 제품 product · 수량 qty · 누락 missing · 추가 added · 변경 changed · **확인 필요 unsure**
- 항목 이름은 기존 `FIELD_ORDER = ('CPU', '메모리', '디스크', 'HBA', 'NIC', 'GPU', '전원', 'OS')` 그대로
- 실제 고객 문서(담당자 이름·전화)는 저장소에 넣지 않는다 → 테스트 자료는 담당 칸을 지운 글자 파일
- 업로드 10MB 제한, 사용자 문구는 한국어

## Review Focus
1. 모르는 양식 PDF·스캔본(글자 없음) → 500이 아니라 "이 양식은 아직 못 읽습니다. 붙여넣기를 써 주세요" 400 (Task 5 테스트)
2. 심의의 OS는 납품확인서에 없다 → OS 줄을 만들지 않음 (사유 폭탄 방지) (Task 4 테스트)
3. 같은 모델 서버가 역할별(DB·Service)로 나뉨 → 메모리만 다른 두 묶음이 엇갈려 짝지어지지 않음 (Task 4 테스트)
4. 한 묶음의 NIC가 OCP·PCIe 두 줄 → 합쳐서 `25G 2P×2` (Task 2 테스트)
5. 페이지가 바뀌며 묶음 중간이 잘림(2쪽 머리 반복) → 머리 줄은 무시하고 묶음이 이어짐 (Task 3 테스트)

---

### Task 1: 항목 글자 → 비교 열쇠 (`spec_keys.py`)

**Files:**
- Create: `receiving/spec_keys.py`
- Test: `receiving/tests.py` (새 클래스 `SpecKeyTest(SimpleTestCase)`)

**Interfaces:**
- Produces: `field_key(field: str, text: str) -> str | None` (3.9라 주석은 `Optional[str]`), `same_by_key(field, a, b) -> str` → `'same' | 'changed' | 'missing' | 'added' | 'unsure'`

- [ ] **Step 1: 실패하는 테스트**
```python
class SpecKeyTest(SimpleTestCase):
    def test_cpu(self):
        k = spec_keys.field_key
        self.assertEqual(k('CPU', 'Xeon Gold 6430 × 2'), '6430×2')
        self.assertEqual(k('CPU', 'Intel Xeon 6511P 2.3GHz 16-core 150W Processor for HPE × 1'), '6511P×1')
        self.assertEqual(k('CPU', 'Xeon 6511P'), '6511P×1')          # 개수 없으면 1
    def test_memory(self):
        k = spec_keys.field_key
        self.assertEqual(k('메모리', 'DDR5 32 × 4'), '32GB×4')
        self.assertEqual(k('메모리', '32GB × 16'), '32GB×16')
        self.assertEqual(k('메모리', 'Samsung 64GB 2Rx4 PC5-6400B-R Kit HPE × 2'), '64GB×2')
    def test_disk_list(self):
        k = spec_keys.field_key
        self.assertEqual(k('디스크', '3.84 TB NVMe × 2'), '3840GB NVME×2')
        self.assertEqual(k('디스크', '1.2TB HDD × 2, 960 GB SSD × 2'), '1200GB HDD×2, 960GB SSD×2')  # 정렬됨
    def test_nic_hba_psu(self):
        k = spec_keys.field_key
        self.assertEqual(k('NIC', '10/25G 2p × 2'), '25G 2P×2')
        self.assertEqual(k('NIC', '10G 2Port × 1'), '10G 2P×1')
        self.assertEqual(k('HBA', '32G 2p FC × 1'), '32G 2P×1')
        self.assertEqual(k('전원', '800W × 2'), '800W×2')
    def test_unparsable_is_none(self):
        self.assertIsNone(spec_keys.field_key('CPU', '고객 지정'))
        self.assertIsNone(spec_keys.field_key('전원', '이중화'))
    def test_same_by_key(self):
        s = spec_keys.same_by_key
        self.assertEqual(s('CPU', 'Xeon 6511P × 1', 'Intel Xeon 6511P 2.3GHz … × 1'), 'same')
        self.assertEqual(s('메모리', '32GB × 4', '64GB × 2'), 'changed')   # 총용량 같아도 변경
        self.assertEqual(s('전원', '이중화', '800W × 2'), 'unsure')
        self.assertEqual(s('NIC', '10G 2P × 1', ''), 'missing')
        self.assertEqual(s('OS', 'Windows Server 2022', 'windows server 2022'), 'same')  # 열쇠 없는 항목은 글자 비교
```
- [ ] **Step 2:** `python manage.py test receiving.tests.SpecKeyTest` → ImportError로 실패
- [ ] **Step 3: 구현** — 글자 끝 `× n`/`x n`/`*n`에서 개수, 여러 부품은 `,`로 나눠 각자 열쇠를 만들고 같은 열쇠는 개수를 더한 뒤 정렬해 `, `로 잇는다. CPU 모델 번호 정규식: `\b(\d{4}[A-Z]{0,2}\+?)\b` 우선(EPYC `9\d{3}[A-Z]?` 포함). 디스크 용량은 GB로 환산(소수 그대로 3.84TB→3840GB), 종류는 NVME/SSD/HDD/SAS/SATA 중 첫 일치. NIC·HBA 속도는 `10/25G`처럼 여러 개면 최고값. `same_by_key`: 양쪽 비었으면 same, 한쪽 비면 missing/added, 열쇠 정의 항목(CPU·메모리·디스크·NIC·HBA·전원·GPU)인데 한쪽이라도 None이면 unsure, 그 밖은 기존 `_same_value` 방식.
- [ ] **Step 4:** 같은 테스트 통과
- [ ] **Step 5:** 커밋 `입고 1-1: 사양 비교 열쇠`

### Task 2: 묶음 부품 → 사양 항목 (`delivery_pdf.specs_from_parts`)

**Files:**
- Create: `receiving/delivery_pdf.py`
- Test: `receiving/tests.py` `DeliveryPartsTest(SimpleTestCase)`

**Interfaces:**
- Consumes: Task 1의 열쇠 모양 (표시 글자가 `field_key`로 다시 읽혀야 함)
- Produces: `specs_from_parts(parts: list[dict]) -> dict[str, str]` — parts 원소 `{'part_no', 'name', 'qty'(float), 'serial'}`; `server_model(name: str) -> str` (`'HPE ProLiant Compute DL320 Gen12 SFF Configure-to-order Server'` → `'DL320 Gen12'`)

- [ ] **Step 1: 실패하는 테스트** — 이번 샘플 DB 서버 부품 23줄을 상수 `DB_PARTS`로 두고:
```python
self.assertEqual(specs_from_parts(DB_PARTS), {
    'CPU': 'Xeon 6511P × 1', '메모리': '64GB × 2', '디스크': '3.84TB NVMe × 2',
    'NIC': '25G 2P × 2', 'HBA': '32G 2P × 1', '전원': '800W × 2'})
self.assertEqual(server_model('HPE ProLiant DL20 Gen11 4SFF Hot Plug Configure-to-order Server'), 'DL20 Gen11')
# Control 서버: 1.2TB SAS HDD ×2, 32GB DDR5 ×1, 500W ×2, HBA 없음
self.assertEqual(specs_from_parts(CTRL_PARTS)['디스크'], '1.2TB HDD × 2')
self.assertNotIn('HBA', specs_from_parts(CTRL_PARTS))
```
- [ ] **Step 2:** 실패 확인
- [ ] **Step 3: 구현** — 분류 순서와 제외 낱말은 스펙 5-3 표 그대로. 본체 줄(`Configure-to-order`)과 트랜시버·`Storage Controller`·케이블·라이저·팬·레일·베젤·라이선스·`Tech Care`·`Heat Sink`·`Backplane`·`Management Module`은 사양에 안 넣음. NIC는 `(\d+)(?:/(\d+))?Gb` 최고값 + `(\d+)-port` → `25G 2P`, 같은 값 합침. HBA는 `HBA` 또는 `FC`.
- [ ] **Step 4:** 통과 확인
- [ ] **Step 5:** 커밋 `입고 1-1: 부품에서 사양 뽑기`

### Task 3: 글자 줄 → 묶음 목록, PDF → 글자 줄

**Files:**
- Modify: `receiving/delivery_pdf.py`
- Create: `receiving/testdata/tobedone_sample.txt` (샘플 PDF를 `pdf_lines`로 뽑은 줄, **담당 줄의 이름·전화 삭제**)
- Modify: `requirements.txt` (`pdfplumber>=0.10`)
- Test: `receiving/tests.py` `DeliveryParseTest(SimpleTestCase)`

**Interfaces:**
- Produces:
  - `pdf_lines(fileobj) -> list[str]` (pdfplumber `page.extract_text()` 줄, 빈 줄 제외)
  - `parse_lines(lines: list[str]) -> dict` → `{'meta': {'vendor', 'received_on'(YYYY-MM-DD|''), 'title'}, 'groups': [{'name','block','summary','model','qty','parts','specs','serials'}]}`
  - `class UnknownFormat(ValidationError)` — 양식 머리(`PRODUCT ID`·`MODEL NAME`·`Q'TY`)가 없을 때
  - `to_items(parsed) -> list[dict]` — add_doc 줄 모양 + `name`·`summary`·`parts` (Task 4가 받음)

- [ ] **Step 1: 실패하는 테스트**
```python
p = parse_lines(Path(TESTDATA, 'tobedone_sample.txt').read_text().splitlines())
self.assertEqual(p['meta']['received_on'], '2026-12-03')
self.assertEqual(p['meta']['vendor'], '투비던아이티')
names = [(g['name'], g['block'], g['model'], g['qty']) for g in p['groups']]
self.assertEqual(names[:3], [('DB 서버', 'server', 'DL320 Gen12', 2), ('Service 서버', 'server', 'DL320 Gen12', 3),
                             ('Control 서버', 'server', 'DL20 Gen11', 1)])
self.assertIn(('넷앱 스토리지', 'storage', 'NetApp A30', 1), names)
self.assertIn(('SAN Switch', 'nw', 'Cisco MDS 9148T 32G FC switch, w/ 24 active ports', 2), names)
san = next(g for g in p['groups'] if g['name'] == 'SAN Switch')
self.assertEqual(san['serials'], ['FLM30123SWG', 'FLM30123ULY'])
svc = p['groups'][1]
self.assertEqual(svc['specs']['메모리'], '96GB × 1')
self.assertTrue(svc['summary'].startswith('DL320gen12 16core'))
self.assertEqual(len(svc['parts']), 23)       # 2쪽 머리가 끼어도 이어짐 (Review Focus 5)
rack = [g for g in p['groups'] if g['block'] == 'etc' and g['name'] == '랙 옵션']
self.assertEqual(len(rack), 4)                # 줄마다 한 제품
with self.assertRaises(UnknownFormat):
    parse_lines(['견적서', '품목 수량 단가'])
items = to_items(p)
self.assertEqual(items[0]['qty'], 2); self.assertEqual(items[0]['name'], 'DB 서버')
```
- [ ] **Step 2:** 실패 확인
- [ ] **Step 3: 구현** — 머리·꼬리 줄(회사 주소, `물품납품`, `Company Name`, `납 품 일`, `건명`, `담당`, `PRODUCT ID…`, `Accepted by`, `Customer Name`, `Signature`, `Delivered by`, `n / n`)은 매 쪽 건너뜀. 부품 줄 정규식 `^\s*(\S+)\s+(.+?)\s+(\d+)(?:\s+S/N\s*:\s*(\S*))?\s*$`; 수량 없는 줄이 `- `로 시작하거나 `포함`으로 끝나면 위 부품 설명에 붙이고 그 줄의 `S/N : 값`도 위 묶음 serials에. 묶음 머리는 품번 모양(`^[A-Z0-9]{4,}-?[A-Z0-9]*$`)이 아닌 첫 토큰 + 수량 없음. 서버 묶음 머리는 `서버` 뒤를 summary로.
- [ ] **Step 4:** 통과 확인. 실제 PDF가 있으면 수동 확인: `python -c "from receiving.delivery_pdf import *;print(parse_lines(pdf_lines(open('<샘플.pdf>','rb')))['groups'][0])"`
- [ ] **Step 5:** 커밋 `입고 1-1: 납품확인서 PDF·글자 읽기`

### Task 4: 모델 칸 + 대조 보강 (장비명 짝짓기, 열쇠, 확인 필요, OS 제외)

**Files:**
- Modify: `receiving/models.py` (SourceItem에 `name` CharField(100, blank), `summary` CharField(300, blank), `parts` JSONField(default=list); CheckLine `RESULT_CHOICES`에 `('unsure', '확인 필요')`)
- Create: `receiving/migrations/0002_delivery_parts.py` (`makemigrations receiving`)
- Modify: `receiving/services.py` — `make_po`(name=SpecItem.name), `add_doc`(name·summary·parts 받기), `norm_model`, `pair_items`, `compare`
- Test: `receiving/tests.py` `DeliveryCompareTest(Base 변형)`

**Interfaces:**
- Consumes: `same_by_key`(Task 1), `to_items`(Task 3)
- Produces: 기존 서비스 시그니처 유지. `norm_model('HPE ProLiant DL320 Gen12') == norm_model('DL320gen12') == 'DL320GEN12'`

- [ ] **Step 1: 실패하는 테스트** — 심의: `DB 서버`(DL320 Gen12, 2대, cpu `Xeon 6511P`×1, mem `64GB`×2, disks NVMe 3.84TB×2, nics `10/25G 2p`×2, hbas `32G 2p`×1, os `Rocky 9`), `Service 서버`(같은 모델, 3대, mem `96GB`×1), `Control 서버`(DL20 Gen11, 1대, cpu `6349P`, mem `32GB`×1, psu 비움), storage `NetApp A30`×1. 납품: `to_items(parse_lines(샘플))`.
```python
rnd = services.compare(self.project, self.po, doc)
prod = {(ln.base_item.name if ln.base_item else ln.target_item.name): ln.result
        for ln in rnd.lines.filter(level='PRODUCT')}
self.assertEqual(prod['DB 서버'], 'same'); self.assertEqual(prod['Service 서버'], 'same')
items = {(ln.base_item.name, ln.field): ln.result for ln in rnd.lines.filter(level='ITEM')}
self.assertEqual(items[('Service 서버', '메모리')], 'same')       # DB·Service 엇갈리지 않음
self.assertNotIn(('DB 서버', 'OS'), items)                        # 납품확인서엔 OS 없음
self.assertNotIn(('Control 서버', '전원'), items)                 # 심의에 없는 항목은 대조 안 함
self.assertTrue(all(r == 'same' for r in items.values()), items)
# 메모리 구성만 다르면 변경 + 사유 필요, 열쇠 못 만들면 확인 필요
```
그리고 기존 `CompareTest`·`ApiTest`가 그대로 통과해야 함.
- [ ] **Step 2:** 실패 확인
- [ ] **Step 3: 구현** — 짝짓기 순서: 품번 → (장비명 정규화 같음 AND 모델 같음) → 모델 → 같은 구역 순서. 장비명 정규화는 공백·`서버`·`server` 제거 후 대문자(`DB 서버`=`DB`). 항목 줄은 **기준(발주서)에 있는 항목만** 만들고, `OS`는 비교 자료에 없으면 건너뜀, 결과는 `same_by_key`. `needs_reason`은 그대로(`same`이 아니면 사유 필요 → unsure 포함).
- [ ] **Step 4:** `python manage.py test receiving` 통과 (SQLite·PostgreSQL)
- [ ] **Step 5:** 커밋 `입고 1-1: 장비명 짝짓기·열쇠 대조·확인 필요`

### Task 5: API — 읽기(저장 안 함) + 원본 파일 첨부

**Files:**
- Modify: `receiving/views.py`, `receiving/urls.py`
- Test: `receiving/tests.py` `ApiTest`에 추가

**Interfaces:**
- Produces:
  - `POST /api/receiving/projects/<code>/delivery/parse/` multipart `file`(PDF) 또는 form `text` → `{'meta':…, 'items': to_items(…)}` (저장 안 함). 10MB 넘으면 400, `UnknownFormat`·글자 없는 PDF는 400 `"이 양식은 아직 못 읽습니다. PDF 내용을 복사해 붙여넣기로 넣어 주세요."`
  - `POST /api/receiving/docs/<doc_id>/file/` multipart `file` → 원본 저장(`SourceDoc.file`, `file_name`), 10MB 제한
  - 기존 `POST …/docs/`가 items의 `name`·`summary`·`parts`를 저장, `doc_dict` 줄에 `name`·`summary`·`parts` 포함

- [ ] **Step 1: 실패하는 테스트** — 샘플 글자를 `text`로 보내 `items[0]['model']=='DL320 Gen12'`; 빈 PDF 바이트(`b'%PDF-1.4\n%%EOF'`)·모르는 글자 → 400 + 위 문구; 11MB 파일 → 400; 저장 후 file 첨부 → `file_name` 반영; 로그인 안 하면 401/403(기존 `test_login_required` 방식).
- [ ] **Step 2:** 실패 확인
- [ ] **Step 3: 구현** — 기존 `@api` 데코레이터·`body()` 그대로. PDF 읽기 실패(pdfplumber 예외)도 같은 400 문구.
- [ ] **Step 4:** 전체 테스트 `python manage.py test` SQLite·PostgreSQL 통과, 바뀐 파일 3.9 문법 확인
- [ ] **Step 5:** 커밋 `입고 1-1: 납품확인서 읽기·원본 첨부 API`

### 마무리 (이 계획의 끝)
- 실제 샘플 PDF로 수동 확인: 읽기 결과 표를 미리보기 아티팩트로 정리 → 사용자 승인 → PR (프로젝트 규칙)
- 서버 반영: `git pull && pip install -r requirements.txt && python manage.py migrate && systemctl restart itam`

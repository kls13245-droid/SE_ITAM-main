# 견적서 입력·업체 비교 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 심의건의 견적 회차에 투비던(HPE)·티앤아이(Dell) 견적서 엑셀을 올려 심의 구조(CIS 줄 + 나머지는 Mainboard 합산)로 분류·매핑·비교하고, 채택한 견적으로 PPT 비용 표 단가·금액을 채운다.

**Architecture:** reviews 앱에 표 4개(QuoteRound·Quote·QuoteGroup·QuoteLine), catalog 앱에 DirectPrice. 읽기(`quote_read.py`) → 분류(`quote_classify.py`) → 저장·매핑·비교·채택(`quote_service.py`) → API(`quote_views.py`) → 구매 사양 엑셀의 숨김 '견적 금액' 열 → 엔진 `build_비용`이 단가·금액을 채움. 화면은 심의건 상세의 '견적' 버튼으로 여는 창(`QuoteEditor.jsx`).

**Tech Stack:** Django 4.2+/DRF 없이 기존 `@api` 함수형 뷰, openpyxl, simple-history, React+Vite+Tailwind.

**Spec:** `docs/superpowers/specs/2026-12-11-quote-compare-design.md`

## Global Constraints

- 금액 기준 = **공급가**(F·G열), VAT 별도. 소비자가는 참고로만 보관.
- 분류 9종: `mainboard` `cpu` `memory` `disk` `gpu` `service` (서버) / `controller` (스토리지 본체, 스토리지 구성품 전부) / `item` (ETC·NW·SW 한 줄) / `os` · `oracle` (직접 구매 대상) / `note` (금액 없음·설명). CIS 없는 서버 부품은 전부 `mainboard`.
- 한 금액으로 온 스토리지 → 전액 controller, disk·service 0, 경고 `'스토리지 금액이 나뉘지 않음 — 업체에 분리 요청'`.
- OS·Oracle: 견적에 OEM 줄 있으면 견적 금액, 없으면 `DirectPrice` 단가 × 사양 수량. 사양서 DSP인데 견적 OEM 없음 / VL인데 견적 OEM 있음 → 경고.
- 비용 표에는 **채택 견적이 있는 가장 최근 회차**만 씀. 채택은 회차당 1개.
- 테이블은 추가만 (기존 표 칸 변경 없음). 마이그레이션 reviews `0022_quotes`, catalog `0005_directprice`.
- **견적서 원본 파일은 저장소에 넣지 않는다** (공개 저장소, 단가·연락처 포함). 테스트는 openpyxl로 같은 배치의 가짜 통합문서를 만들어 쓴다.
- **견적서 원본 파일은 웹서버의 `/home/mirero/ITAM_ADDFILES/estimate/<연도>/` 에 저장** (2026-12-11 강재규). 설정 `QUOTE_FILES_ROOT` (환경 변수 `ITAM_QUOTE_FILES_ROOT`로 바꿀 수 있음, 기본값 위 경로), `reviews/quote_storage.py`의 `quote_storage()`(FileSystemStorage, 호출형이라 경로가 마이그레이션에 박히지 않음) + `upload_to='%Y/'`. MEDIA 밖이라 주소로 열리지 않고 로그인한 사용자만 API로 내려받음 (`_file_response`). 견적 삭제 때 파일도 지움. 테스트는 `override_settings(QUOTE_FILES_ROOT=임시 폴더)`.
- 화면 글·메시지 한국어, 존댓말.
- 테스트: `python3 manage.py test reviews catalog receiving` 전부 통과 + `cd frontend && npm run build`.

## Review Focus

1. 견적서 안 '묶음 머리 줄 + 상세 줄'의 **금액 이중 계산**(티앤아이 Rack 8.6M = Rack+PDU+KVM, SW 30.9M = HA 30.9M, OS 9.6M 아래 1.6M 설명 줄) → 읽은 합계가 견적서 소계·합계와 같아야 함 (Task 2 `test_tni_totals_match`, `test_tobedone_totals_match`).
2. 투비던 서버 부품 줄은 **대당 금액**(머리 줄 F와 합이 같음), 티앤아이는 **묶음 전체 금액**(머리 줄 G와 합이 같음) → 대당 금액이 두 양식에서 같은 의미 (Task 2 `test_unit_basis`).
3. 같은 사양 서버 여러 줄(S2-DM-LDR01~05)에 견적 묶음 하나(×5) → 각 줄에 대당 금액, 매핑 줄 수 ≠ 묶음 수량이면 경고 (Task 4 `test_group_to_many_rows`).
4. 견적을 올린 뒤 구매 사양을 고침 → '사양 변경됨' 표시, 채택·금액은 유지, 지워진 줄 매핑은 끊김 표시 (Task 4 `test_spec_changed_flag`).
5. 시트가 여러 개(ATOMS / ATOMS+Samsung Parts) → 시트 목록을 돌려주고 고른 시트만 읽음, 읽지 못하는 양식은 한국어 안내 오류 (Task 2 `test_sheet_choice`, `test_unknown_format`).

---

### Task 1: 표 추가 (QuoteRound·Quote·QuoteGroup·QuoteLine·DirectPrice)

**Files:**
- Modify: `reviews/models.py` (끝에 추가), `catalog/models.py` (끝에 추가), `config/settings.py` (`QUOTE_FILES_ROOT`)
- Create: `reviews/quote_storage.py`, `reviews/admin.py`, `catalog/admin.py`
- Create: `reviews/migrations/0022_quotes.py`, `catalog/migrations/0005_directprice.py` (makemigrations)
- Test: `reviews/test_quote_models.py`

**Interfaces:**
- Produces:
  - `QuoteRound(case FK ReviewCase related_name='quote_rounds', no int, stage choices [('SPEC','SPEC 산정'),('REVIEW','심의 중')] default 'SPEC', spec_snapshot JSON list, requested_on Date null, note Text, created_by FK User null, created_at)`, UK(case, no), ordering ['case','no'], history.
  - `Quote(round FK related_name='quotes', vendor Char(100), maker Char(30), quote_no Char(100), quote_date Date null, file FileField(storage=quote_storage, upload_to='%Y/'), file_name, sheet Char(100), fmt Char(20) ('tobedone'|'tni'), conditions JSON dict, total_supply Float null, read_total Float null, adopted bool default False, uploaded_by FK User null, uploaded_at auto_now_add, note)`, history. 저장 때 adopted=True면 같은 회차 다른 견적 adopted=False (`save()` 안에서).
  - `QuoteGroup(quote FK related_name='groups', order, label Char(150), desc Char(500), qty Float default 1, kind choices server/item/section, spec_items M2M SpecItem blank related_name='quote_groups')`
  - `QuoteLine(quote FK related_name='lines', group FK QuoteGroup null related_name='lines', target_group FK QuoteGroup null related_name='+' (교체 부품을 붙일 서버 묶음), order, row int (엑셀 행), label Char(50) (A열 글자), part_no Char(100), desc Char(500), qty Float null, unit_supply Float null, amount_supply Float null, unit_list Float null, amount_list Float null, per_unit bool (True = 금액이 대당), category Char(12), auto_category Char(12), spec_item FK SpecItem null SET_NULL related_name='quote_lines', part_key Char(150) db_index, unit_part_price Float null, warn Char(200))`, Meta index (part_key,). 
  - `catalog.DirectPrice(key Char(30) unique (SW_PRODUCTS 키), unit_price Float, unit_note Char(50), base_date Date null, note, updated_at, history)` — `db_table` 기본값(catalog_directprice).

- [ ] **Step 1: 실패 테스트** `reviews/test_quote_models.py::QuoteModelTest`
  - `test_adopt_is_unique_per_round`: 회차 하나에 Quote 2개, 둘 다 `adopted=True`로 차례로 save → DB에서 adopted True는 두 번째 1개.
  - `test_round_no_unique`: 같은 case·no 두 번 create → `IntegrityError`.
- [ ] **Step 2:** `python3 manage.py test reviews.test_quote_models` → FAIL (import error)
- [ ] **Step 3:** 모델·admin 작성, `python3 manage.py makemigrations reviews catalog -n quotes` (catalog 이름은 `directprice`로 고침)
- [ ] **Step 4:** 테스트 PASS, `python3 manage.py migrate` 성공
- [ ] **Step 5:** 커밋 `feat(quotes): 견적 회차·견적서·묶음·줄, 직접 구매 단가 표 추가`

### Task 2: 견적서 엑셀 읽기 `reviews/quote_read.py`

**Files:**
- Create: `reviews/quote_read.py`, `reviews/test_quote_read.py` (가짜 통합문서를 만드는 도우미 `make_tobedone_wb()`, `make_tni_wb(samsung=False)` 포함 — Task 4·5도 import해서 씀)

**Interfaces:**
- Consumes: `receiving.delivery_forms._rows, _find_header, _key, _num, _date`
- Produces:
  - `sheet_names(fileobj) -> list[str]`
  - `read_quote(fileobj, sheet: str | None = None) -> dict` 반환
    ```
    {'fmt': 'tobedone'|'tni', 'sheet': str,
     'meta': {'vendor', 'quote_no', 'quote_date' (ISO), 'conditions': {'납기','결제','유효기간','보증'} (있는 것만), 'stated_total': float|None},
     'groups': [{'key': int, 'label', 'desc', 'qty', 'kind': 'server'|'item'|'section'}],
     'lines':  [{'row', 'label', 'part_no', 'desc', 'qty', 'unit_supply', 'amount_supply', 'unit_list', 'amount_list',
                 'group': key|None, 'per_unit': bool, 'head': bool}],
     'read_total': float}
    ```
    `head=True` 줄(묶음 머리·구역 머리)은 금액 합에 넣지 않는다. `read_total` = head 아닌 줄 amount_supply 합(per_unit 줄은 × 묶음 qty).
  - `class QuoteFormatError(ValidationError)` — 메시지 `'이 견적서 양식은 아직 못 읽습니다. 투비던아이티·티앤아이 견적서 엑셀인지 확인해 주세요.'`

규칙 (둘 다 머리줄 `P/N | 내 역 | 수량 | 소비자가(단가,합계) | 공급가(단가,합계)`, A~G열):
- 양식 판정: 머리줄 위 20줄에 `QUOTATION` 또는 `투비던` → tobedone, `NO : TNI` 또는 `tnitech` → tni. 아니면 `QuoteFormatError`.
- 끝: `소 계`/`총 공급가` 줄(투비던은 구역마다 소계 — 계속 읽음, `총 공급가`에서 끝; 티앤아이는 첫 `소 계`에서 끝). 금액 0·빈 줄, `**`로 시작하는 줄, `※` 줄은 `note`로만 (금액 합 제외, groups에도 안 넣음).
- **묶음 판정 (합 맞추기)**: 금액 있는 줄 R에서, 바로 아래 금액 있는 줄들을 차례로 더해 R의 공급 합계(G) 또는 공급 단가(F)와 같아지면(오차 < 1원) R = 머리, 그 줄들 = 자식. 자식 범위 안에서도 같은 규칙을 다시 적용(재귀). F와 맞으면 자식 `per_unit=True`.
- 머리 종류: 자식 중 CPU 줄(`delivery_pdf._classify(desc)[0]=='CPU'` 또는 A열 'CPU')이 있으면 `server`; A열이 비면 `section` (투비던 '소프트웨어'·'스위치'·'랙 옵션' — 자식은 각자 독립, group=None); 그 밖 `item` (티앤아이 Rack, T1-DM25-1GL2, SW, Parts, 투비던 Storage).
- 티앤아이 설명 되풀이 줄: A열이 비고 수량 1, 금액이 바로 위 A열 있는 줄의 공급 단가(F)와 같은 줄 → `note` (OS 9.6M 아래 1.6M, Parts 아래 되풀이 줄). 단, 그 줄이 합 맞추기로 이미 자식이 된 경우는 자식 규칙이 먼저.
- meta: 투비던 `Date :` 옆 칸, `납품 기한`·`결제 조건`·`유효 일자` 옆 칸, vendor = 상호(㈜ 제거). 티앤아이 `NO :`·`일 자 :`, `※ 견적 유효기간`·`※ 무상하자보증`·`※ 대금지급` 줄, vendor '티앤아이'. stated_total: 티앤아이 A7 숫자(제목 아래 첫 숫자 칸), 투비던 마지막 `소 계` 합.

- [ ] **Step 1: 도우미 + 실패 테스트** (견본 두 파일과 같은 행·열 배치, 금액은 견본 값 그대로 — 단가 값은 공개되어도 되는 가짜가 아니라면 바꿔도 되지만 합 관계는 유지)
  - `test_tobedone_totals_match`: 서버 3묶음(DB ×2 단가 51,381,000, Service ×3 46,746,000, Control ×1 12,875,000) + Storage 261,300,000 + 소프트웨어 58,651,000 + 스위치 72,860,000 + 랙 옵션 5,432,000 → `read_total == 51381000*2 + 46746000*3 + 12875000 + 261300000 + 58651000 + 72860000 + 5432000`
  - `test_tni_totals_match`: ATOMS 시트 → `read_total == 193500000 == meta['stated_total']`; Samsung 시트 → `269140000`
  - `test_unit_basis`: 투비던 DB 서버 묶음 자식 `per_unit` 전부 True, 자식 금액 합 = 51,381,000; 티앤아이 T-ATOMS-DB 자식 `per_unit` False, 합 57,800,000
  - `test_group_kinds`: 투비던 'DB 서버'=server, 'Storage'=item, '스위치' 구역=section 이고 그 자식 3줄 group None; 티앤아이 'Rack'=item(자식 Rack·PDU·KVM), 'SW'=item(자식 HA 1줄)
  - `test_meta`: 투비던 quote_date '2026-06-22', 납기 '발주후 3주', 결제 '납품후 현금'; 티앤아이 quote_no 'TNI26_061688', 유효기간 '2026.06.30 까지', 보증 '검수 후 60개월 (Server, Storage)'
  - `test_sheet_choice`: 2시트 파일 `sheet_names` → ['ATOMS','ATOMS+Samsung Parts'], `read_quote(f, 'ATOMS+Samsung Parts')['sheet']` 그 이름
  - `test_unknown_format`: 머리줄만 있고 판정 글자가 없는 파일 → `QuoteFormatError`
- [ ] **Step 2:** `python3 manage.py test reviews.test_quote_read` → FAIL
- [ ] **Step 3:** 구현
- [ ] **Step 4:** PASS. 추가로 로컬 견본(`/home/claude/q/a.xlsx`, `b.xlsx`, 저장소 밖)으로 `read_total`이 위 값과 같은지 한 번 실행해 확인
- [ ] **Step 5:** 커밋 `feat(quotes): 투비던·티앤아이 견적서 엑셀 읽기 (묶음·대당 금액·조건)`

### Task 3: 줄 분류·부품 열쇠 `reviews/quote_classify.py`

**Files:**
- Create: `reviews/quote_classify.py`, `reviews/test_quote_classify.py`

**Interfaces:**
- Consumes: `receiving.delivery_pdf._classify`, `receiving.spec_keys.field_key`
- Produces:
  - `CATEGORIES = ('mainboard','cpu','memory','disk','gpu','service','controller','item','os','oracle','note')`
  - `classify(line: dict, group_kind: str | None) -> str` — line은 Task 2 줄 dict
  - `part_key(category: str, line: dict) -> str` — cpu/memory/disk/gpu는 `field_key('CPU'|'메모리'|'디스크'|'GPU', desc)`에서 '×n' 뺀 값 앞에 분류(`cpu:6511P`, `memory:64GB`, `disk:3840GB NVME`), 못 만들면·그 밖은 `pn:` + P/N 대문자·공백 제거, P/N도 없으면 `desc:` + desc 앞 60자 정규화
  - `is_oem(line) -> bool` — desc 대문자에 'OEM'

판정 순서:
1. 금액 없음 → `note`
2. 티앤아이 A열 라벨 우선: CPU→cpu, Memory→memory, SSD/HDD/Disk→disk, GPU→gpu, Warranty→service, OS→os, Parts→ 내용으로 memory/disk, Base/NIC/PERC/HBA→mainboard(server 묶음 안), Rack/PDU/KVM/SW/HA/Base(서버 아닌 묶음)→item
3. desc: `WINDOWS` 또는 `RED HAT|RHEL` 이면서 서버 묶음 밖 → os (RHEL은 os이되 직접 구매 대상 아님), `ORACLE` → oracle; 워런티 `TECH CARE|PROSUPPORT|WARRANTY|CARE PACK|HW SERVICE` → service; 그 밖 서버 묶음 안은 `_classify` 결과 CPU→cpu, 메모리→memory, 디스크→disk, GPU→gpu, 나머지(None·NIC·HBA·전원)→mainboard; `MR216|PERC|CONTROLLER`는 디스크 낱말이 있어도 mainboard
4. 서버 묶음 밖: 스토리지 낱말(`NETAPP|UNITY|POWERSTORE|PURE|스토리지|STORAGE`)이거나 group kind item에 스토리지 머리 → controller; 그 밖 → item

- [ ] **Step 1: 실패 테스트** — 표 기반 `test_cases` (subTest): 견본 실제 desc 그대로
  - `P74505-B21 Intel Xeon 6511P …` → cpu, `Samsung 64GB 2Rx4 PC5-6400B-R Kit HPE` → memory, `HPE 3.84TB NVMe Gen4 … SSD` → disk, `HPE MR216i-o … Storage Controller` → mainboard, `HPE ProLiant … Backplane Kit` → mainboard, `Intel E810-XXVDA2 … Adapter` → mainboard, `HPE SN1620E 32Gb 2p FC SecureHBA` → mainboard, `HPE 5 Year Tech Care Basic …` → service, `HPE iLO Advanced …License…` → mainboard, 티앤아이 A='Warranty' → service, A='SSD' `M.2 480GB (BOSS-N1 …)` → disk, A='PERC' → mainboard, A='Parts' `16GB RDIMM … (Samsung)` → memory, A='OS' `Windows 2025 … (Dell OEM)` → os, 투비던 `NetApp A30`(Storage item 묶음) → controller, `Cisco MDS 9148T …` → item, `RoseHA for (Linux) …` → item, `Red Hat Enterprise Linux …` → os
  - `test_part_key`: 6511P 두 양식 desc → 같은 `cpu:6511P`; `pn:P47789-B21` (앞뒤 공백 있는 P/N)
  - `test_is_oem`
- [ ] **Step 2:** FAIL 확인 → **Step 3:** 구현 → **Step 4:** PASS
- [ ] **Step 5:** 커밋 `feat(quotes): 견적 줄 심의 분류·부품 열쇠`

### Task 4: 저장·매핑·비교·채택 `reviews/quote_service.py`

**Files:**
- Create: `reviews/quote_service.py`, `reviews/test_quote_service.py`

**Interfaces:**
- Consumes: Task 1 모델, `read_quote`, `classify`/`part_key`/`is_oem`, `services.case_items`, `receiving.services.spec_fields, same_model, norm_name`, `receiving.delivery_pdf.specs_from_parts`, `receiving.spec_keys.same_by_key`, `spec.basis_of/basis_for`
- Produces:
  - `create_round(case, user=None, stage='SPEC', note='') -> QuoteRound` (no = 마지막+1, snapshot = `case_items(case)`)
  - `add_quote(round, fileobj, file_name, sheet=None, vendor='', user=None) -> Quote` — 읽기·분류·자동 매핑까지
  - `auto_map(quote) -> None` — server 묶음 ↔ 신규(origin new) server 줄: ① `same_model` + CPU 열쇠 같음, ② 같은 사양 줄이 여러 개면 묶음 qty만큼 순서대로; item 묶음/독립 줄 ↔ storage/etc/nw/license 줄: `same_model` 또는 낱말(KVM·RACK·PDU·스위치 모델·RoseHA·Windows·Oracle) → `spec_item` 또는 `group.spec_items`; 서버 묶음 밖 memory/disk 줄(Parts)은 같은 part_key 를 가진 server 묶음이 하나면 `target_group`
  - `set_line(line, category=None, spec_item_id=…, target_group_id=…)`, `set_group(group, spec_item_ids: list[int])`
  - `adopt(quote) -> None`, `unadopt(quote)`
  - `round_summary(round) -> dict`:
    ```
    {'round': {...}, 'spec_changed': bool, 'quotes': [{'id','vendor','maker','sheet','adopted','conditions','total','read_total','stated_total','warnings':[str]}],
     'rows': [{'spec_item': id|None, 'name', 'block', 'qty', 'category', 'amounts': {quote_id: float|None}, 'source': {quote_id: 'quote'|'direct'|None}, 'check': {quote_id: [str]}}],
     'unmapped': {quote_id: [line ids]}}
    ```
    `rows` 순서 = 스냅샷 줄 순서 × 분류 순서(mainboard,cpu,memory,disk,gpu,service / controller,disk,service / item / os·oracle).
  - `cost_prices(case) -> dict[int, dict]` — 채택 견적이 있는 최근 회차 기준 `{spec_item_id: {'svr','cpu','ram','disks':[…],'gpu','war','sto','sto_disks':[…],'etc','sw'}}` (값 = 그 줄 전체 금액 = 대당 × 줄 수량, 원). Task 6이 씀.
  - `price_rows(filters) -> list[dict]` (Task 7)

금액 규칙: 서버 묶음 분류별 대당 금액 = Σ(줄 금액 ÷ (per_unit ? 1 : 묶음 qty)) + target_group으로 붙은 교체 부품(÷ 붙은 묶음 qty); 매핑 줄마다 대당 금액. 디스크가 여러 종류면 사양 디스크 순서에 `disk` 열쇠로 나눠 담고 못 맞추면 첫 디스크에. item·controller = 줄 금액 합(묶음 전체). license os/oracle 줄: 견적에 매핑된 OEM 줄 있으면 그 금액, 없으면 `DirectPrice[basis].unit_price × 사양 qty` (`source='direct'`), DirectPrice 없으면 None + 경고 `'직접 구매 단가 미등록'`.

경고(quotes[].warnings / rows[].check): 읽은 합계 ≠ 견적서 합계(차액 표시), 매핑 안 된 금액 줄 수, 묶음 수량 ≠ 매핑 줄 수, 스토리지 controller만 있음(Global Constraints 문구), DSP인데 OEM 없음 `'사양서는 DSP(OEM)인데 견적에 OEM 없음 — 직접 구매 단가로 넣음'`, VL인데 OEM 있음 `'사양서는 VL인데 견적에 OEM 있음'`, 사양 대조 다름(`spec_fields` vs `specs_from_parts(묶음 자식 대당 수량)` 를 `same_by_key`로 CPU·메모리·디스크·GPU, 결과 'changed'면 `'메모리: 요청 64GB×2 / 견적 16GB×8'` 식).

- [ ] **Step 1: 실패 테스트** (Task 2 도우미로 파일 생성, 심의건·구매 사양 줄은 테스트에서 만듦: 티앤아이용 R470 DB 2줄·Master/Loader 4줄·KVM·Rack ETC·스위치 NW·RoseHA·Windows DSP License)
  - `test_round_snapshot`: 회차 1·2 번호, snapshot 줄 수 = 구매 사양 줄 수
  - `test_auto_map_servers`: T-ATOMS-DB 묶음 → DB 2줄, Master,Loader → 4줄
  - `test_group_to_many_rows`: 사양 줄 3개인데 묶음 ×2 → 경고에 '묶음 수량 2 / 매핑 3'
  - `test_summary_tni_db`: DB 줄 하나의 mainboard = (3,020,000+3,480,000+1,020,000)/2 = 3,760,000, cpu 3,250,000, memory 7,160,000, disk 9,800,000, service 4,930,000
  - `test_tobedone_storage_lump`: Storage 묶음 → controller 261,300,000, 경고 문구 포함
  - `test_parts_target_group`: Samsung 시트 32GB Parts → Master,Loader 묶음 target_group, 그 줄 memory 대당 += 19,920,000/4
  - `test_direct_price`: Windows DSP 사양 + 견적 OEM 있음 → source 'quote', 금액 9,600,000 (아래 1,600,000 되풀이 줄은 더하지 않음); OEM 없는 견적 + DirectPrice(win_dsp, 1,500,000) 사양 qty 7 → 10,500,000 source 'direct' + DSP 경고; Oracle EE 사양 + DirectPrice 없음 → None + '직접 구매 단가 미등록'
  - `test_adopt_and_cost_prices`: 회차 1 채택 A, 회차 2 채택 B → `cost_prices` 는 B 값; 회차 2 채택 해제 → A 값
  - `test_spec_changed_flag`: 회차 만든 뒤 SpecItem 메모리 수정 → `spec_changed True`, 금액 그대로; 매핑된 줄 삭제 → 그 행 spec_item None + 경고
  - `test_totals_warning`: read_total ≠ stated_total 이면 '견적서 합계와 다름' 경고
- [ ] **Step 2:** FAIL → **Step 3:** 구현 → **Step 4:** PASS
- [ ] **Step 5:** 커밋 `feat(quotes): 견적 회차·매핑·업체 비교·채택·직접 구매 단가 규칙`

### Task 5: API

**Files:**
- Create: `reviews/quote_views.py`, `reviews/test_quote_api.py`
- Modify: `reviews/urls.py`

**Interfaces:**
- Consumes: Task 4 함수, 기존 `reviews.views`의 `@api` 데코레이터·`body()` (같은 방식으로 import)
- Produces (모두 로그인 필요, JSON):
  - `GET/POST api/reviews/<case_id>/quote-rounds/` — 목록 / 새 회차 `{stage, note}`
  - `GET/DELETE api/reviews/quote-rounds/<round_id>/` — `round_summary` / 삭제(채택 견적 있으면 400 `'채택한 견적이 있는 회차는 지울 수 없습니다.'`)
  - `POST api/reviews/quote-rounds/<round_id>/sheets/` (multipart file) → `{'sheets': [...]}`
  - `POST api/reviews/quote-rounds/<round_id>/quotes/` (multipart file, sheet, vendor) → summary
  - `GET api/reviews/quotes/<id>/file/` → 원본 견적서 내려받기 (`views._file_response`, 받은 파일 이름 그대로)
  - `DELETE api/reviews/quotes/<id>/` (파일도 삭제), `POST api/reviews/quotes/<id>/adopt/` `{adopted: bool}` → summary
  - `GET api/reviews/quotes/<id>/lines/` → 줄 목록(그룹·분류·매핑·경고), `PUT api/reviews/quote-lines/<id>/` `{category, spec_item, target_group}`, `PUT api/reviews/quote-groups/<id>/` `{spec_items: [...]}`
  - `GET/PUT api/catalog/direct-prices/` → 목록 `[{key, name(SW_PRODUCTS 이름), unit_price, unit_note, base_date}]` / 저장 (키는 win_vl, win_dsp, oracle_ee, oracle_se, mssql, rhel 고정 목록)
  - `GET api/reviews/quote-prices/excel/?part_key=&vendor=&from=&to=` → Task 7

- [ ] **Step 1: 실패 테스트** `test_flow`: 로그인 → 회차 생성 → sheets → 업로드(티앤아이 Samsung 시트) → 줄 분류 수정 → 채택 → 회차 GET에 adopted True; 비로그인 403(파일 내려받기 포함); 올린 파일이 `QUOTE_FILES_ROOT/<올해>/` 아래에 있고 내려받은 바이트가 같음; 견적 삭제 뒤 파일 없음; 다른 심의건 줄 id로 매핑 → 400
- [ ] **Step 2–4:** FAIL → 구현 → PASS
- [ ] **Step 5:** 커밋 `feat(quotes): 견적 API`

### Task 6: 비용 표 단가·금액 채우기

**Files:**
- Modify: `reviews/spec.py` (`SPEC_HEADER` 뒤 견적 열, `build_workbook(..., prices=None)`), `reviews/services.py` (`generate`·`_build_ppt`·미리 보기에서 `prices=quote_service.cost_prices(case)` 전달 — `user_args(case)`에 넣으면 세 곳 모두 반영), `reviews/engine/make_ppt.py` (`build_비용`)
- Test: `reviews/test_quote_cost.py`

**Interfaces:**
- Consumes: `cost_prices(case)` (Task 4)
- Produces: 구매 사양 시트 열 `AU`~`BD` 머리글(1행) `Server 견적금액`·`CPU 견적금액`·`RAM 견적금액`·`DISK1 견적금액`·`DISK2 견적금액`·`GPU 견적금액`·`워런티 견적금액`·`STORAGE 견적금액`·`ETC 견적금액`·`SW 견적금액`. `prices`가 None·빈 dict면 열을 만들지 않음 (기존 엑셀과 동일). 배포용은 `DIST_HIDE_FROM`('AF') 규칙으로 이미 숨김. 디스크 추가 행(`server_extra_rows`)·스토리지 디스크 행에는 그 행 디스크 금액.
- 엔진: CIS 열 찾기와 같은 방식으로 `견적금액` 머리글 열 탐색(`price` dict, 열 이름 = CIS 키와 같게 svr/cpu/ram/disk1/disk2/gpu/war/sto/etc/sw). `item()`에서 값이 있으면 `cells[7] = 금액(줄 값)`, `cells[6] = 금액 ÷ (표 수량 × 행 수량 G)` 반올림, 둘 다 `f'{v:,.0f}'`. 없으면 지금처럼 빈칸(→ `restore_cost_values`가 원본 값 유지).

- [ ] **Step 1: 실패 테스트**
  - `test_workbook_price_columns`: prices 있음 → AU1 'Server 견적금액', 서버 행 AU = 값; prices None → AU1 비어 있음 (기존 테스트 영향 없음)
  - `test_cost_table_prices`: 서버 1줄(CPU 수량 1, 메모리 ×2)·스토리지 1줄 심의건 + prices → `build_비용`(엑셀을 `make_ppt`의 시트 읽기로 열어서) 행에서 `R470 - Memory` 금액 7,160,000, 단가 3,580,000, `Controller` 금액 261,300,000
  - `test_no_prices_unchanged`: prices 없을 때 비용 표 단가·금액 칸 빈 문자열
- [ ] **Step 2–4:** FAIL → 구현 → PASS, 기존 `python3 manage.py test reviews` 전부 PASS
- [ ] **Step 5:** 커밋 `feat(quotes): 채택 견적으로 PPT 비용 표 단가·금액 채움`

### Task 7: 부품별 가격 추이 뽑기 준비

**Files:**
- Modify: `reviews/quote_service.py` (`price_rows`), `reviews/quote_views.py`, `reviews/admin.py` (QuoteLine 목록 필터: category, quote__vendor, quote__quote_date, 검색 part_key/desc)
- Test: `reviews/test_quote_api.py` 에 추가

**Interfaces:**
- Produces: `price_rows(part_key='', vendor='', date_from=None, date_to=None) -> list[{'quote_date','vendor','maker','quote_no','case','round','category','part_key','part_no','desc','qty','unit_part_price','adopted'}]`, 정렬 part_key, quote_date. 엑셀 1시트 '부품 단가' 같은 열.
- `unit_part_price` = 대당 단가(투비던 per_unit 줄은 F, 티앤아이는 G ÷ 수량)로 `add_quote` 때 채움.

- [ ] **Step 1:** `test_price_rows`: 두 견적 올림 → part_key 'cpu:6511P' 행 2개(투비던·티앤아이), 단가 825,000 / 3,250,000; 엑셀 응답 content-type xlsx, 머리글 '부품'
- [ ] **Step 2–4:** FAIL → 구현 → PASS
- [ ] **Step 5:** 커밋 `feat(quotes): 부품별 단가 목록·엑셀 내보내기`

### Task 8: 화면 `QuoteEditor.jsx`

**Files:**
- Create: `frontend/src/components/QuoteEditor.jsx`
- Modify: `frontend/src/components/ReviewDocs.jsx` ('구성도 편집' 버튼 옆 '견적' 버튼 → 창 열기, `DiagramEditor`와 같은 전체 창 방식)

**Interfaces:**
- Consumes: Task 5 API (`apiJson`, `apiFetch` from `../api/client`)
- 화면(설계안 '화면' 절 그대로): 위 회차 탭(`1차 · SPEC 산정 · 12-01` + ✓채택 표시, `+ 새 회차`), 회차 안 견적서 카드(업체·시트·합계·경고 수·채택/해제·삭제), `견적서 올리기`(파일 → 시트가 2개 이상이면 시트 고르기 → 업체 이름(자동 채움) 확인), 비교 표(요청 장비 × 항목 행, 견적서별 금액 열, 차액 열 = 첫 두 견적, 직접 구매는 금액 뒤 `직접` 회색 표시, 경고는 ⚠ + title), 합계·조건 행, 줄 보기(견적서 카드에서 '줄 보기' → 원본 줄 표: 행 번호·A열·P/N·내역·수량·공급 금액·분류 select·매핑 select·교체 부품 대상 select), '직접 구매 단가' 작은 표(6개 키, 단가·단위·기준일 편집·저장), '사양 변경됨' 띠 + '새 회차 만들기' 버튼.
- 숫자 `toLocaleString('ko-KR')`, 색·글꼴은 `DiagramEditor`·`ReceivingCompare`와 같은 Tailwind 패턴.

- [ ] **Step 1:** 구현
- [ ] **Step 2:** `cd frontend && npm run build` 성공, `npx eslint src/components/QuoteEditor.jsx src/components/ReviewDocs.jsx` 오류 0
- [ ] **Step 3:** 로컬 Django(`python3 manage.py runserver`, 테스트 사용자) + Vite에서 Playwright: 심의건 만들기 → 견적 → 회차 → 두 가짜 견적 올리기 → 분류 하나 바꾸기 → 채택 → 1440px 스크린숏 2장(비교 표, 줄 보기)
- [ ] **Step 4:** 커밋 `feat(quotes): 견적 비교 화면`

### Task 9: 전체 확인·미리 보기·문서

- [ ] **Step 1:** `python3 manage.py test` 전체 PASS, `python3 manage.py makemigrations --check --dry-run` 변경 없음
- [ ] **Step 2:** 저장소 밖 실제 견본 두 파일로 스크립트 실행 → 묶음별 금액·합계 표 출력, 견적서 소계와 일치 확인
- [ ] **Step 3:** 스크린숏·실제 견본 결과로 미리 보기 아티팩트를 만들어 사용자 승인 요청 (프로젝트 지침 3번: 승인 전 push 금지)
- [ ] **Step 4:** 승인 후 새 브랜치 `claude/quote-compare` push, PR, 병합 후 서버 반영 순서 안내: `mkdir -p /home/mirero/ITAM_ADDFILES/estimate` + 웹 서비스 실행 계정 쓰기 권한, migrate, 프론트엔드 빌드
- [ ] **Step 5:** 프로젝트 문서 `DB 구조 개선안/DB_재설계_공유노트.md` 4장에 견적 표·결정 기록, 팀 작업 보드에 '강재규 / 견적서 입력·업체 비교' 카드

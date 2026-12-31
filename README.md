# MiSM (Mirero Service Management)

SE 서비스 관리 시스템 (Django + React). 옛 이름 ITAM — 2026-12-11 MiSM으로 변경.

> 이름만 바뀌었습니다. 저장소 이름(SE_ITAM-main), 서비스 이름(`itam`), 환경 변수(`ITAM_*`), DB 이름, 경로(`/etc/itam/…`)는 그대로입니다.

## 실행

### 백엔드
```bash
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver 0.0.0.0:8000
```

### 프론트엔드
```bash
cd frontend
npm install
npm run dev -- --host 0.0.0.0
```

## 환경변수

| 변수 | 기본값 | 설명 |
|---|---|---|
| `DJANGO_SECRET_KEY` | insecure default | 운영 시 반드시 변경 |
| `DJANGO_DEBUG` | `True` | 운영 시 `False` |
| `DJANGO_ALLOWED_HOSTS` | `*` | 예: `192.168.70.250,localhost` |
| `CSRF_TRUSTED_ORIGINS` | localhost/250:5173 | 프론트 화면 주소 목록 (쉼표 구분). **화면을 여는 주소가 여기에 없으면 저장·삭제가 403으로 막힙니다.** CORS 허용 목록으로도 쓰입니다 |
| `FRONTEND_URL` | `/` | 관리자 페이지 '사이트 보기' 링크 |
| `VITE_API_URL` | `http://192.168.70.250:8000` | 프론트 API 주소 |

## 인증

로그인 후 세션 쿠키로 API를 보호합니다. 프론트는 `credentials: 'include'`로 요청합니다.
저장·삭제 요청은 CSRF 토큰(`X-CSRFToken` 헤더)이 있어야 합니다. 프론트는 시작할 때 `/api/csrf/`에서 토큰을 받습니다.

### 삭제 (관리자 확인)
캠퍼스·건물·랙·장비·현장 장비를 지울 때는 경고 창에서 **관리자(staff) 아이디와 비밀번호**를 입력해야 합니다.
- 관리자 = Django 관리자 페이지에 들어갈 수 있는 계정 (`createsuperuser`로 만든 계정 또는 관리자 페이지에서 '스태프 권한'을 준 계정)
- 일반 사용자로 로그인했어도 관리자가 자기 계정을 입력하면 삭제됩니다.
- 랙·건물·캠퍼스를 지우면 안에 있는 장비도 함께 지워집니다.
- 비밀번호를 5번 틀리면 5분 동안 삭제가 막힙니다. (PM 점검 기록 삭제는 확인 창만)

## CSV 가져오기

랙 화면의 **CSV 가져오기** → 파일 선택 → 검사 결과 확인 → 확정 순서로 동작합니다.
양식은 같은 창의 **양식 내려받기**(`/api/server/import/template/`)에서 받을 수 있습니다.

- 필수: `hostname`, `start_u`(장비의 가장 아래 U)
- U 겹침·랙 높이 초과·호스트명 중복·잘못된 상태값/IP가 있는 행은 저장하지 않고 이유를 보여줍니다.
- 이미 다른 장비가 쓰는 IP는 경고로만 표시합니다. (Virtual IP는 검사하지 않음)
- 한글 열 이름(호스트명, 모델명, 시작U 등)과 엑셀 기본 CSV(CP949)도 읽습니다.

## 서버 현황 (PM)

고객사 현장에 설치된 서버 목록입니다. 랙 실장도와는 따로 관리합니다. 왼쪽 메뉴 **Field → 서버 현황**에서 볼 수 있습니다. (같은 Field 그룹에 **장애·유지보수**가 있습니다)
데이터는 monday 'SE파트 - PM 현황' 보드에서 내보낸 CSV를 가져옵니다. (자동 연동은 아직 없음)

- 화면의 **등록 양식**으로 빈 양식(monday PM 현황과 같은 열)을 받아 작성한 뒤 **CSV로 등록**, 또는 서버에서:
  ```bash
  python manage.py import_field_assets monday_PM현황_20261109.csv --dry-run   # 확인만
  python manage.py import_field_assets monday_PM현황_20261109.csv
  ```
- monday ID가 없는 행은 새 장비로 등록합니다. **같은 현장(그룹)에 같은 호스트명**이 이미 있거나 파일 안에서 겹치면 중복으로 건너뜁니다.
- monday ID가 있는 행은 같은 ID의 장비를 갱신하고, 파일에 없는 장비는 지우지 않습니다.
- 상태·IPMI 상태·PM 상태·부품 상태·날짜가 정해진 값이 아니면 그 행은 오류로 제외됩니다.
- 호스트명·IP는 현장마다 겹칠 수 있어 중복 검사를 하지 않습니다.
- **장비 추가 / 정보 수정**: 화면의 *장비 추가* 버튼, 장비 상세의 연필 아이콘
- **PM**은 아래 'PM 현황' 화면에서 관리합니다. (2026-12-29)
- **여러 대 한꺼번에 바꾸기**: 목록 왼쪽 체크박스로 서버를 고르고(머리줄 체크 = 보이는 목록 전체) *한꺼번에 바꾸기*
  - 정보 변경: 체크한 항목(상태, IPMI 상태, 워런티 종료, 현장, 단지, 제품, Model, 비고)만 같은 값으로. 호스트명·S/N·IP는 한 대씩
  - 한 번에 500대까지, 하나라도 잘못되면 전부 취소
- ITAM에서 수정했거나 점검 기록을 남긴 장비에는 `ITAM` 표시가 붙고, monday CSV를 다시 가져와도 덮어쓰지 않습니다.

## PM 현황

**유지보수 → PM 현황** (2026-12-29). 서버·스토리지를 함께 보며 위쪽 [전체 | PM 대상 | PM 완료 | PM 미완료]로 나눕니다.

- **PM 대상·일정 지정**: 전체에서 장비를 여러 대 골라 PM 구분(유지보수 계약 · 영업 판단 · 비대상), 주기(월별·분기별·반기별·연별), 예정일(선택)을 한 번에 지정합니다. 처음에는 모두 비대상입니다.
- **완료 판정**: 달력 기준입니다. 월별은 매월 1일, 분기·반기·연별은 1월 1일부터 3·6·12개월씩. 이번 기간에 PM 한 날짜가 있으면 완료, 새 기간이 시작되면 다시 미완료입니다. 지난 기간에 못 한 PM은 따지지 않습니다. (저장하지 않고 `assets/pm.py`에서 계산)
- **PM 등록**: 점검일·결과·작업자·작업 내용과 장비별 부품 상태를 넣으면 PM 완료로 옮겨집니다. 부품 불량이거나 결과가 '확인 필요'면 장애·유지보수에 'PM (후속 조치)' 건이 자동 등록됩니다(진행 중 건이 있으면 그 건에 기록).
- 하나뿐인 점검 기록을 지우면 장비의 PM 날짜·결과는 기록을 넣기 전 값으로 돌아갑니다.

## 현장 장비를 랙에 임시 배치

현장 장비(PM)를 랙 실장도에 자동으로 넣습니다. 위치는 임시이므로, 실제 위치는 화면에서 드래그해 옮기면 됩니다.

화면: 현장 장비 화면의 **랙에 배치 (미배치 N대)** 버튼 → 결과 확인 → 배치. 서버 명령으로도 할 수 있습니다.

```bash
python manage.py place_field_assets --dry-run   # 어떻게 배치될지 확인만
python manage.py place_field_assets             # 실제 배치
```

- 캠퍼스 = 단지, 건물 = 현장(monday 그룹에서 제품명을 뺀 부분), 랙 = `{제품}-RACK-01` (42U, U1부터 차례로, 맨 위 2U 비움)
- 랙이 차면 `-02` 랙을 새로 만듭니다. 이미 배치한 장비는 건너뛰므로 다시 실행해도 중복되지 않습니다.
- 같은 현장에 같은 호스트명이 있으면 ` (2)`를 붙이고, 형식이 맞지 않는 IP는 비워 둔 채 설명란에 원래 값을 남깁니다.
- 호스트명 중복 검사는 **같은 건물 안**에서만 합니다. (현장이 다르면 ControlPC 같은 같은 이름 허용)
- 배치한 뒤 현장 장비에서 고친 **호스트명·모델·상태·S/N·IP**는 랙 장비에도 반영됩니다. 랙 위치·크기·전력·LAN은 랙 화면에서 따로 관리합니다.
- 현장 장비 상세의 **랙 위치 → 랙에서 보기**로 해당 랙으로 이동합니다.
- 랙 장비를 지우면 그 현장 장비는 다시 '미배치'로 표시됩니다.

## monday 기준정보 가져오기 (PJT 코드·고객사 코드)

화면: **기준정보 → PJT 코드**. 관리자(staff)가 **monday에서 가져오기**를 누르면 monday 두 보드를 읽어 ITAM DB에 저장합니다. monday가 원본이고 ITAM에서는 고치지 않습니다.

- '프로젝트 코드' 보드: 정한 그룹만 가져옵니다 (기본 `{year}년 매출` = 올해 매출 그룹, 2027년이 되면 `2027년 매출`). 지난해 코드는 그대로 남습니다. 코드는 monday 표기 그대로 두고, 형식이 맞으면 연도·고객사·라인·제품·버전·구분으로 나눕니다.
- '고객사 코드' 보드: 전체를 가져옵니다. 화면의 **사이트**는 PJT 코드의 고객사+라인으로 이 표에서 찾아 보여 줍니다 (PJT 표에 복사하지 않음).
- monday에서 지워진 코드는 지우지 않고 'monday에서 사라짐'으로 남깁니다. 가져올 때마다 기록(누가·언제·몇 건)이 남습니다.

**엑셀로 넣기** (monday API 토큰을 쓸 수 없을 때): 같은 화면의 **엑셀로 넣기**(관리자)에서 대상(PJT 코드 / 고객사 코드 / 사업장)을 고르고 monday 보드의 '엑셀로 내보내기' 파일을 그대로 올립니다. 검사 결과(건수·그룹·추가·바뀜·확인할 점)를 본 뒤 **반영**을 눌러야 저장됩니다.
- PJT 코드는 파일에 있는 그룹 중 넣을 그룹을 고릅니다 (기본: 올해 매출 그룹).
- 항목 ID가 없는 파일은 코드가 같은 기존 줄을 갱신합니다 (중복으로 쌓이지 않음). 파일에 없는 기존 코드는 체크했을 때만 '사라짐'으로 표시합니다.
- 사업장 표(monday '사업장' 보드: 사업장 이름 → 사이트 코드)는 PJT 화면에서 사이트 옆에 사업장 이름을 붙이는 데 씁니다. PJT → 고객사 코드 표(고객사+라인 → 사이트) → 사업장 표 순서로 이어집니다.
- 직접 만든 표는 화면의 양식(.xlsx)대로 첫 줄에 머리글을 두면 됩니다. CSV도 됩니다.

서버 설정 (한 번, API를 쓸 때):
1. 서버가 `https://api.monday.com` 에 접속할 수 있어야 합니다.
2. `/etc/itam/monday.env` 파일 (권한 600, 저장소에 넣지 않음):
   ```
   MONDAY_API_TOKEN=monday에서 받은 API 토큰
   # 필요할 때만 (기본값)
   # MONDAY_PJT_GROUPS={year}년 매출, {next}년 매출        ({year}=올해, {next}=내년, 쉼표로 여러 그룹. 예: {year}년 매출, 2025년 매출. 비우면 전체)
   # MONDAY_PJT_BOARD_ID=5143996341
   # MONDAY_CUSTOMER_BOARD_ID=5560608175
   # MONDAY_PRODUCT_BOARD_ID=5564157174
   ```
   토큰은 발급한 계정의 권한으로 동작하므로, 가능하면 두 보드만 볼 수 있는 전용 계정의 토큰을 씁니다.
3. `python manage.py migrate` 후 서비스 재시작.

## 수명·라이선스 (EOL·EOSL · S/W 관리대장 · 워런티, 2026-12-09)

상단 메뉴 **자산 수명 → 수명·라이선스**. monday 'SE파트 - H/W EOL 및 EOSL'·'[라이센스]구독 라이센스 관리' 보드를 대신합니다 (monday 보드는 이관 후 폐기).

- **만료 관리**: 구독 만료·영구 라이선스 유지보수 종료·워런티 종료·EOL·EOSL을 한곳에 (지남 / 30 / 60 / 90일).
- **S/W 라이선스**: 고객사에 납품한 구매 S/W의 영구·구독 라이선스. 기간은 고치지 않고 **갱신·연장할 때마다 줄을 추가**하며, 지금 만료일 = 가장 늦은 종료일. 할당(장비 S/N·VM별 사용 수량), OEM·DSP 장비 귀속 경고.
- **라이선스 키**: 암호화해 저장하고 화면에는 끝 4자리만. 로그인한 사용자는 '보기'·'복사' 가능하며 누를 때마다 **열람 기록**이 남습니다.
- **워런티**: 장비 S/N별 기간 줄 (최초·연장).
- **EOL·EOSL**: 모델별 (분류+제조사+모델). 날짜를 바꿀 때 변경 사유 필수, 대체 모델 연결, 사용 장비 수.
- **monday 이관** (관리자): 보드 '엑셀로 내보내기' 파일을 올리면 검사 결과를 먼저 보여 주고 '반영'으로 저장. 서버 현황의 '워런티 종료' 칸도 워런티 첫 줄로 옮길 수 있습니다.

### 라이선스 키 암호화 설정 (서버 반영 전 한 번)
```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# 나온 값을 /etc/itam/db.env 에 한 줄 추가 (또는 환경 변수 ITAM_LICENSE_KEY)
ITAM_LICENSE_KEY=<위 값>
```
- 이 값이 없으면 키를 저장·보기 할 수 없습니다 (나머지 기능은 동작).
- **이 값을 잃어버리면 저장된 키를 읽을 수 없습니다.** DB 백업과 따로 안전한 곳에 보관하세요.
- 키 이관 뒤 monday 보드의 라이선스 키 칸은 지워 주세요.

서버 반영: `pip install -r requirements.txt`(cryptography 추가) → `migrate`(catalog 0004, lifecycle 0001) → 프런트 빌드 → 재시작.

## 테스트

```bash
python manage.py test assets
```


## 운영 배포 (gunicorn + Nginx)

### 1. 프론트 빌드
```bash
cd frontend
npm install
npm run build
```
`VITE_API_URL`을 비우면 같은 주소의 `/api`를 사용합니다.

### 2. 백엔드
```bash
pip install -r requirements.txt
python manage.py migrate
gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 3
```

환경변수 예:
```bash
export DJANGO_DEBUG=False
export DJANGO_ALLOWED_HOSTS=192.168.70.250,localhost
export CSRF_TRUSTED_ORIGINS=http://192.168.70.250
export DJANGO_SECRET_KEY=임의-긴-문자열
```

### 3. Nginx
`deploy/nginx.conf`를 서버 경로에 맞게 복사합니다.
- API `/api/` → gunicorn `127.0.0.1:8000`
- 화면 `/` → `frontend/dist`

### 4. systemd
`deploy/itam.service`를 `/etc/systemd/system/`에 넣고
```bash
systemctl daemon-reload
systemctl enable --now itam
```

## ADB 심의 (ADB-Doc)

왼쪽 메뉴 **Docs → ADB 심의**에서 심의 PPT와 배포용 엑셀을 만듭니다. PC용 `InvestPPT.exe`(make_ppt.py)와 같은 엔진(`reviews/engine/make_ppt.py`)을 서버에서 돌리므로, 각자 PC에 exe를 깔 필요가 없습니다.

1. **PPT 템플릿 올리기** (처음 한 번): 심의건 화면 위쪽 'PPT 템플릿'에서 `.pptx`를 올립니다.
2. **새 심의건**: 구매 사양 엑셀(.xlsm/.xlsx)을 올리면 업무명을 엑셀에서 읽어 옵니다.
3. **PPT 만들기**: PPT와 배포용 엑셀(매크로 제거)이 만들어지고, 만든 기록이 남습니다.

**완성된 심의 PPT로 시작하기** (반대 방향): '새 심의건'에서 `.pptx`를 고르면 PPT의 비용 내역·HW/SW 자원 현황 표에서 구매 사양(서버 부품·스토리지·ETC·NW·License)을 채우고, 업무명·라인명·제품도 PPT에서 읽습니다. 이미 있는 심의건은 구매 사양 화면의 '엑셀·PPT에서 불러오기'로 바꿀 수 있고, 그 뒤 '구매 사양 엑셀'로 엑셀을 내려받습니다 (`reviews/ppt_read.py`).
- 서버 OS는 SW 구성도에서 읽은 추정값, License 수량은 PPT 숫자를 그대로(직접 입력) 넣습니다. VM 수·코어 수는 PPT에 없어 비워 둡니다.
- 기준정보에 없는 모델·CPU 등은 자동 추가하지 않고 경고 목록과 화면의 '목록에 없음' 표시로 알립니다. 1쪽 추진 내용 표의 장비 수가 비용 내역과 다르면 경고합니다.

**심의 전체 현황판** (심의건 탭 위쪽): 연도별 총 건수와 대기·진행·완료 건수. 숫자를 누르면 아래 목록이 그 심의건만 보입니다.
상태 6단계는 3구분으로 셉니다 (`ReviewCase.STATUS_STAGE`): 대기 = 작성중·반려, 진행 = 심의중·승인·구매중, 완료 = 입고완료.

**CIS 코드 관리** 탭: 품목별 CIS 코드 추가·수정·삭제(삭제는 관리자 확인)와 변경 이력(품목별 / 전체). CIS 코드는 고객사에서 받은 값을 입력합니다. 이름 관리자 이름을 비우면 `code_품목`으로 만들어집니다.

**Part 등록** 탭: 서버·스토리지·CPU·메모리·디스크·HBA·NIC·GPU·네트워크·OS·SW 등 구매 사양에서 고르는 값을 직접 추가·이름 바꾸기·삭제합니다. 모든 변경은 이력에 남습니다.
- 서버 제조사를 추가하면 `서버모델_제조사` 목록이, 서버 모델을 추가하면 `List_모델`(CPU 호환 목록)이 같이 만들어집니다 (스토리지 제조사 → `스토리지모델_제조사`).
- CPU는 클럭·코어와 호환 서버 모델을 함께 입력합니다. CPU 이름을 바꾸거나 지우면 호환 목록도 따라 바뀝니다.

**기준정보 (이름 관리자)** 탭: 심의 매크로 엑셀의 이름 관리자 내용(품목 CIS 코드, 선택 목록, CPU 사양)을 DB로 가져옵니다. 화면에서 매크로 엑셀을 올리거나 명령어로 가져올 수 있습니다.

```bash
python manage.py import_review_master 26년라인명_제품_투자심의_매크로_V3.xlsm --dry-run   # 바뀔 내용만 확인
python manage.py import_review_master 26년라인명_제품_투자심의_매크로_V3.xlsm
```

- 올린 파일과 만든 파일은 `media/` 폴더(환경변수 `DJANGO_MEDIA_ROOT`로 바꿀 수 있음)에 저장됩니다. **백업할 때 `db.sqlite3`와 함께 `media/` 폴더도 챙겨 주세요.**
- PC용 make_ppt.py를 고치면 `reviews/engine/make_ppt.py`도 같은 파일로 바꿔 주세요.
- 회사 보안(DRM)이 걸린 엑셀은 서버에서 열 수 없으니 해제 후 올려야 합니다.

## 장애·유지보수

**유지보수 → 장애·유지보수**(상단 유지보수를 누르면 바로 열림)에서 장애 / PM(후속 조치) / 유지 보수 건을 입력하고, 건마다 날짜별 후속 조치를 쌓습니다.

- 건: 유형, 제목, 상태(접수·진행 중·대기·보류·완료·취소), 날짜, 관련 장비(현장 장비 호스트명을 고르면 연결), '주간보고에 넣지 않기'
  - 완료로 바꾸면 완료일이 오늘로 채워지고, 다시 진행 중으로 바꾸면 비워집니다
  - 삭제는 관리자 확인이 필요합니다 (후속 조치와 서비스 레포트도 함께 삭제)
  - 날짜 (2026-12-29): 장애·PM은 발생일·조치일·완료일, 유지 보수는 접수일·진행일·완료일
  - 입력칸은 장애·PM이 접수 내용 + 현상·원인·조치·결과·재발방지대책, 유지 보수가 접수 내용 + 조치 내용. 적은 칸만 주간보고 글에 `현상: …`으로 나갑니다
  - 접수 양식 (2026-12-30, 이전 유지보수 웹페이지 양식): 완료조건, 접수자·접수일·프로젝트 코드·요청자·유무상·납기일, 접수 내용, 결과
    - 프로젝트 코드는 필수. 예전 건과 H/W·PM 현황에서 자동 등록된 건은 비어 있을 수 있고 상세에 '없음'으로 표시됩니다
    - 납기일은 작업 보드의 마감일로 보입니다. 완료조건이 남아 있어도 완료로 바꿀 수 있습니다(안내만)
  - 취소한 건은 건수 표·주간보고·작업 보드에서 빠지고, 연결된 H/W 장비 상태는 되돌립니다. 접수한 건은 건수 표의 '보류 및 대기'에 셉니다
- **서비스 레포트**: 건마다 파일을 여러 개 올립니다 (한 파일 19MB까지, PDF·이미지·오피스·한글·zip·메일). 서버 보관소 `/home/mirero/ITAM_ADDFILES/service_report/<연도>/`에 저장되고 로그인해야 받을 수 있습니다. 환경 변수 `ITAM_SERVICE_REPORT_ROOT`로 바꿀 수 있습니다. 삭제는 관리자 확인. `backup-db.sh`는 DB만 백업하므로 이 폴더는 따로 백업해 주세요
- 후속 조치 (예전 이름 '진행 기록', 2026-12-30): 모든 유형. 목록에서 행 왼쪽 화살표나 '모두 펼치기'로 펼쳐 보고, 그 자리에서 추가·고치기·순서 바꾸기·지우기를 합니다(없는 건도 펼쳐서 넣을 수 있음). 담당자는 작성 계정의 이름(실명이 없으면 아이디)으로 채워지고 고칠 수 있습니다(비우면 작성 계정). 날짜 + 담당자 + 내용 + 들여쓰기(1~3). 순서를 바꿀 수 있습니다
- 건수 표: 올해 총 건수 · 진행 중 · 완료 · 보류 및 대기
  - 표 아래 **표 수정**으로 진행 중·완료·보류 및 대기 숫자를 직접 고칠 수 있습니다 (총 건수는 세 칸의 합)
  - 고친 숫자와 ITAM에 입력된 건수의 차이가 보정값으로 저장되어, 나중에 건을 추가·완료하면 표도 따라 바뀝니다
- **주간보고 글**: 주간보고 「[20xx년 장애 및 유지보수]」 섹션에 붙여 넣을 글(건수 표 + `[장애] 제목 | 상태` + `(MM/DD) 진행 내용`)을 만들어 복사합니다
  - 들어가는 건: 끝나지 않은 건 전부 + 최근 7일 안에 끝난 건 ('주간보고에 넣지 않기' 제외)

처음 배포할 때 `python manage.py migrate`로 표를 만듭니다.

## 사이드바 메뉴 편집

사이드바 메뉴 위 작은 설정 아이콘을 누르면 편집할 수 있습니다. 배치는 **계정마다** 서버에 저장되어 어느 PC에서 열어도 같습니다.

- 그룹 추가 / 이름 바꾸기 / 삭제(안의 메뉴는 위 그룹으로 옮겨짐) / 위아래 순서 바꾸기
- 메뉴를 끌어서 다른 그룹으로 옮기거나 순서 바꾸기 (화살표 버튼으로도 가능, 그룹 끝에서 누르면 옆 그룹으로)
- ↺ 버튼으로 처음 배치로 되돌리기
- 새 메뉴가 생기면 마지막 그룹에 자동으로 붙습니다. Site Topology(캠퍼스·건물)는 맨 아래 고정입니다


## 데이터 폴더 옮기기 (DB를 별도 볼륨으로)

DB(`db.sqlite3`), 업로드 파일(`media/`), 백업(`backups/`)은 기본으로 코드 폴더에 있습니다. OS 디스크가 아닌 별도 볼륨에 두려면:

```bash
df -h                                  # 새 볼륨이 마운트됐는지 확인 (예: /data)
cd /root/SE_ITAM-main && git pull
./move-data.sh /data/itam              # 멈춤 → 복사 → 무결성·행 수 비교 → /etc/itam/data_dir 기록 → 다시 시작
```

- 위치는 `/etc/itam/data_dir` 파일(또는 환경변수 `ITAM_DATA_DIR`)로 정해지며, ITAM·`python manage.py`·`backup-db.sh`가 모두 같은 위치를 씁니다
- 볼륨이 마운트되지 않으면(`.itam-data` 표시 파일이 없으면) ITAM이 빈 DB를 새로 만들지 않고 시작을 멈춥니다
- 원래 파일은 지우지 않습니다. 되돌리기: `rm /etc/itam/data_dir && systemctl restart itam`
- 볼륨은 재부팅 후에도 붙도록 `/etc/fstab`에 등록돼 있어야 합니다


## PostgreSQL로 옮기기 (SQLite → PostgreSQL)

기본 DB는 SQLite(`데이터 폴더/db.sqlite3`)입니다. PostgreSQL을 쓰려면 아래 순서로 옮깁니다. 업로드 파일(`media/`)은 그대로 데이터 폴더에 둡니다.

```bash
# 1) PostgreSQL 설치·DB 만들기 (Rocky/RHEL 기준, 처음 한 번)
dnf install -y postgresql-server
postgresql-setup --initdb
systemctl enable --now postgresql
sudo -u postgres psql -c "CREATE USER itam WITH PASSWORD '비밀번호';"
sudo -u postgres psql -c "CREATE DATABASE itam OWNER itam ENCODING 'UTF8' TEMPLATE template0;"
#    /var/lib/pgsql/data/pg_hba.conf 에서 127.0.0.1 줄의 방식을 scram-sha-256(또는 md5)으로 → systemctl restart postgresql

# 2) 접속 정보 (root만 읽게)
cat > /etc/itam/db.env <<'CONF'
ITAM_DB_ENGINE=postgresql
ITAM_DB_NAME=itam
ITAM_DB_USER=itam
ITAM_DB_PASSWORD=비밀번호
ITAM_DB_HOST=127.0.0.1
ITAM_DB_PORT=5432
CONF
chmod 600 /etc/itam/db.env

# 3) 옮기기 (ITAM 멈춤 → SQLite 백업 → 점검 → 옮기기 → 다시 시작)
cd /root/SE_ITAM-main && git pull && pip install -r requirements.txt
systemctl stop itam
ITAM_DB_ENGINE=sqlite ./backup-db.sh          # 옮기기 전 SQLite 백업
python scripts/sqlite_to_postgres.py          # 점검만 (글자 길이·NUL 문자·없어진 권한)
python scripts/sqlite_to_postgres.py --apply  # 표 만들기 → 옮기기 → 표마다 행 수 비교
systemctl start itam
```

- 접속 정보는 환경변수 `ITAM_DB_*` 또는 `/etc/itam/db.env`로 정해지며, ITAM·`python manage.py`·`backup-db.sh`가 모두 같은 곳을 씁니다
- 옮긴 뒤 `./backup-db.sh`는 `pg_dump`로 `backups/db-날짜.pgdump`를 만듭니다 (되돌리기: `pg_restore --clean -d itam 파일`)
- 원본 `db.sqlite3`는 지우지 않습니다. 되돌리기: `/etc/itam/db.env`의 줄을 `ITAM_DB_ENGINE=sqlite`로 바꾸고 `systemctl restart itam` (단, PostgreSQL로 바꾼 뒤 입력한 내용은 SQLite에 없습니다)
- 옮기기가 끝나면 데이터 폴더(`db.sqlite3` 옆)에 `MOVED_TO_POSTGRESQL` 표시 파일이 생깁니다. 이 파일이 있으면 DB 설정(`ITAM_DB_ENGINE`)이 빠졌을 때 ITAM과 `backup-db.sh`가 옛 SQLite로 동작하지 않고 멈춥니다 (원인은 `journalctl -u itam`에 나옴). 일부러 SQLite를 쓰려면 `ITAM_DB_ENGINE=sqlite`를 적습니다
- 이 표시 파일 기능 전에 옮긴 서버는 한 번만: `echo "PostgreSQL로 옮김" > "$(cat /etc/itam/data_dir 2>/dev/null || pwd)/MOVED_TO_POSTGRESQL"`
- 옮길 PostgreSQL DB는 비어 있어야 합니다. 로그인은 옮긴 뒤 다시 해야 합니다 (세션은 옮기지 않음)

"""서버 모델별 PCIe 슬롯 초안 (2026-11-30, 제조사 공개 사양서 기준)

python manage.py load_slot_specs 로 DB에 넣는다 (이미 있는 모델은 건드리지 않음).
화면(ADB 심의 > PCIe 슬롯)에서 고친 값이 기준이고, 이 파일은 처음 채울 때만 쓴다.

슬롯 적는 법: 'x16 FH' / 'x8 LP' / 'x16'(높이 사양서에 없음) / 뒤에 ' C2'를 붙이면 두 번째 CPU가 있어야 쓰는 슬롯.
레인은 전기적 레인(커넥터 크기가 아님). 라이저 구성은 기본 구성부터 큰 구성 순으로 적는다 (검사는 앞에서부터 맞춰 봄).
status: DRAFT = 사양서 표로 확인한 초안 / CHECK = 사양서를 못 읽었거나 표가 서로 달라 사람이 확인해야 함
"""


def _slot(text):
    t = text.split()
    return {'lanes': t[0], 'height': next((x for x in t[1:] if x in ('FH', 'LP')), ''), 'cpu2': 'C2' in t[1:]}


def C(name, *slots, nic=None):
    """라이저 구성 하나. nic를 주면 이 구성에서만 전용 NIC 슬롯을 그것으로 본다"""
    out = {'name': name, 'slots': [_slot(s) for s in slots]}
    if nic is not None:
        out['nic_slots'] = nic
    return out


OCP = {'kind': 'OCP 3.0', 'cpu2': False}
OCP_C2 = {'kind': 'OCP 3.0', 'cpu2': True}
RNDC = {'kind': 'rNDC', 'cpu2': False}
FLOM = {'kind': 'FlexibleLOM', 'cpu2': False}

DELL = 'https://www.delltechnologies.com/asset/en-us/products/servers/technical-support/poweredge-{}-technical-guide.pdf'
HPE = 'https://www.hpe.com/us/en/collaterals/collateral.{}.html'


def S(maker, model, sockets, configs, nic=(), status='DRAFT', note='', gpu='', source=''):
    return {'maker': maker, 'model': model, 'sockets': sockets, 'configs': configs, 'nic_slots': list(nic),
            'status': status, 'note': note, 'gpu_note': gpu, 'source': source}


SPECS = [
    # ------------------------------------------------------------------ DELL 14G (Gen3)
    S('DELL', 'R240', 1, [C('기본', 'x4 LP', 'x8 FH')],
      note='슬롯1 x8 커넥터(x4 레인) LP, 슬롯2 x16 커넥터(x8 레인) FH. BOSS를 넣으면 PCIe 슬롯 1개를 씀.',
      source='https://cdn.shopify.com/s/files/1/0248/8539/5502/files/poweredge-r240-technical-guide.pdf'),
    S('DELL', 'R340', 1, [C('기본', 'x4 LP', 'x8 FH')],
      note='슬롯1 x8 커넥터(x4 레인) LP, 슬롯2 x16 커넥터(x8 레인) FH. PERC는 전용 슬롯이라 세지 않음.',
      source='https://cdn.shopify.com/s/files/1/0248/8539/5502/files/PowerEdge_R340_Technical_Guide.pdf'),
    S('DELL', 'R640', 2, [C('LP 3개 (라이저 1A+2A)', 'x16 LP', 'x16 LP', 'x16 LP C2'),
                          C('LP 1개 + FH 1개 (라이저 1B+2B)', 'x16 LP', 'x16 FH')],
      nic=[RNDC], status='CHECK',
      note='라이저 표가 사양서 요약에서만 확인됨. 라이저 2B가 CPU 1개에서도 동작한다는 본문과 표가 다름. rNDC 전용 슬롯 1개.',
      source='https://coloradosos.gov/pubs/elections/VotingSystems/DVS-DemocracySuite517/documentation/DellPoweredgeR640TechGuide.pdf'),
    S('DELL', 'R740', 2, [C('최대 8슬롯 (라이저 1+2+3)', 'x16 FH', 'x8 FH', 'x16 FH', 'x8 FH', 'x16 FH C2', 'x8 FH C2',
                          'x16 FH C2', 'x8 FH C2')],
      nic=[RNDC], status='CHECK',
      note='사양서 원문을 못 읽음. R750 사양서 비교표 기준 "PCIe 3.0 최대 8개 (x16 최대 4개)"만 반영. 슬롯별 CPU 연결은 추정.',
      gpu='더블 와이드 GPU는 사양서로 확인 필요'),
    # ------------------------------------------------------------------ DELL 15G (Gen4)
    S('DELL', 'R250', 1, [C('기본', 'x8', 'x16')], status='CHECK',
      note='기술 가이드 원문을 못 읽음. PCIe 4.0 슬롯 2개로만 넣음 (레인·높이 확인 필요).'),
    S('DELL', 'R350', 1, [C('기본', 'x8 LP', 'x8 LP')], status='CHECK',
      note='제3자 리뷰 기준: PCIe 4.0 슬롯 2개(하프 높이·하프 길이) + PERC 전용 슬롯. 델 사양서로 확인 필요.',
      source='https://www.itpro.com/infrastructure/server-storage/368348/dell-emc-poweredge-r350-review-a-compact-and-powerful-server'),
    S('DELL', 'R650', 2, [C('LP 3개 (R2a+R3a)', 'x16 LP', 'x16 LP C2', 'x16 LP C2'),
                          C('FH 2개 (R1a+R4c+R4d)', 'x16 FH', 'x16 FH C2')],
      nic=[OCP],
      note='라이저 표(Table 12)는 CPU별 슬롯 수만 있고 높이는 그림 설명(3x LP / 2x FH) 기준. 후면 드라이브 구성은 LP 1개만 남음.',
      gpu='75W 싱글 와이드 최대 3개', source=DELL.format('r650')),
    S('DELL', 'R750', 2, [C('구성 8 (CPU 1개, R1b+R2a)', 'x8', 'x8', 'x16'),
                          C('구성 2 (R1a+R2a+R3b+R4a)', 'x16', 'x16', 'x8 C2', 'x8 C2', 'x16 C2', 'x16 C2'),
                          C('구성 4 (R1c+R2a+R3a+R4a, x16 6개)', 'x16', 'x16', 'x16', 'x16 C2', 'x16 C2', 'x16 C2'),
                          C('구성 1 (R1b+R2a+R3b+R4b, 8슬롯)', 'x8', 'x8', 'x16', 'x8 C2', 'x8 C2', 'x8 C2', 'x8 C2', 'x16 C2')],
      nic=[OCP],
      note='라이저 표(Table 11)의 CPU별 x8·x16 슬롯 수 기준. 슬롯 높이는 사양서에 없음 (2U라 대부분 FH).',
      gpu='더블 와이드 FH·FL 300W 최대 2개', source=DELL.format('r750')),
    # ------------------------------------------------------------------ DELL 16G
    S('DELL', 'R360', 1, [C('기본 (버터플라이 라이저)', 'x16', 'x16')],
      note='PCIe 4.0 슬롯 2개. 레인·높이는 사양서에 없음. 전용 NIC 슬롯 없음 (온보드 1GbE 2포트).',
      gpu='60W 싱글 와이드 1개', source=DELL.format('r360')),
    S('DELL', 'R660', 2, [C('LP 3개 (R2P+R3P)', 'x16 LP', 'x16 LP', 'x16 LP C2'),
                          C('FH 2개 (R1P+R4P)', 'x16 FH', 'x16 FH C2')],
      nic=[OCP],
      note='사양서 본문은 "x16 LP 최대 3개", 비교표는 "Gen5 2개 + Gen4 3개"로 서로 다름. CPU 1개 구성(4·8번)은 슬롯 2개라 세 번째 슬롯을 CPU2로 둠.',
      gpu='75W 싱글 와이드 최대 3개 (A2·L4는 R2Q 라이저)', source=DELL.format('r660')),
    S('DELL', 'R760', 2, [C('최대 8슬롯', 'x16 FH', 'x8 FH', 'x16 FH', 'x8 FH', 'x16 FH C2', 'x8 FH C2', 'x16 FH C2', 'x8 FH C2')],
      nic=[OCP], status='CHECK',
      note='기술 가이드를 아직 대조하지 못함. "PCIe 최대 8개 + OCP 3.0 1개"만 반영. 라이저별 구성과 CPU 연결 확인 필요.'),
    # ------------------------------------------------------------------ DELL 17G
    S('DELL', 'R470', 1, [C('후면 2슬롯 (R2u+R4a 등)', 'x16', 'x16'),
                          C('전면+후면 4슬롯 (RF1c+R2t+R4b)', 'x16', 'x16', 'x16', 'x16')],
      nic=[OCP],
      note='PCIe 5.0 x16 최대 4개. 후면 I/O는 OCP 1개, 전면 I/O는 OCP 최대 2개. 슬롯 높이는 사양서에 없음.',
      gpu='75W 싱글 와이드 최대 4개 (L4 FH)', source=DELL.format('r470')),
    S('DELL', 'R670', 2, [C('후면 2슬롯 (R2b+R4b)', 'x16', 'x16 C2'), C('최대 3슬롯', 'x16', 'x16', 'x16 C2')],
      nic=[OCP, OCP], status='CHECK',
      note='PCIe 5.0 x16 최대 3개, OCP 3.0 2개. 라이저별 슬롯 번호·CPU 연결이 사양서 요약에서 불분명.',
      gpu='75W 싱글 와이드 최대 3개', source=DELL.format('r670')),
    S('DELL', 'R770', 2, [C('최대 8슬롯 (x16 최대 6개)', 'x16 FH', 'x16 FH', 'x16 FH', 'x8 FH', 'x16 FH C2', 'x16 FH C2',
                          'x16 FH C2', 'x8 FH C2')],
      nic=[OCP, OCP], status='CHECK',
      note='PCIe 5.0 최대 8개(x16 최대 6개), OCP 3.0 2개(후면 슬롯 4·10). 후면 OCP 하나는 라이저 3 자리를 씀. 라이저 조합별 슬롯 수 확인 필요.',
      gpu='더블 와이드 350W 최대 3개 또는 싱글 와이드 75W 6개', source=DELL.format('r770')),
    S('DELL', 'R6715', 1, [C('2슬롯 (R2q+R4b 등)', 'x16', 'x16'), C('최대 3슬롯', 'x16', 'x16', 'x16')],
      nic=[OCP, OCP], status='CHECK',
      note='PCIe 5.0 x16 최대 3개, OCP 3.0 2개. 3슬롯이 되는 라이저 구성을 사양서 요약에서 확정 못 함.',
      gpu='75W 최대 3개', source='https://www.delltechnologies.com/asset/en-au/products/servers/technical-support/poweredge-r6715-technical-guide.pdf'),
    S('DELL', 'R6725', 2, [C('기본 (슬롯 1·4, OCP 2개)', 'x16 C2', 'x16'),
                           C('슬롯 2를 PCIe로 (OCP 1개)', 'x16 C2', 'x16 LP C2', 'x16', nic=[OCP])],
      nic=[OCP_C2, OCP], status='CHECK',
      note='설치 매뉴얼은 슬롯 2를 OCP로만, 스펙 시트는 "슬롯 2 = x16 LP 또는 OCP"로 적음. 슬롯 1·2는 CPU2 연결.',
      gpu='75W 싱글 와이드 최대 3개',
      source='https://www.dell.com/support/manuals/en-us/poweredge-r6725/r6725_ism/expansion-card-riser-specifications'),
    S('DELL', 'R7715', 1, [C('최대 8슬롯', *(['x16'] * 8))], nic=[OCP, OCP], status='CHECK',
      note='PCIe 5.0 x16 최대 8개. OCP는 비교표엔 2개, 후면 그림엔 1개로 서로 다름. 라이저 구성별 슬롯 수 확인 필요.',
      gpu='더블 와이드 400W 최대 3개 또는 싱글 와이드 75W 6개',
      source='https://www.delltechnologies.com/asset/en-in/products/servers/technical-support/poweredge-r7715-technical-guide.pdf'),
    S('DELL', 'R7725', 2, [C('최대 8슬롯', 'x16', 'x16', 'x16', 'x16', 'x16 C2', 'x16 C2', 'x16 C2', 'x16 C2')],
      nic=[OCP, OCP], status='CHECK',
      note='PCIe 5.0 x16 최대 8개, OCP 3.0 2개(두 번째는 라이저 1 필요). 슬롯별 CPU 연결은 사양서에 없어 반반으로 둠.',
      gpu='더블 와이드 450W 최대 2개 또는 싱글 와이드 6개',
      source='https://www.delltechnologies.com/asset/en-in/products/servers/technical-support/poweredge-r7725-technical-guide.pdf'),

    # ------------------------------------------------------------------ HPE DL20
    S('HPE', 'DL20 Gen10', 1, [C('기본 FIO 라이저 (LP+FH)', 'x8 LP', 'x8 FH'),
                               C('FlexibleLOM 라이저', 'x8 FH', nic=[FLOM])],
      note='FlexibleLOM을 쓰려면 FlexibleLOM 라이저가 필요하고, 그때 LP 슬롯이 없어짐.',
      source='https://support.hpe.com/hpesc/public/api/document/a00053820enw'),
    S('HPE', 'DL20 Gen10+', 1, [C('기본 FIO 라이저 (LP+FH)', 'x8 LP', 'x8 FH')],
      note='PCIe 4.0 2개. 전용 NIC 슬롯 없음 (온보드 1GbE 2포트).',
      source='https://cdn.shopify.com/s/files/1/0248/8539/5502/files/HPE_ProLiant_DL20_Gen10_Plus_server-a50002583enw.pdf'),
    S('HPE', 'DL20 Gen11', 1, [C('기본 (슬롯 1)', 'x16 FH'), C('2슬롯 라이저', 'x16 FH', 'x8')],
      nic=[OCP], status='CHECK',
      note='QuickSpecs 표는 PCIe 슬롯 1개(x16 FHHL) + 외부 OCP 3.0(x4)만 적었는데, 부품 목록에 x16/x8 2슬롯 라이저가 보여 확인 필요.',
      source=HPE.format('a50007009enw')),
    S('HPE', 'DL20 Gen12', 1, [C('기본 (슬롯 1)', 'x16 FH'), C('2슬롯 라이저', 'x16 FH', 'x8')],
      nic=[OCP], status='CHECK', note='QuickSpecs를 못 구함. DL20 Gen11과 같다고 보고 넣음.'),
    # ------------------------------------------------------------------ HPE DL320 / DL340
    S('HPE', 'DL320 Gen11', 1, [C('기본 (1차 라이저)', 'x16 FH'), C('2차 라이저 추가', 'x16 FH', 'x16 FH')],
      nic=[OCP], note='PCIe 5.0 x16 FHHL 2개(2차 라이저가 있어야 2개). OCP 3.0 1개.',
      gpu='L4 싱글 와이드만 (전면 2개 또는 후면 1개)',
      source='https://cdn.shopify.com/s/files/1/0248/8539/5502/files/HPE_ProLiant_DL320_Gen11-a50004315enw.pdf'),
    S('HPE', 'DL320 Gen12', 1, [C('기본 (1차 라이저)', 'x16 FH'), C('2차 라이저 추가', 'x16 FH', 'x16 FH')],
      nic=[OCP, OCP], note='PCIe 5.0 x16 FHHL 2개. 후면 OCP A(기본)·B(옵션). 전면 OCP 2개 옵션은 후면과 같이 못 씀.',
      gpu='GPU 모델: 더블 와이드 2개 또는 싱글 와이드 4개', source=HPE.format('a50004283enw')),
    S('HPE', 'DL340 Gen12', 1, [C('1차 라이저 (슬롯 3)', 'x16 FH'), C('1차+2차 라이저 (슬롯 3·6)', 'x16 FH', 'x16 FH')],
      nic=[OCP], status='CHECK',
      note='싱글 소켓 2U. 1차(슬롯 3)·2차(슬롯 6) CEM 라이저와 후면 캡티브 라이저(최대 2)가 있으나 슬롯 표를 원문으로 못 읽음.',
      gpu='더블 와이드 최대 4개 (사양서 요약)', source=HPE.format('a50004261enw')),
    # ------------------------------------------------------------------ HPE DL360
    S('HPE', 'DL360 Gen10', 2, [C('1차 라이저 (FH+LP)', 'x16 FH', 'x8 LP'),
                                C('1차 + 2차 라이저 (CPU2)', 'x16 FH', 'x8 LP', 'x16 LP C2')],
      nic=[FLOM], note='2차 FH 라이저를 달면 1차 슬롯 2가 빠짐 (FH는 최대 2개). FlexibleLOM 1개.',
      source='https://www.laptopsdirect.co.uk/PDFs/SOLUDL360-003_ProductDataSheetBrochure1.PDF'),
    S('HPE', 'DL360 Gen10+', 2, [C('1차 라이저 (FH+LP)', 'x16 FH', 'x16 LP'),
                                 C('1차 + 2차 라이저 (CPU2)', 'x16 FH', 'x16 LP', 'x16 LP C2')],
      nic=[OCP, OCP_C2], status='CHECK',
      note='QuickSpecs 원문을 못 읽음. DL360 Gen10·Gen11 구성(PCIe 3개, OCP 3.0)을 따라 넣음.'),
    S('HPE', 'DL360 Gen11', 2, [C('1차 라이저 (FH+LP)', 'x16 FH', 'x16 LP'),
                                C('1차 + 2차 라이저 (CPU2)', 'x16 FH', 'x16 LP', 'x16 LP C2')],
      nic=[OCP, OCP_C2], status='CHECK',
      note='QuickSpecs 원문을 못 읽음. PCIe 5.0 3개 + OCP 3.0 2개로 넣음. 2차 라이저·OCP 2의 CPU2 필요 여부 확인 필요.'),
    S('HPE', 'DL360 Gen12', 2, [C('1차 라이저 (FH+LP)', 'x16 FH', 'x16 LP'),
                                C('1차 + 2차 라이저', 'x16 FH', 'x16 LP', 'x16 LP C2')],
      nic=[OCP, OCP], status='CHECK',
      note='슬롯 표가 중간에 잘려 요약으로만 확인. 2차 라이저가 CPU2를 요구하는지 표와 설명이 다름.',
      source=HPE.format('a50006984enw')),
    # ------------------------------------------------------------------ HPE DL380
    S('HPE', 'DL380 Gen10', 2, [C('1차 라이저 (x8·x16·x8)', 'x8 FH', 'x16 FH', 'x8 FH'),
                                C('+2차 라이저 (CPU2)', 'x8 FH', 'x16 FH', 'x8 FH', 'x8 FH C2', 'x16 FH C2', 'x8 FH C2'),
                                C('+2차+3차 라이저 (CPU2)', 'x8 FH', 'x16 FH', 'x8 FH', 'x8 FH C2', 'x16 FH C2', 'x8 FH C2',
                                  'x8 FH C2', 'x8 FH C2')],
      nic=[FLOM], status='CHECK', note='슬롯 표를 사양서 요약으로만 확인. FlexibleLOM 1개.',
      source='https://www.hpe.com/uk/en/collaterals/collateral.a00008180enw.html'),
    S('HPE', 'DL380 Gen10+', 2, [C('1차 라이저 기본 (x8·x16·x8)', 'x8 FH', 'x16 FH', 'x8 FH'),
                                 C('+2차 라이저 (CPU2)', 'x8 FH', 'x16 FH', 'x8 FH', 'x8 FH C2', 'x16 FH C2', 'x8 FH C2'),
                                 C('+2차+3차 라이저 (CPU2)', 'x8 FH', 'x16 FH', 'x8 FH', 'x8 FH C2', 'x16 FH C2', 'x8 FH C2',
                                   'x8 FH C2', 'x8 FH C2')],
      nic=[OCP],
      note='PCIe 4.0, 2·3차 라이저는 CPU2 필요. 1차 옵션 3(x16 3개)도 있음. OCP 3.0 슬롯 수는 사양서에 없어 1개로 둠.',
      source='https://cdn.shopify.com/s/files/1/0248/8539/5502/files/HPE_ProLiant_DL380_Gen10_Plus_Server-a50002553enw.pdf'),
    S('HPE', 'DL380 Gen11', 2, [C('1차 라이저 기본 (x8·x16·x8)', 'x8 FH', 'x16 FH', 'x8 FH'),
                                C('+2차 라이저 (CPU2)', 'x8 FH', 'x16 FH', 'x8 FH', 'x8 FH C2', 'x16 FH C2', 'x8 FH C2'),
                                C('+2차+3차 라이저 (CPU2)', 'x8 FH', 'x16 FH', 'x8 FH', 'x8 FH C2', 'x16 FH C2', 'x8 FH C2',
                                  'x16 FH C2', 'x16 FH C2')],
      nic=[OCP, OCP], status='CHECK', note='QuickSpecs 원문을 못 읽음. DL380 Gen12와 같은 라이저 구성으로 넣음.'),
    S('HPE', 'DL380 Gen12', 2, [C('1차 라이저 기본 (x8·x16·x8)', 'x8 FH', 'x16 FH', 'x8 FH'),
                                C('+2차 라이저 (CPU2)', 'x8 FH', 'x16 FH', 'x8 FH', 'x8 FH C2', 'x16 FH C2', 'x8 FH C2'),
                                C('+2차+3차 라이저 (CPU2)', 'x8 FH', 'x16 FH', 'x8 FH', 'x8 FH C2', 'x16 FH C2', 'x8 FH C2',
                                  'x16 FH C2', 'x16 FH C2')],
      nic=[OCP, OCP],
      note='PCIe 5.0, 2·3차 라이저는 CPU2 필요. 2차 x16 3개 라이저와 3차 라이저는 같이 못 씀. 후면 OCP A·B (전면 OCP와 같이 못 씀).',
      source=HPE.format('a00073551enw')),
    # ------------------------------------------------------------------ HPE AMD
    S('HPE', 'DL325 Gen11', 1, [C('기본 (슬롯 1)', 'x16 FH'), C('2차 라이저 추가 (슬롯 1·2)', 'x16 FH', 'x16')],
      nic=[OCP, OCP], note='PCIe 5.0 x16. 슬롯 2는 LP 또는 FH. 전면 슬롯 4·5는 GPU 모델 전용. OCP 3.0 2개(x8).',
      gpu='GPU 모델: 싱글 와이드 4개 또는 더블 와이드 2개', source=HPE.format('a50004297enw')),
    S('HPE', 'DL325 Gen12', 1, [C('기본', 'x16'), C('슬롯 1 추가', 'x16', 'x16')],
      nic=[OCP, OCP], status='CHECK',
      note='표에 슬롯 1~6이 있으나 일부는 GPU·전면 전용으로 보여 후면 2개로만 넣음. 후면 OCP A(기본)·B(옵션).',
      gpu='GPU 모델: 싱글 와이드 4개 또는 더블 와이드 2개', source=HPE.format('a50009232enw')),
    S('HPE', 'DL345 Gen11', 1, [C('기본 2슬롯 (슬롯 3·6)', 'x16 FH', 'x16 FH'),
                                C('4슬롯 (P57116-B21)', 'x16 FH', 'x16 FH', 'x16 FH', 'x16 FH'),
                                C('6슬롯 (P57117-B21)', *(['x16 FH'] * 6))],
      nic=[OCP, OCP], note='PCIe 5.0 x16 FHHL. 전면 슬롯 9·11·14·16은 GPU 모델 전용.',
      gpu='GPU 모델: 싱글 와이드 4개 또는 더블 와이드 2개', source=HPE.format('a50004298enw')),
    S('HPE', 'DL345 Gen12', 1, [C('기본 2슬롯 (슬롯 3·6)', 'x16 FH', 'x16 FH'),
                                C('4슬롯', 'x16 FH', 'x16 FH', 'x16 FH', 'x16 FH'), C('6슬롯', *(['x16 FH'] * 6))],
      nic=[OCP, OCP], status='CHECK', note='Gen12 QuickSpecs를 못 구함. DL345 Gen11과 같다고 보고 넣음.'),
    S('HPE', 'DL365 Gen11', 2, [C('기본 (슬롯 1)', 'x16 FH'), C('2차 라이저 추가 (CPU2)', 'x16 FH', 'x16 C2')],
      nic=[OCP, OCP_C2],
      note='PCIe 5.0 x16. 슬롯 2는 LP 또는 FH 중 하나. 전면 슬롯 4·5는 GPU 모델 전용. OCP 2는 2P 케이블 키트 필요(추정).',
      gpu='GPU 모델: 싱글·더블 와이드 2개', source=HPE.format('a50004299enw')),
    S('HPE', 'DL365 Gen12', 2, [C('기본 (슬롯 1)', 'x16 FH'), C('2차 라이저 추가 (CPU2)', 'x16 FH', 'x16 C2')],
      nic=[OCP, OCP_C2], status='CHECK', note='Gen12 QuickSpecs를 못 구함. DL365 Gen11과 같다고 보고 넣음.'),
    S('HPE', 'DL385 Gen11', 2, [C('기본 (슬롯 3)', 'x16 FH'),
                                C('1차 업그레이드 (슬롯 1~3)', 'x16 FH', 'x16 FH', 'x16 FH'),
                                C('+2차 라이저 (슬롯 4~6, CPU2)', 'x16 FH', 'x16 FH', 'x16 FH', 'x16 FH C2', 'x16 FH C2', 'x16 FH C2'),
                                C('+3차 라이저 (슬롯 7·8, CPU2)', 'x16 FH', 'x16 FH', 'x16 FH', 'x16 FH C2', 'x16 FH C2',
                                  'x16 FH C2', 'x16 FH C2', 'x16 FH C2')],
      nic=[OCP, OCP_C2],
      note='PCIe 5.0 x16 FHHL. 기본은 슬롯 3 하나뿐. OCP 2개를 쓰려면 2P 케이블 키트(P57849-B21) 필요.',
      gpu='GPU 모델: 더블 와이드 4개 또는 싱글 와이드 8개 (후면 슬롯 GPU 미지원)', source=HPE.format('a50004300enw')),
    S('HPE', 'DL385 Gen12', 2, [C('기본 (슬롯 3)', 'x16 FH'),
                                C('1차 업그레이드 (슬롯 1~3)', 'x16 FH', 'x16 FH', 'x16 FH'),
                                C('+2차 라이저 (CPU2)', 'x16 FH', 'x16 FH', 'x16 FH', 'x16 FH C2', 'x16 FH C2', 'x16 FH C2'),
                                C('+3차 라이저 (CPU2)', 'x16 FH', 'x16 FH', 'x16 FH', 'x16 FH C2', 'x16 FH C2', 'x16 FH C2',
                                  'x16 FH C2', 'x16 FH C2')],
      nic=[OCP, OCP_C2], status='CHECK', note='Gen12 QuickSpecs를 못 구함. DL385 Gen11과 같다고 보고 넣음.'),
]

"""견적서 테스트용 가짜 통합문서 (2026-12-11)

실제 견적서(투비던아이티 HPE·티앤아이 Dell)와 같은 행·열 배치, 같은 묶음·합 관계를 갖지만
금액·연락처는 가짜다 (공개 저장소에 실제 단가·연락처를 넣지 않는다).
열: A P/N, B 내역, C 수량, D 소비자 단가, E 소비자 합계, F 공급 단가, G 공급 합계, H 할인율(티앤아이)
"""
import io
from datetime import datetime

from openpyxl import Workbook

# ---------------------------------------------------------------------------
# 티앤아이 (Dell). 부품 줄 금액은 묶음 전체 기준. 금액 = (A, B, C 수량, F 공급 단가, G 공급 합계)
# ---------------------------------------------------------------------------
TNI_DB = [   # T-ATOMS-DB ×2, 대당 7,400,000 / 합 14,800,000
    ('Base', '2.5" Chassis with up to 8 Hard Drives (SAS/SATA), Smart Flow,', 2, 1_000_000, 2_000_000),
    ('', 'ReadyRails Sliding with Cable arm', None, None, None),
    ('', 'Standard Bezel', None, None, None),
    ('', 'iDRAC9, Enterprise 17G', None, None, None),
    ('', 'Dual, Hot-plug, Power Supply Redundant (1+1), 800W, Mixed Mode, NAF', None, None, None),
    ('CPU', 'Intel Xeon 6 Performance 6511P 2.3G, 16C/32T, 72M Cache, Turbo, (150W) DDR5-6400', 2, 1_000_000, 2_000_000),
    ('Memory', '16GB RDIMM 6400Mt/s, Single Rank', 8, 500_000, 4_000_000),
    ('SSD', 'M.2 480GB (BOSS-N1 컨트롤러 카드 포함, RAID 1)', 4, 300_000, 1_200_000),
    ('SSD', '960GB SSD SATA Read Intensive 6Gbps 512e 2.5in Hot-plug AG Drive, 1 DWPD', 4, 400_000, 1_600_000),
    ('NIC', 'Broadcom 57414 Dual Port 10/25GbE SFP28 (10G GBIC 포함)', 4, 200_000, 800_000),
    ('PERC', 'PERC H365i Controller, Front, DCMHS', 2, 100_000, 200_000),
    ('Warranty', 'ProSupport Plus 및 4시간 미션 크리티컬 Initial, 60 개월', 2, 1_500_000, 3_000_000),
]
TNI_ML = [   # T-ATOMS-Master,Loader ×4, 대당 5,500,000 / 합 22,000,000
    ('Base', '2.5" Chassis with up to 8 Hard Drives (SAS/SATA), Smart Flow,', 4, 1_000_000, 4_000_000),
    ('', 'iDRAC9, Enterprise 17G', None, None, None),
    ('CPU', 'Intel Xeon 6 Performance 6507P 3.5G, 8C/16T, 24GT/s, 48M Cache, Turbo, (150W) DDR5-6400', 4, 800_000, 3_200_000),
    ('Memory', '32GB RDIMM, 6400MT/s, Dual Rank', 4, 900_000, 3_600_000),
    ('SSD', '960GB SSD SATA Read Intensive 6Gbps 512 2.5in Hot-plug AG Drive, 1 DWPD', 8, 400_000, 3_200_000),
    ('NIC', 'Broadcom 57414 Dual Port 10/25GbE SFP28 (10G GBIC 포함)', 8, 200_000, 1_600_000),
    ('PERC', 'PERC H365i Controller, Front, DCMHS', 4, 100_000, 400_000),
    ('Warranty', 'ProSupport Plus 및 4시간 미션 크리티컬 Initial, 60 개월', 4, 1_500_000, 6_000_000),
]
TNI_PARTS = [   # 삼성 교체 부품 (머리 줄 + 되풀이 상세 줄), 합 13,600,000
    ('Parts', '16GB RDIMM 6400Mt/s, Single Rank\xa0 (Samsung)', 8, 500_000, 4_000_000),
    ('', '16GB RDIMM 6400Mt/s, Single Rank\xa0 (Samsung)', 1, 500_000, 4_000_000),
    ('Parts', '32GB RDIMM, 6400MT/s, Dual Rank\xa0 (Samsung)', 4, 900_000, 3_600_000),
    ('', '32GB RDIMM, 6400MT/s, Dual Rank\xa0 (Samsung)', 1, 900_000, 3_600_000),
    ('Parts', '960GB SSD SATA Read Intensive 6Gbps 512e 2.5in Hot-plug AG Drive, 1 DWPD\xa0 (Samsung)', 12, 400_000, 4_800_000),
    ('', 'PM893A Samsung 960GB SATA RI SSD', 1, 400_000, 4_800_000),
    ('Parts', 'M.2 960GB SSD (Samsung)', 4, 300_000, 1_200_000),
    ('', 'MZVL6960HFLB 960GB M.2 SSD', 1, 300_000, 1_200_000),
]
TNI_TAIL = [
    ('OS', 'Windows 2025 Standard server 16 Core (Dell OEM)', 6, 150_000, 900_000),
    ('', 'Windows 2025 Standard server 16 Core (Dell OEM) ', 1, 150_000, 150_000),   # 설명 되풀이 (합에 안 들어감)
    ('Rack', '42U Rack (PDU, KVM 포함)\t', 1, 3_000_000, 3_000_000),
    ('Rack', 'DELL NetShelter SX 42U/600mm/1200mm/BASIC Rack AR3300X717(1)', 1, 1_000_000, 1_000_000),
    ('PDU', 'RACK PDU 2G, METERED, ZEROU, 32A, 230V, (36) C13 & (6) C19', 4, 250_000, 1_000_000),
    ('KVM', 'ATEN 17 inch Single Rail 16-Port PS/2-USB LCD KVMP #CL5716M', 1, 1_000_000, 1_000_000),
    ('', 'ATEN 1.8m cable #2L-5202U_R * 16ea ', 1, None, None),
    ('T1-DM25-1GL2', 'DCS-7010TX-48-F', 1, 2_000_000, 2_000_000),
    ('Base', 'Arista 7010TX, 48x 10/100/1000 RJ45 & 4 x 25G SFP (1/10/25GbE) switch, frontto rear air, 2xAC', 1, 1_400_000, 1_400_000),
    ('', 'Enhanced License for Arista Fixed 1G/mG Ethernet Switches (OSPF, BGP, ISIS,PIM)', 1, 300_000, 300_000),
    ('', '1-Month Shared Service Contract for 7010TX-48, SW and 24x7x4 HourReplacement', 12, 25_000, 300_000),
    ('SW', 'RoseMirrorHA (HA, Realtime Data Replication, 데이터시점복구, OS, Disk I/O HANG 감지 및 자동 페일오버)', 3, 1_000_000, 3_000_000),
    ('HA', 'RoseMirrorHA v6.1 for Windows', 1, 1_000_000, 3_000_000),
    ('', ' - High Availability S/W ; failover, failback', 1, None, None),
]
TNI_TOTAL = 45_700_000
TNI_SAMSUNG_TOTAL = TNI_TOTAL + 13_600_000


def _put(ws, r, a, b, qty, unit, amount, rate=None):
    ws.cell(r, 1, a or None)
    ws.cell(r, 2, b)
    if qty is not None:
        ws.cell(r, 3, qty)
    if unit is not None:
        ws.cell(r, 4, unit * 3)          # 소비자가 (가짜, 공급가의 3배)
        ws.cell(r, 5, (amount or 0) * 3)
        ws.cell(r, 6, unit)
        ws.cell(r, 7, amount)
    if rate is not None:
        ws.cell(r, 8, rate)


def _tni_sheet(ws, samsung):
    total = TNI_SAMSUNG_TOTAL if samsung else TNI_TOTAL
    ws['A3'] = 'NO : TNI26_000001'
    ws['A4'] = '수  신 : 미래로시스템㈜ 귀하'
    ws['A5'] = '일  자 : 2026년 06월 16일'
    ws['A6'] = '제  목 : 테스트 프로젝트'
    ws['A7'] = total
    ws['G9'] = '[단위: 원]'
    for c, v in zip('ABCDF', ('P/N', '내 역', '수량', '소비자가', '공급가')):
        ws[f'{c}10'] = v
    for c, v in zip('DEFG', ('단가', '합계', '단가', '합계')):
        ws[f'{c}11'] = v
    r = 12
    _put(ws, r, 'T-ATOMS-DB', 'PowerEdge R470 16core 2.3Ghz 1CPU(16core), 64GB RAM, M.2 480GB *2, 960GB SSD* 2, 10G 2P*2',
         2, 7_400_000, 14_800_000)
    for row in TNI_DB:
        r += 1
        _put(ws, r, *row)
    r += 1
    _put(ws, r, 'T-ATOMS-Master,Loader', 'PowerEdge R470 8core 3.5Ghz 1CPU(8core), 32GB RAM, 960GB SSD*2, 10G 2P*2',
         4, 5_500_000, 22_000_000)
    for row in TNI_ML:
        r += 1
        _put(ws, r, *row)
    for row in (TNI_PARTS if samsung else []) + TNI_TAIL:
        r += 1
        _put(ws, r, *row)
    r += 1
    ws.cell(r, 1, '소 계')
    ws.cell(r, 4, total * 3)
    ws.cell(r, 6, total)
    ws.cell(r + 2, 2, '※ 영업대표: 홍길동 부장 +82-10-0000-0000 (test@example.com)')
    ws.cell(r + 3, 2, '※ 견적 유효기간 : 2026.06.30 까지')
    ws.cell(r + 4, 2, '※ 무상하자보증 : 검수 후 60개월 (Server, Storage)')
    ws.cell(r + 5, 2, '※ 대금지급 : 납품 후 계산서 발행 / 익월말 현금 지급')


def make_tni_wb(samsung=False):
    """티앤아이 견적서. samsung=True면 'ATOMS'와 'ATOMS+Samsung Parts' 두 시트"""
    wb = Workbook()
    ws = wb.active
    ws.title = 'ATOMS'
    _tni_sheet(ws, False)
    if samsung:
        _tni_sheet(wb.create_sheet('ATOMS+Samsung Parts'), True)
    return _bytes(wb)


# ---------------------------------------------------------------------------
# 투비던아이티 (HPE). 서버 부품 줄 금액은 대당 기준 (머리 줄 F 단가와 합이 같음)
# ---------------------------------------------------------------------------
TBD_DB = [   # DB 서버 ×2, 대당 5,000,000
    ('P71437-B21', 'HPE ProLiant Compute DL320 Gen12 SFF Configure-to-order Server', 1, 600_000, 600_000),
    ('P74505-B21', 'Intel Xeon 6511P 2.3GHz 16-core 150W Processor for HPE', 1, 700_000, 700_000),
    ('P71956-B21', 'HPE ProLiant Compute DL320 Gen12 Performance Heat Sink Kit', 1, 50_000, 50_000),
    ('P80763-B21', 'Samsung 64GB 2Rx4 PC5-6400B-R Kit HPE', 2, 800_000, 1_600_000),
    (' P75084-B21', 'HPE ProLiant Compute DL3XX Gen12 1U 8SFF x1 Tri-Mode U.3 L-Shaped Backplane Kit', 1, 100_000, 100_000),
    (' P78806-B21', 'HPE 3.84TB NVMe Gen4 High Performance Read Intensive SFF BC U.3 Static PM1753 SSD', 2, 500_000, 1_000_000),
    ('P47789-B21', 'HPE MR216i-o Gen11 x16 Lanes without Cache OCP SPDM Storage Controller', 1, 100_000, 100_000),
    (' P10106-B21', 'Intel E810-XXVDA2 Ethernet 10/25Gb 2-port SFP28 OCP3 Adapter for HPE', 1, 200_000, 200_000),
    (' 455883-B21 ', 'HPE BladeSystem c-Class 10Gb SFP+ SR Transceiver ', 2, 25_000, 50_000),
    (' S4S01A', 'HPE SN1620E 32Gb 2p FC SecureHBA', 1, 200_000, 200_000),
    (' P73190-B21', 'HPE 800W M-CRPS Platinum Hot Plug Power Supply Kit', 2, 50_000, 100_000),
    (' 512485-B21 ', ' HPE iLO Advanced 1-server License with 1yr Support on iLO Licensed Features ', 1, 50_000, 50_000),
    ('H44TKE', 'HPE 5 Year Tech Care Basic wDMR DL320 Gen12 SP HW Service', 1, 250_000, 250_000),
]
TBD_CTL = [  # Control 서버 ×1, 1,000,000
    ('P65392-B21', 'HPE ProLiant DL20 Gen11 4SFF Hot Plug Configure-to-order Server', 1, 300_000, 300_000),
    ('P77166-B21', ' Intel Xeon 6337P 3.5GHz 6-core 65W FIO Processor for HPE ', 1, 200_000, 200_000),
    (' P64339-F21 ', ' HPE 32GB (1x32GB) Dual Rank x8 DDR5-4800 CAS-40-39-39 Unbuffered Standard FIO Memory Kit ', 1, 150_000, 150_000),
    (' P28586-B21', 'HPE 1.2TB SAS 12G Mission Critical 10K SFF BC 3-year Warranty Multi Vendor HDD', 2, 75_000, 150_000),
    ('H42PJE', 'HPE 5 Year Tech Care Basic wDMR DL20 Gen11 HW Service', 1, 200_000, 200_000),
]
TBD_TOTAL = 5_000_000 * 2 + 1_000_000 + 20_000_000 + 4_000_000 + 7_000_000 + 1_000_000


def make_tobedone_wb():
    wb = Workbook()
    ws = wb.active
    ws.title = 'case 1       '
    ws['E2'] = '등록번호 : 000-00-00000'
    ws['E3'] = '상    호 : 투비던아이티㈜'
    ws['A8'] = 'QUOTATION'
    ws['A10'], ws['B10'], ws['E10'], ws['F10'] = '수       신:', '미래로시스템', 'Date : ', datetime(2026, 6, 22)
    ws['A11'], ws['B11'] = '참       조:', '담당자 귀하'
    ws['A12'], ws['B12'] = '합계 금액:', 0
    ws['A13'], ws['B13'] = '납품 기한:', '발주후 3주'
    ws['A15'], ws['B15'] = '결제 조건:', '납품후 현금'
    ws['A16'], ws['B16'] = '유효 일자:', '견적일로부터 3일'
    for c, v in zip('ABCDF', ('P/N', '내 역', '수량', '소비자가', '공급가')):
        ws[f'{c}18'] = v
    for c, v in zip('DEFG', ('단가', '합계', '단가', '합계')):
        ws[f'{c}19'] = v
    r = 20

    def server(label, desc, qty, unit, parts):
        nonlocal r
        _put(ws, r, label, desc, qty, unit, unit * qty)
        for p in parts:
            r += 1
            _put(ws, r, *p)
        r += 1
        ws.cell(r, 1, '소 계')
        ws.cell(r, 7, unit)
        r += 1

    def section(title, total, rows):
        nonlocal r
        _put(ws, r, None, title, 1, total, total)
        for p in rows:
            r += 1
            if p is None:
                ws.cell(r, 5, 0)
                ws.cell(r, 6, 0)
                ws.cell(r, 7, 0)
            else:
                _put(ws, r, *p)
        r += 1
        ws.cell(r, 1, '소 계')
        ws.cell(r, 7, total)
        r += 1

    server('DB 서버', 'DL320gen12 16core 2.3Ghz 1CPU, 128GB RAM, 3.84TB Nvme*2, 10/25G 2p NIC*1, 32G 2p HBA*1', 2, 5_000_000, TBD_DB)
    server('Control 서버', 'DL20gen11 6core 3.5Ghz 1CPU, 32GB RAM, 1.2TB HDD*2', 1, 1_000_000, TBD_CTL)
    # 스토리지: 'Storage' 머리 + 'NetApp A30' 한 줄 (금액 하나로 옴) + 설명 줄
    _put(ws, r, 'Storage', '넷앱 스토리지', 1, 20_000_000, 20_000_000)
    r += 1
    _put(ws, r, None, 'NetApp A30', 1, 20_000_000, 20_000_000)
    for t in ('- 25GbE  x 8port, 32G FC x 8port', '- Nvme 1.92TB x 20EA (Usable 8TB)', '- 5year warranty (디스크미반납)'):
        r += 1
        _put(ws, r, None, t, None, 0, 0)
    r += 1
    ws.cell(r, 1, '소 계')
    ws.cell(r, 7, 20_000_000)
    r += 1
    section('소프트웨어', 4_000_000, [
        (None, '** HA', None, 0, 0),
        ('SAN 세트', 'RoseHA for (Linux) Server Edition', 1, 1_000_000, 1_000_000),
        None,
        (None, '** Redhat HP OEM', None, 0, 0),
        ('G3J33AAE', 'Red Hat Enterprise Linux Server 2 Sockets or 2 Guests 5 Year Subscription 9x5 Support E-LTU', 6, 500_000, 3_000_000),
    ])
    section('스위치', 7_000_000, [
        (None, '** L2 25G 스위치 ', None, 0, 0),
        ('24포트 ', 'Dell EMC 스위치 S5224F-ON 스위치, 24x 25GbE SFP28, 4x 100GbE QSFP28 포트', 2, 2_000_000, 4_000_000),
        (None, 'DELL 25GbE SFP28 트랜시버  12개 포함', None, 0, 0),
        ('48포트 ', 'Aruba Instant On 1830 48G 4SFP Switch', 1, 1_000_000, 1_000_000),
        ('24포트', 'Cisco MDS 9148T 32G FC switch, w/ 24 active ports', 2, 1_000_000, 2_000_000),
    ])
    section('랙 옵션', 1_000_000, [
        (None, '** RACK', None, 0, 0),
        ('P9K07A', 'HPE 42U 600x1075mm Adv G2 Kit Pllt Rack', 1, 400_000, 400_000),
        (' P59520-B21 ', 'HPE/EN G3 B 1P 7.3kVA HH INTL PDU ', 4, 50_000, 200_000),
        (None, 'Power Receptacle (32A) Female', 4, 25_000, 100_000),
        ('KVM', 'Aten 8포트 17" 모니터 일체형 KVM스위치', 1, 300_000, 300_000),
    ])
    ws.cell(r, 1, '총   공  급  가 (VAT별도)')
    ws.cell(r + 1, 1, '총   공  급  가 (VAT포함)')
    ws.cell(r + 1, 7, 0)
    return _bytes(wb)


def make_unknown_wb():
    wb = Workbook()
    ws = wb.active
    for c, v in zip('ABC', ('P/N', '내 역', '수량')):
        ws[f'{c}5'] = v
    ws['A6'], ws['B6'], ws['C6'] = 'X', '무언가', 1
    return _bytes(wb)


def _bytes(wb):
    f = io.BytesIO()
    wb.save(f)
    f.seek(0)
    return f

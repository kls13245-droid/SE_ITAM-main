"""NW·ETC 모델별 기준 Spec 초안 (2026-12-07, 제조사 공식 사양 페이지 기준)

python manage.py load_model_specs 로 DB에 넣는다 (화면 '기준정보 > 모델 Spec'의 '공식 사양 초안 넣기'와 같음).
화면에서 고친 값이 기준이고, 이 파일은 처음 채울 때만 쓴다.

- Spec 글자는 기준정보 목록에 이미 있는 표기 방식을 따른다: 포트종류(속도)*개수 를 ' & '로 잇는다.
  넣을 때 같은 포트 구성의 값이 목록에 이미 있으면 그 값을 쓰고 새 값을 만들지 않는다 (model_specs.signature).
- 모델이 기준정보 모델 목록에 없으면 연결만 만들고 선택 목록은 건드리지 않는다.
- 상태는 모두 '초안'. 담당자가 확인한 뒤 화면에서 '확인'으로 바꾼다.
"""

DELL_DC = 'https://www.dell.com/en-ca/shop/cty/sf/networking-data-center-switches'
DELL_10G = 'https://www.dell.com/en-us/shop/povw/networking-s-series-10gbe'
DELL_1G = 'https://www.dell.com/en-us/shop/ipovw/networking-s3248t-on'
CHECKED = '2026-12-07'
JL815A_SPEC = 'RJ45(1G)*48 & SFP(1G)*4 & PoE+ 24포트(370W)'
ARUBA_1830 = 'https://www.hpe.com/no/en/instant-on/switches/1830-series.html'


def L(group, maker, model, spec, source, note=''):
    return {'group': group, 'maker': maker, 'model': model, 'spec': spec, 'source': source,
            'checked_on': CHECKED, 'status': 'DRAFT', 'note': note}


SPECS = [
    # ------------------------------------------------------------------ DELL 25G (S5200·S5100)
    L('스위치', 'DELL', 'S5248F-ON', 'SFP(1/10/25G)*48 & QSFP(100G)*4 & QSFP-DD(200G)*2',
      'https://infohub.delltechnologies.com/l/dell-emc-smartfabric-os10-switch-configuration-guide-for-vxrail/dell-emc-powerswitch-s5248f-on-30',
      'Dell 쇼핑 페이지는 QSFP28-DD 2개를 100GbE로, Dell InfoHub는 200GbE로 적음. 포트 2개(200G) 기준.'),
    L('스위치', 'DELL', 'S5224F-ON', 'SFP(1/10/25G)*24 & QSFP(100G)*4', DELL_DC),
    L('스위치', 'DELL', 'S5212F-ON', 'SFP(1/10/25G)*12 & QSFP(100G)*3', DELL_DC, '하프 랙 폭 1U'),
    L('스위치', 'DELL', 'S5296F-ON', 'SFP(1/10/25G)*96 & QSFP(100G)*8', DELL_DC, '2U'),
    L('스위치', 'DELL', 'S5148F-ON', 'SFP(1/10/25G)*48 & QSFP(40/100G)*6',
      'https://dl.dell.com/topicspdf/networking-s5148f-on_Install-Guide_en-us.pdf',
      '설치 가이드: SFP28 48포트 1/10/25GbE, QSFP28 6포트 40/100GbE.'),
    # ------------------------------------------------------------------ DELL 10G (S4100)
    L('스위치', 'DELL', 'S4148F-ON', 'SFP(1/10G)*48 & QSFP(40G)*2 & QSFP(100G)*4', DELL_10G,
      'S4100 사양서: SFP+ 48포트, 40GbE 2포트, 100GbE(QSFP28, 10/25/40/50 겸용) 4포트.'),
    L('스위치', 'DELL', 'S4148T-ON', 'RJ45(1/10G)*48 & QSFP(40G)*2 & QSFP(100G)*4', DELL_10G,
      '10GBASE-T 48포트. 40GbE 2포트, 100GbE 4포트는 S4148F-ON과 같음.'),
    L('스위치', 'DELL', 'S4128F-ON', 'SFP(1/10G)*28 & QSFP(100G)*2', DELL_10G),
    # ------------------------------------------------------------------ DELL 1G
    L('스위치', 'DELL', 'S3248T-ON', 'RJ45(1G)*48 & SFP(10G)*4 & QSFP(100G)*2', DELL_1G,
      'QSFP28 100GbE 2포트는 뒷면 업링크.'),
    # ------------------------------------------------------------------ CISCO SAN (ETC 'SAN'도 '스위치' 목록을 씀)
    # SAN 활성 포트 수는 라이선스라 Spec에 넣지 않고 구매 사양의 'Active' 칸에 적는다 (2026-12-21 강재규)
    L('스위치', 'CISCO', 'MDS 9148T', 'FC(8/16/32)*48',
      'https://www.cisco.com/c/en/us/products/collateral/storage-networking/mds-9100-series-multilayer-fabric-switches/data-sheet-c78-740623.html',
      '48포트 중 기본 24포트 활성, 8포트 단위 라이선스로 48포트까지. 활성 포트 수는 구매 사양 Active 칸.'),
    L('스위치', 'CISCO', 'MDS 9132T', 'FC(8/16/32)*32',
      'https://www.cisco.com/c/en/us/products/collateral/storage-networking/mds-9100-series-multilayer-fabric-switches/datasheet-c78-739613.html',
      '기본 8포트 활성 → 라이선스로 16포트, 16포트 확장 모듈로 32포트. 활성 포트 수는 구매 사양 Active 칸.'),
    # ------------------------------------------------------------------ ARISTA
    L('스위치', 'ARISTA', 'DCS 7010TX', 'RJ45(1G)*48 & SFP(1/10/25G)*4',
      'https://www.arista.com/en/products/7010x-series'),
    # ------------------------------------------------------------------ 2026-12-21 Spec 통일 (운영 DB에 쓰는 모델)
    #   기준정보 목록의 제조사 이름(ARUBA)과 모델 이름에 맞춤
    L('스위치', 'ARUBA', 'JL814A InstantON 1830', 'RJ45(1G)*48 & SFP(1G)*4', ARUBA_1830, 'Instant On 1830 48G 4SFP. SFP는 1G.'),
    L('스위치', 'ARUBA', 'JL815A InstantOn 1830', JL815A_SPEC, ARUBA_1830,
      'Instant On 1830 48G 24p Class4 PoE 4SFP 370W. SFP는 1G. JL814A와 PoE로 구분.'),
    # 기준정보 '기타' 목록에 있는 모델 (2026-12-22 강재규: 연결 없는 모델 3개)
    L('기타', 'ARUBA', 'JL815A Instant ON 1830', JL815A_SPEC, ARUBA_1830, '스위치 목록의 JL815A와 같은 장비.'),
    L('기타', 'APC', 'AP6009A', '220~240V 32A (220V 기준 7040W)/C13*20 & C19*6',
      'https://www.apc.com/kr/ko/product/AP6009A/',
      'NetShelter 기본 랙 PDU, 수직형(Zero U). 랙과 함께 공급하는 PDU.'),
    L('스위치', 'CISCO', 'SFP-10G-SR', 'SFP+ 10Gbps MM/LC',
      'https://www.cisco.com/c/en/us/products/collateral/interfaces-modules/transceiver-modules/data_sheet_c78-455693.html',
      '10GBASE-SR 트랜시버, 멀티모드 850nm 최대 300m(OM3/OM4), LC 듀플렉스.'),
    L('스위치', 'ARISTA', 'DCS 7050SX3', 'SFP(1/10/25G)*48 & QSFP(100G)*8',
      'https://www.arista.com/en/products/7050x3-series', '7050SX3-48YC8 (강재규 확인 2026-12-21).'),
    L('KVM', 'ATEN', 'CL5716M', '17인치 16PORT 모니터 일체형', 'https://www.aten.com/global/en/products/kvm/lcd-kvm-switches/cl5716m/'),
    # Rack Spec은 본체만. 함께 공급하는 PDU(32A·63A, 수량)는 구매 사양 Rack 줄 PDU 칸 (2026-12-22 강재규)
    L('Rack', 'HPE', 'Adv G2 Kit Pllt Rack', '42U/600mm x 1075mm', '',
      '모델명 42U 600x1075mm. PDU는 구매 사양 PDU 칸.'),
    L('Rack', 'DELL', 'Netshelter SX AR3300', '42U/600 x 1200 x 1991(W x D x H)',
      'https://www.apc.com/shop/us/en/products/APC-NetShelter-SX-42U-600mm-Wide-x-1200mm-Deep-Enclosure-with-Sides-Black/P-AR3300',
      'PDU는 구매 사양 PDU 칸.'),
]

import { forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react';
import { Plus, X, Copy, Trash2, ArrowUp, ArrowDown, GripVertical, Save, Loader2, Upload, Download, AlertTriangle, Calculator } from 'lucide-react';
import { apiJson, jsonBody, API_BASE_URL } from '../api/client';
import { projectColor } from './reviewUi';

/*
 * 구매 사양 화면 입력 (엑셀 '구매 사양' + 'SW-수량산정' 시트를 화면으로 옮긴 것)
 *  - 선택 목록은 기준정보(이름 관리자) 값으로 제안하고, 목록에 없는 값도 직접 입력할 수 있다
 *  - 장비 구분, Total, 클럭·코어, 라이선스 수량 등 엑셀 수식이 하던 계산은 서버가 하고 회색 글자로 보여 준다
 */

let seq = 0;
const newKey = () => `k${++seq}`;
const withKeys = (items) => items.map(it => ({ ...it, _k: newKey() }));
const strip = (items) => items.map(({ _k, ...it }) => it); // eslint-disable-line no-unused-vars
const clone = (v) => JSON.parse(JSON.stringify(v));
// 모델명 → 이름 관리자 이름 조각 (예: DL380 Gen10+ → DL380_Gen10Plus, 엑셀 이름 규칙과 같음)
const us = (s) => String(s || '').trim().replace(/ /g, '_').replace(/\+/g, 'Plus');

const BLOCKS = [
  ['server', '서버'], ['storage', '스토리지'], ['etc', 'ETC (SAN·Rack·KVM)'], ['nw', 'NW (스위치)'], ['license', 'License'],
];
// 서버 부품 (디스크·HBA·NIC·GPU는 서버마다 필요한 만큼 추가·삭제)
const blankPart = {
  disks: () => ({ type: '', size: '', unit: 'TB', qty: '' }),
  hbas: () => ({ model: '', qty: '' }), nics: () => ({ model: '', qty: '' }), gpus: () => ({ model: '', qty: '' }),
};
const BLANK = {
  server: () => ({ block: 'server', kind: '서버', name: '', usage: '', maker: '', model: '', qty: 1, origin: 'new', note: '',
    data: { cpu_qty: 1, mem_qty: 1, disks: [blankPart.disks()], hbas: [], nics: [blankPart.nics()], gpus: [], sw: {} } }),
  storage: () => ({ block: 'storage', kind: '스토리지', name: '', usage: '', maker: '', model: '', qty: 1, origin: 'new', note: '',
    data: { disks: [{ type: '', size: '', unit: 'TB', count: '', ratio: '' }] } }),
  etc: () => ({ block: 'etc', kind: 'SAN', name: '', usage: '', maker: '', model: '', qty: 1, origin: 'new', note: '', data: { spec: '' } }),
  nw: () => ({ block: 'nw', kind: '10G L2 Switch', name: '', usage: '', maker: '', model: '', qty: 1, origin: 'new', note: '', data: { spec: '' } }),
  license: () => ({ block: 'license', kind: 'OS', name: '', usage: '', maker: '', model: '', qty: '', origin: 'auto', note: '',
    data: { version: '', edition: '', basis: '' } }),
};
const SW_SHORT = {
  win_vl: 'Win VL', win_dsp: 'Win DSP', rhel: 'RHEL', vsphere: 'vSphere', vcenter: 'vCenter', roseha_win: 'RoseHA Win',
  rose_mirror: 'Rose Mirror', roseha_linux: 'RoseHA Linux', oracle_ee: 'Oracle EE', oracle_se: 'Oracle SE', mssql: 'MS-SQL',
};
// ETC 유형 → 선택 목록 이름의 가운데 부분 (엑셀 데이터 유효성 검사 수식과 같은 규칙)
const etcGroup = (kind) => (/SAN/i.test(kind) ? '스위치' : /Rack/i.test(kind) ? 'Rack' : /KVM/i.test(kind) ? 'KVM' : '기타');
// NW 제조사 목록: 1G·25G는 기준정보에 따로 있고, 10G는 없으면 스위치 제조사 전체에서 고른다 (추가하면 제조사_10G스위치로)
const nwMakerLists = (kind) => (/25G/i.test(kind) ? ['제조사_25G스위치'] : /(^|[^0-9])1G/i.test(kind) ? ['제조사_1G스위치']
  : ['제조사_10G스위치', '제조사_25G스위치', '제조사_1G스위치']);
// 모델 ↔ 기준 Spec (기준정보 '모델 Spec' 탭). 서버 model_specs.link_key와 같은 열쇠 규칙 (S5248F-ON = S5248F)
const normModel = (v) => { const s = String(v || '').toUpperCase().replace(/[^0-9A-Z]/g, ''); return s.endsWith('ON') && s.length > 4 ? s.slice(0, -2) : s; };
const linkKey = (group, maker, model) => `${group}|${String(maker || '').trim().toUpperCase()}|${normModel(model)}`;
const rowGroup = (it) => (it.block === 'etc' ? etcGroup(it.kind) : '스위치');
// 기존 장비(이미 보유, 구매 안 함) / 신규 장비. License는 서버 줄의 구분으로 보유·구매 수량을 나눠 계산한다
const ORIGIN_LABEL = { new: '신규', existing: '기존', mixed: '변경(증설)' };
const isOld = (it) => it.origin === 'existing';
// 줄 바탕색: 기존 장비는 노란색, 나머지는 한 줄씩 번갈아 옅은 회색 (n = 표 안에서 몇 번째 장비인지)
const rowBg = (it, n) => (isOld(it) ? 'bg-amber-50/60' : n % 2 ? 'bg-slate-100' : '');
// 원본(PPT·엑셀에서 가져온 줄) / 추가(화면에서 '줄 추가'·복사로 넣은 줄)
function SrcTag({ it }) {
  return it.from_source
    ? <span className="block mt-0.5 text-[10px] text-slate-500" title="원본 PPT·엑셀에서 가져온 줄">원본</span>
    : <span className="block mt-0.5 text-[10px] text-blue-600" title="화면에서 추가한 줄">추가</span>;
}
function OriginSel({ v, on }) {
  return (
    <select value={v === 'existing' ? 'existing' : 'new'} onChange={e => on(e.target.value)}
      title="기존 장비: 이미 보유한 장비 (구매·비용에서 빠지고 PPT HW 자원 현황에는 AS-IS 보유 수량으로 들어감)"
      className={`border rounded-md px-1.5 py-1 text-xs font-medium ${v === 'existing' ? 'border-amber-300 bg-amber-100 text-amber-800' : 'border-slate-200 bg-white text-slate-700'}`}>
      <option value="new">신규</option><option value="existing">기존</option>
    </select>
  );
}
// License 줄: 자동(서버 줄의 기존/신규로 보유·구매 수량을 나눔) / 신규(모두 구매) / 기존(모두 보유, 구매 안 함)
function LicenseOriginSel({ v, on }) {
  const val = v === 'existing' || v === 'new' ? v : 'auto';
  return (
    <select value={val} onChange={e => on(e.target.value)}
      title={'자동: 기존 서버분은 보유, 신규 서버분은 구매\n신규: 모두 구매\n기존: 이미 보유 (구매·비용에서 빠짐)'}
      className={`border rounded-md px-1.5 py-1 text-xs font-medium ${val === 'existing' ? 'border-amber-300 bg-amber-100 text-amber-800' : 'border-slate-200 bg-white text-slate-700'}`}>
      <option value="auto">자동</option><option value="new">신규</option><option value="existing">기존</option>
    </select>
  );
}
const ADD = '__add__';
const ADD_THIS = '__add_this__'; // 목록에 없는 지금 값을 그대로 목록에 추가
const SAME = '__same__:'; // 목록에 없는 값을 기존 항목과 같은 것으로 연결 (별칭 저장)
// 느슨한 비교 키: 대소문자·공백·기호 무시, 숫자 뒤 단위(GB·TB·G·EA) 무시 (DDR5_32GB = DDR5_32. 서버 ppt_read.loose와 같은 규칙)
const looseKey = (s) => String(s || '').toUpperCase().replace(/(\d)\s*(GB|TB|G|T|EA)(?![A-Z])/g, '$1')
  .replace(/\+/g, 'PLUS').replace(/[^0-9A-Z가-힣]/g, '');
const bigrams = (s) => { const out = []; for (let i = 0; i < s.length - 1; i += 1) out.push(s.slice(i, i + 2)); return out; };
// 목록에 없는 값과 비슷한 기준정보 값 (점수 높은 순, 최대 n개)
const similar = (value, options, n = 3) => {
  const a = looseKey(value);
  if (!a) return [];
  const ga = bigrams(a);
  return options.map(o => {
    const b = looseKey(o);
    if (!b) return [o, 0];
    if (a === b) return [o, 1];
    if (a.includes(b) || b.includes(a)) return [o, 0.8 * Math.min(a.length, b.length) / Math.max(a.length, b.length) + 0.15];
    const gb = bigrams(b);
    const hit = ga.filter(g => { const i = gb.indexOf(g); if (i < 0) return false; gb.splice(i, 1); return true; }).length;
    return [o, (2 * hit) / (ga.length + bigrams(b).length || 1)];
  }).filter(([, sc]) => sc >= 0.35 || options.length === 1).sort((x, y) => y[1] - x[1]).slice(0, n);
};
// 선택 목록 이름들 → 실제 목록 키, 고를 수 있는 값, 지금 값이 목록에 없는지
const selInfo = (v, names, lists) => {
  const keys = names.map(n => findList(lists, n)).filter(Boolean);
  const options = [...new Set(keys.flatMap(n => lists[n] || []))];
  const value = v == null ? '' : String(v);
  return { keys, options, value, missing: value !== '' && !options.includes(value) };
};
const AUTOSAVE_MS = 1500; // 입력이 이만큼 멈추면 자동 저장
// 이름 관리자 이름은 대소문자를 가리지 않는다 (예: 제조사_HyperVisor = 제조사_Hypervisor)
const findList = (lists, name) => {
  if (lists[name]) return name;
  const low = name.toLowerCase();
  return Object.keys(lists).find(n => n.toLowerCase() === low);
};

const cellCls = 'border border-slate-200 rounded px-1.5 py-1 text-xs outline-none focus:ring-2 focus:ring-blue-400 bg-white';
const btn = 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium border transition-colors disabled:opacity-50';
const btnGhost = `${btn} bg-white border-slate-200 text-slate-600 hover:bg-slate-50`;
const btnPrimary = `${btn} bg-blue-600 border-blue-600 text-white hover:bg-blue-700`;
// PCIe 슬롯 검사 결과 (서버가 계산): ok 들어감 / warn 넘치지만 슬롯 정보가 '확인 필요' / error 넘침(PPT 만들기 막힘) / unknown 슬롯 정보 없음
const SLOT_STYLE = {
  ok: 'bg-emerald-50 text-emerald-700 border-emerald-200', warn: 'bg-amber-50 text-amber-700 border-amber-200',
  error: 'bg-red-50 text-red-700 border-red-200', unknown: 'bg-slate-50 text-slate-500 border-slate-200',
};
const SLOT_SHORT = { ok: '장착 가능', warn: '확인 필요', error: '슬롯 부족', unknown: '정보 없음' };
function SlotBadge({ r }) {
  if (!r) return <span className="text-slate-300">-</span>;
  return (
    <div className={`border rounded px-1.5 py-1 text-[11px] leading-snug w-52 whitespace-normal ${SLOT_STYLE[r.level]}`} title={r.text}>
      <div className="font-bold">{SLOT_SHORT[r.level]}</div>
      {r.place ? (<>
        {r.place.map((p, i) => <div key={i} className="flex justify-between gap-2"><span>{p.part} × {p.qty}</span><b className="whitespace-nowrap">{p.slot}</b></div>)}
        {r.riser && <div className="mt-0.5 pt-0.5 border-t border-current/20">필요 라이저: <b>{r.riser}</b></div>}
        <div className="opacity-75">사용 {r.use}{r.status === 'CHECK' && ' (슬롯 정보 확인 필요)'}</div>
        {r.note && <div className="mt-0.5 font-bold">{r.note}</div>}
      </>) : <div>{r.text}</div>}
    </div>
  );
}
const th = 'px-1.5 py-1.5 text-[11px] font-bold text-slate-500 whitespace-nowrap text-left';
const td = 'px-1 py-1 align-middle';
const tdTop = 'px-1 py-1 align-top';
const rowLine = 'border-b border-slate-300'; // 장비 한 줄마다 구분선 (스토리지는 디스크가 여러 줄이어도 장비 단위로 한 번)
const fmt = (v) => (v === null || v === undefined || v === '' ? '-' : String(v));

// 입력칸·표 조각 (컴포넌트 밖에 두어야 입력할 때 칸이 다시 만들어지지 않아 커서가 유지된다)
function Inp({ v, on, w = 'w-24', ph }) {
  return <input className={`${cellCls} ${w}`} value={v ?? ''} placeholder={ph} onChange={e => on(e.target.value)} />;
}
// 기준정보 목록에서만 고르는 칸. 목록에 없는 값은 '목록에 추가'로 기준정보에 넣은 뒤 고른다
function Sel({ v, on, names, lists, onAdd, onSame, w = 'w-28', needs, addTo, prefer }) {
  if (!names) {
    return <select disabled className={`${cellCls} ${w} text-slate-400`}><option>{needs || '-'}</option></select>;
  }
  const { keys, options, value, missing } = selInfo(v, names, lists);
  const target = addTo || keys[0] || names[0];
  return (
    <select className={`${cellCls} ${w} ${missing ? 'border-amber-400 bg-amber-50 text-amber-800' : ''} ${value ? '' : 'text-slate-400'}`}
      value={value} title={missing ? `기준정보 목록에 없는 값입니다. 목록에서 다시 고르거나 '＋ ${value} 목록에 추가'를 눌러 주세요.` : value}
      onChange={e => (e.target.value === ADD ? onAdd(target, on, missing ? value : '')
        : e.target.value === ADD_THIS ? onAdd(target, on, value)
        : e.target.value.startsWith(SAME) ? onSame(target, value, e.target.value.slice(SAME.length), on) : on(e.target.value))}>
      <option value="">{keys.length ? '선택' : '목록 없음'}</option>
      {missing && <option value={value}>⚠ {value} (목록에 없음)</option>}
      {missing && <option value={ADD_THIS} className="text-blue-600 font-bold">＋ '{value}' 목록에 추가</option>}
      {missing && similar(value, options).map(([o]) => (
        <option key={`same-${o}`} value={SAME + o} className="text-emerald-700">＝ '{o}'와 같은 항목 (다음부터 자동)</option>
      ))}
      {prefer && options.includes(prefer) && <option key="__prefer" value={prefer} className="text-teal-700 font-bold" title="모델 기준 Spec">★ {prefer}</option>}
      {options.filter(o => o !== prefer).map(o => <option key={o} value={o} className="text-slate-800">{o}</option>)}
      <option value={ADD} className="text-blue-600">＋ 목록에 추가…</option>
    </select>
  );
}
function AddModal({ req, onClose, onDone }) {
  const [value, setValue] = useState(req.value || '');
  const [clock, setClock] = useState('');
  const [cores, setCores] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const isCpu = req.name.startsWith('List_');
  const submit = (e) => {
    e.preventDefault();
    setBusy(true); setErr('');
    apiJson('/api/reviews/master/lists/add/', jsonBody('POST', { name: req.name, value, clock, cores }))
      .then(l => onDone(l, value.trim()))
      .catch(er => { setErr(er.message); setBusy(false); });
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/30 flex items-center justify-center p-4" onClick={onClose}>
      <form onSubmit={submit} onClick={e => e.stopPropagation()} className="bg-white rounded-2xl shadow-xl p-5 w-full max-w-md space-y-3">
        <div className="text-base font-bold text-slate-800">기준정보 목록에 추가</div>
        <div className="text-xs text-slate-500">목록 <span className="font-medium text-slate-700" title={req.name}>{req.label || req.name}</span>에 값을 더하고 이 칸에 넣습니다. 변경 이력이 남고, 다른 심의건에서도 이 값을 고를 수 있습니다.</div>
        <label className="block text-sm text-slate-600">추가할 값
          <input autoFocus={!req.value} className={`${cellCls} w-full text-sm py-2`} value={value} onChange={e => setValue(e.target.value)} placeholder="철자를 한 번 더 확인해 주세요" /></label>
        {isCpu && (
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-sm text-slate-600">클럭 (GHz)<input className={`${cellCls} w-full text-sm py-2`} value={clock} onChange={e => setClock(e.target.value)} placeholder="예: 2.3" /></label>
            <label className="block text-sm text-slate-600">코어 수<input className={`${cellCls} w-full text-sm py-2`} value={cores} onChange={e => setCores(e.target.value)} placeholder="예: 16" /></label>
          </div>
        )}
        {err && <div className="text-xs text-red-600">{err}</div>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className={btnGhost}>취소</button>
          <button autoFocus={!!req.value} disabled={busy || !value.trim()} className={btnPrimary}>{busy ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />} 추가하고 고르기</button>
        </div>
      </form>
    </div>
  );
}
// PPT·엑셀에서 불러온 값 중 기준정보 목록에 없는 것 정리: 줄마다 '새로 추가' / '기존 항목과 같음(별칭)' / '건너뜀'
function AddAllModal({ missing, onClose, onDone }) {
  const [rows, setRows] = useState(() => missing.map(m => {
    const best = m.cands[0];
    return { ...m, act: best && best[1] >= 0.8 ? SAME + best[0] : 'add', clock: '', cores: '' };
  }));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const set = (i, f, v) => setRows(prev => prev.map((r, j) => (j === i ? { ...r, [f]: v } : r)));
  const adds = rows.filter(r => r.act === 'add');
  const sames = rows.filter(r => r.act.startsWith(SAME));
  const submit = (e) => {
    e.preventDefault();
    setBusy(true); setErr('');
    // 차례로 보낸다 (SQLite는 쓰기 두 개가 겹치면 잠김)
    let added = [];
    (adds.length ? apiJson('/api/reviews/master/lists/add-many/', jsonBody('POST', {
      items: adds.map(r => ({ name: r.name, value: r.value, clock: r.clock, cores: r.cores })) })).then(d => { added = d.lists; }) : Promise.resolve())
      .then(() => (sames.length ? apiJson('/api/reviews/master/aliases/', jsonBody('POST', {
        items: sames.map(r => ({ list_name: r.name, alias: r.value, value: r.act.slice(SAME.length) })) })) : null))
      .then(() => onDone(added, adds.length, sames.map(r => ({ name: r.name, from: r.value, to: r.act.slice(SAME.length) }))))
      .catch(er => { setErr(er.message); setBusy(false); });
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/30 flex items-center justify-center p-4" onClick={onClose}>
      <form onSubmit={submit} onClick={e => e.stopPropagation()} className="bg-white rounded-2xl shadow-xl p-5 w-full max-w-3xl space-y-3">
        <div className="text-base font-bold text-slate-800">목록에 없는 값 정리</div>
        <div className="text-xs text-slate-500">글자만 다르고 같은 품목이면 <b className="text-emerald-700">＝ 기존 항목</b>을 고르세요. 표의 값이 기존 항목으로 바뀌고,
          별칭으로 저장돼 다음 PPT부터는 자동으로 맞춰 들어갑니다. 정말 새 품목이면 <b className="text-blue-700">새로 추가</b>.
          모두 변경 이력이 남습니다.</div>
        <div className="max-h-[55vh] overflow-y-auto border border-slate-200 rounded-lg">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 sticky top-0"><tr>
              <th className={th}>PPT 값</th><th className={th}>기준정보 목록</th><th className={th}>처리</th>
            </tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={`${r.name}|${r.value}`} className="border-t border-slate-100 align-top">
                  <td className={`${td} font-medium text-slate-800`}>{r.value}</td>
                  <td className={`${td} text-slate-600`} title={r.name}>{r.label || r.name}</td>
                  <td className={td}>
                    <select className={`${cellCls} w-72 ${r.act.startsWith(SAME) ? 'text-emerald-700' : r.act === 'add' ? 'text-blue-700' : 'text-slate-400'}`}
                      value={r.act} onChange={e => set(i, 'act', e.target.value)}>
                      {r.cands.map(([o]) => <option key={o} value={SAME + o}>＝ '{o}'와 같은 항목</option>)}
                      {r.others.length > 0 && (
                        <optgroup label="다른 목록 값과 같음">
                          {r.others.map(o => <option key={o} value={SAME + o}>＝ {o}</option>)}
                        </optgroup>
                      )}
                      <option value="add">＋ 새로 추가</option>
                      <option value="skip">건너뜀 (그대로 둠)</option>
                    </select>
                    {r.name.startsWith('List_') && r.act === 'add' && (
                      <div className="flex gap-1 mt-1">
                        <input className={`${cellCls} w-20`} value={r.clock} onChange={e => set(i, 'clock', e.target.value)} placeholder="클럭 GHz" />
                        <input className={`${cellCls} w-16`} value={r.cores} onChange={e => set(i, 'cores', e.target.value)} placeholder="코어 수" />
                        <span className="text-[10px] text-slate-400 self-center">새 CPU면 입력</span>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="text-[11px] text-slate-400">CIS 코드가 없는 품목('CIS 확인')은 기준정보 메뉴 › CIS 코드 관리 맨 위 '품목 없음' 줄에서 따로 추가합니다.</div>
        {err && <div className="text-xs text-red-600">{err}</div>}
        <div className="flex justify-end gap-2">
          <button type="button" onClick={onClose} className={btnGhost}>취소</button>
          <button disabled={busy || !(adds.length + sames.length)} className={btnPrimary}>
            {busy ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />}
            {[sames.length && `${sames.length}개 연결`, adds.length && `${adds.length}개 추가`].filter(Boolean).join(' · ') || '적용'}</button>
        </div>
      </form>
    </div>
  );
}
// 줄마다 기준정보 목록에서 고르는 칸들 {v 값, names 목록 이름들, path 칸 위치} (아래 표의 sel(...) 호출과 같은 규칙)
function listFields(it) {
  const d = it.data || {};
  const f = (v, names, ...path) => ({ v, names, path });
  const parts = (key, field, names) => (Array.isArray(d[key]) ? d[key] : []).map((p, i) => f(p[field], names, 'data', key, i, field));
  if (it.block === 'server') {
    return [
      f(it.maker, ['제조사_서버'], 'maker'), f(it.model, it.maker ? [`서버모델_${it.maker}`] : null, 'model'), f(d.os, ['OS'], 'data', 'os'),
      f(d.cpu, it.model ? [`List_${us(it.model)}`] : null, 'data', 'cpu'), f(d.mem, ['MEMORY'], 'data', 'mem'),
      ...parts('hbas', 'model', ['HBA']), ...parts('nics', 'model', ['NIC']),
      ...parts('gpus', 'model', it.model ? [`GPU_${us(it.model)}`] : null),
    ];
  }
  if (it.block === 'storage') {
    return [f(it.maker, ['제조사_스토리지'], 'maker'), f(it.model, it.maker ? [`스토리지모델_${it.maker}`] : null, 'model'),
    ];   // 디스크 종류는 4가지 고정이라 목록에 추가하지 않음 (2026-12-22)
  }
  if (it.block === 'etc' || it.block === 'nw') {
    const group = it.block === 'etc' ? etcGroup(it.kind) : '스위치';
    const makerLists = it.block === 'etc' ? (it.kind ? [`제조사_${it.kind}`] : null) : nwMakerLists(it.kind);
    return [f(it.maker, makerLists, 'maker'), f(it.model, it.maker ? [`모델_${group}_${it.maker}`] : null, 'model'),
      f(d.spec, it.maker ? [`Spec_${group}_${it.maker}`] : null, 'data', 'spec')];
  }
  if (it.block === 'license') {
    return [f(it.maker, it.kind ? [`제조사_${it.kind}`] : null, 'maker'), f(it.model, it.maker ? [`SW_${it.maker}`] : null, 'model'),
      f(d.version, it.model ? [`${us(it.model)}_ver`] : null, 'data', 'version'),
      f(d.edition, it.model ? [`${us(it.model)}_Edition`] : null, 'data', 'edition')];
  }
  return [];
}
// 목록에 없는 칸이 들어갈 목록 이름 (Sel의 target과 같은 규칙. addTo를 쓰는 칸은 없음)
const targetOf = (names, lists) => { const k = names.map(n => findList(lists, n)).find(Boolean); return k || names[0]; };
function collectMissing(items, lists, labels) {
  if (!Object.keys(lists).length) return [];
  const out = new Map();
  items.forEach(it => listFields(it).forEach(({ v, names }) => {
    if (!names) return;
    const info = selInfo(v, names, lists);
    if (!info.missing) return;
    const name = targetOf(names, lists);
    const key = `${name}\u0000${info.value}`;
    if (!out.has(key)) {
      const cands = similar(info.value, info.options);
      out.set(key, { name, label: labels[name], value: info.value, cands,
        others: info.options.filter(o => !cands.some(([c]) => c === o)) });
    }
  }));
  return [...out.values()];
}
const setPath = (obj, [k, ...rest], value) => {
  if (!rest.length) return Array.isArray(obj) ? obj.map((x, i) => (i === k ? value : x)) : { ...obj, [k]: value };
  const cur = obj?.[k] ?? (typeof rest[0] === 'number' ? [] : {});
  return Array.isArray(obj) ? obj.map((x, i) => (i === k ? setPath(cur, rest, value) : x)) : { ...obj, [k]: setPath(cur, rest, value) };
};
// 같은 목록에서 from 값을 쓰는 칸을 모두 to로 바꾼다 ('기존 항목과 같음')
function replaceValues(items, lists, changes) {
  return items.map(it => listFields(it).reduce((acc, { v, names, path }) => {
    if (!names) return acc;
    const ch = changes.find(c => c.from === String(v ?? '') && c.name === targetOf(names, lists));
    return ch ? setPath(acc, path, ch.to) : acc;
  }, it));
}
// 서버 한 줄 안의 부품 목록 (줄마다 삭제, 아래 '＋'로 추가)
// grow: 기존 서버면 부품마다 '기존/증설' (증설 부품은 PPT·엑셀에 빨간 글씨, 비용 내역엔 증설 부품만, 2026-12-09)
// keep: 목록이 비어도 빈 입력 줄 하나를 보여 준다 (Disk·NIC). 빈 부품은 저장할 때 빠지므로
//       다시 열면 입력칸이 사라지던 문제 (2026-12-16)
function PartList({ parts, onChange, blank, label, children, grow, keep }) {
  const saved = Array.isArray(parts) ? parts : [];
  const placeholder = keep && saved.length === 0;
  const list = placeholder ? [blank()] : saved;
  const set = (i) => (f, v) => onChange(list.map((p, j) => (j === i ? { ...p, [f]: v } : p)));
  return (
    <div className="flex flex-col gap-1">
      {list.map((p, i) => (
        <div key={i} className={`flex items-center gap-1 ${grow && p.add ? 'text-red-600' : ''}`}>
          {grow && <AddSel v={p.add} on={v => set(i)('add', v)} />}
          {children(p, set(i))}
          {placeholder ? <span className="w-[16px]" /> : (
            <button title={`${label} 빼기`} onClick={() => onChange(list.filter((_, j) => j !== i))}
              className="p-0.5 text-slate-300 hover:text-red-600"><X size={12} /></button>)}
        </div>
      ))}
      <button onClick={() => onChange([...list, blank()])}
        className="text-[11px] text-blue-600 hover:text-blue-800 text-left whitespace-nowrap">＋ {label} 추가</button>
    </div>
  );
}
function AddSel({ v, on }) {
  return (
    <select title="기존 장비에 이번에 더하는 부품이면 '증설'" value={v ? 'add' : 'old'} onChange={e => on(e.target.value === 'add')}
      className={`${cellCls} w-14 ${v ? 'border-red-300 bg-red-50 text-red-600 font-bold' : ''}`}>
      <option value="old">기존</option><option value="add">증설</option></select>
  );
}
function Auto({ children, title }) {
  return <span title={title} className="text-xs text-slate-500 whitespace-nowrap">{children}</span>;
}
function Code({ v }) {
  return v === '확인필요'
    ? <span title="CIS 코드 관리에 이 품목이 없습니다. 기준정보 메뉴 › CIS 코드 관리 맨 위 '품목 없음' 줄에서 추가해 주세요." className="text-[10px] text-amber-600 flex items-center gap-0.5 whitespace-nowrap"><AlertTriangle size={10} />CIS 확인</span> : null;
}
// 디스크 종류는 4가지로 고정 (2026-12-22). 위에서부터 먼저 맞는 것: M.2·BOSS → NVMe·U.2·U.3 → SSD → HDD·NL-SAS
const DISK_TYPES = ['M.2', 'NVMe', 'SSD', 'HDD'];
const DISK_HINT = '견적서 상세 품목줄을 보고 위에서부터 먼저 맞는 것을 고릅니다. M.2·BOSS → M.2 / NVMe·U.2·U.3 → NVMe / 그 밖의 SSD → SSD / HDD·NL-SAS → HDD';
function DiskSel({ v, on }) {
  const value = v == null ? '' : String(v);
  const hit = DISK_TYPES.find(t => t.toUpperCase() === value.toUpperCase());   // 예전 'NVME' = 'NVMe'
  const old = value !== '' && !hit;
  return (
    <select aria-label="디스크 종류" value={hit || value} onChange={e => on(e.target.value)} title={old ? `예전 표기입니다. ${DISK_HINT}` : DISK_HINT}
      className={`${cellCls} w-24 ${old ? 'border-amber-400 bg-amber-50 text-amber-800' : ''} ${value ? '' : 'text-slate-400'}`}>
      <option value="">선택</option>
      {old && <option value={value}>{value} (예전 표기)</option>}
      {DISK_TYPES.map(t => <option key={t} value={t}>{t}</option>)}
    </select>
  );
}
// 서버 계산 결과는 빈 디스크 줄을 뺀 순서
const filledDisks = (disks) => (Array.isArray(disks) ? disks : []).filter(p => [p.type, p.size, p.qty].some(v => String(v ?? '').trim() !== ''));
// 디스크 CIS 코드와 확인 상태. 못 찾으면 용량이 같은 등록 품목을 보여 주고, 고르면 이 종류의 품목으로 등록해 다음부터 자동으로 쓴다
function DiskCis({ r, onLink }) {
  if (!r || r.code === undefined || (!r.code && r.state === null && !(r.cands || []).length)) return null;
  if (r.code && r.code !== '확인필요') {
    return (
      <span className="text-[10px] whitespace-nowrap flex items-center gap-1"><span className="font-mono text-slate-500">{r.code}</span>
        {r.state === 'ok' ? <span className="text-emerald-700">확정</span>
          : r.state === 'suspect' ? <span className="text-red-600 font-bold" title="CIS 코드 관리에서 '오류 의심'으로 표시한 코드입니다.">오류 의심</span>
            : <span className="text-amber-700" title="고객사에 확인되지 않은 코드입니다. CIS 코드 관리에서 확인 상태를 '확정'으로 바꿀 수 있습니다.">확인 안 됨</span>}</span>
    );
  }
  return (
    <div className="flex flex-col gap-0.5">
      {r.code === '확인필요' ? <Code v={r.code} /> : <span className="text-[10px] text-amber-600">CIS 코드 비어 있음</span>}
      {(r.cands || []).map(p => (
        <span key={p.id} className="text-[10px] text-slate-500 whitespace-nowrap">같은 용량: {p.name}{p.vendor && ` ${p.vendor}`}{' '}
          {p.cis_code ? <button type="button" onClick={() => onLink(p)} className="text-blue-600 hover:underline"
            title="이 코드를 지금 고른 종류의 품목으로 등록합니다. 다른 제품일 수 있으니 확인하고 눌러 주세요.">{p.cis_code} 연결</button>
            : '(코드 없음)'}</span>))}
    </div>
  );
}
// 줄 맨 앞 끌기 손잡이 (점 6개). 같은 표 안에서 끌어 놓아 순서를 바꾼다
function GripCell({ drag }) {
  return (
    <td className={`${td} w-5 pr-0`}>
      {drag && (
        <span title="끌어서 순서 바꾸기" draggable onDragStart={drag.onDragStart} onDragEnd={drag.onDragEnd}
          className="inline-flex p-1 text-slate-400 hover:text-slate-700 cursor-grab active:cursor-grabbing align-middle"><GripVertical size={14} /></span>
      )}
    </td>
  );
}
function RowTools({ onMove, onCopy, onRemove }) {
  return (
    <td className={`${td} whitespace-nowrap`}>
      <button title="위로" onClick={() => onMove(-1)} className="p-1 text-slate-400 hover:text-slate-700"><ArrowUp size={13} /></button>
      <button title="아래로" onClick={() => onMove(1)} className="p-1 text-slate-400 hover:text-slate-700"><ArrowDown size={13} /></button>
      <button title="복사" onClick={onCopy} className="p-1 text-slate-400 hover:text-blue-600"><Copy size={13} /></button>
      <button title="삭제" onClick={onRemove} className="p-1 text-slate-400 hover:text-red-600"><Trash2 size={13} /></button>
    </td>
  );
}
// 과제(PJT)가 2개 이상인 심의건: 줄 맨 앞 칸 (고르기 체크 + 과제 선택). 모든 줄은 과제 하나에 속한다
function ProjectCell({ it, projects, checked, onCheck, onPick }) {
  const i = projects.findIndex(p => p.id === it.project);
  return (
    <td className={`${td} whitespace-nowrap`}>
      <span className="inline-flex items-center gap-1">
        <input type="checkbox" checked={checked} onChange={e => onCheck(e.target.checked)} aria-label="이 줄 고르기" />
        <select value={it.project ?? ''} onChange={e => onPick(Number(e.target.value))} title="이 줄이 속한 과제"
          className={`border rounded-md px-1 py-1 text-[11px] font-medium max-w-28 ${projectColor(i)}`}>
          {projects.map((p, j) => <option key={p.id} value={p.id}>{j + 1}. {p.name}</option>)}
        </select>
      </span>
    </td>
  );
}
function ProjectHead({ rows, picked, onPick }) {
  const all = rows.length > 0 && rows.every(it => picked.has(it._k));
  return (
    <th className={th}>
      <span className="inline-flex items-center gap-1">
        <input type="checkbox" checked={all} disabled={!rows.length} aria-label="이 표의 보이는 줄 모두 고르기"
          onChange={e => onPick(rows.map(it => it._k), e.target.checked)} /> 과제
      </span>
    </th>
  );
}
// 과제 고르기 막대: 과제별로 보기, 고른 줄을 과제로 옮기기
function ProjectBar({ projects, items, filter, setFilter, picked, clearPicked, onMove }) {
  const [chosen, setTarget] = useState(projects[0]?.id);
  const target = projects.some(p => p.id === chosen) ? chosen : projects[0]?.id;   // 고른 과제가 빠지면 첫 과제
  const count = (id) => items.filter(it => it.project === id).length;
  const chip = (active) => `px-2.5 py-1 rounded-md border text-xs font-medium ${active ? 'ring-2 ring-offset-1 ring-slate-400' : ''}`;
  return (
    <div className="border border-slate-200 rounded-xl p-3 bg-slate-50/60 flex flex-wrap items-center gap-2">
      <span className="text-sm font-bold text-slate-700 mr-1">과제별 보기</span>
      <button onClick={() => setFilter('ALL')} className={`${chip(filter === 'ALL')} bg-white text-slate-600 border-slate-200`}>전체 {items.length}</button>
      {projects.map((p, i) => (
        <button key={p.id} onClick={() => setFilter(p.id)} className={`${chip(filter === p.id)} ${projectColor(i)}`}>
          {i + 1}. {p.name} {count(p.id)}</button>
      ))}
      <div className="ml-auto flex items-center gap-2">
        <span className="text-xs text-slate-500">{picked.size}줄 고름</span>
        <select value={target ?? ''} onChange={e => setTarget(Number(e.target.value))} className={`${cellCls} text-sm py-1.5`}>
          {projects.map((p, i) => <option key={p.id} value={p.id}>{i + 1}. {p.name}(으)로</option>)}
        </select>
        <button onClick={() => onMove(target)} disabled={!picked.size} className={btnPrimary}>고른 줄 옮기기</button>
        {picked.size > 0 && <button onClick={clearPicked} className="text-xs text-slate-400 hover:text-slate-600 underline">고르기 해제</button>}
      </div>
    </div>
  );
}
function Section({ label, count, onAdd, children }) {
  return (
    <div className="border border-slate-200 rounded-xl overflow-hidden">
      <div className="flex items-center justify-between px-3 py-2 bg-slate-50 border-b border-slate-200">
        <div className="text-sm font-bold text-slate-700">{label} <span className="text-slate-400 font-normal">{count}줄</span></div>
        <button onClick={onAdd} className={`${btnGhost} py-1`}><Plus size={13} /> 줄 추가</button>
      </div>
      <div className="overflow-x-auto">{children}</div>
    </div>
  );
}

// SW 수량 산정 빈 칸의 자동 값 (입력칸 회색 글자)
const autoPh = (v) => (v == null || v === '' ? '' : String(v));

const SpecEditor = forwardRef(function SpecEditor({ c, showToast, onCaseChanged, initialWarnings }, ref) {
  const [items, setItems] = useState(null);
  const [calc, setCalc] = useState({ rows: [], sw_total: {} });
  const [meta, setMeta] = useState({ sw_products: [], license_basis: {}, kinds: { etc: [], nw: [], license: [] } });
  const [lists, setLists] = useState({});
  const [labels, setLabels] = useState({}); // 이름 관리자 이름 → 화면 이름
  const [modelSpecs, setModelSpecs] = useState({}); // 모델 열쇠 → { spec, status } (NW·ETC 모델을 고르면 Spec 자동 채움)
  const [dirty, setDirty] = useState(false);
  const [busy, setBusy] = useState('');
  const [warnings, setWarnings] = useState(initialWarnings || []);
  const [addReq, setAddReq] = useState(null); // { name, on, value }
  const [addAll, setAddAll] = useState(false);

  const calcTimer = useRef(null);
  const fileRef = useRef(null);
  // 자동 저장: 바꿀 때마다 version +1, 저장이 끝나면 그 version을 savedVersion으로 기록
  const itemsRef = useRef(null);
  const versionRef = useRef(0);
  const savedVersionRef = useRef(0);
  const savingRef = useRef(null);
  const autoTimer = useRef(null);
  const mountedRef = useRef(true);
  const [saveState, setSaveState] = useState({ status: 'idle', at: null, error: '' });
  useEffect(() => { itemsRef.current = items; }, [items]);
  const [loadErr, setLoadErr] = useState('');
  // 과제(PJT): 2개 이상이면 줄마다 과제를 고른다. filter = 'ALL' 또는 과제 id, picked = 고른 줄(_k)
  const projects = useMemo(() => c.projects || [], [c.projects]);
  const multi = projects.length >= 2;
  const projectKey = projects.map(p => p.id).join(',');
  const [filter, setFilter] = useState('ALL');
  const [picked, setPicked] = useState(() => new Set());
  // 과제를 더하거나 빼면(심의건 수정) 서버가 줄을 이미 옮겨 두었으므로 화면도 같은 규칙으로 맞춘다 (저장하지 않음)
  const [seenProjects, setSeenProjects] = useState(projectKey);
  if (seenProjects !== projectKey) {
    setSeenProjects(projectKey);
    const ids = projects.map(p => p.id);
    setItems(prev => prev && prev.map(it => {
      const want = ids.length >= 2 ? (ids.includes(it.project) ? it.project : ids[0]) : null;
      return want === (it.project ?? null) ? it : { ...it, project: want };
    }));
    setFilter(f => (ids.includes(f) ? f : 'ALL'));
    setPicked(new Set());
  }

  useEffect(() => {
    apiJson(`/api/reviews/${c.id}/items/`).then(d => {
      setItems(withKeys(d.items)); setCalc(d.calc); setMeta({ sw_products: d.sw_products, license_basis: d.license_basis || {}, kinds: d.kinds });
    }).catch(err => { setLoadErr(err.message); showToast(err.message, 'error'); });
    apiJson('/api/reviews/master/').then(d => {
      setLists(Object.fromEntries(d.lists.map(l => [l.name, l.values]))); setLabels(Object.fromEntries(d.lists.map(l => [l.name, l.label])));
      setModelSpecs(Object.fromEntries((d.model_specs || []).map(m => [m.key, m])));
    })
      .catch(() => {});
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [c.id]);

  // 입력이 멈추면 서버에서 계산값만 다시 받아 온다 (저장하지 않음)
  const recalc = (next) => {
    clearTimeout(calcTimer.current);
    calcTimer.current = setTimeout(() => {
      apiJson(`/api/reviews/${c.id}/items/calc/`, jsonBody('POST', { items: strip(next) }))
        .then(d => setCalc(d.calc)).catch(() => { /* 입력 중 잘못된 값은 저장할 때 알려 줌 */ });
    }, 400);
  };
  useEffect(() => () => clearTimeout(calcTimer.current), []);

  const update = (fn) => setItems(prev => {
    const next = fn(prev);
    versionRef.current += 1;
    setDirty(true);
    recalc(next);
    clearTimeout(autoTimer.current);
    autoTimer.current = setTimeout(() => { persist().catch(() => {}); }, AUTOSAVE_MS);
    return next;
  });
  const setField = (k, field, value) => update(prev => prev.map(it => (it._k === k ? { ...it, [field]: value } : it)));
  const setData = (k, field, value) => update(prev => prev.map(it => (it._k === k ? { ...it, data: { ...it.data, [field]: value } } : it)));
  // NW·ETC 모델 고르기: Spec이 비었거나 이전 모델의 기준 Spec 그대로면 새 모델의 기준 Spec으로 바꾼다 (직접 고른 Spec은 그대로)
  const setNwModel = (k, value) => update(prev => prev.map(it => {
    if (it._k !== k) return it;
    const group = rowGroup(it);
    const cur = (it.data || {}).spec || '';
    const before = modelSpecs[linkKey(group, it.maker, it.model)];
    const after = modelSpecs[linkKey(group, it.maker, value)];
    const auto = !cur || (before && cur === before.spec);
    if (!auto) return { ...it, model: value };
    return { ...it, model: value, data: { ...it.data, spec: after ? after.spec : (cur && before ? '' : cur) } };
  }));
  const setSw = (k, key, value) => update(prev => prev.map(it => (it._k === k ? { ...it, data: { ...it.data, sw: { ...(it.data.sw || {}), [key]: value } } } : it)));
  const setDisk = (k, i, field, value) => update(prev => prev.map(it => {
    if (it._k !== k) return it;
    const disks = it.data.disks.map((d, j) => (j === i ? { ...d, [field]: value } : d));
    return { ...it, data: { ...it.data, disks } };
  }));
  const addDisk = (k) => update(prev => prev.map(it => (it._k === k
    ? { ...it, data: { ...it.data, disks: [...it.data.disks, { type: '', size: '', unit: 'TB', count: '', ratio: '' }] } } : it)));
  const removeDisk = (k, i) => update(prev => prev.map(it => (it._k === k
    ? { ...it, data: { ...it.data, disks: it.data.disks.filter((_, j) => j !== i) } } : it)));
  const add = (block) => update(prev => {
    const last = prev.map(it => it.block).lastIndexOf(block);
    const at = last >= 0 ? last + 1 : prev.filter(it => BLOCKS.findIndex(b => b[0] === it.block) <= BLOCKS.findIndex(b => b[0] === block)).length;
    return [...prev.slice(0, at), { ...BLANK[block](), project: defaultProject(), _k: newKey() }, ...prev.slice(at)];
  });
  const duplicate = (k) => update(prev => {
    const i = prev.findIndex(it => it._k === k);
    const copy = { ...clone(strip([prev[i]])[0]), id: null, from_source: false, _k: newKey() };
    return [...prev.slice(0, i + 1), copy, ...prev.slice(i + 1)];
  });
  const remove = (k) => update(prev => prev.filter(it => it._k !== k));
  // 새 줄의 과제: 과제별 보기 중이면 그 과제, 아니면 첫 과제 (과제가 하나면 없음)
  const defaultProject = () => (multi ? (filter !== 'ALL' ? filter : projects[0].id) : null);
  const pickRows = (keys, on) => setPicked(prev => {
    const next = new Set(prev);
    keys.forEach(k => (on ? next.add(k) : next.delete(k)));
    return next;
  });
  const moveToProject = (id) => {
    const keys = picked;
    update(prev => prev.map(it => (keys.has(it._k) ? { ...it, project: id } : it)));
    const name = projects.find(p => p.id === id)?.name;
    showToast(`${keys.size}줄을 '${name}'(으)로 옮겼습니다.`);
    setPicked(new Set());
  };
  // 서버 OS·SW 수량 산정으로 필요한 라이선스 줄을 License 표 끝에 더한다
  const addLicenses = (rows) => update(prev => [...prev, ...rows.map(r => ({ ...clone(r), project: multi ? (r.project ?? defaultProject()) : null, _k: newKey() }))]);
  // License 줄: 제품·에디션을 고르면 수량 기준을 그 제품 것으로 맞춘다
  const basisOf = (model, edition) => {
    const keys = meta.license_basis?.[model] || [];
    const ed = String(edition || '').toUpperCase();
    return keys.find(x => (ed === 'LINUX' && x.endsWith('linux')) || (ed === 'WINDOWS' && x.endsWith('win'))
      || (ed === 'ENTERPRISE' && x.endsWith('_ee')) || (ed === 'STANDARD' && x.endsWith('_se'))) || keys[0] || '';
  };
  const setLicense = (k, field, value) => update(prev => prev.map(it => {
    if (it._k !== k) return it;
    const next = field === 'model' ? { ...it, model: value } : { ...it, data: { ...it.data, [field]: value } };
    const keys = meta.license_basis?.[next.model];
    if (keys) next.data = { ...next.data, basis: basisOf(next.model, next.data.edition) };
    return next;
  }));
  const move = (k, dir) => update(prev => {
    const i = prev.findIndex(it => it._k === k);
    let j = i + dir;
    while (j >= 0 && j < prev.length && prev[j].block !== prev[i].block) j += dir;
    if (j < 0 || j >= prev.length) return prev;
    const next = [...prev];
    [next[i], next[j]] = [next[j], next[i]];
    return next;
  });
  // 끌어서 놓기: k 줄을 target 줄 앞(또는 뒤)으로. 같은 표(block) 안에서만
  const moveTo = (k, target, after) => update(prev => {
    const from = prev.find(it => it._k === k), to = prev.find(it => it._k === target);
    if (!from || !to || k === target || from.block !== to.block) return prev;
    const rest = prev.filter(it => it._k !== k);
    const at = rest.findIndex(it => it._k === target) + (after ? 1 : 0);
    return [...rest.slice(0, at), from, ...rest.slice(at)];
  });
  const dragRef = useRef(null);            // 끌고 있는 줄 { k, block }
  const [dropAt, setDropAt] = useState(null); // 놓을 자리 표시 { k, after }
  const dragOf = (it) => ({
    onDragStart: (e) => {
      dragRef.current = { k: it._k, block: it.block };
      e.dataTransfer.effectAllowed = 'move';
      e.dataTransfer.setData('text/plain', String(it._k));
      const tr = e.currentTarget.closest('tr');
      if (tr) e.dataTransfer.setDragImage(tr, 20, 20);
    },
    onDragEnd: () => { dragRef.current = null; setDropAt(null); },
  });
  // 줄(tr)에 붙이는 놓기 처리. 스토리지처럼 한 장비가 여러 줄이면 first/last로 위·아래 판단
  const dropOf = (it, first = true, last = true) => ({
    onDragOver: (e) => {
      const src = dragRef.current;
      if (!src || src.block !== it.block) return;
      e.preventDefault();
      e.dataTransfer.dropEffect = 'move';
      const r = e.currentTarget.getBoundingClientRect();
      const after = !first || (last && e.clientY > r.top + r.height / 2);
      if (dropAt?.k !== it._k || dropAt?.after !== after) setDropAt({ k: it._k, after, src: src.k });
    },
    onDrop: (e) => {
      const src = dragRef.current;
      if (!src || src.block !== it.block) return;
      e.preventDefault();
      if (dropAt) moveTo(src.k, it._k, dropAt.after);
      dragRef.current = null; setDropAt(null);
    },
  });
  // 놓을 자리 파란 선 (스토리지 여러 줄이면 첫 줄 위 / 마지막 줄 아래에만)
  const dropLine = (it, first = true, last = true) => {
    if (!dropAt || dropAt.k !== it._k || dropAt.src === it._k) return '';
    if (!dropAt.after && first) return 'shadow-[inset_0_2px_0_0_#3b82f6]';
    if (dropAt.after && last) return 'shadow-[inset_0_-2px_0_0_#3b82f6]';
    return '';
  };

  // 지금 화면 내용을 저장한다. 저장 중이면 끝난 뒤 이어서 저장 (같은 줄이 두 번 만들어지지 않게)
  const persist = () => {
    if (savingRef.current) return savingRef.current.then(() => persist());
    const snapshot = itemsRef.current, ver = versionRef.current;
    if (!snapshot || ver === savedVersionRef.current) return Promise.resolve(null);
    if (mountedRef.current) setSaveState(s => ({ ...s, status: 'saving' }));
    const p = apiJson(`/api/reviews/${c.id}/items/`, jsonBody('PUT', { items: strip(snapshot) }))
      .then(d => {
        savedVersionRef.current = ver;
        if (!mountedRef.current) return d;
        // 새 줄에 서버가 준 id를 붙인다. 입력 중인 칸은 그대로 두어 커서가 튀지 않게 함
        const sameShape = d.items.length === snapshot.length && d.items.every((it, i) => it.block === snapshot[i].block);
        if (sameShape) {
          const ids = Object.fromEntries(snapshot.map((it, i) => [it._k, d.items[i].id]));
          setItems(prev => prev.map(it => (ids[it._k] && it.id !== ids[it._k] ? { ...it, id: ids[it._k] } : it)));
        } else if (versionRef.current === ver) {
          setItems(withKeys(d.items));
        }
        if (versionRef.current === ver) { setDirty(false); setCalc(d.calc); }
        setSaveState({ status: 'saved', at: new Date(), error: '' });
        onCaseChanged(d.case);
        return d;
      })
      .catch(err => {
        if (mountedRef.current) setSaveState({ status: 'error', at: null, error: err.message });
        throw err;
      })
      .finally(() => { savingRef.current = null; });
    savingRef.current = p.catch(() => {});
    return p;
  };
  const save = () => {
    clearTimeout(autoTimer.current);
    setBusy('save');
    return persist().finally(() => setBusy(''));
  };
  useImperativeHandle(ref, () => ({ save, isDirty: () => versionRef.current !== savedVersionRef.current }));

  // 다른 심의건·메뉴로 나가면(화면이 닫히면) 저장하지 않은 내용을 바로 저장
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      clearTimeout(autoTimer.current);
      if (versionRef.current !== savedVersionRef.current) persist().catch(() => {});
    };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // 저장 전에 브라우저를 닫거나 새로고침하면 경고
  useEffect(() => {
    if (!dirty) return undefined;
    const warn = (e) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  // PPT와 엑셀을 함께 고르면 둘을 합쳐 읽는다 (2026-12-16): PPT = CPU·메모리 표기·License·NW 유형, 엑셀 = NIC·HBA·코어·VM 수·스토리지 가용률
  const importExcel = (picked) => {
    const files = Array.isArray(picked) ? picked : picked ? [picked] : [];
    const ppt = files.find(f => /\.pptx$/i.test(f.name));
    const xl = files.find(f => !/\.pptx$/i.test(f.name));
    if (files.length > 2 || (files.length === 2 && !(ppt && xl))) { showToast('PPT 1개와 엑셀 1개를 함께 고르거나, 파일 하나만 골라 주세요.', 'error'); return; }
    const file = ppt || xl || null;
    const both = !!(ppt && xl);
    const src = both ? 'PPT + 엑셀' : file && ppt ? 'PPT' : '엑셀';
    // 만든 자료를 고친 파일이면 '수정본 올리기'를 안내 (이 방법은 줄을 모두 새로 만들어 구성도 편집값이 끊김, 2026-12-11)
    const tip = '\n\n※ 이 심의건에서 만든 자료를 고친 파일이면 취소하고, 아래 \'만든 자료\'의 \'수정본 올리기\'를 써 주세요. '
      + '여기서 불러오면 구매 사양 줄을 모두 새로 만들어 랙 실장도·리소스 산정 등 구성도 편집값이 끊깁니다.';
    const msg = (both ? '지금 입력한 구매 사양을 PPT와 엑셀을 합친 내용으로 바꾸고, 두 파일을 원본으로 보관합니다. 계속할까요?'
      : src === 'PPT' ? '지금 입력한 구매 사양을 PPT 내용으로 바꾸고, 이 PPT를 내려받기 바탕(원본)으로 보관합니다. 계속할까요?'
      : `지금 입력한 구매 사양을 ${src} 내용으로 바꿉니다. 계속할까요?`) + (items.length ? tip : '');
    if ((items.length || ppt) && !window.confirm(msg)) return;
    setBusy('import');
    const fd = new FormData();
    if (file) fd.append('file', file);
    if (both) fd.append('excel', xl);
    apiJson(`/api/reviews/${c.id}/items/import/`, { method: 'POST', body: fd })
      .then(d => {
        clearTimeout(autoTimer.current); versionRef.current += 1; savedVersionRef.current = versionRef.current;
        setItems(withKeys(d.items)); setCalc(d.calc); setDirty(false); setWarnings(d.warnings || []); onCaseChanged(d.case);
        showToast(`${src}에서 ${d.items.length}줄을 불러왔습니다.`);
      })
      .catch(err => showToast(err.message, 'error')).finally(() => setBusy(''));
  };

  // 기준정보 목록에서 고르는 칸. names가 없으면(앞 칸을 아직 안 고름) needs 문구로 막아 둔다
  const sel = (v, on, names, w, needs, addTo, prefer) => (
    <Sel v={v} on={on} names={names} lists={lists} w={w} needs={needs} addTo={addTo} prefer={prefer}
      onAdd={(name, pick, value) => setAddReq({ name, label: labels[name], on: pick, value })} onSame={sameAs} />
  );
  // '기존 항목과 같음': 이 심의건에서 같은 값을 쓰는 칸을 모두 바꾸고, 별칭을 저장해 다음 PPT부터 자동으로 맞춘다
  const applySame = (changes) => update(prev => replaceValues(prev, lists, changes));
  const sameAs = (name, from, to) => {
    applySame([{ name, from, to }]);
    apiJson('/api/reviews/master/aliases/', jsonBody('POST', { items: [{ list_name: name, alias: from, value: to }] }))
      .then(() => showToast(`'${from}'을(를) '${to}'(으)로 바꿨습니다. 다음 PPT부터 자동으로 맞춥니다.`))
      .catch(err => showToast(`값은 바꿨지만 별칭 저장 실패: ${err.message}`, 'error'));
  };
  // 같은 용량의 등록 품목 코드를 지금 고른 디스크 종류에 연결: 종류 이름으로 새 품목을 등록 (원래 이름은 고객사 등록명으로 남김)
  const linkDisk = (disk, cand, usage) => {
    const size = String(disk.size ?? '').trim();
    apiJson('/api/reviews/master/codes/', jsonBody('POST', { name: `${disk.type} ${size}`, vendor: cand.vendor, usage, category: 'disk',
      cis_code: cand.cis_code, customer_name: cand.name }))
      .then(() => { showToast(`'${disk.type} ${size}' 품목에 ${cand.cis_code}을(를) 연결했습니다. 다음부터 자동으로 들어갑니다.`); recalc(items); })
      .catch(err => showToast(err.message, 'error'));
  };
  // 기준정보 목록에 없는 값 모음 ('목록에 없는 값 한 번에 추가'용)
  const missingAll = useMemo(() => collectMissing(items || [], lists, labels), [items, lists, labels]);

  const calcOf = useMemo(() => {
    const m = {};
    (items || []).forEach((it, i) => { m[it._k] = calc.rows?.[i] || {}; });
    return m;
  }, [items, calc]);

  if (!items) return loadErr
    ? <div className="p-6 text-center text-sm text-red-600">구매 사양을 불러오지 못했습니다: {loadErr}<div className="text-xs text-slate-500 mt-1">서버 반영 직후라면 마이그레이션(python3 manage.py migrate)과 재시작이 됐는지 확인해 주세요.</div></div>
    : <div className="p-6 text-center text-sm text-slate-400">불러오는 중...</div>;
  const filtering = multi && filter !== 'ALL';
  const of = (block) => items.filter(it => it.block === block && (!filtering || it.project === filter));
  const servers = of('server');
  const swProducts = meta.sw_products;
  const projHead = (block) => (multi ? <ProjectHead rows={of(block)} picked={picked} onPick={pickRows} /> : null);
  const projCell = (it) => (multi ? <ProjectCell it={it} projects={projects} checked={picked.has(it._k)}
    onCheck={on => pickRows([it._k], on)} onPick={id => setField(it._k, 'project', id)} /> : null);
  // SW 수량 산정 소계: 과제별 보기 중이면 보이는 서버만 더한다 (전체는 서버 계산값)
  const round6 = (v) => Math.round(v * 1e6) / 1e6;
  const sumSw = (list) => Object.fromEntries(swProducts.map(p => [p.key,
    round6(list.reduce((a, it) => a + (Number(calcOf[it._k]?.sw?.[p.key]) || 0), 0))]));
  const swTotal = filtering ? sumSw(servers) : calc.sw_total;
  const swExisting = filtering ? sumSw(servers.filter(isOld)) : calc.sw_existing;
  const needs = (calc.license_needs || []).filter(n => !filtering || n.project === filter);
  const needProject = (n) => {
    if (!multi || filtering) return null;
    const i = projects.findIndex(p => p.id === n.project);
    return i < 0 ? null : <span className={`text-[10px] border rounded px-1 ${projectColor(i)}`}>{i + 1}. {projects[i].name}</span>;
  };

  return (
    <div className="space-y-4">
      {addAll && <AddAllModal missing={missingAll} onClose={() => setAddAll(false)} onDone={(ls, n, sames) => {
        setLists(prev => ({ ...prev, ...Object.fromEntries(ls.map(l => [l.name, l.values])) }));
        setLabels(prev => ({ ...prev, ...Object.fromEntries(ls.map(l => [l.name, l.label])) }));
        if (sames.length) applySame(sames);
        setAddAll(false);
        showToast([sames.length && `${sames.length}개를 기존 항목으로 연결`, n && `${n}개를 기준정보에 추가`].filter(Boolean).join(', ') + '했습니다.');
      }} />}
      {addReq && <AddModal req={addReq} onClose={() => setAddReq(null)} onDone={(l, value) => {
        setLists(prev => ({ ...prev, [l.name]: l.values })); setLabels(prev => ({ ...prev, [l.name]: l.label }));
        addReq.on(value); setAddReq(null);
        showToast(`기준정보 '${l.label || l.name}'에 '${value}'을(를) 추가했습니다.`);
      }} />}
      {Object.keys(lists).length === 0 && (
        <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-3">
          기준정보 목록이 비어 있어 고를 값이 없습니다. 기준정보 메뉴 › '선택 목록·CPU'에서 매크로 엑셀을 먼저 가져와 주세요.
        </div>
      )}

      <div className="flex flex-wrap items-center gap-2">
        <button onClick={() => save().then(() => showToast('구매 사양을 저장했습니다.')).catch(err => showToast(err.message, 'error'))}
          disabled={!!busy || !dirty} className={btnPrimary}>
          {busy === 'save' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} 저장
        </button>
        <span className="text-xs">
          {saveState.status === 'saving' ? <span className="text-slate-500">저장 중...</span>
            : saveState.status === 'error' && dirty ? <span className="text-red-600 font-medium">자동 저장 못 함: {saveState.error}</span>
            : dirty ? <span className="text-amber-600 font-medium">입력을 멈추면 자동으로 저장합니다.</span>
            : saveState.at ? <span className="text-slate-400">저장됨 {saveState.at.toLocaleTimeString('ko-KR', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Seoul' })}</span> : null}
        </span>
        <div className="ml-auto flex flex-wrap gap-2">
          <input ref={fileRef} type="file" accept=".xlsm,.xlsx,.pptx" multiple className="hidden"
            onChange={e => { const fs = [...(e.target.files || [])]; e.target.value = ''; if (fs.length) importExcel(fs); }} />
          <button onClick={() => fileRef.current?.click()} disabled={!!busy} className={btnGhost}
            title={'구매 사양 엑셀(.xlsm/.xlsx) 또는 완성된 투자심의 PPT(.pptx)에서 읽어 옵니다.\nPPT와 엑셀을 함께 고르면(Ctrl+클릭) 둘을 합쳐 읽습니다: PPT = CPU·메모리 표기·License·NW 유형, 엑셀 = NIC·HBA·코어·VM 수·스토리지 가용률'}>
            {busy === 'import' ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />} 엑셀·PPT에서 불러오기
          </button>
          {c.has_source && <button onClick={() => importExcel(null)} disabled={!!busy} className={btnGhost} title={c.source_name}>
            <Upload size={14} /> 올려 둔 엑셀에서 불러오기</button>}
          {items.length > 0 && !dirty && <a download href={`${API_BASE_URL}/api/reviews/${c.id}/items/excel/`} className={btnGhost}>
            <Download size={14} /> 구매 사양 엑셀</a>}
        </div>
      </div>
      {missingAll.length > 0 && (
        <div className="text-xs text-amber-800 bg-amber-50 border border-amber-300 rounded-lg p-3 flex flex-wrap items-center gap-2">
          <AlertTriangle size={13} />
          <span className="font-bold">기준정보 목록에 없는 값 {missingAll.length}개</span>
          <span className="text-amber-700 truncate max-w-[50vw]" title={missingAll.map(m => m.value).join(', ')}>
            {missingAll.slice(0, 6).map(m => m.value).join(', ')}{missingAll.length > 6 ? ' 외' : ''}</span>
          <button onClick={() => setAddAll(true)} className="ml-auto bg-white border border-amber-300 rounded-lg px-2 py-1 hover:bg-amber-100 font-medium">
            목록에 없는 값 한 번에 정리…</button>
        </div>
      )}
      {warnings.length > 0 && (
        <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-3 space-y-0.5">
          {warnings.map((w, i) => <div key={i}>{w}</div>)}
        </div>
      )}
      <p className="text-xs text-slate-500 flex items-center gap-1"><Calculator size={12} /> 회색 글자는 자동 계산값입니다. 제조사·모델·CPU 같은 칸은 기준정보 목록에서 고르고, 목록에 없으면 '＋ 목록에 추가'로 넣습니다.</p>

      {multi && <ProjectBar projects={projects} items={items} filter={filter} setFilter={(f) => { setFilter(f); setPicked(new Set()); }}
        picked={picked} clearPicked={() => setPicked(new Set())} onMove={moveToProject} />}

      {/* 서버 */}
      <Section onAdd={() => add('server')} label="서버" count={servers.length}>
        <table className="text-xs">
          <thead className="bg-white border-b border-slate-300"><tr>
            {projHead('server')}{['', '기존/신규', '장비명', '제조사', '모델', '수량', 'OS', '장비 구분', 'CPU', '클럭 / 코어', 'CPU 수', '메모리', '수', 'Total',
              'Disk (종류 · 크기 · 단위 · 수)', 'HBA (제품 · 수)', 'NIC (종류 · 수)', 'GPU (제품 · 수)', '장착 위치 (1대 기준)', 'PPT 용도', '비고', ''].map((h, i) => <th key={i} className={th}>{h}</th>)}
          </tr></thead>
          <tbody>
            {servers.map((it, n) => {
              const d = it.data, k = it._k, cc = calcOf[k];
              return (
                <tr key={k} {...dropOf(it)} className={`${rowLine} ${rowBg(it, n)} ${dropLine(it)}`}>
                  {projCell(it)}<GripCell drag={dragOf(it)} />
                  <td className={td}><OriginSel v={it.origin} on={v => setField(k, 'origin', v)} /><SrcTag it={it} />
                    {cc.origin === 'mixed' && <div className="text-[10px] font-bold text-red-600 whitespace-nowrap">변경(증설)</div>}</td>
                  <td className={td}><Inp v={it.name} on={v => setField(k, 'name', v)} w="w-28" ph="호스트명" /></td>
                  <td className={td}>{sel(it.maker, v => setField(k, 'maker', v), ['제조사_서버'], 'w-24')}</td>
                  <td className={td}>{sel(it.model, v => setField(k, 'model', v), it.maker ? [`서버모델_${it.maker}`] : null, 'w-32', '제조사 먼저')}
                    <Code v={cc.codes?.svr} /></td>
                  <td className={td}><Inp v={it.qty} on={v => setField(k, 'qty', v)} w="w-12" /></td>
                  <td className={td}>{sel(d.os, v => setData(k, 'os', v), ['OS'], 'w-32')}</td>
                  <td className={td}><Auto>{cc.usage || '-'}</Auto></td>
                  <td className={td}>{sel(d.cpu, v => setData(k, 'cpu', v), it.model ? [`List_${us(it.model)}`] : null, 'w-40', '모델 먼저')}</td>
                  <td className={td}><Auto>{d.cpu ? `${fmt(cc.clock)}GHz / ${fmt(cc.cores)}core` : '-'}</Auto></td>
                  <td className={td}><Inp v={d.cpu_qty} on={v => setData(k, 'cpu_qty', v)} w="w-12" /></td>
                  <td className={td}>{sel(d.mem, v => setData(k, 'mem', v), ['MEMORY'], 'w-28')}</td>
                  <td className={td}><Inp v={d.mem_qty} on={v => setData(k, 'mem_qty', v)} w="w-12" />
                    {isOld(it) && <div className="mt-1 flex items-center gap-1" title="기존 서버에 같은 메모리를 더 꽂는 개수 (증설)">
                      <span className={`text-[10px] whitespace-nowrap ${d.mem_add ? 'text-red-600 font-bold' : 'text-slate-400'}`}>증설</span>
                      <Inp v={d.mem_add} on={v => setData(k, 'mem_add', v)} w="w-12" /></div>}</td>
                  <td className={td}><Auto>{cc.mem_total != null ? `${cc.mem_total}GB` : '-'}</Auto></td>
                  <td className={tdTop}>
                    <PartList parts={d.disks} onChange={v => setData(k, 'disks', v)} blank={blankPart.disks} label="Disk" grow={isOld(it)} keep>
                      {(p, set) => <>
                        <DiskSel v={p.type} on={v => set('type', v)} />
                        <Inp v={p.size} on={v => set('size', v)} w="w-14" ph="크기" />
                        <select className={cellCls} value={p.unit || ''} onChange={e => set('unit', e.target.value)}>
                          <option value="TB">TB</option><option value="GB">GB</option><option value="">-</option>
                        </select>
                        <Inp v={p.qty} on={v => set('qty', v)} w="w-12" ph="수" />
                        <DiskCis r={(cc.disks || [])[filledDisks(d.disks).indexOf(p)]} onLink={cand => linkDisk(p, cand, 'server')} />
                      </>}
                    </PartList></td>
                  <td className={tdTop}>
                    <PartList parts={d.hbas} onChange={v => setData(k, 'hbas', v)} blank={blankPart.hbas} label="HBA" grow={isOld(it)}>
                      {(p, set) => <>{sel(p.model, v => set('model', v), ['HBA'], 'w-28')}<Inp v={p.qty} on={v => set('qty', v)} w="w-12" ph="수" /></>}
                    </PartList></td>
                  <td className={tdTop}>
                    <PartList parts={d.nics} onChange={v => setData(k, 'nics', v)} blank={blankPart.nics} label="NIC" grow={isOld(it)} keep>
                      {(p, set) => <>{sel(p.model, v => set('model', v), ['NIC'], 'w-28')}<Inp v={p.qty} on={v => set('qty', v)} w="w-12" ph="수" /></>}
                    </PartList></td>
                  <td className={tdTop}>
                    <PartList parts={d.gpus} onChange={v => setData(k, 'gpus', v)} blank={blankPart.gpus} label="GPU" grow={isOld(it)}>
                      {(p, set) => <>{sel(p.model, v => set('model', v), it.model ? [`GPU_${us(it.model)}`] : null, 'w-28', '모델 먼저')}<Inp v={p.qty} on={v => set('qty', v)} w="w-12" ph="수" /></>}
                    </PartList></td>
                  <td className={tdTop}><SlotBadge r={cc.slots} /></td>
                  <td className={td}><Inp v={(it.data || {}).ppt_use} on={v => setData(k, 'ppt_use', v)} w="w-40" ph="HW 자원 현황 용도" /></td>
                  <td className={td}><Inp v={it.note} on={v => setField(k, 'note', v)} w="w-32" /></td>
                  <RowTools onMove={dir => move(it._k, dir)} onCopy={() => duplicate(it._k)} onRemove={() => remove(it._k)} />
                </tr>
              );
            })}
          </tbody>
        </table>
      </Section>

      {servers.some(it => ['error', 'warn'].includes(calcOf[it._k]?.slots?.level)) && (
        <div className="text-xs bg-red-50 border border-red-200 rounded-lg p-3 space-y-1">
          <div className="font-bold text-red-700 flex items-center gap-1"><AlertTriangle size={13} /> PCIe 슬롯을 넘는 서버가 있습니다.</div>
          {servers.filter(it => ['error', 'warn'].includes(calcOf[it._k]?.slots?.level)).map(it => (
            <div key={it._k} className={calcOf[it._k].slots.level === 'error' ? 'text-red-700' : 'text-amber-700'}>
              {it.name || '(장비명 없음)'} · {it.model}: {calcOf[it._k].slots.text}</div>
          ))}
          <div className="text-slate-500">빨간 줄은 PPT 만들기가 막힙니다. NIC는 OCP 같은 전용 NIC 슬롯부터 채우고, GPU는 x16 전체 높이 슬롯에만 넣어 셉니다.
            노란 줄은 슬롯 정보나 RAID 자리를 확인해야 하는 것이라 경고만 합니다. 슬롯 정보는 기준정보 메뉴 › 'PCIe 슬롯'에서 고칠 수 있습니다.</div>
        </div>
      )}

      {/* SW-수량산정 */}
      <div className="border border-violet-200 rounded-xl overflow-hidden">
        <div className="px-3 py-2 bg-violet-50 border-b border-violet-200">
          <div className="text-sm font-bold text-violet-800">SW 수량 산정 <span className="font-normal text-violet-600/80">서버마다 OS·VM 수와 코어 수를 넣으면 라이선스 수량이 계산됩니다. 빈 칸은 서버 OS·CPU로 채운 회색 값(베어메탈 Windows·RHEL·무상 Linux = 대수)을 씁니다. 무상 Linux(Ubuntu·CentOS·Rocky 등)는 VM 수에만 들어가고 라이선스는 잡지 않습니다.</span></div>
        </div>
        <div className="overflow-x-auto">
          <table className="text-xs">
            <thead className="bg-white border-b border-slate-300"><tr>
              <th className={th}>장비명</th><th className={th} title="기존 장비 서버에서 나온 수량은 이미 보유한 라이선스로 보고 구매 수량에서 뺍니다.">기존/신규</th><th className={th}>VM 설치</th><th className={th}>CPU 수</th>
              <th className={th} title="베어메탈이면 Windows 서버 1대 = 1, VM 호스트면 Windows VM 수">Windows</th>
              <th className={th} title="RHEL(유상) — 베어메탈이면 RHEL 서버 1대 = 1, VM 호스트면 RHEL VM 수. RHEL 라이선스가 계산됩니다.">RHEL</th>
              <th className={th} title="무상 Linux(Ubuntu·CentOS·Rocky·Alma 등) — 베어메탈이면 1대 = 1, VM 호스트면 VM 수. 라이선스는 잡지 않고, SW 아키텍처에 VM OS 칸이 생깁니다.">무상 Linux</th>
              <th className={th}>Core 수</th>
              {swProducts.map(p => (
                <th key={p.key} className={`${th} ${p.rule === 'manual' ? '' : 'bg-slate-50'}`} title={`${p.name}\n${p.unit}${p.rule === 'manual' ? ' (직접 입력)' : ' (자동 계산)'}`}>
                  {SW_SHORT[p.key] || p.key}</th>
              ))}
            </tr></thead>
            <tbody>
              {servers.length === 0 && <tr><td colSpan={8 + swProducts.length} className="p-4 text-center text-slate-400">서버 줄을 먼저 추가해 주세요.</td></tr>}
              {servers.map((it, n) => {
                const d = it.data, k = it._k, cc = calcOf[k];
                return (
                  <tr key={k} className={`${rowLine} ${rowBg(it, n)}`}>
                    <td className={`${td} font-medium text-slate-700 whitespace-nowrap`}>{it.name || '(장비명 없음)'}</td>
                    <td className={td}>{isOld(it) ? <span className="text-amber-700 font-medium">기존</span> : <Auto>신규</Auto>}</td>
                    <td className={td}><Auto>{cc.vm ? 'O' : '-'}</Auto></td>
                    <td className={td}><Auto>{fmt(d.cpu_qty)}</Auto></td>
                    {/* 비워 두면 서버 OS·CPU로 채운 회색 값(자동)을 씁니다. 입력하면 입력값이 우선 */}
                    <td className={td}><Inp v={d.vm_win} on={v => setData(k, 'vm_win', v)} w="w-14" ph={autoPh(cc.sw_auto?.vm_win)} /></td>
                    <td className={td}><Inp v={d.vm_linux} on={v => setData(k, 'vm_linux', v)} w="w-14" ph={autoPh(cc.sw_auto?.vm_linux)} /></td>
                    <td className={td}><Inp v={d.vm_free} on={v => setData(k, 'vm_free', v)} w="w-14" ph={autoPh(cc.sw_auto?.vm_free)} /></td>
                    <td className={td}><Inp v={d.core} on={v => setData(k, 'core', v)} w="w-14" ph={autoPh(cc.sw_auto?.core)} /></td>
                    {swProducts.map(p => (
                      <td key={p.key} className={`${td} ${p.rule === 'manual' ? '' : 'bg-slate-50 text-center'}`}>
                        {p.rule === 'manual'
                          ? <Inp v={d.sw?.[p.key]} on={v => setSw(k, p.key, v)} w="w-14" />
                          : <Auto>{fmt(cc.sw?.[p.key])}</Auto>}
                      </td>
                    ))}
                  </tr>
                );
              })}
              {servers.length > 0 && (
                <tr className="bg-amber-50 font-bold">
                  <td className={`${td} text-slate-700`} colSpan={7}>{filtering ? '소계 (이 과제)' : '소계'}</td>
                  {swProducts.map(p => <td key={p.key} className={`${td} text-center`}>{fmt(swTotal?.[p.key])}</td>)}
                </tr>
              )}
              {servers.some(isOld) && <>
                <tr className="text-slate-600">
                  <td className={td} colSpan={7}>└ 기존 장비분 (보유, 구매 안 함)</td>
                  {swProducts.map(p => <td key={p.key} className={`${td} text-center`}>{fmt(swExisting?.[p.key])}</td>)}
                </tr>
                <tr className="text-slate-600">
                  <td className={td} colSpan={7}>└ 신규 장비분 (구매)</td>
                  {swProducts.map(p => <td key={p.key} className={`${td} text-center`}>
                    {fmt(Math.round(((Number(swTotal?.[p.key]) || 0) - (Number(swExisting?.[p.key]) || 0)) * 1e6) / 1e6)}</td>)}
                </tr>
              </>}
            </tbody>
          </table>
        </div>
      </div>

      {/* 스토리지 */}
      <Section onAdd={() => add('storage')} label="스토리지" count={of('storage').length}>
        <table className="text-xs">
          <thead className="bg-white border-b border-slate-300"><tr>
            {projHead('storage')}{['', '기존/신규', '장비명', '용도', '제조사', '모델', '수량', '디스크 구분', '디스크: 종류', '크기', '단위', '개수', 'Usable (입력)', '가용율', 'Total / Usable', '디스크 용도', '', 'PPT 용도', '비고', ''].map((h, i) => <th key={i} className={th}>{h}</th>)}
          </tr></thead>
          <tbody>
            {of('storage').map((it, n) => {
              const k = it._k, cc = calcOf[k], disks = it.data.disks || [];
              return disks.map((dk, i) => (
                <tr key={`${k}-${i}`} {...dropOf(it, i === 0, i === disks.length - 1)}
                  className={`${i === disks.length - 1 ? rowLine : ''} ${rowBg(it, n)} ${dropLine(it, i === 0, i === disks.length - 1)}`}>
                  {i === 0 ? <>{projCell(it)}<GripCell drag={dragOf(it)} /></> : <>{multi && <td />}<td /></>}
                  {i === 0 ? <>
                    <td className={td}><OriginSel v={it.origin} on={v => setField(k, 'origin', v)} /><SrcTag it={it} />
                      {cc.origin === 'mixed' && <div className="text-[10px] font-bold text-red-600 whitespace-nowrap">변경(증설)</div>}</td>
                    <td className={td}><Inp v={it.name} on={v => setField(k, 'name', v)} w="w-28" />
                      {/DAE|SHELF/i.test(`${it.name || ''} ${it.model || ''}`) && <div className="text-[10px] text-red-600 max-w-[7rem]" title="DAE는 스토리지 줄 하나로 넣지 말고, 증설할 스토리지 줄의 '디스크 구분'에서 'DAE 증설'로 넣어 주세요.">DAE는 기존 스토리지 줄의 'DAE 증설'로</div>}</td>
                    <td className={td}><Inp v={it.usage} on={v => setField(k, 'usage', v)} w="w-32" /></td>
                    <td className={td}>{sel(it.maker, v => setField(k, 'maker', v), ['제조사_스토리지'], 'w-28')}</td>
                    <td className={td}>{sel(it.model, v => setField(k, 'model', v), it.maker ? [`스토리지모델_${it.maker}`] : null, 'w-28', '제조사 먼저')}<Code v={cc.codes?.sto} /></td>
                    <td className={td}><Inp v={it.qty} on={v => setField(k, 'qty', v)} w="w-12" /></td>
                  </> : <td colSpan={6} />}
                  <td className={td}>
                    {/* 디스크 구분: 기존 스토리지 = 기존 디스크 / 증설 디스크 / DAE 증설, 신규 스토리지 = 디스크 / DAE (DAE는 스토리지 줄 안에서, 2026-12-09) */}
                    <select title="기존 스토리지에 이번에 더하는 디스크·DAE면 '증설' (PPT·엑셀에 빨간 글씨, 비용 내역엔 증설분만)"
                      className={`${cellCls} ${dk.add && isOld(it) ? 'border-red-300 bg-red-50 text-red-600 font-bold' : ''}`}
                      value={dk.dae ? 'dae' : (dk.add && isOld(it)) ? 'add' : 'old'}
                      onChange={e => { const v = e.target.value; setDisk(k, i, 'dae', v === 'dae'); setDisk(k, i, 'add', v !== 'old' && isOld(it)); }}>
                      <option value="old">{isOld(it) ? '기존 디스크' : '디스크'}</option>
                      {isOld(it) && <option value="add">증설 디스크</option>}
                      <option value="dae">{isOld(it) ? 'DAE 증설' : 'DAE'}</option></select></td>
                  {dk.dae ? <>
                    <td className={`${td} ${isOld(it) ? 'text-red-600' : ''}`}><Inp v={dk.type} on={v => setDisk(k, i, 'type', v)} w="w-24" ph="DAE 모델" /></td>
                    <td className={td} colSpan={2}><span className="text-[10px] text-slate-400">DAE (디스크 선반)</span></td>
                    <td className={td}><Inp v={dk.count} on={v => setDisk(k, i, 'count', v)} w="w-12" ph="수" /></td>
                    <td className={td} /><td className={td} />
                  </> : <>
                  <td className={`${td} ${dk.add && isOld(it) ? 'text-red-600' : ''}`}><DiskSel v={dk.type} on={v => setDisk(k, i, 'type', v)} />
                    <DiskCis r={(cc.disks || [])[i]} onLink={cand => linkDisk(dk, cand, 'storage')} /></td>
                  <td className={td}><Inp v={dk.size} on={v => setDisk(k, i, 'size', v)} w="w-16" /></td>
                  <td className={td}><select className={cellCls} value={dk.unit || ''} onChange={e => setDisk(k, i, 'unit', e.target.value)}>
                    <option value="TB">TB</option><option value="GB">GB</option><option value="">-</option></select></td>
                  <td className={td}><Inp v={dk.count} on={v => setDisk(k, i, 'count', v)} w="w-12" /></td>
                  {/* Usable 직접 입력 → 가용율 = Usable ÷ Total(크기 × 개수) 자동 (RAID 방식은 스토리지마다 달라 넣지 않음, 같은 종류·크기 디스크는 묶어서, 2026-12-11) */}
                  <td className={td}><div className="flex items-center gap-1">
                    <Inp v={dk.usable_in} on={v => setDisk(k, i, 'usable_in', v)} w="w-16" ph={cc.disks?.[i]?.usable_in ? '묶음' : '예: 14'} />
                    <select className={cellCls} value={dk.usable_unit || 'TB'} onChange={e => setDisk(k, i, 'usable_unit', e.target.value)}>
                      <option value="TB">TB</option><option value="GB">GB</option></select></div></td>
                  <td className={td}>{cc.disks?.[i]?.usable_in
                    ? <span title="가용율 = Usable ÷ Total (같은 종류·크기 디스크 묶음)" className="text-xs text-slate-600 whitespace-nowrap">
                        {cc.disks[i].ratio != null ? `${(cc.disks[i].ratio * 100).toFixed(1)}%` : '-'} <span className="text-[10px] text-slate-400">자동</span></span>
                    : <Inp v={dk.ratio} on={v => setDisk(k, i, 'ratio', v)} w="w-14" ph="0.8" />}</td>
                  </>}
                  <td className={td}><span title="Usable = 크기 × (개수 - 2) × 가용율" className={`text-xs whitespace-nowrap ${cc.disks?.[i]?.add ? 'text-red-600 font-bold' : 'text-slate-500'}`}>{fmt(cc.disks?.[i]?.total)} / {fmt(cc.disks?.[i]?.usable)} {dk.unit}{cc.disks?.[i]?.add ? ' 증설' : ''}</span></td>
                  {/* 디스크 용도: 엑셀 '리소스 산정' 스토리지 표의 용도 칸 (예: SSD = DB 저장용, SATA = DATA 저장용, 2026-12-11) */}
                  <td className={td}>{dk.dae ? null : <Inp v={dk.purpose} on={v => setDisk(k, i, 'purpose', v)} w="w-32" ph="예: DB 저장용" />}</td>
                  <td className={`${td} whitespace-nowrap`}>
                    {i === disks.length - 1 && <button title="디스크 줄 추가" onClick={() => addDisk(k)} className="p-1 text-slate-400 hover:text-blue-600"><Plus size={13} /></button>}
                    {disks.length > 1 && <button title="디스크 줄 삭제" onClick={() => removeDisk(k, i)} className="p-1 text-slate-400 hover:text-red-600"><Trash2 size={12} /></button>}
                  </td>
                  {i === 0 ? <><td className={td}><Inp v={(it.data || {}).ppt_use} on={v => setData(k, 'ppt_use', v)} w="w-40" ph="HW 자원 현황 용도" /></td><td className={td}><Inp v={it.note} on={v => setField(k, 'note', v)} w="w-28" /></td><RowTools onMove={dir => move(it._k, dir)} onCopy={() => duplicate(it._k)} onRemove={() => remove(it._k)} /></> : <td colSpan={3} />}
                </tr>
              ));
            })}
          </tbody>
        </table>
      </Section>

      {/* ETC, NW */}
      {['etc', 'nw'].map(block => (
        <Section key={block} onAdd={() => add(block)} label={BLOCKS.find(b => b[0] === block)[1]} count={of(block).length}>
          <table className="text-xs">
            <thead className="bg-white border-b border-slate-300"><tr>
              {projHead(block)}{['', '기존/신규', '유형', '장비명', '용도', '제조사', '모델', 'Spec', '수량', 'PPT 용도', '비고', ''].map((h, i) => <th key={i} className={th}>{h}</th>)}
            </tr></thead>
            <tbody>
              {of(block).map((it, n) => {
                const k = it._k, cc = calcOf[k];
                const group = block === 'etc' ? etcGroup(it.kind) : '스위치';
                const makerLists = block === 'etc' ? (it.kind ? [`제조사_${it.kind}`] : null) : nwMakerLists(it.kind);
                const link = it.model ? modelSpecs[linkKey(group, it.maker, it.model)] : null;
                const spec = (it.data || {}).spec || '';
                return (
                  <tr key={k} {...dropOf(it)} className={`${rowLine} ${rowBg(it, n)} ${dropLine(it)}`}>
                    {projCell(it)}<GripCell drag={dragOf(it)} />
                    <td className={td}><OriginSel v={it.origin} on={v => setField(k, 'origin', v)} /><SrcTag it={it} /></td>
                    <td className={td}>
                      <select className={`${cellCls} w-32`} value={it.kind} onChange={e => setField(k, 'kind', e.target.value)}>
                        {[...new Set([...(meta.kinds[block] || []), it.kind])].filter(Boolean).map(v => <option key={v} value={v}>{v}</option>)}
                      </select>
                    </td>
                    <td className={td}><Inp v={it.name} on={v => setField(k, 'name', v)} w="w-28" ph={cc.name} /></td>
                    <td className={td}><Inp v={it.usage} on={v => setField(k, 'usage', v)} w="w-36" ph={cc.usage} /></td>
                    <td className={td}>{sel(it.maker, v => setField(k, 'maker', v), makerLists, 'w-28')}</td>
                    <td className={td}>{sel(it.model, v => setNwModel(k, v), it.maker ? [`모델_${group}_${it.maker}`] : null, 'w-40', '제조사 먼저')}<Code v={cc.codes?.etc} /></td>
                    <td className={td}>{sel(it.data.spec, v => setData(k, 'spec', v), it.maker ? [`Spec_${group}_${it.maker}`] : null, 'w-72', '제조사 먼저', undefined, link?.spec)}
                      {link && spec === link.spec && (
                        <span className="block mt-0.5 text-[10px] text-teal-600" title="기준정보 > 모델 Spec에 연결된 값">
                          모델 기준{link.status === 'DRAFT' ? ' (초안, 확인 전)' : ''}</span>
                      )}
                      {link && spec && spec !== link.spec && (
                        <button type="button" onClick={() => setData(k, 'spec', link.spec)} title={`모델 기준: ${link.spec}`}
                          className="block mt-0.5 text-[10px] text-amber-700 hover:underline">모델 기준과 다름 · 기준 값으로</button>
                      )}
                      {/SAN/i.test(it.kind || '') && (
                        <span className="flex items-center gap-1 mt-0.5 text-[10px] text-slate-500" title="활성 포트 라이선스 수. 문서에는 'Spec (24Active)'로 이어서 씁니다.">
                          라이선스 <Inp v={(it.data || {}).active} on={v => setData(k, 'active', v)} w="w-12" ph="24" /> Active
                        </span>
                      )}
                      {/^rack$/i.test(it.kind || '') && (
                        <span className="flex items-center gap-1 mt-0.5 text-[10px] text-slate-500" title="랙과 함께 공급하는 PDU. 문서에는 'Spec/32A PDU * 4ea'로 이어서 쓰고, 랙 실장도 전력 계산에 씁니다.">
                          PDU <Inp v={(it.data || {}).pdu_amp} on={v => setData(k, 'pdu_amp', v)} w="w-12" ph="32" />A ×
                          <Inp v={(it.data || {}).pdu_qty} on={v => setData(k, 'pdu_qty', v)} w="w-10" ph="4" />ea
                        </span>
                      )}
                    </td>
                    <td className={td}><Inp v={it.qty} on={v => setField(k, 'qty', v)} w="w-12" /></td>
                    <td className={td}><Inp v={(it.data || {}).ppt_use} on={v => setData(k, 'ppt_use', v)} w="w-40" ph="HW 자원 현황 용도" /></td>
                    <td className={td}><Inp v={it.note} on={v => setField(k, 'note', v)} w="w-32" /></td>
                    <RowTools onMove={dir => move(it._k, dir)} onCopy={() => duplicate(it._k)} onRemove={() => remove(it._k)} />
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Section>
      ))}

      {/* License */}
      <Section onAdd={() => add('license')} label="License" count={of('license').length}>
        {needs.length > 0 && (
          <div className="px-3 py-2 bg-amber-50 border-b border-amber-200 text-xs text-amber-800 flex flex-wrap items-center gap-2">
            <span className="font-bold">서버 OS·SW 수량 산정 기준으로 빠진 라이선스</span>
            {needs.map(n => n.choice ? (
              <span key={n.key} className="inline-flex items-center gap-1 bg-white border border-amber-200 rounded-lg pl-2 pr-1 py-0.5" title={n.reason}>
                {needProject(n)}{n.label}
                {n.choice.map(c => <button key={c.label} onClick={() => addLicenses([c.row])}
                  className="px-1.5 py-0.5 rounded bg-amber-100 hover:bg-amber-200 font-medium">＋ {c.label}</button>)}
              </span>
            ) : (
              <button key={n.key} onClick={() => addLicenses([n.row])} title={n.reason}
                className="bg-white border border-amber-200 rounded-lg px-2 py-0.5 hover:bg-amber-100 font-medium inline-flex items-center gap-1">＋ {needProject(n)}{n.label}</button>
            ))}
            {needs.filter(n => !n.choice).length > 1 && (
              <button onClick={() => addLicenses(needs.filter(n => !n.choice).map(n => n.row))}
                className="ml-auto text-amber-900 underline">{needs.some(n => n.choice) ? 'Windows 말고 모두 추가' : '모두 추가'}</button>
            )}
          </div>
        )}
        <table className="text-xs">
          <thead className="bg-white border-b border-slate-300"><tr>
            {projHead('license')}{['', '기존/신규', '유형', '제조사', '제품', '버전', 'Edition', '수량 기준 (SW 수량 산정)', '전체 수량', '구매', '보유', '구분', '라이선스', '단위', '비고', ''].map((h, i) => <th key={i} className={th}>{h}</th>)}
          </tr></thead>
          <tbody>
            {of('license').map((it, n) => {
              const d = it.data, k = it._k, cc = calcOf[k];
              return (
                <tr key={k} {...dropOf(it)} className={`${rowLine} ${rowBg(it, n)} ${dropLine(it)}`}>
                  {projCell(it)}<GripCell drag={dragOf(it)} />
                  <td className={td}><LicenseOriginSel v={it.origin} on={v => setField(k, 'origin', v)} /><SrcTag it={it} /></td>
                  <td className={td}>
                    <select className={cellCls} value={it.kind} onChange={e => setField(k, 'kind', e.target.value)}>
                      {[...new Set([...(meta.kinds.license || []), it.kind])].filter(Boolean).map(v => <option key={v} value={v}>{v}</option>)}
                    </select>
                  </td>
                  <td className={td}>{sel(it.maker, v => setField(k, 'maker', v), it.kind ? [`제조사_${it.kind}`] : null, 'w-36', '유형 먼저')}</td>
                  <td className={td}>{sel(it.model, v => setLicense(k, 'model', v), it.maker ? [`SW_${it.maker}`] : null, 'w-44', '제조사 먼저')}<Code v={cc.codes?.sw} /></td>
                  <td className={td}>{sel(d.version, v => setData(k, 'version', v), it.model ? [`${us(it.model)}_ver`] : null, 'w-24', '제품 먼저')}</td>
                  <td className={td}>{sel(d.edition, v => setLicense(k, 'edition', v), it.model ? [`${us(it.model)}_Edition`] : null, 'w-28', '제품 먼저')}</td>
                  <td className={td}>
                    <select className={`${cellCls} w-48`} value={d.basis || ''} onChange={e => setData(k, 'basis', e.target.value)}
                      title={swProducts.find(p => p.key === d.basis)?.name || '수량을 직접 입력'}>
                      <option value="">직접 입력</option>
                      {/* 제품에 맞는 수량 기준만 보여 준다. 기준이 없는 제품(자사 프로그램 등)은 직접 입력만 (예전에 고른 값은 보이게 남김) */}
                      {swProducts.filter(p => (meta.license_basis?.[it.model] || []).includes(p.key) || p.key === d.basis)
                        .map(p => <option key={p.key} value={p.key}>{SW_SHORT[p.key] || p.key} 합계 ({p.unit})</option>)}
                    </select>
                  </td>
                  <td className={td}>{cc.basis_used
                    ? <Auto>{cc.qty == null && !cc.qty_existing ? '-' : fmt(Math.round(((Number(cc.qty) || 0) + (Number(cc.qty_existing) || 0)) * 1e6) / 1e6)}</Auto>
                    : <span className="inline-flex items-center gap-1"><Inp v={it.qty} on={v => setField(k, 'qty', v)} w="w-14" ph={cc.qty_blank_ok ? '영업' : undefined} />
                      {cc.qty_blank_ok && <span className="text-[10px] text-slate-500 whitespace-nowrap" title="자사 SW(제조사 미래로시스템)는 수량을 비워도 PPT·엑셀 표에 줄이 들어가고 수량 칸만 빈칸으로 나갑니다 (영업에서 작성)">수량 빈칸으로 넣음</span>}
                      {cc.qty_missing && !d.basis && <span className="text-[10px] text-red-600 font-medium whitespace-nowrap" title="수량이 비어 있거나 0이면 SW 자원 현황·비용 내역·과제 개요에서 빠집니다">수량 없음 · PPT에서 빠짐</span>}
                      {d.basis && (cc.basis_ignored
                        ? <span className="text-[10px] text-amber-700 whitespace-nowrap" title="이 제품에 맞지 않는 수량 기준이라 입력한 수량을 씁니다. 수량 기준을 '직접 입력'으로 바꿔 주세요.">기준 안 맞음</span>
                        : <span className="text-[10px] text-amber-700 whitespace-nowrap" title="고른 수량 기준의 SW 수량 산정 합계가 0이라 입력한 수량을 씁니다. SW 수량 산정 표에 값을 넣으면 자동 계산으로 바뀝니다.">산정값 없음</span>)}</span>}</td>
                  <td className={td} title="전체 수량 중 이번에 구매하는 수량 (PPT 비용 내역·SW 자원 현황 TO-BE 구매 수량)">
                    {cc.origin === 'mixed' ? <span className="text-xs font-bold text-red-600 whitespace-nowrap">{fmt(cc.qty)}</span> : <Auto>{cc.qty ? fmt(cc.qty) : '-'}</Auto>}</td>
                  <td className={td} title="전체 수량 중 이미 보유한 수량 ('기존'을 골랐거나, 자동일 때 기존 서버에서 나온 수량)">
                    <span className={cc.qty_existing ? 'text-amber-700 font-medium' : 'text-slate-400'}>{cc.qty_existing ? fmt(cc.qty_existing) : '-'}</span></td>
                  <td className={td}><span className={cc.origin === 'mixed' ? 'text-red-600 font-bold' : cc.origin && cc.origin !== 'new' ? 'text-amber-700 font-medium' : 'text-slate-400'}>
                    {ORIGIN_LABEL[cc.origin] || '신규'}</span></td>
                  <td className={td}><Auto>{cc.license || '-'}</Auto></td>
                  <td className={td}><Auto>{cc.unit || '-'}</Auto></td>
                  <td className={td}><Inp v={it.note} on={v => setField(k, 'note', v)} w="w-32" /></td>
                  <RowTools onMove={dir => move(it._k, dir)} onCopy={() => duplicate(it._k)} onRemove={() => remove(it._k)} />
                </tr>
              );
            })}
          </tbody>
        </table>
      </Section>
    </div>
  );
});

export default SpecEditor;

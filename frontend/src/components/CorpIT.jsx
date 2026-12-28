import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Plus, Upload, Download, MapPin, X, ArrowRightLeft, Undo2, UserRoundCog, Wrench, Trash2, Pencil, Search,
  ArrowUp, ArrowDown, Check, AlertTriangle, Phone,
} from 'lucide-react';
import { apiFetch, apiJson, jsonBody } from '../api/client';
import { btnGhost, btnPrimary, input } from './receivingUi';
import MenuIcon from './MenuIcon';
import RackDiagram from './RackDiagram';

/*
 * 사내 전산 (2026-12-21 박정식 요청) — 설계 docs/superpowers/specs/2026-12-21-corpit-design.md
 *  화면 키: corpstock(입출고·재고, 유지보수 › 사내 재고 'stock' 도 같은 화면) · corpops(사내 운영) · corprack(랙 레이아웃) · corppm(PM)
 *  장비 키 = 관리코드 + H/W S/N (PJT 코드 없음). 운영 팀 · 관리 담당 정/부 · 운영 위치(사무실·창고·사내 전산실·외부 IDC)
 *  상태: 재고(창고) → 개인 지급(사무실) / 사내 서버 운영(전산실·IDC·랙) → 회수(창고) …, 고객사 공급·폐기는 끝
 */

const API = '/api/corpit';
const STATUS_CLS = {
  STOCK: 'bg-orange-50 text-orange-700 border-orange-200', ASSIGNED: 'bg-blue-50 text-blue-700 border-blue-200',
  INSERVICE: 'bg-violet-50 text-violet-700 border-violet-200', SUPPLIED: 'bg-slate-100 text-slate-600 border-slate-200',
  DISPOSED: 'bg-slate-100 text-slate-400 border-slate-200',
};
const PM_CLS = { over: 'text-red-600 font-bold', due: 'text-orange-600 font-bold', ok: 'text-slate-600' };
const PM_LABEL = { over: '지남', due: '임박', ok: '' };
const KINDS = [['server', '서버'], ['desktop', '데스크톱'], ['notebook', '노트북'], ['etc', '기타']];
const LOC_KINDS = [['OFFICE', '사무실'], ['WAREHOUSE', '창고'], ['ROOM', '사내 전산실'], ['IDC', '외부 IDC']];
const OUT_KINDS = [['OUT_ASSIGN', '개인 지급'], ['OUT_SERVER', '사내 서버 투입'], ['OUT_SUPPLY', '고객사 공급'], ['OUT_DISPOSE', '폐기']];
const PM_ITEMS = ['백신', 'OS 패치', '디스크 상태', '백업 확인', '로그 점검', '청소·외관', '펌웨어'];
// App 의 showToast 는 렌더마다 새 함수라 effect 의존성에 넣으면 계속 다시 불러온다 → 늘 같은 함수로 감쌈
function useStableToast(showToast) {
  const ref = useRef(showToast);
  useEffect(() => { ref.current = showToast; });
  return useCallback((...args) => ref.current?.(...args), []);
}
const today = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);

const Badge = ({ a }) => <span className={`px-2 py-0.5 rounded-full border text-xs whitespace-nowrap ${STATUS_CLS[a.status]}`}>{a.status_label}</span>;

// 창·옆 창은 body 에 그린다: 본문(main)이 z-0 쌓임 맥락이라 그 안에서는 상단 메뉴(z-40) 위로 올라갈 수 없음
const toBody = (node) => createPortal(node, document.body);

function Modal({ title, onClose, children, wide }) {
  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);
  return toBody(
    <div className="fixed inset-0 z-[70] bg-slate-900/40 flex items-center justify-center p-4" onMouseDown={onClose}>
      <div className={`bg-white rounded-2xl shadow-xl w-full ${wide ? 'max-w-3xl' : 'max-w-lg'} max-h-[90vh] flex flex-col`} onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b border-slate-200">
          <h3 className="font-bold text-slate-800">{title}</h3>
          <button onClick={onClose} className="p-1 text-slate-400 hover:text-slate-700"><X size={18} /></button>
        </div>
        <div className="p-5 overflow-y-auto">{children}</div>
      </div>
    </div>
  );
}

const Field = ({ label, req, children, span }) => (
  <label className={`flex flex-col gap-1 text-xs text-slate-600 ${span ? 'col-span-2' : ''}`}>
    <span>{label}{req && <span className="text-orange-600"> *</span>}</span>{children}
  </label>
);

function LocSelect({ value, onChange, locations, kinds, placeholder = '위치 고르기' }) {
  const opts = locations.filter((l) => kinds.includes(l.kind) && (l.is_active || l.id === value));
  return (
    <select className={input} value={value || ''} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
      <option value="">{placeholder}</option>
      {opts.map((l) => <option key={l.id} value={l.id}>{l.name} ({l.kind_label})</option>)}
    </select>
  );
}

// ---------------------------------------------------------------------------
// 입고 등록 · 장비 고치기 폼
// ---------------------------------------------------------------------------
function AssetForm({ meta, initial, onSave, onClose, isNew }) {
  const [f, setF] = useState(() => initial || { kind: 'desktop', team: '', manager_main: '', manager_sub: '', date: today() });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e?.target ? e.target.value : e }));
  const save = () => { setBusy(true); onSave(f).finally(() => setBusy(false)); };
  const t = (k, label, req, props = {}) => <Field label={label} req={req}><input className={input} value={f[k] ?? ''} onChange={set(k)} {...props} /></Field>;
  return (
    <Modal title={isNew ? '입고 등록 (비품 구매)' : `장비 고치기 · ${f.mgmt_no}`} onClose={onClose} wide>
      <datalist id="corp-teams">{meta.teams.map((x) => <option key={x} value={x} />)}</datalist>
      <datalist id="corp-people">{meta.people.map((x) => <option key={x} value={x} />)}</datalist>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Field label="구분" req><select className={input} value={f.kind} onChange={set('kind')}>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
        {t('mgmt_no', isNew ? '관리코드 (비우면 자동)' : '관리코드', !isNew, { placeholder: 'MR-PC-2612-0001' })}
        {t('serial_number', 'H/W S/N', true)}
        {t('maker', '제조사')}
        {t('model_name', '모델')}
        {t('cpu', 'CPU')}
        {t('memory', '메모리')}
        {t('disk', '디스크')}
        {t('os', 'OS')}
        {t('hostname', 'hostname')}
        {t('ip', 'IP')}
        {t('vendor', '구매처')}
        {t('purchased_on', '구매일', false, { type: 'date' })}
        {t('warranty_until', '워런티 만료일', false, { type: 'date' })}
        {t('pm_cycle_months', 'PM 주기(개월, 비면 대상 아님)', false, { type: 'number', min: 1 })}
        {t('team', '운영 팀', true, { list: 'corp-teams' })}
        {t('manager_main', '관리 담당 (정)', true, { list: 'corp-people' })}
        {t('manager_sub', '관리 담당 (부)', false, { list: 'corp-people' })}
        {isNew && <Field label="입고 창고" req><LocSelect value={f.location} onChange={set('location')} locations={meta.locations} kinds={['WAREHOUSE']} /></Field>}
        {isNew && t('date', '입고일', true, { type: 'date' })}
        <Field label="메모" span><input className={input} value={f.note ?? ''} onChange={set('note')} /></Field>
      </div>
      <div className="flex justify-end gap-2 mt-5">
        <button className={btnGhost} onClick={onClose}>취소</button>
        <button className={btnPrimary} disabled={busy} onClick={save}>{isNew ? '입고 등록' : '저장'}</button>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// 출고 · 회수 · 위치 이동 · 사용자 변경
// ---------------------------------------------------------------------------
function EventModal({ meta, asset, kind: kind0, preset = {}, onDone, onClose, showToast }) {
  const [kind, setKind] = useState(kind0);
  const [f, setF] = useState({ date: today(), size_u: asset.size_u || 1, ...preset });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e?.target ? e.target.value : e }));
  const locKinds = { OUT_ASSIGN: ['OFFICE'], REASSIGN: ['OFFICE'], OUT_SERVER: ['ROOM', 'IDC'], IN_RETURN: ['WAREHOUSE'],
    MOVE: asset.status === 'STOCK' ? ['WAREHOUSE'] : asset.status === 'ASSIGNED' ? ['OFFICE'] : ['ROOM', 'IDC'] }[kind];
  const racks = meta.racks.filter((r) => r.location === f.location);
  const isServerPlace = kind === 'OUT_SERVER' || (kind === 'MOVE' && asset.status === 'INSERVICE');
  const titles = { OUT_ASSIGN: '개인 지급', OUT_SERVER: '사내 서버 투입', OUT_SUPPLY: '고객사 공급', OUT_DISPOSE: '폐기', IN_RETURN: '회수 (재고로)', MOVE: '위치 이동', REASSIGN: '사용자 변경' };
  const save = () => {
    setBusy(true);
    apiJson(`${API}/assets/${asset.id}/events/`, jsonBody('POST', { ...f, kind }))
      .then((d) => { showToast(`${asset.mgmt_no} · ${titles[kind]} 처리했습니다.`); onDone(d.asset); })
      .catch((e) => showToast(e.message, 'error')).finally(() => setBusy(false));
  };
  return (
    <Modal title={`${titles[kind]} · ${asset.mgmt_no}`} onClose={onClose}>
      <p className="text-xs text-slate-500 mb-3">{asset.kind_label} · {asset.model_name || '-'} · S/N {asset.serial_number} · 지금: {asset.status_label}{asset.where ? ` (${asset.where})` : ''}</p>
      {asset.status === 'STOCK' && kind0 !== 'MOVE' && !preset.rack && (
        <div className="flex gap-1 mb-4">
          {OUT_KINDS.map(([k, l]) => (
            <button key={k} onClick={() => setKind(k)} className={`px-3 py-1.5 rounded-lg text-sm border ${kind === k ? 'bg-slate-800 text-white border-slate-800' : 'bg-white border-slate-300 text-slate-600'}`}>{l}</button>
          ))}
        </div>
      )}
      <div className="grid grid-cols-2 gap-3">
        <Field label="일자" req><input type="date" className={input} value={f.date} onChange={set('date')} /></Field>
        {locKinds && (
          <Field label={{ OFFICE: '사무실', WAREHOUSE: '창고' }[locKinds[0]] || '전산실·IDC'} req={kind !== 'REASSIGN'}>
            <LocSelect value={f.location} onChange={(v) => setF((x) => ({ ...x, location: v, rack: null, start_u: '' }))} locations={meta.locations} kinds={locKinds} />
          </Field>
        )}
        {(kind === 'OUT_ASSIGN' || kind === 'REASSIGN') && <>
          <Field label="사용자" req><input className={input} value={f.user_name || ''} onChange={set('user_name')} list="corp-people" /></Field>
          <Field label="부서"><input className={input} value={f.dept || ''} onChange={set('dept')} /></Field>
        </>}
        {isServerPlace && <>
          <Field label="랙 (선택)">
            <select className={input} value={f.rack || ''} onChange={(e) => setF((x) => ({ ...x, rack: e.target.value ? Number(e.target.value) : null }))}>
              <option value="">랙 없이 위치만</option>
              {racks.map((r) => <option key={r.id} value={r.id}>{r.name} ({r.total_u}U)</option>)}
            </select>
          </Field>
          <Field label="시작 U"><input type="number" min={1} className={input} disabled={!f.rack} value={f.start_u || ''} onChange={set('start_u')} /></Field>
          <Field label="크기 (U)"><input type="number" min={1} className={input} disabled={!f.rack} value={f.size_u || ''} onChange={set('size_u')} /></Field>
          <Field label="용도"><input className={input} value={f.purpose ?? asset.purpose ?? ''} onChange={set('purpose')} placeholder="예: AD·파일 서버" /></Field>
        </>}
        {kind === 'OUT_SUPPLY' && <Field label="고객사·사이트" req span><input className={input} value={f.party || ''} onChange={set('party')} placeholder="예: SEC 화성 S3" /></Field>}
        <Field label="메모" span><input className={input} value={f.note || ''} onChange={set('note')} /></Field>
      </div>
      {kind === 'OUT_DISPOSE' && <p className="text-xs text-red-600 mt-3">폐기하면 되돌릴 수 없습니다(이력은 남음).</p>}
      <div className="flex justify-end gap-2 mt-5">
        <button className={btnGhost} onClick={onClose}>취소</button>
        <button className={btnPrimary} disabled={busy} onClick={save}>{titles[kind]}</button>
      </div>
    </Modal>
  );
}

function PMModal({ asset, onDone, onClose, showToast, meta }) {
  const [f, setF] = useState({ date: today(), items: [], result: 'ok', worker: '', note: '' });
  const toggle = (it) => setF((x) => ({ ...x, items: x.items.includes(it) ? x.items.filter((y) => y !== it) : [...x.items, it] }));
  const save = () => apiJson(`${API}/assets/${asset.id}/pm/`, jsonBody('POST', f))
    .then((d) => { showToast(`${asset.mgmt_no} PM을 기록했습니다.`); onDone(d.asset); }).catch((e) => showToast(e.message, 'error'));
  return (
    <Modal title={`PM 기록 · ${asset.mgmt_no}`} onClose={onClose}>
      <div className="grid grid-cols-2 gap-3">
        <Field label="점검일" req><input type="date" className={input} value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} /></Field>
        <Field label="담당자"><input className={input} list="corp-people" value={f.worker} onChange={(e) => setF({ ...f, worker: e.target.value })} /></Field>
        <datalist id="corp-people">{meta.people.map((x) => <option key={x} value={x} />)}</datalist>
        <Field label="점검 항목" span>
          <div className="flex flex-wrap gap-1.5">
            {PM_ITEMS.map((it) => (
              <button key={it} onClick={() => toggle(it)} className={`px-2.5 py-1 rounded-full text-xs border ${f.items.includes(it) ? 'bg-emerald-600 text-white border-emerald-600' : 'bg-white border-slate-300 text-slate-600'}`}>{it}</button>
            ))}
          </div>
        </Field>
        <Field label="결과">
          <select className={input} value={f.result} onChange={(e) => setF({ ...f, result: e.target.value })}>
            <option value="ok">정상</option><option value="fixed">조치</option><option value="issue">이상</option>
          </select>
        </Field>
        <Field label="메모"><input className={input} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></Field>
      </div>
      <div className="flex justify-end gap-2 mt-5">
        <button className={btnGhost} onClick={onClose}>취소</button><button className={btnPrimary} onClick={save}>기록</button>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// 장비 자세히 (옆 창)
// ---------------------------------------------------------------------------
function AssetDrawer({ id, meta, onClose, onChanged, showToast, askDelete }) {
  const [a, setA] = useState(null);
  const [modal, setModal] = useState(null);
  const load = useCallback(() => apiJson(`${API}/assets/${id}/`).then((d) => setA(d.asset)).catch((e) => showToast(e.message, 'error')), [id, showToast]);
  useEffect(() => { load(); }, [load]);
  const done = (asset) => { setA(asset); setModal(null); onChanged(); };
  if (!a) return null;
  const row = (k, v) => <div className="flex text-sm py-1 border-b border-slate-100"><span className="w-28 shrink-0 text-slate-500">{k}</span><span className="text-slate-800 break-all">{v || '-'}</span></div>;
  const ended = a.status === 'SUPPLIED' || a.status === 'DISPOSED';
  return toBody(
    <div className="fixed inset-y-0 right-0 z-[60] w-full max-w-md bg-white shadow-2xl border-l border-slate-200 flex flex-col">
      <div className="px-5 py-4 border-b border-slate-200 flex items-start justify-between">
        <div>
          <div className="font-mono font-bold text-slate-800">{a.mgmt_no}</div>
          <div className="text-xs text-slate-500 mt-0.5">{a.kind_label} · {a.maker} {a.model_name} · S/N {a.serial_number}</div>
          <div className="mt-2 flex items-center gap-2"><Badge a={a} /><span className="text-xs text-slate-500">{a.where}</span></div>
        </div>
        <button onClick={onClose} className="p-1 text-slate-400 hover:text-slate-700"><X size={18} /></button>
      </div>
      <div className="px-5 py-3 flex flex-wrap gap-1.5 border-b border-slate-200">
        {a.status === 'STOCK' && <button className={btnPrimary} onClick={() => setModal({ t: 'event', kind: 'OUT_ASSIGN' })}><ArrowRightLeft size={14} /> 출고</button>}
        {(a.status === 'ASSIGNED' || a.status === 'INSERVICE') && <button className={btnGhost} onClick={() => setModal({ t: 'event', kind: 'IN_RETURN' })}><Undo2 size={14} /> 회수</button>}
        {a.status === 'ASSIGNED' && <button className={btnGhost} onClick={() => setModal({ t: 'event', kind: 'REASSIGN' })}><UserRoundCog size={14} /> 사용자 변경</button>}
        {!ended && <button className={btnGhost} onClick={() => setModal({ t: 'event', kind: 'MOVE', preset: { location: a.location, rack: a.rack, start_u: a.start_u } })}><MapPin size={14} /> 위치 이동</button>}
        {!ended && <button className={btnGhost} onClick={() => setModal({ t: 'pm' })}><Wrench size={14} /> PM 기록</button>}
        <button className={btnGhost} onClick={() => setModal({ t: 'edit' })}><Pencil size={14} /> 고치기</button>
        {a.events.length <= 1 && !a.intake_server && (
          <button className={`${btnGhost} text-red-600`} onClick={() => askDelete({ title: '사내 전산 장비 지우기', target: `${a.mgmt_no} (S/N ${a.serial_number})`,
            warnings: ['잘못 입고한 장비만 지웁니다. 쓰던 장비는 폐기로 처리해 주세요.'], url: `${API}/assets/${a.id}/`,
            onDone: () => { showToast('지웠습니다.'); onChanged(); onClose(); } })}><Trash2 size={14} /></button>
        )}
      </div>
      <div className="flex-1 overflow-y-auto px-5 py-3">
        {row('운영 팀', a.team)}
        {row('관리 담당', [a.manager_main && `정 ${a.manager_main}`, a.manager_sub && `부 ${a.manager_sub}`].filter(Boolean).join(' · '))}
        {a.status === 'ASSIGNED' && row('사용자', [a.user_name, a.dept].filter(Boolean).join(' · '))}
        {a.status === 'INSERVICE' && row('용도', a.purpose)}
        {row('사양', [a.cpu, a.memory, a.disk, a.os].filter(Boolean).join(' / '))}
        {row('hostname · IP', [a.hostname, a.ip].filter(Boolean).join(' · '))}
        {row('구매', [a.purchased_on, a.vendor].filter(Boolean).join(' · '))}
        {row('워런티 만료', a.warranty_until)}
        {row('출처', a.source_label)}
        {row('PM', a.pm_cycle_months ? `${a.pm_cycle_months}개월마다${a.next_pm ? ` · 다음 ${a.next_pm}` : ''}` : '대상 아님')}
        {a.note && row('메모', a.note)}
        <h4 className="font-bold text-sm text-slate-700 mt-5 mb-2">이력</h4>
        <ol className="relative border-l border-slate-200 ml-1.5">
          {a.events.map((e) => (
            <li key={e.id} className="ml-4 mb-3">
              <span className={`absolute -left-[5px] w-2.5 h-2.5 rounded-full ${e.kind.startsWith('IN') ? 'bg-orange-400' : e.kind === 'MOVE' ? 'bg-slate-400' : 'bg-blue-500'}`} />
              <div className="text-xs text-slate-500">{e.date} · {e.by}</div>
              <div className="text-sm font-medium text-slate-800">{e.kind_label}{e.party ? ` — ${e.party}` : ''}</div>
              {(e.from_where || e.to_where) && <div className="text-xs text-slate-500">{e.from_where || '-'} → {e.to_where || '-'}</div>}
              {e.note && <div className="text-xs text-slate-500 whitespace-pre-line">{e.note}</div>}
            </li>
          ))}
        </ol>
        {a.pms.length > 0 && <>
          <h4 className="font-bold text-sm text-slate-700 mt-4 mb-2">PM 이력</h4>
          {a.pms.map((p) => (
            <div key={p.id} className="text-xs border border-slate-200 rounded-lg p-2 mb-1.5">
              <b>{p.date}</b> · {p.result_label} · {p.worker}<div className="text-slate-500">{p.items.join(', ')}{p.note ? ` — ${p.note}` : ''}</div>
            </div>
          ))}
        </>}
      </div>
      {modal?.t === 'event' && <EventModal meta={meta} asset={a} kind={modal.kind} preset={modal.preset} onDone={done} onClose={() => setModal(null)} showToast={showToast} />}
      {modal?.t === 'pm' && <PMModal meta={meta} asset={a} onDone={done} onClose={() => setModal(null)} showToast={showToast} />}
      {modal?.t === 'edit' && <AssetForm meta={meta} initial={a} onClose={() => setModal(null)}
        onSave={(f) => apiJson(`${API}/assets/${a.id}/`, jsonBody('PUT', f)).then((d) => { showToast('저장했습니다.'); done(d.asset); }).catch((e) => showToast(e.message, 'error'))} />}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 위치 관리 · 랙 폼
// ---------------------------------------------------------------------------
function LocationModal({ meta, onClose, reload, showToast }) {
  const [f, setF] = useState({ name: '', kind: 'OFFICE', address: '' });
  const [edit, setEdit] = useState(null);
  const call = (url, method, payload, msg) => apiJson(url, jsonBody(method, payload)).then(() => { showToast(msg); reload(); }).catch((e) => showToast(e.message, 'error'));
  return (
    <Modal title="위치 관리 (사무실·창고·사내 전산실·외부 IDC)" onClose={onClose} wide>
      <div className="flex gap-2 mb-4">
        <input className={`${input} flex-1`} placeholder="위치 이름 (예: 판교 본사 3층, 본사 창고)" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} />
        <select className={input} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{LOC_KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
        <input className={input} placeholder="주소" value={f.address} onChange={(e) => setF({ ...f, address: e.target.value })} />
        <button className={btnPrimary} onClick={() => call(`${API}/locations/`, 'POST', f, '위치를 추가했습니다.').then(() => setF({ ...f, name: '', address: '' }))}><Plus size={14} /> 추가</button>
      </div>
      <table className="w-full text-sm">
        <thead><tr className="text-left text-xs text-slate-500 border-b"><th className="py-1.5">이름</th><th>종류</th><th>주소</th><th>사용</th><th /></tr></thead>
        <tbody>
          {meta.locations.map((l) => edit?.id === l.id ? (
            <tr key={l.id} className="border-b">
              <td className="py-1"><input className={input} value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} /></td>
              <td><select className={input} value={edit.kind} onChange={(e) => setEdit({ ...edit, kind: e.target.value })}>{LOC_KINDS.map(([k, lb]) => <option key={k} value={k}>{lb}</option>)}</select></td>
              <td><input className={input} value={edit.address} onChange={(e) => setEdit({ ...edit, address: e.target.value })} /></td>
              <td><input type="checkbox" checked={edit.is_active} onChange={(e) => setEdit({ ...edit, is_active: e.target.checked })} /></td>
              <td className="text-right whitespace-nowrap">
                <button className={btnPrimary} onClick={() => call(`${API}/locations/${l.id}/`, 'PUT', edit, '저장했습니다.').then(() => setEdit(null))}>저장</button>
              </td>
            </tr>
          ) : (
            <tr key={l.id} className={`border-b ${l.is_active ? '' : 'text-slate-400'}`}>
              <td className="py-1.5">{l.name}</td><td>{l.kind_label}</td><td>{l.address}</td><td>{l.is_active ? '사용' : '안 함'}</td>
              <td className="text-right whitespace-nowrap">
                <button className="p-1 text-slate-400 hover:text-slate-700" onClick={() => setEdit(l)}><Pencil size={14} /></button>
                <button className="p-1 text-slate-400 hover:text-red-600" onClick={() => call(`${API}/locations/${l.id}/`, 'DELETE', {}, '지웠습니다 (이력이 있으면 사용 안 함으로 바뀝니다).')}><Trash2 size={14} /></button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Modal>
  );
}

function RackModal({ rack, location, onClose, onSaved, showToast }) {
  const [f, setF] = useState(rack || { name: '', total_u: 42, floor: '', room: '', note: '', location });
  const save = () => apiJson(rack ? `${API}/racks/${rack.id}/` : `${API}/racks/`, jsonBody(rack ? 'PUT' : 'POST', f))
    .then(() => { showToast('랙을 저장했습니다.'); onSaved(); }).catch((e) => showToast(e.message, 'error'));
  const del = () => apiJson(`${API}/racks/${rack.id}/`, jsonBody('DELETE', {}))
    .then(() => { showToast('랙을 지웠습니다.'); onSaved(); }).catch((e) => showToast(e.message, 'error'));
  const t = (k, l, p = {}) => <Field label={l}><input className={input} value={f[k] ?? ''} onChange={(e) => setF({ ...f, [k]: e.target.value })} {...p} /></Field>;
  return (
    <Modal title={rack ? `랙 고치기 · ${rack.name}` : '랙 추가'} onClose={onClose}>
      <div className="grid grid-cols-2 gap-3">{t('name', '랙 이름 *')}{t('total_u', '총 U', { type: 'number', min: 1 })}{t('floor', '층')}{t('room', '구역')}<div className="col-span-2">{t('note', '메모')}</div></div>
      <div className="flex justify-between mt-5">
        <div>{rack && <button className={`${btnGhost} text-red-600`} onClick={del}><Trash2 size={14} /> 랙 지우기</button>}</div>
        <div className="flex gap-2"><button className={btnGhost} onClick={onClose}>취소</button><button className={btnPrimary} onClick={save}>저장</button></div>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// 목록 표 (재고 · 운영 · PM 공통)
// ---------------------------------------------------------------------------
function AssetTable({ rows, cols, onOpen, action }) {
  if (!rows.length) return <div className="text-center text-sm text-slate-400 py-16">장비가 없습니다.</div>;
  return (
    <table className="w-full text-sm">
      <thead className="sticky top-0 bg-slate-50 z-10">
        <tr className="text-left text-xs text-slate-500 border-b border-slate-200">
          {cols.map(([k, l]) => <th key={k} className="px-3 py-2 font-medium whitespace-nowrap">{l}</th>)}{action && <th />}
        </tr>
      </thead>
      <tbody>
        {rows.map((a) => (
          <tr key={a.id} className="border-b border-slate-100 hover:bg-slate-50 cursor-pointer" onClick={() => onOpen(a.id)}>
            {cols.map(([k]) => <td key={k} className="px-3 py-2 whitespace-nowrap">{CELL[k] ? CELL[k](a) : a[k] || '-'}</td>)}
            {action && <td className="px-3 py-1 text-right" onClick={(e) => e.stopPropagation()}>{action(a)}</td>}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
const CELL = {
  mgmt_no: (a) => <span className="font-mono font-bold text-slate-800">{a.mgmt_no}</span>,
  serial_number: (a) => <span className="font-mono text-xs">{a.serial_number}</span>,
  model: (a) => <span>{a.kind_label} · {[a.maker, a.model_name].filter(Boolean).join(' ') || '-'}</span>,
  status: (a) => <Badge a={a} />,
  managers: (a) => <span>{a.manager_main}{a.manager_sub ? <span className="text-slate-400"> / {a.manager_sub}</span> : ''}</span>,
  user: (a) => <span>{a.user_name}{a.dept ? <span className="text-slate-400"> · {a.dept}</span> : ''}</span>,
  next_pm: (a) => a.next_pm ? <span className={PM_CLS[a.pm_state]}>{a.next_pm} {PM_LABEL[a.pm_state]}</span> : <span className="text-slate-300">-</span>,
  source: (a) => <span className={a.source === 'undelivered' ? 'text-amber-700' : 'text-slate-500'}>{a.source_label}</span>,
};

function Filters({ meta, f, setF, extra }) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <div className="relative"><Search size={14} className="absolute left-2.5 top-2.5 text-slate-400" />
        <input className={`${input} pl-8 w-64`} placeholder="관리코드·S/N·모델·hostname·담당자" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} /></div>
      <select className={input} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}><option value="">구분 전체</option>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>
      <select className={input} value={f.team} onChange={(e) => setF({ ...f, team: e.target.value })}><option value="">운영 팀 전체</option>{meta.teams.map((x) => <option key={x}>{x}</option>)}</select>
      <select className={input} value={f.manager} onChange={(e) => setF({ ...f, manager: e.target.value })}><option value="">관리 담당 전체</option>{meta.people.map((x) => <option key={x}>{x}</option>)}</select>
      {extra}
    </div>
  );
}

function useAssets(status, f, tick) {
  const [rows, setRows] = useState([]);
  useEffect(() => {
    const p = new URLSearchParams({ status, ...Object.fromEntries(Object.entries(f).filter(([, v]) => v)) });
    const t = setTimeout(() => apiJson(`${API}/assets/?${p}`).then((d) => setRows(d.assets)).catch(() => {}), 200);
    return () => clearTimeout(t);
  }, [status, f, tick]);
  return rows;
}

const BLANK_F = { q: '', kind: '', team: '', manager: '' };

// ---------------------------------------------------------------------------
// 화면들
// ---------------------------------------------------------------------------
function StockView({ meta, tick, open, refresh, showToast }) {
  const [tab, setTab] = useState('stock');
  const [f, setF] = useState(BLANK_F);
  const [modal, setModal] = useState(null);
  const [log, setLog] = useState([]);
  const [importResult, setImportResult] = useState(null);
  const rows = useAssets('STOCK', f, tick);
  useEffect(() => { if (tab === 'log') apiJson(`${API}/events/`).then((d) => setLog(d.events)).catch(() => {}); }, [tab, tick]);
  const upload = (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    const fd = new FormData();
    fd.append('file', file);
    apiJson(`${API}/import/`, { method: 'POST', body: fd }).then((d) => { setImportResult(d); refresh(); }).catch((err) => showToast(err.message, 'error'));
  };
  const downloadTemplate = () => apiFetch(`${API}/import/template/`).then((r) => r.blob()).then((b) => {
    const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = '사내전산_입고양식.xlsx'; a.click();
  });
  return (
    <>
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex gap-1">
          {[['stock', `재고 ${meta.counts.STOCK ?? 0}`], ['log', '입출고 이력']].map(([k, l]) => (
            <button key={k} onClick={() => setTab(k)} className={`px-3 py-1.5 rounded-lg text-sm font-medium ${tab === k ? 'bg-slate-800 text-white' : 'text-slate-600 hover:bg-slate-200'}`}>{l}</button>
          ))}
        </div>
        <div className="flex gap-2">
          <button className={btnGhost} onClick={downloadTemplate}><Download size={14} /> 엑셀 양식</button>
          <label className={`${btnGhost} cursor-pointer`}><Upload size={14} /> 엑셀로 입고<input type="file" accept=".xlsx" className="hidden" onChange={upload} /></label>
          <button className={btnPrimary} onClick={() => setModal({ t: 'new' })}><Plus size={14} /> 입고 등록</button>
        </div>
      </div>
      {tab === 'stock' ? <>
        <Filters meta={meta} f={f} setF={setF} />
        <div className="flex-1 min-h-0 overflow-auto bg-white rounded-2xl border border-slate-200">
          <AssetTable rows={rows} onOpen={open}
            cols={[['mgmt_no', '관리코드'], ['serial_number', 'S/N'], ['model', '구분·모델'], ['location_name', '창고'], ['team', '운영 팀'], ['managers', '관리 담당 정/부'], ['source', '출처'], ['purchased_on', '구매일']]}
            action={(a) => <button className={btnGhost} onClick={() => setModal({ t: 'out', a })}><ArrowRightLeft size={14} /> 출고</button>} />
        </div>
      </> : (
        <div className="flex-1 min-h-0 overflow-auto bg-white rounded-2xl border border-slate-200">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-slate-50"><tr className="text-left text-xs text-slate-500 border-b">{['일자', '관리코드', '종류', '출발 → 도착', '상대', '메모', '처리자'].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
            <tbody>{log.map((e) => (
              <tr key={e.id} className="border-b border-slate-100 hover:bg-slate-50 cursor-pointer" onClick={() => open(e.asset)}>
                <td className="px-3 py-2 whitespace-nowrap">{e.date}</td><td className="px-3 font-mono font-bold">{e.mgmt_no}</td>
                <td className={`px-3 whitespace-nowrap ${e.kind.startsWith('IN') ? 'text-orange-700' : e.kind === 'MOVE' ? 'text-slate-500' : 'text-blue-700'}`}>{e.kind_label}</td>
                <td className="px-3 text-xs text-slate-600">{e.from_where || '-'} → {e.to_where || '-'}</td><td className="px-3">{e.party}</td>
                <td className="px-3 text-xs text-slate-500 max-w-xs truncate" title={e.note}>{e.note}</td><td className="px-3 text-xs">{e.by}</td>
              </tr>))}</tbody>
          </table>
        </div>
      )}
      {modal?.t === 'new' && <AssetForm isNew meta={meta} onClose={() => setModal(null)}
        onSave={(f2) => apiJson(`${API}/assets/`, jsonBody('POST', f2)).then((d) => { showToast(`${d.asset.mgmt_no} 입고했습니다.`); setModal(null); refresh(); }).catch((e) => showToast(e.message, 'error'))} />}
      {modal?.t === 'out' && <EventModal meta={meta} asset={modal.a} kind="OUT_ASSIGN" onDone={() => { setModal(null); refresh(); }} onClose={() => setModal(null)} showToast={showToast} />}
      {importResult && (
        <Modal title="엑셀 입고 결과" onClose={() => setImportResult(null)}>
          <p className="text-sm">등록 <b>{importResult.created}</b>대{importResult.errors.length ? <>, 오류 <b className="text-red-600">{importResult.errors.length}</b>줄 (오류 줄은 등록하지 않았습니다)</> : ''}</p>
          <ul className="mt-3 text-xs text-red-600 space-y-1">{importResult.errors.map((e) => <li key={e.row}>{e.row}번째 줄: {e.error}</li>)}</ul>
        </Modal>
      )}
    </>
  );
}

function OpsView({ meta, tick, open, refresh, showToast }) {
  const [tab, setTab] = useState('ASSIGNED');
  const [f, setF] = useState(BLANK_F);
  const [modal, setModal] = useState(null);
  const rows = useAssets(tab, f, tick);
  const cols = tab === 'ASSIGNED'
    ? [['mgmt_no', '관리코드'], ['serial_number', 'S/N'], ['model', '구분·모델'], ['user', '사용자·부서'], ['location_name', '사무실'], ['team', '운영 팀'], ['managers', '관리 담당 정/부'], ['next_pm', '다음 PM']]
    : [['mgmt_no', '관리코드'], ['serial_number', 'S/N'], ['model', '모델'], ['hostname', 'hostname'], ['ip', 'IP'], ['where', '위치·랙'], ['purpose', '용도'], ['team', '운영 팀'], ['managers', '관리 담당 정/부'], ['next_pm', '다음 PM']];
  return (
    <>
      <div className="flex gap-1">
        {[['ASSIGNED', `개인 지급 PC ${meta.counts.ASSIGNED ?? 0}`], ['INSERVICE', `사내 서버 ${meta.counts.INSERVICE ?? 0}`]].map(([k, l]) => (
          <button key={k} onClick={() => setTab(k)} className={`px-3 py-1.5 rounded-lg text-sm font-medium ${tab === k ? 'bg-slate-800 text-white' : 'text-slate-600 hover:bg-slate-200'}`}>{l}</button>
        ))}
      </div>
      <Filters meta={meta} f={f} setF={setF} />
      <div className="flex-1 min-h-0 overflow-auto bg-white rounded-2xl border border-slate-200">
        <AssetTable rows={rows} cols={cols} onOpen={open} action={(a) => (
          <div className="flex gap-1 justify-end">
            {tab === 'ASSIGNED' && <button className={btnGhost} onClick={() => setModal({ a, kind: 'REASSIGN' })}><UserRoundCog size={14} /> 사용자 변경</button>}
            <button className={btnGhost} onClick={() => setModal({ a, kind: 'IN_RETURN' })}><Undo2 size={14} /> 회수</button>
          </div>
        )} />
      </div>
      {modal && <EventModal meta={meta} asset={modal.a} kind={modal.kind} onDone={() => { setModal(null); refresh(); }} onClose={() => setModal(null)} showToast={showToast} />}
    </>
  );
}

function RackView({ meta, tick, open, refresh, showToast }) {
  const places = meta.locations.filter((l) => l.kind === 'ROOM' || l.kind === 'IDC').sort((x, y) => (x.kind === y.kind ? 0 : x.kind === 'ROOM' ? -1 : 1));
  const [locId, setLocId] = useState(null);
  const [rackId, setRackId] = useState(null);
  const [racks, setRacks] = useState([]);
  const [loose, setLoose] = useState([]);
  const [modal, setModal] = useState(null);
  const loc = places.find((p) => p.id === locId) || places[0];
  useEffect(() => {
    if (!loc) return;
    apiJson(`${API}/racks/?location=${loc.id}`).then((d) => setRacks(d.racks)).catch(() => {});
    apiJson(`${API}/assets/?status=INSERVICE,STOCK&kind=server`).then((d) => setLoose(d.assets.filter((a) => a.kind === 'server' && !a.rack && (a.status === 'STOCK' || a.location === loc.id)))).catch(() => {});
  }, [loc?.id, tick]); // eslint-disable-line react-hooks/exhaustive-deps
  const rack = racks.find((r) => r.id === rackId) || racks[0];
  const servers = (rack?.assets || []).map((a) => ({ ...a, hostname: a.hostname || a.mgmt_no, status: 'OPER', specs: { asset_type: 'server' } }));
  const place = (u) => setModal({ t: 'pick', u });
  return (
    <div className="flex-1 min-h-0 flex gap-3">
      <div className="w-56 shrink-0 bg-white rounded-2xl border border-slate-200 p-3 overflow-y-auto">
        <div className="text-xs font-bold text-slate-500 mb-2">사내 전산실 · 외부 IDC</div>
        {!places.length && <p className="text-xs text-slate-400">위치 관리에서 사내 전산실·외부 IDC 위치를 먼저 추가해 주세요.</p>}
        {places.map((p) => (
          <div key={p.id} className="mb-2">
            <button onClick={() => { setLocId(p.id); setRackId(null); }} className={`w-full text-left px-2 py-1.5 rounded-lg text-sm font-medium ${loc?.id === p.id ? 'bg-violet-50 text-violet-700' : 'text-slate-700 hover:bg-slate-50'}`}>
              {p.name}<span className="text-xs text-slate-400 ml-1">{p.kind_label}</span>
            </button>
            {loc?.id === p.id && racks.map((r) => (
              <button key={r.id} onClick={() => setRackId(r.id)} className={`w-full text-left pl-5 pr-2 py-1 rounded text-xs ${rack?.id === r.id ? 'text-violet-700 font-bold' : 'text-slate-500 hover:text-slate-800'}`}>
                {r.name} <span className="text-slate-400">{r.used_u}/{r.total_u}U</span>
              </button>
            ))}
          </div>
        ))}
        {loc && <button className={`${btnGhost} w-full justify-center mt-2`} onClick={() => setModal({ t: 'rack' })}><Plus size={14} /> 랙 추가</button>}
      </div>
      {rack ? (
        <RackDiagram rack={{ ...rack, total_u_space: rack.total_u }} servers={servers} onEmptyUClick={place}
          onServerClick={(s) => open(s.id)} onRackNameClick={() => setModal({ t: 'rack', rack })}
          onCopyImage={() => showToast('사내 전산 랙은 그림 복사를 지원하지 않습니다.', 'warning')} />
      ) : loc && <div className="flex-1 flex items-center justify-center text-sm text-slate-400 bg-white rounded-2xl border border-slate-200">{loc.name}에 랙이 없습니다. [랙 추가]로 만들어 주세요.</div>}
      {rack && (
        <div className="flex-1 min-w-0 bg-white rounded-2xl border border-slate-200 p-4 overflow-y-auto">
          <div className="flex items-center justify-between">
            <h3 className="font-bold text-slate-800">{loc.name} › {rack.name}</h3>
            <button className={btnGhost} onClick={() => setModal({ t: 'rack', rack })}><Pencil size={14} /> 랙 고치기</button>
          </div>
          <p className="text-xs text-slate-500 mt-1">{[rack.floor, rack.room].filter(Boolean).join(' · ')} {rack.total_u}U · 사용 {rack.used_u}U · 빈 U를 누르면 서버를 넣습니다.</p>
          <AssetTable rows={rack.assets.slice().sort((x, y) => y.start_u - x.start_u)} onOpen={open}
            cols={[['start_u', 'U'], ['mgmt_no', '관리코드'], ['hostname', 'hostname'], ['model', '모델'], ['purpose', '용도'], ['managers', '관리 담당']]} />
          <h4 className="font-bold text-sm text-slate-700 mt-5 mb-1">랙에 없는 서버</h4>
          <p className="text-xs text-slate-500 mb-2">이 위치에서 운영 중이지만 랙 자리가 없는 서버와 재고 서버입니다.</p>
          <AssetTable rows={loose} onOpen={open} cols={[['mgmt_no', '관리코드'], ['model', '모델'], ['status', '상태'], ['location_name', '위치']]} />
        </div>
      )}
      {modal?.t === 'rack' && <RackModal rack={modal.rack} location={loc?.id} onClose={() => setModal(null)} showToast={showToast}
        onSaved={() => { setModal(null); setRackId(null); refresh(); }} />}
      {modal?.t === 'pick' && (
        <Modal title={`${rack.name} U${modal.u}에 넣을 서버`} onClose={() => setModal(null)}>
          {!loose.length && <p className="text-sm text-slate-500">넣을 수 있는 서버가 없습니다. 재고 서버를 입고하거나, 운영 서버의 위치를 이곳으로 옮겨 주세요.</p>}
          {loose.map((a) => (
            <button key={a.id} className="w-full text-left border border-slate-200 rounded-lg px-3 py-2 mb-1.5 hover:bg-violet-50"
              onClick={() => setModal({ t: 'event', a, u: modal.u, kind: a.status === 'STOCK' ? 'OUT_SERVER' : 'MOVE' })}>
              <span className="font-mono font-bold">{a.mgmt_no}</span> <span className="text-sm text-slate-600">{a.model_name}</span> <Badge a={a} />
            </button>
          ))}
        </Modal>
      )}
      {modal?.t === 'event' && <EventModal meta={meta} asset={modal.a} kind={modal.kind}
        preset={{ location: loc.id, rack: rack.id, start_u: modal.u, size_u: modal.a.size_u || 1 }}
        onDone={() => { setModal(null); refresh(); }} onClose={() => setModal(null)} showToast={showToast} />}
    </div>
  );
}

function PMView({ meta, tick, open, refresh, showToast }) {
  const [rows, setRows] = useState([]);
  const [only, setOnly] = useState('');
  const [modal, setModal] = useState(null);
  useEffect(() => { apiJson(`${API}/pm/due/`).then((d) => setRows(d.assets)).catch(() => {}); }, [tick]);
  const n = (s) => rows.filter((r) => r.pm_state === s).length;
  const shown = only ? rows.filter((r) => r.pm_state === only) : rows;
  return (
    <>
      <div className="flex items-center gap-2">
        {[['', `전체 ${rows.length}`], ['over', `지남 ${n('over')}`], ['due', `30일 이내 ${n('due')}`], ['ok', `여유 ${n('ok')}`]].map(([k, l]) => (
          <button key={k} onClick={() => setOnly(k)} className={`px-3 py-1.5 rounded-lg text-sm font-medium ${only === k ? 'bg-slate-800 text-white' : 'text-slate-600 hover:bg-slate-200'}`}>{l}</button>
        ))}
        <span className="text-xs text-slate-500 ml-2">PM 주기가 있는 운영 장비(개인 지급·사내 서버). 다음 예정일 = 마지막 PM(없으면 지급·투입일) + 주기</span>
      </div>
      <div className="flex-1 min-h-0 overflow-auto bg-white rounded-2xl border border-slate-200">
        <AssetTable rows={shown} onOpen={open}
          cols={[['next_pm', '다음 PM'], ['mgmt_no', '관리코드'], ['model', '구분·모델'], ['status', '상태'], ['where', '위치'], ['user', '사용자'], ['team', '운영 팀'], ['managers', '관리 담당 정/부']]}
          action={(a) => <button className={btnGhost} onClick={() => setModal(a)}><Wrench size={14} /> PM 기록</button>} />
      </div>
      {modal && <PMModal meta={meta} asset={modal} onDone={() => { setModal(null); refresh(); }} onClose={() => setModal(null)} showToast={showToast} />}
    </>
  );
}

// ---------------------------------------------------------------------------
// 현황 (2026-12-29 박정식) — 상단 '사내 전산'을 바로 누르면 여는 화면
//  H/W 경고는 자리만: 수집 방식(제조사 관리 도구 API — iLO·iDRAC 등 / SNMP)이 정해지면 /api/corpit/home/ 의 alerts 로 채운다
//  alerts 한 줄 = { id, asset, mgmt_no, where, severity: 'critical'|'warning'|'info', message, collected_at, source }
// ---------------------------------------------------------------------------
const SEV = { critical: ['심각', 'bg-red-50 text-red-700 border-red-200'], warning: ['경고', 'bg-amber-50 text-amber-700 border-amber-200'], info: ['정보', 'bg-slate-50 text-slate-600 border-slate-200'] };
const VENDOR_COLS = [['company', '업체명'], ['sales_name', '영업 담당'], ['sales_phone', '영업 전화'], ['maint_name', '유지보수 담당'], ['maint_phone', '유지보수 전화'], ['note', '메모']];

function Stat({ label, value, sub, tone }) {
  return (
    <div className="bg-white rounded-2xl border border-slate-200 px-5 py-4">
      <div className="text-xs text-slate-500">{label}</div>
      <div className={`text-3xl font-bold mt-1 ${tone || 'text-slate-800'}`}>{value}</div>
      {sub && <div className="text-xs text-slate-500 mt-1">{sub}</div>}
    </div>
  );
}

function VendorTable({ rows, setRows, showToast }) {
  const [edit, setEdit] = useState(null);       // { id | 'new', ...값 }
  const call = (url, method, payload) => apiJson(url, jsonBody(method, payload)).then((d) => { setRows(d.vendors); return d; });
  const save = () => {
    const isNew = edit.id === 'new';
    call(isNew ? `${API}/vendors/` : `${API}/vendors/${edit.id}/`, isNew ? 'POST' : 'PUT', edit)
      .then(() => { showToast(`${edit.category} 연락처를 저장했습니다.`); setEdit(null); })
      .catch((e) => showToast(e.message, 'error'));
  };
  const [confirmDel, setConfirmDel] = useState(null);
  const del = (v) => {
    setConfirmDel(null);
    call(`${API}/vendors/${v.id}/`, 'DELETE', {}).then(() => showToast(`${v.category} 항목을 지웠습니다.`)).catch((e) => showToast(e.message, 'error'));
  };
  const move = (v, dir) => call(`${API}/vendors/${v.id}/move/`, 'POST', { dir }).catch((e) => showToast(e.message, 'error'));
  const cell = 'px-3 py-2 align-middle';
  const editRow = (
    <tr className="bg-teal-50/40 border-b border-slate-100">
      <td className={cell}><input autoFocus className={`${input} w-28 font-bold`} placeholder="항목" value={edit?.category || ''} onChange={(e) => setEdit({ ...edit, category: e.target.value })} /></td>
      {VENDOR_COLS.map(([k, l]) => (
        <td key={k} className={cell}><input className={`${input} w-full`} placeholder={l} value={edit?.[k] || ''} onChange={(e) => setEdit({ ...edit, [k]: e.target.value })}
          onKeyDown={(e) => { if (e.key === 'Enter') save(); if (e.key === 'Escape') setEdit(null); }} /></td>
      ))}
      <td className={`${cell} text-right whitespace-nowrap`}>
        <button className={btnPrimary} onClick={save}><Check size={14} /> 저장</button>
        <button className="p-2 text-slate-400 hover:text-slate-700" onClick={() => setEdit(null)} title="취소"><X size={14} /></button>
      </td>
    </tr>
  );
  return (
    <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
      <div className="flex items-center justify-between px-5 py-3 border-b border-slate-200">
        <div>
          <h3 className="font-bold text-slate-800 flex items-center gap-2"><Phone size={16} className="text-teal-600" /> 외주 업체 연락처</h3>
          <p className="text-xs text-slate-500 mt-0.5">회사 전산 시스템의 외주 항목별 대표 연락처입니다. 연필을 눌러 고치고, 화살표로 순서를 바꿉니다.</p>
        </div>
        <button className={btnGhost} onClick={() => setEdit({ id: 'new', category: '' })}><Plus size={14} /> 항목 추가</button>
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-slate-50">
            <tr className="text-left text-xs text-slate-500 border-b border-slate-200">
              <th className="px-3 py-2 font-medium" rowSpan={2}>항목</th><th className="px-3 py-2 font-medium" rowSpan={2}>업체명</th>
              <th className="px-3 pt-2 font-medium text-center border-l border-slate-200" colSpan={2}>영업</th>
              <th className="px-3 pt-2 font-medium text-center border-l border-slate-200" colSpan={2}>유지보수</th>
              <th className="px-3 py-2 font-medium border-l border-slate-200" rowSpan={2}>메모</th><th rowSpan={2} />
            </tr>
            <tr className="text-left text-xs text-slate-400 border-b border-slate-200">
              <th className="px-3 pb-2 font-normal border-l border-slate-200">이름</th><th className="px-3 pb-2 font-normal">전화</th>
              <th className="px-3 pb-2 font-normal border-l border-slate-200">이름</th><th className="px-3 pb-2 font-normal">전화</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((v, i) => edit?.id === v.id ? <Fragment key={v.id}>{editRow}</Fragment> : (
              <tr key={v.id} className="border-b border-slate-100 hover:bg-slate-50 group">
                <td className={`${cell} font-bold text-slate-800 whitespace-nowrap`}>{v.category}</td>
                <td className={cell}>{v.company || <span className="text-slate-300">-</span>}</td>
                <td className={`${cell} border-l border-slate-100`}>{v.sales_name || <span className="text-slate-300">-</span>}</td>
                <td className={`${cell} font-mono text-xs whitespace-nowrap`}>{v.sales_phone}</td>
                <td className={`${cell} border-l border-slate-100`}>{v.maint_name || <span className="text-slate-300">-</span>}</td>
                <td className={`${cell} font-mono text-xs whitespace-nowrap`}>{v.maint_phone}</td>
                <td className={`${cell} text-xs text-slate-500 border-l border-slate-100`}>{v.note}</td>
                <td className={`${cell} text-right whitespace-nowrap`}>
                  <span className="text-[11px] text-slate-400 mr-2 hidden xl:inline" title="마지막 수정">{v.updated_by}{v.updated_at ? ` · ${v.updated_at.slice(0, 10)}` : ''}</span>
                  <button className="p-1.5 text-slate-400 hover:text-slate-700 disabled:opacity-30" disabled={i === 0} onClick={() => move(v, 'up')} title="위로"><ArrowUp size={14} /></button>
                  <button className="p-1.5 text-slate-400 hover:text-slate-700 disabled:opacity-30" disabled={i === rows.length - 1} onClick={() => move(v, 'down')} title="아래로"><ArrowDown size={14} /></button>
                  <button className="p-1.5 text-slate-400 hover:text-teal-700" onClick={() => setEdit({ ...v })} title="고치기"><Pencil size={14} /></button>
                  <button className="p-1.5 text-slate-400 hover:text-red-600" onClick={() => (v.company || v.sales_name || v.maint_name ? setConfirmDel(v) : del(v))} title="지우기"><Trash2 size={14} /></button>
                </td>
              </tr>
            ))}
            {edit?.id === 'new' && editRow}
            {!rows.length && edit?.id !== 'new' && <tr><td colSpan={8} className="text-center text-sm text-slate-400 py-8">항목이 없습니다. [항목 추가]로 서버·NETWORK·GW 등을 넣어 주세요.</td></tr>}
          </tbody>
        </table>
      </div>
      {confirmDel && (
        <Modal title="외주 연락처 지우기" onClose={() => setConfirmDel(null)}>
          <p className="text-sm text-slate-700"><b>{confirmDel.category}</b> 항목과 연락처({confirmDel.company || '업체명 없음'})를 지웁니다. 변경 이력에는 남습니다.</p>
          <div className="flex justify-end gap-2 mt-5">
            <button className={btnGhost} onClick={() => setConfirmDel(null)}>취소</button>
            <button className={`${btnPrimary} !bg-red-600`} onClick={() => del(confirmDel)}>지우기</button>
          </div>
        </Modal>
      )}
    </div>
  );
}

function HomeView({ tick, open, showToast }) {
  const [d, setD] = useState(null);
  const [vendorRows, setVendorRows] = useState([]);
  useEffect(() => {
    apiJson(`${API}/home/`).then((x) => { setD(x); setVendorRows(x.vendors); }).catch((e) => showToast(e.message, 'error'));
  }, [tick, showToast]);
  if (!d) return <div className="flex-1 flex items-center justify-center text-sm text-slate-400">불러오는 중…</div>;
  const c = d.counts;
  const group = (kinds) => d.places.filter((p) => kinds.includes(p.kind));
  const place = (p, main, sub) => (
    <div key={p.id} className="flex items-center justify-between py-2 border-b border-slate-100 last:border-0 text-sm">
      <span className="text-slate-700">{p.name}<span className="text-xs text-slate-400 ml-1.5">{p.kind_label}</span></span>
      <span className="text-slate-800 font-semibold">{main}{sub && <span className="text-xs text-slate-400 font-normal ml-1.5">{sub}</span>}</span>
    </div>
  );
  return (
    <div className="flex-1 min-h-0 overflow-y-auto flex flex-col gap-4 pb-6">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <Stat label="사내 서버 운영" value={c.INSERVICE} sub="사내 전산실·외부 IDC" tone="text-violet-700" />
        <Stat label="개인 지급 PC" value={c.ASSIGNED} sub="사무실" tone="text-blue-700" />
        <Stat label="재고" value={c.STOCK} sub="창고" tone="text-orange-700" />
        <Stat label="PM 지남 · 30일 이내" value={<>{d.pm.over}<span className="text-slate-300 mx-1">·</span><span className="text-orange-600">{d.pm.due}</span></>}
          sub="사내 전산 › PM에서 기록" tone={d.pm.over ? 'text-red-600' : 'text-slate-800'} />
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 overflow-hidden">
        <div className="flex items-center justify-between px-5 py-3 border-b border-slate-200">
          <h3 className="font-bold text-slate-800 flex items-center gap-2"><AlertTriangle size={16} className="text-red-500" /> H/W 경고</h3>
          {!d.alerts_ready && <span className="text-xs px-2 py-0.5 rounded-full bg-slate-100 text-slate-500 border border-slate-200">수집 준비 중</span>}
        </div>
        <table className="w-full text-sm">
          <thead className="bg-slate-50"><tr className="text-left text-xs text-slate-500 border-b border-slate-200">
            {['장비', '위치·랙', '심각도', '내용', '수집 시각', '출처'].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}
          </tr></thead>
          <tbody>
            {d.alerts.map((a) => (
              <tr key={a.id} className="border-b border-slate-100 hover:bg-slate-50 cursor-pointer" onClick={() => a.asset && open(a.asset)}>
                <td className="px-3 py-2 font-mono font-bold">{a.mgmt_no}</td><td className="px-3 text-xs">{a.where}</td>
                <td className="px-3"><span className={`px-2 py-0.5 rounded-full border text-xs ${(SEV[a.severity] || SEV.info)[1]}`}>{(SEV[a.severity] || SEV.info)[0]}</span></td>
                <td className="px-3">{a.message}</td><td className="px-3 text-xs">{a.collected_at}</td><td className="px-3 text-xs">{a.source}</td>
              </tr>
            ))}
            {!d.alerts.length && (
              <tr><td colSpan={6} className="text-center py-10">
                <div className="text-sm text-slate-500">{d.alerts_ready ? '지금 경고가 없습니다.' : '서버 경고 수집은 아직 연결되지 않았습니다.'}</div>
                {!d.alerts_ready && <div className="text-xs text-slate-400 mt-1">제조사 관리 도구(HPE iLO · Dell iDRAC 등) API 또는 SNMP로 받도록 연결하면 여기에 표시됩니다.</div>}
              </td></tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        {[[['ROOM', 'IDC'], '사내 전산실 · 외부 IDC', (p) => place(p, `서버 ${p.servers}`, `랙 실장 ${p.racked}`)],
          [['OFFICE'], '사무실', (p) => place(p, `PC ${p.pcs}`)],
          [['WAREHOUSE'], '창고', (p) => place(p, `재고 ${p.stock}`)]].map(([kinds, title, row]) => (
          <div key={title} className="bg-white rounded-2xl border border-slate-200 px-5 py-3">
            <h3 className="font-bold text-sm text-slate-700 mb-1">{title}</h3>
            {group(kinds).map(row)}
            {!group(kinds).length && <p className="text-xs text-slate-400 py-2">위치가 없습니다. [위치 관리]에서 추가해 주세요.</p>}
          </div>
        ))}
      </div>

      <VendorTable rows={vendorRows} setRows={setVendorRows} showToast={showToast} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// 사내 입고 → 재고로 돌리기 (Intake.jsx 에서 씀)
// ---------------------------------------------------------------------------
export function ToCorpStockModal({ server, onClose, onDone, showToast: rawToast }) {
  const showToast = useStableToast(rawToast);
  const [meta, setMeta] = useState(null);
  const [f, setF] = useState({ kind: server.asset_type === 'server' ? 'server' : 'etc', team: '', manager_main: '', manager_sub: '' });
  useEffect(() => { apiJson(`${API}/`).then(setMeta).catch((e) => showToast(e.message, 'error')); }, [showToast]);
  const save = () => apiJson(`${API}/from-intake/${server.id}/`, jsonBody('POST', f))
    .then((d) => { showToast(`사내 전산 재고 ${d.asset.mgmt_no}로 돌렸습니다.`); onDone(d.asset); }).catch((e) => showToast(e.message, 'error'));
  return (
    <Modal title="사내 전산 재고로 돌리기 (납품 미진행)" onClose={onClose}>
      <p className="text-xs text-slate-500 mb-3">
        {server.hostname || server.model_name} · S/N {server.serial_number || '없음'} — 관리코드를 새로 받고 사내 전산 › 입출고·재고에서 관리합니다.
        원래 PJT 코드는 입고 이력 메모에만 남고, 사내 입고 랙에서는 빠져 '넘긴 장비' 기록으로 남습니다.
      </p>
      {meta && <>
        <datalist id="corp-teams">{meta.teams.map((x) => <option key={x} value={x} />)}</datalist>
        <datalist id="corp-people">{meta.people.map((x) => <option key={x} value={x} />)}</datalist>
        <div className="grid grid-cols-2 gap-3">
          <Field label="구분" req><select className={input} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{KINDS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          <Field label="입고 창고" req><LocSelect value={f.location} onChange={(v) => setF({ ...f, location: v })} locations={meta.locations} kinds={['WAREHOUSE']} /></Field>
          <Field label="운영 팀" req><input className={input} list="corp-teams" value={f.team} onChange={(e) => setF({ ...f, team: e.target.value })} /></Field>
          <Field label="관리 담당 (정)" req><input className={input} list="corp-people" value={f.manager_main} onChange={(e) => setF({ ...f, manager_main: e.target.value })} /></Field>
          <Field label="관리 담당 (부)"><input className={input} list="corp-people" value={f.manager_sub} onChange={(e) => setF({ ...f, manager_sub: e.target.value })} /></Field>
        </div>
      </>}
      <div className="flex justify-end gap-2 mt-5">
        <button className={btnGhost} onClick={onClose}>취소</button>
        <button className={btnPrimary} disabled={!server.serial_number} onClick={save}>재고로 돌리기</button>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
const TITLES = { corphome: '사내 전산 현황', corpstock: '입출고·재고', stock: '사내 재고 (입출고·재고)', corpops: '사내 운영', corprack: '랙 레이아웃', corppm: 'PM' };
const EMPTY_META = { locations: [], racks: [], teams: [], people: [], counts: {} };

export default function CorpIT({ view, showToast: rawToast, askDelete }) {
  const showToast = useStableToast(rawToast);
  const [meta, setMeta] = useState(EMPTY_META);
  const [tick, setTick] = useState(0);
  const [openId, setOpenId] = useState(null);
  const [locModal, setLocModal] = useState(false);
  const loadMeta = useCallback(() => apiJson(`${API}/`).then(setMeta).catch((e) => showToast(e.message, 'error')), [showToast]);
  useEffect(() => { loadMeta(); }, [loadMeta, tick]);
  const refresh = () => setTick((t) => t + 1);
  const props = { meta, tick, open: setOpenId, refresh, showToast };
  const kind = view === 'stock' ? 'corpstock' : view;
  const summary = useMemo(() => [['STOCK', '재고'], ['ASSIGNED', '개인 지급'], ['INSERVICE', '사내 서버']].map(([k, l]) => `${l} ${meta.counts[k] ?? 0}`).join(' · '), [meta]);
  return (
    <div className="flex-1 flex flex-col min-h-0 p-4 gap-3">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div>
          <h2 className="text-xl font-bold text-slate-800 flex items-center gap-2"><MenuIcon view={view} size={22} /> {TITLES[view]}</h2>
          <p className="text-xs text-slate-500 mt-0.5">사내 전산 장비 = 관리코드 + H/W S/N · {summary}</p>
        </div>
        <button className={btnGhost} onClick={() => setLocModal(true)}><MapPin size={14} /> 위치 관리</button>
      </div>
      {!meta.locations.some((l) => l.kind === 'WAREHOUSE') && (
        <div className="text-sm bg-amber-50 border border-amber-200 text-amber-800 rounded-xl px-4 py-2">
          창고 위치가 없습니다. [위치 관리]에서 창고·사무실·사내 전산실·외부 IDC를 먼저 추가해 주세요.
        </div>
      )}
      {kind === 'corphome' && <HomeView {...props} />}
      {kind === 'corpstock' && <StockView {...props} />}
      {kind === 'corpops' && <OpsView {...props} />}
      {kind === 'corprack' && <RackView {...props} />}
      {kind === 'corppm' && <PMView {...props} />}
      {openId && <AssetDrawer id={openId} meta={meta} onClose={() => setOpenId(null)} onChanged={refresh} showToast={showToast} askDelete={askDelete} />}
      {locModal && <LocationModal meta={meta} onClose={() => setLocModal(false)} reload={loadMeta} showToast={showToast} />}
    </div>
  );
}


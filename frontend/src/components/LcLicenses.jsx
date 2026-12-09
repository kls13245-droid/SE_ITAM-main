import { useEffect, useRef, useState } from 'react';
import {
  Plus, Search, KeyRound, Eye, Copy, Trash2, Pencil, History, AlertTriangle, CalendarPlus, Server, Loader2, FileKey2,
} from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { Badge, Dday, Field, Modal } from './lifecycleUi';
import { STATUS_STYLE, btnDanger, btnGhost, btnPrimary, btnSmall, fmtDate, fmtDateTime, input, td, th } from './lifecycleStyle';

/*
 * S/W 관리대장 (2026-12-09): 고객사에 납품한 구매 S/W의 영구·구독 라이선스.
 *  - 기간은 고치지 않고 줄로 쌓는다 (구독 갱신·유지보수 연장 = 기간 추가). 지금 만료일·상태는 서버가 계산.
 *  - 할당: 어느 장비(S/N)·VM에 몇 개를 썼는지. OEM·DSP는 장비 귀속이라 S/N 필수, 옮기면 경고.
 *  - 키: 끝 4자리만 보이고 '보기'·'복사'를 누를 때마다 열람 기록이 남는다.
 */
const KIND_TABS = [['', '전체'], ['subscription', '구독'], ['perpetual', '영구']];

export default function LcLicenses({ opts, showToast, askDelete }) {
  const [kind, setKind] = useState('');
  const [q, setQ] = useState('');
  const [retired, setRetired] = useState(false);
  const [rows, setRows] = useState(null);
  const [form, setForm] = useState(null);      // 새로 만들기·고치기 대상
  const [openId, setOpenId] = useState(null);  // 상세

  const load = () => {
    const p = new URLSearchParams({ ...(kind ? { kind } : {}), ...(q ? { q } : {}), ...(retired ? { retired: '1' } : {}) });
    apiJson(`/api/lifecycle/licenses/?${p}`).then(r => setRows(r.licenses)).catch(e => showToast(e.message, 'error'));
  };
  useEffect(() => { const t = setTimeout(load, q ? 250 : 0); return () => clearTimeout(t); }, [kind, q, retired]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex bg-white border border-slate-200 rounded-lg p-1">
          {KIND_TABS.map(([k, label]) => (
            <button key={k} onClick={() => setKind(k)}
              className={`px-3 py-1 rounded-md text-sm ${kind === k ? 'bg-indigo-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>{label}</button>
          ))}
        </div>
        <div className="relative w-72">
          <Search size={14} className="absolute left-2.5 top-2.5 text-slate-400" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="제품·현장·PJT·호스트·S/N" className={`${input} pl-8 py-1.5`} />
        </div>
        <label className="text-sm text-slate-600 flex items-center gap-1.5"><input type="checkbox" checked={retired} onChange={e => setRetired(e.target.checked)} /> 폐기 포함</label>
        <button className={`${btnPrimary} ml-auto`} onClick={() => setForm({ kind: kind || 'subscription', basis: 'core', quantity: 0 })}>
          <Plus size={16} /> 라이선스 추가
        </button>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl overflow-auto">
        <table className="min-w-full">
          <thead className="bg-slate-50 border-b border-slate-200">
            <tr><th className={th}>유형</th><th className={th}>제품</th><th className={th}>현장·PJT</th><th className={th}>수량 (사용/보유)</th>
              <th className={th}>만료·지원 종료</th><th className={th}>상태</th><th className={th}>키</th></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows === null && <tr><td colSpan={7} className="p-6 text-center text-slate-400"><Loader2 className="inline animate-spin" size={18} /></td></tr>}
            {rows?.length === 0 && <tr><td colSpan={7} className="p-6 text-center text-sm text-slate-400">라이선스가 없습니다. 오른쪽 위 <b>라이선스 추가</b> 또는 <b>monday 이관</b>으로 넣어 주세요.</td></tr>}
            {rows?.map(l => (
              <tr key={l.id} className="hover:bg-indigo-50/40 cursor-pointer" onClick={() => setOpenId(l.id)}>
                <td className={td}><Badge className={l.kind === 'subscription' ? 'bg-sky-50 text-sky-700 border-sky-200' : 'bg-violet-50 text-violet-700 border-violet-200'}>{l.kind_label}</Badge>
                  {l.form_label && <span className="ml-1 text-[11px] text-slate-400">{l.form_label}</span>}</td>
                <td className={td}><div className="font-medium text-slate-800">{[l.product_name, l.version, l.edition].filter(Boolean).join(' ')}</div>
                  {l.product_cis ? <div className="text-[11px] text-slate-400">CIS {l.product_cis}</div> : <div className="text-[11px] text-amber-600">CIS 품목 미연결</div>}</td>
                <td className={td}><div>{l.name || '-'}</div><div className="text-[11px] text-slate-400">{l.pjt_code || l.customer || 'PJT 미연결'}</div></td>
                <td className={td}><span className={l.over ? 'text-red-600 font-semibold' : ''}>{l.used} / {l.quantity}</span> <span className="text-xs text-slate-400">{l.basis_label}</span>
                  {l.over && <AlertTriangle size={13} className="inline ml-1 text-red-500" />}</td>
                <td className={td}>{fmtDate(l.end)} <Dday days={l.days_left} /></td>
                <td className={td}><Badge className={STATUS_STYLE[l.status]}>{l.status_label}</Badge></td>
                <td className={td}>{l.key_count ? <span className="text-xs text-slate-500 flex items-center gap-1"><KeyRound size={12} />{l.key_count}</span> : '-'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {form && <LicenseForm opts={opts} value={form} showToast={showToast} onClose={() => setForm(null)}
        onSaved={(l) => { setForm(null); load(); setOpenId(l.id); }} />}
      {openId && !form && <LicenseDetail id={openId} opts={opts} showToast={showToast} askDelete={askDelete}
        onClose={() => { setOpenId(null); load(); }} onEdit={(l) => setForm(l)} onDeleted={() => { setOpenId(null); load(); }} />}
    </div>
  );
}

// ---------------------------------------------------------------------------
// PJT 코드 고르기 (기준정보 PJT 코드 자동 완성, 등록된 코드만)
// ---------------------------------------------------------------------------
function PjtPicker({ value, onChange }) {
  const [q, setQ] = useState(value || '');
  const [hits, setHits] = useState([]);
  const [open, setOpen] = useState(false);
  const seq = useRef(0);
  useEffect(() => {
    if (!open || q.length < 2) return undefined;
    const n = ++seq.current;
    const t = setTimeout(() => apiJson(`/api/core/pjt-codes/search/?all=1&q=${encodeURIComponent(q)}`)
      .then(r => { if (n === seq.current) setHits(r.codes); }).catch(() => {}), 200);
    return () => clearTimeout(t);
  }, [q, open]);
  return (
    <div className="relative">
      <input className={input} value={q} placeholder="PJT 코드 몇 글자 (예: SECS5L)"
        onFocus={() => setOpen(true)} onBlur={() => setTimeout(() => setOpen(false), 150)}
        onChange={e => { setQ(e.target.value); if (!e.target.value) onChange(''); }} />
      {open && q.length >= 2 && hits.length > 0 && (
        <div className="absolute z-10 mt-1 w-full bg-white border border-slate-200 rounded-lg shadow-lg max-h-56 overflow-auto">
          {hits.map(h => (
            <button type="button" key={h.code} onMouseDown={() => { onChange(h.code); setQ(h.code); setOpen(false); }}
              className="block w-full text-left px-3 py-1.5 text-sm hover:bg-indigo-50">
              <span className="font-mono">{h.code}</span> <span className="text-xs text-slate-400">{h.site}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 추가·수정
// ---------------------------------------------------------------------------
function LicenseForm({ opts, value, onClose, onSaved, showToast }) {
  const isNew = !value.id;
  const [f, setF] = useState({ ...value, period: { start: '', end: '', reason: 'new' } });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF(s => ({ ...s, [k]: e?.target ? (e.target.type === 'checkbox' ? e.target.checked : e.target.value) : e }));
  const perp = f.kind === 'perpetual';
  const save = () => {
    setBusy(true);
    const payload = { ...f };
    if (!isNew || !f.period.end) delete payload.period;
    const req = isNew ? apiJson('/api/lifecycle/licenses/', jsonBody('POST', payload))
      : apiJson(`/api/lifecycle/licenses/${f.id}/`, jsonBody('PUT', payload));
    req.then(r => { showToast(isNew ? '라이선스를 추가했습니다.' : '저장했습니다.'); onSaved(r.license); })
      .catch(e => showToast(e.message, 'error')).finally(() => setBusy(false));
  };
  const pickPart = (e) => {
    const id = e.target.value;
    const p = opts.software_parts.find(x => String(x.id) === id);
    setF(s => ({ ...s, product_id: id || null, product_name: s.product_name || (p ? p.name : ''), maker: s.maker || (p ? p.vendor : '') }));
  };
  return (
    <Modal title={isNew ? '라이선스 추가' : '라이선스 수정'} icon={<FileKey2 size={18} className="text-indigo-600" />} onClose={onClose} busy={busy}
      footer={<><button className={btnGhost} onClick={onClose} disabled={busy}>취소</button>
        <button className={btnPrimary} onClick={save} disabled={busy}>{busy && <Loader2 size={14} className="animate-spin" />}저장</button></>}>
      <div className="flex bg-slate-100 rounded-lg p-1 w-max">
        {opts.license_kinds.map(([k, label]) => (
          <button key={k} type="button" onClick={() => setF(s => ({ ...s, kind: k }))}
            className={`px-4 py-1 rounded-md text-sm ${f.kind === k ? 'bg-white shadow font-medium text-slate-800' : 'text-slate-600'}`}>{label}</button>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <Field label="CIS 품목 (Software, 등록된 것만)" hint="없으면 비워 두고 제품명만 적어도 됩니다 (목록에 'CIS 품목 미연결' 표시)">
          <select className={input} value={f.product_id || ''} onChange={pickPart}>
            <option value="">(선택 안 함)</option>
            {opts.software_parts.map(p => <option key={p.id} value={p.id}>{p.name}{p.vendor ? ` · ${p.vendor}` : ''} ({p.cis_code || '코드 없음'})</option>)}
          </select>
        </Field>
        <Field label="제품명 *"><input className={input} value={f.product_name || ''} onChange={set('product_name')} placeholder="예: Windows Server, VMware vSphere" /></Field>
        <Field label="제조사"><input className={input} value={f.maker || ''} onChange={set('maker')} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="버전"><input className={input} value={f.version || ''} onChange={set('version')} placeholder="2022, 8, 9" /></Field>
          <Field label="에디션"><input className={input} value={f.edition || ''} onChange={set('edition')} placeholder="Standard" /></Field>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Field label="수량 기준"><select className={input} value={f.basis} onChange={set('basis')}>
            {opts.basis.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          <Field label="수량"><input type="number" min="0" className={input} value={f.quantity ?? 0} onChange={set('quantity')} /></Field>
        </div>
        <Field label="관리 이름" hint="예: NRD-V vSphere (monday 아이템 이름)"><input className={input} value={f.name || ''} onChange={set('name')} /></Field>
        <Field label="PJT 코드" hint="기준정보 PJT 코드에서 고릅니다 (01·51 등 모든 코드)"><PjtPicker value={f.pjt_code} onChange={v => setF(s => ({ ...s, pjt_code: v, pjt_id: null }))} /></Field>
        <Field label="고객사·현장 (PJT가 없을 때)"><input className={input} value={f.customer || ''} onChange={set('customer')} /></Field>
        <Field label="공급사"><input className={input} value={f.supplier || ''} onChange={set('supplier')} /></Field>
        <Field label="계약·계정 번호"><input className={input} value={f.account_no || ''} onChange={set('account_no')} /></Field>
        <Field label="증빙 보관 위치"><input className={input} value={f.evidence || ''} onChange={set('evidence')} placeholder="예: 공유폴더 경로, 구매 증서 PDF" /></Field>
      </div>
      {perp && (
        <div className="border border-violet-200 bg-violet-50/40 rounded-lg p-3 grid grid-cols-3 gap-3">
          <Field label="라이선스 형태" hint="OEM·DSP는 처음 설치한 장비에 귀속">
            <select className={input} value={f.form || ''} onChange={set('form')}>
              <option value="">(모름)</option>{opts.forms.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
          <Field label="증서·COA 번호"><input className={input} value={f.certificate_no || ''} onChange={set('certificate_no')} /></Field>
          <Field label="구매일"><input type="date" className={input} value={f.purchased_on || ''} onChange={set('purchased_on')} /></Field>
        </div>
      )}
      {isNew && (
        <div className="border border-slate-200 rounded-lg p-3">
          <div className="text-xs font-semibold text-slate-500 mb-2">{perp ? '첫 유지보수 기간 (없으면 비워 두세요)' : '첫 사용 기간'}</div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="시작일"><input type="date" className={input} value={f.period.start} onChange={e => setF(s => ({ ...s, period: { ...s.period, start: e.target.value } }))} /></Field>
            <Field label="종료일"><input type="date" className={input} value={f.period.end} onChange={e => setF(s => ({ ...s, period: { ...s.period, end: e.target.value } }))} /></Field>
          </div>
        </div>
      )}
      <Field label="메모"><textarea rows={2} className={input} value={f.note || ''} onChange={set('note')} /></Field>
      {!isNew && <label className="text-sm text-slate-600 flex items-center gap-2"><input type="checkbox" checked={!!f.retired} onChange={set('retired')} /> 폐기 (목록·만료 알림에서 뺌)</label>}
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// 상세: 기간 · 할당 · 키
// ---------------------------------------------------------------------------
function LicenseDetail({ id, opts, onClose, onEdit, onDeleted, showToast, askDelete }) {
  const [l, setL] = useState(null);
  const [warn, setWarn] = useState([]);
  const load = () => apiJson(`/api/lifecycle/licenses/${id}/`).then(r => setL(r.license)).catch(e => showToast(e.message, 'error'));
  useEffect(() => { load(); }, [id]); // eslint-disable-line react-hooks/exhaustive-deps
  const after = (r, msg) => { setL(r.license); setWarn(r.warnings || []); if (msg) showToast(msg); };
  const fail = (e) => showToast(e.message, 'error');

  if (!l) return <Modal title="라이선스" onClose={onClose}><Loader2 className="animate-spin text-slate-400" /></Modal>;
  const title = [l.product_name, l.version, l.edition].filter(Boolean).join(' ');
  const del = () => askDelete({
    title: '라이선스 삭제', target: `${title} (${l.name || l.kind_label})`,
    warnings: ['기간·할당·키가 모두 지워집니다. 더 쓰지 않는 라이선스는 지우지 말고 "폐기"로 표시하는 것을 권합니다.'],
    url: `/api/lifecycle/licenses/${l.id}/`, onDone: () => { showToast('삭제했습니다.'); onDeleted(); },
  });
  return (
    <Modal wide title={title} icon={<FileKey2 size={18} className="text-indigo-600" />} onClose={onClose}
      footer={<><button className={btnDanger} onClick={del}><Trash2 size={14} /> 삭제</button>
        <button className={btnGhost} onClick={() => onEdit(l)}><Pencil size={14} /> 정보 수정</button>
        <button className={btnPrimary} onClick={onClose}>닫기</button></>}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge className={STATUS_STYLE[l.status]}>{l.status_label}</Badge>
        <span>{l.kind_label}{l.form_label ? ` · ${l.form_label}` : ''}</span>
        <span className="text-slate-400">|</span><span>{l.name || '-'}</span>
        <span className="text-slate-400">|</span><span className="font-mono text-xs">{l.pjt_code || l.customer || 'PJT 미연결'}</span>
        <span className="text-slate-400">|</span><span className={l.over ? 'text-red-600 font-semibold' : ''}>사용 {l.used} / 보유 {l.quantity} {l.basis_label}</span>
        {l.end && <><span className="text-slate-400">|</span><span>{l.kind === 'subscription' ? '만료' : '유지보수 종료'} {l.end} <Dday days={l.days_left} /></span></>}
      </div>
      {(l.certificate_no || l.account_no || l.evidence || l.supplier || l.note) && (
        <div className="text-xs text-slate-500 bg-slate-50 rounded-lg p-2.5 space-y-0.5">
          {l.certificate_no && <div>증서·COA: {l.certificate_no}</div>}{l.account_no && <div>계약·계정: {l.account_no}</div>}
          {l.evidence && <div>증빙: {l.evidence}</div>}{l.supplier && <div>공급사: {l.supplier}</div>}
          {l.note && <div className="whitespace-pre-wrap">메모: {l.note}</div>}
        </div>
      )}
      {(l.alerts.length > 0 || warn.length > 0) && (
        <div className="bg-amber-50 border border-amber-200 rounded-lg p-2.5 text-sm text-amber-800 space-y-1">
          {[...new Set([...l.alerts, ...warn])].map((w, i) => <div key={i} className="flex gap-1.5"><AlertTriangle size={15} className="mt-0.5 shrink-0" />{w}</div>)}
        </div>
      )}
      <Periods l={l} opts={opts} after={after} fail={fail} />
      <Allocations l={l} opts={opts} after={after} fail={fail} />
      <Keys l={l} opts={opts} after={after} fail={fail} showToast={showToast} />
    </Modal>
  );
}

function Section({ icon, title, hint, action, children }) {
  return (
    <section className="border border-slate-200 rounded-lg">
      <div className="flex items-center justify-between px-3 py-2 bg-slate-50 border-b border-slate-200 rounded-t-lg">
        <div className="text-sm font-semibold text-slate-700 flex items-center gap-1.5">{icon}{title}{hint && <span className="text-xs font-normal text-slate-400 ml-1">{hint}</span>}</div>
        {action}
      </div>
      <div className="p-3">{children}</div>
    </section>
  );
}

function Periods({ l, opts, after, fail }) {
  const defKind = l.kind === 'subscription' ? 'use' : 'support';
  const blank = { kind: defKind, start: l.end || '', end: '', contract_no: '', reason: l.periods.length ? 'renew' : 'new', note: '' };
  const [f, setF] = useState(null);
  const add = () => apiJson(`/api/lifecycle/licenses/${l.id}/periods/`, jsonBody('POST', f)).then(r => { after(r, '기간을 추가했습니다.'); setF(null); }).catch(fail);
  const del = (p) => { if (window.confirm(`${p.start || ''} ~ ${p.end} 기간 줄을 지울까요? (잘못 넣은 줄만 지우세요. 갱신은 새 줄로 추가합니다)`)) apiJson(`/api/lifecycle/periods/${p.id}/`, { method: 'DELETE' }).then(r => after(r, '지웠습니다.')).catch(fail); };
  return (
    <Section icon={<CalendarPlus size={15} className="text-indigo-500" />} title={l.kind === 'subscription' ? '사용 기간' : '유지보수 기간'}
      hint="갱신·연장은 고치지 말고 새 줄로 추가 — 가장 늦은 종료일이 지금 값"
      action={!f && <button className={btnSmall} onClick={() => setF(blank)}><Plus size={12} /> {l.periods.length ? '갱신·연장 추가' : '기간 추가'}</button>}>
      {f && (
        <div className="grid grid-cols-6 gap-2 mb-3 items-end">
          <Field label="구분"><select className={input} value={f.kind} onChange={e => setF({ ...f, kind: e.target.value })}>{opts.period_kinds.map(([k, x]) => <option key={k} value={k}>{x}</option>)}</select></Field>
          <Field label="시작일"><input type="date" className={input} value={f.start} onChange={e => setF({ ...f, start: e.target.value })} /></Field>
          <Field label="종료일 *"><input type="date" className={input} value={f.end} onChange={e => setF({ ...f, end: e.target.value })} /></Field>
          <Field label="사유"><select className={input} value={f.reason} onChange={e => setF({ ...f, reason: e.target.value })}>{opts.period_reasons.map(([k, x]) => <option key={k} value={k}>{x}</option>)}</select></Field>
          <Field label="계약 번호"><input className={input} value={f.contract_no} onChange={e => setF({ ...f, contract_no: e.target.value })} /></Field>
          <div className="flex gap-1"><button className={btnPrimary} onClick={add}>추가</button><button className={btnGhost} onClick={() => setF(null)}>취소</button></div>
        </div>
      )}
      {l.periods.length === 0 ? <div className="text-sm text-slate-400">기간이 없습니다.</div> : (
        <table className="min-w-full"><thead><tr><th className={th}>구분</th><th className={th}>시작</th><th className={th}>종료</th><th className={th}>사유</th><th className={th}>계약 번호</th><th className={th}>처리</th><th className={th} /></tr></thead>
          <tbody className="divide-y divide-slate-100">{l.periods.map((p, i) => (
            <tr key={p.id} className={i === 0 ? 'bg-indigo-50/40' : 'text-slate-400'}>
              <td className={td}>{p.kind_label}{i === 0 && <Badge className="ml-1 bg-indigo-50 text-indigo-700 border-indigo-200">지금</Badge>}</td>
              <td className={td}>{fmtDate(p.start)}</td><td className={td}>{p.end}</td><td className={td}>{p.reason_label}</td>
              <td className={td}>{p.contract_no || '-'}</td><td className={td}><span className="text-xs">{p.created_by || '-'}</span></td>
              <td className={td}><button className="text-slate-300 hover:text-red-500" onClick={() => del(p)} title="잘못 넣은 줄 지우기"><Trash2 size={14} /></button></td>
            </tr>))}</tbody></table>
      )}
    </Section>
  );
}

function Allocations({ l, opts, after, fail }) {
  const blank = { target: 'device', serial_number: '', hostname: '', quantity: 1, installed_version: l.version || '', start: '', end: '', note: '' };
  const [f, setF] = useState(null);
  const save = () => {
    const req = f.id ? apiJson(`/api/lifecycle/allocations/${f.id}/`, jsonBody('PUT', f)) : apiJson(`/api/lifecycle/licenses/${l.id}/allocations/`, jsonBody('POST', f));
    req.then(r => { after(r, '저장했습니다.'); setF(null); }).catch(fail);
  };
  const del = (a) => { if (window.confirm(`${a.hostname || a.serial_number} 할당을 지울까요? (설치를 해제했다면 지우지 말고 '해제일'을 넣으세요)`)) apiJson(`/api/lifecycle/allocations/${a.id}/`, { method: 'DELETE' }).then(r => after(r, '지웠습니다.')).catch(fail); };
  return (
    <Section icon={<Server size={15} className="text-indigo-500" />} title="할당 (설치)" hint={l.bound ? `${l.form_label}: 장비 S/N 필수, 다른 장비로 옮기면 경고` : '해제일을 넣으면 사용 수량에서 빠짐'}
      action={!f && <button className={btnSmall} onClick={() => setF(blank)}><Plus size={12} /> 할당 추가</button>}>
      {f && (
        <div className="grid grid-cols-8 gap-2 mb-3 items-end">
          <Field label="대상"><select className={input} value={f.target} onChange={e => setF({ ...f, target: e.target.value })}>{opts.alloc_targets.map(([k, x]) => <option key={k} value={k}>{x}</option>)}</select></Field>
          <Field label={l.bound ? 'S/N *' : 'S/N'}><input className={input} value={f.serial_number} onChange={e => setF({ ...f, serial_number: e.target.value })} /></Field>
          <Field label="호스트명·VM"><input className={input} value={f.hostname} onChange={e => setF({ ...f, hostname: e.target.value })} /></Field>
          <Field label="수량"><input type="number" min="0" className={input} value={f.quantity} onChange={e => setF({ ...f, quantity: e.target.value })} /></Field>
          <Field label="설치 버전"><input className={input} value={f.installed_version} onChange={e => setF({ ...f, installed_version: e.target.value })} /></Field>
          <Field label="설치일"><input type="date" className={input} value={f.start || ''} onChange={e => setF({ ...f, start: e.target.value })} /></Field>
          <Field label="해제일"><input type="date" className={input} value={f.end || ''} onChange={e => setF({ ...f, end: e.target.value })} /></Field>
          <div className="flex gap-1"><button className={btnPrimary} onClick={save}>저장</button><button className={btnGhost} onClick={() => setF(null)}>취소</button></div>
        </div>
      )}
      {l.allocations.length === 0 ? <div className="text-sm text-slate-400">할당이 없습니다.</div> : (
        <table className="min-w-full"><thead><tr><th className={th}>대상</th><th className={th}>S/N</th><th className={th}>호스트명·VM</th><th className={th}>수량</th><th className={th}>설치 버전</th><th className={th}>설치일</th><th className={th}>해제일</th><th className={th} /></tr></thead>
          <tbody className="divide-y divide-slate-100">{l.allocations.map(a => (
            <tr key={a.id} className={a.active ? '' : 'text-slate-400 line-through decoration-slate-300'}>
              <td className={td}>{a.target_label}</td><td className={`${td} font-mono text-xs`}>{a.serial_number || '-'}</td><td className={td}>{a.hostname || '-'}</td>
              <td className={td}>{a.quantity}</td><td className={td}>{a.installed_version || '-'}</td><td className={td}>{fmtDate(a.start)}</td><td className={td}>{fmtDate(a.end)}</td>
              <td className={td}><button className="text-slate-300 hover:text-slate-600 mr-2" onClick={() => setF({ ...a, start: a.start || '', end: a.end || '' })} title="고치기"><Pencil size={14} /></button>
                <button className="text-slate-300 hover:text-red-500" onClick={() => del(a)} title="지우기"><Trash2 size={14} /></button></td>
            </tr>))}</tbody></table>
      )}
    </Section>
  );
}

function Keys({ l, opts, after, fail, showToast }) {
  const [f, setF] = useState(null);
  const [shown, setShown] = useState({});   // 키 id → 보이는 값
  const [log, setLog] = useState(null);
  const add = () => apiJson(`/api/lifecycle/licenses/${l.id}/keys/`, jsonBody('POST', f)).then(r => { after(r, '키를 암호화해 저장했습니다.'); setF(null); }).catch(fail);
  const reveal = (k, action) => apiJson(`/api/lifecycle/keys/${k.id}/reveal/`, jsonBody('POST', { action })).then(r => {
    if (action === 'copy') {
      navigator.clipboard?.writeText(r.key).then(() => showToast('키를 복사했습니다 (열람 기록에 남음).')).catch(() => setShown(s => ({ ...s, [k.id]: r.key })));
    } else setShown(s => ({ ...s, [k.id]: r.key }));
    if (log) loadLog();
  }).catch(fail);
  const del = (k) => { if (window.confirm(`키 ${k.label || ''} (${k.masked})를 지울까요? 열람 기록은 남습니다.`)) apiJson(`/api/lifecycle/keys/${k.id}/`, { method: 'DELETE' }).then(r => after(r, '지웠습니다.')).catch(fail); };
  const loadLog = () => apiJson(`/api/lifecycle/licenses/${l.id}/key-log/`).then(r => setLog(r.log)).catch(fail);
  return (
    <Section icon={<KeyRound size={15} className="text-indigo-500" />} title="라이선스 키" hint="암호화 저장 · 보기/복사할 때마다 기록"
      action={<div className="flex gap-1">
        <button className={btnSmall} onClick={() => (log ? setLog(null) : loadLog())}><History size={12} /> 열람 기록</button>
        {!f && <button className={btnSmall} onClick={() => setF({ label: '', key: '' })} disabled={!opts.crypto_ready}><Plus size={12} /> 키 등록</button>}
      </div>}>
      {!opts.crypto_ready && <div className="text-xs text-amber-700 mb-2">서버에 암호화 설정(ITAM_LICENSE_KEY)이 없어 키를 저장·보기 할 수 없습니다. 관리자에게 요청해 주세요.</div>}
      {f && (
        <div className="grid grid-cols-6 gap-2 mb-3 items-end">
          <Field label="구분" className="col-span-1"><input className={input} value={f.label} onChange={e => setF({ ...f, label: e.target.value })} placeholder="vCenter" /></Field>
          <Field label="키 *" className="col-span-4"><input className={`${input} font-mono`} autoComplete="off" value={f.key} onChange={e => setF({ ...f, key: e.target.value })} /></Field>
          <div className="flex gap-1"><button className={btnPrimary} onClick={add}>저장</button><button className={btnGhost} onClick={() => setF(null)}>취소</button></div>
        </div>
      )}
      {l.keys.length === 0 ? <div className="text-sm text-slate-400">등록된 키가 없습니다.</div> : (
        <div className="space-y-1.5">{l.keys.map(k => (
          <div key={k.id} className="flex items-center gap-2 text-sm">
            <span className="w-28 text-slate-500 truncate">{k.label || '키'}</span>
            <code className="flex-1 bg-slate-50 border border-slate-200 rounded px-2 py-1 text-xs break-all">{shown[k.id] || k.masked}</code>
            {shown[k.id] ? <button className={btnSmall} onClick={() => setShown(s => ({ ...s, [k.id]: undefined }))}>가리기</button>
              : <button className={btnSmall} onClick={() => reveal(k, 'view')} disabled={!opts.crypto_ready}><Eye size={12} /> 보기</button>}
            <button className={btnSmall} onClick={() => reveal(k, 'copy')} disabled={!opts.crypto_ready}><Copy size={12} /> 복사</button>
            <button className="text-slate-300 hover:text-red-500" onClick={() => del(k)} title="지우기"><Trash2 size={14} /></button>
          </div>))}</div>
      )}
      {log && (
        <div className="mt-3 border-t border-slate-100 pt-2 max-h-40 overflow-auto">
          {log.length === 0 ? <div className="text-xs text-slate-400">기록이 없습니다.</div> : log.map((x, i) => (
            <div key={i} className="text-xs text-slate-500 flex gap-3"><span className="w-36">{fmtDateTime(x.at)}</span><span className="w-12 font-medium">{x.action_label}</span><span className="w-20">{x.user || '-'}</span><span className="truncate">{x.key}</span></div>
          ))}
        </div>
      )}
    </Section>
  );
}

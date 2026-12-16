import { useEffect, useState } from 'react';
import { Plus, Search, History, Loader2, Cpu, ArrowRight, Server } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { Badge, Dday, Field, Modal } from './lifecycleUi';
import { ANNOUNCE_STYLE, btnDanger, btnGhost, btnPrimary, fmtDate, fmtDateTime, input, td, th } from './lifecycleStyle';

/*
 * EOL·EOSL (모델 수명 주기, 2026-12-09): monday 'SE파트 - H/W EOL 및 EOSL' 보드를 대신한다.
 *  - 제조사와 모델을 나눠 저장 (분류+제조사+모델이 같으면 같은 모델). 'A30'처럼 이름이 같아도 분류로 구분.
 *  - 발표 상태: 발표됨 / 미발표('N/A') / 미확인(아직 안 적음).
 *  - 대체 모델은 글자가 아니라 다른 모델로 연결. 날짜를 바꿀 때는 사유를 적고 변경 이력에 남는다.
 *  - '사용 장비'는 H/W 현황·랙 장비·입고 장비의 모델 이름으로 센다 (장비 표 통합 전).
 */
export default function LcModels({ opts, showToast, askDelete }) {
  const [cat, setCat] = useState('');
  const [q, setQ] = useState('');
  const [data, setData] = useState(null);
  const [form, setForm] = useState(null);
  const [hist, setHist] = useState(null);
  const [devices, setDevices] = useState(null);

  const load = () => {
    const p = new URLSearchParams({ ...(cat ? { category: cat } : {}), ...(q ? { q } : {}) });
    apiJson(`/api/lifecycle/models/?${p}`).then(setData).catch(e => showToast(e.message, 'error'));
  };
  useEffect(() => { const t = setTimeout(load, q ? 250 : 0); return () => clearTimeout(t); }, [cat, q]); // eslint-disable-line react-hooks/exhaustive-deps

  const openHistory = (m) => apiJson(`/api/lifecycle/models/${m.id}/history/`).then(r => setHist({ m, rows: r.history })).catch(e => showToast(e.message, 'error'));
  const openDevices = (m) => apiJson(`/api/lifecycle/models/${m.id}/devices/`).then(r => setDevices({ m, ...r })).catch(e => showToast(e.message, 'error'));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex bg-white border border-slate-200 rounded-lg p-1">
          {[['', '전체'], ...opts.model_categories].map(([k, label]) => (
            <button key={k} onClick={() => setCat(k)}
              className={`px-3 py-1 rounded-md text-sm ${cat === k ? 'bg-indigo-600 text-white' : 'text-slate-600 hover:bg-slate-100'}`}>{label}</button>
          ))}
        </div>
        <div className="relative w-64">
          <Search size={14} className="absolute left-2.5 top-2.5 text-slate-400" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="제조사·모델·메모" className={`${input} pl-8 py-1.5`} />
        </div>
        <button className={`${btnPrimary} ml-auto`} onClick={() => setForm({ category: cat || 'server', announce: 'unknown' })}><Plus size={16} /> 모델 추가</button>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl overflow-auto">
        <table className="min-w-full">
          <thead className="bg-slate-50 border-b border-slate-200">
            <tr><th className={th}>분류</th><th className={th}>제조사</th><th className={th}>모델</th><th className={th}>EOL (판매 종료)</th>
              <th className={th}>EOSL (지원 종료)</th><th className={th}>발표</th><th className={th}>대체 모델</th><th className={th}>사용 장비</th><th className={th}>메모</th><th className={th} /></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {!data && <tr><td colSpan={10} className="p-6 text-center text-slate-400"><Loader2 className="inline animate-spin" size={18} /></td></tr>}
            {data?.models.length === 0 && <tr><td colSpan={10} className="p-6 text-center text-sm text-slate-400">모델이 없습니다. <b>monday 이관</b>으로 EOL 보드를 넣거나 <b>모델 추가</b>를 눌러 주세요.</td></tr>}
            {data?.models.map(m => (
              <tr key={m.id} className="hover:bg-indigo-50/40">
                <td className={td}>{m.category_label}</td>
                <td className={td}>{m.maker}</td>
                <td className={`${td} font-medium text-slate-800 cursor-pointer hover:underline`} onClick={() => setForm(m)}>{m.model}</td>
                <td className={td}>{fmtDate(m.eol_date)} {m.eol_date && <Dday days={m.eol_days} muted />}</td>
                <td className={td}>{fmtDate(m.eosl_date)} {m.eosl_date && <Dday days={m.eosl_days} />}</td>
                <td className={td}><Badge className={ANNOUNCE_STYLE[m.announce]}>{m.announce_label}</Badge></td>
                <td className={td}>{m.successor ? <span className="flex items-center gap-1 text-indigo-700"><ArrowRight size={12} />{m.successor}</span> : '-'}</td>
                <td className={td}>{m.impact ? <button className="text-indigo-700 hover:underline flex items-center gap-1" onClick={() => openDevices(m)}><Server size={12} />{m.impact}대</button> : <span className="text-slate-300">0</span>}</td>
                <td className={`${td} max-w-[220px] truncate text-xs text-slate-500`} title={m.note}>{m.note || ''}</td>
                <td className={td}><button className="text-slate-400 hover:text-indigo-600" title="변경 이력" onClick={() => openHistory(m)}><History size={15} /></button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {form && <ModelForm opts={opts} value={form} all={data?.all || []} showToast={showToast} askDelete={askDelete}
        onClose={() => setForm(null)} onSaved={() => { setForm(null); load(); }} />}
      {hist && (
        <Modal title={`${hist.m.maker} ${hist.m.model} 변경 이력`} icon={<History size={18} className="text-indigo-600" />} onClose={() => setHist(null)}>
          {hist.rows.map((h, i) => (
            <div key={i} className="border-b border-slate-100 pb-2 text-sm">
              <div className="flex gap-3 text-xs text-slate-500"><span>{fmtDateTime(h.at)}</span><span>{h.user || '-'}</span>
                <span className="font-medium text-slate-700">{h.type === '+' ? '등록' : h.type === '-' ? '삭제' : '변경'}</span>{h.reason && <span>사유: {h.reason}</span>}</div>
              {h.changes.map((c, j) => <div key={j} className="text-xs mt-0.5"><b>{c.field}</b>: <span className="text-slate-400 line-through">{c.before || '(빈칸)'}</span> → {c.after || '(빈칸)'}</div>)}
            </div>
          ))}
        </Modal>
      )}
      {devices && (
        <Modal title={`${devices.m.maker} ${devices.m.model} 사용 장비 ${devices.count}대`} icon={<Server size={18} className="text-indigo-600" />} onClose={() => setDevices(null)}>
          <p className="text-xs text-slate-400">H/W 현황·랙 장비·입고 장비의 모델 이름에 '{devices.m.model}'이 들어간 장비입니다 (장비 표 통합 전이라 이름으로 찾음).</p>
          <table className="min-w-full"><thead><tr><th className={th}>호스트명</th><th className={th}>S/N</th><th className={th}>어디</th></tr></thead>
            <tbody className="divide-y divide-slate-100">{devices.devices.map((x, i) => <tr key={i}><td className={td}>{x.hostname}</td><td className={`${td} font-mono text-xs`}>{x.serial_number || '-'}</td><td className={td}>{x.where}</td></tr>)}</tbody></table>
        </Modal>
      )}
    </div>
  );
}

function ModelForm({ opts, value, all, onClose, onSaved, showToast, askDelete }) {
  const isNew = !value.id;
  const [f, setF] = useState({ ...value, reason: '' });
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setF(s => ({ ...s, [k]: e.target.value }));
  const dateChanged = !isNew && ((f.eol_date || null) !== (value.eol_date || null) || (f.eosl_date || null) !== (value.eosl_date || null));
  const save = () => {
    setBusy(true);
    const req = isNew ? apiJson('/api/lifecycle/models/', jsonBody('POST', f)) : apiJson(`/api/lifecycle/models/${f.id}/`, jsonBody('PUT', f));
    req.then(() => { showToast('저장했습니다.'); onSaved(); }).catch(e => showToast(e.message, 'error')).finally(() => setBusy(false));
  };
  const del = () => askDelete({
    title: '모델 삭제', target: `${value.maker} ${value.model}`, warnings: ['이 모델을 대체 모델로 가리키던 연결도 풀립니다.'],
    url: `/api/lifecycle/models/${value.id}/`, onDone: () => { showToast('삭제했습니다.'); onSaved(); },
  });
  return (
    <Modal title={isNew ? '모델 추가' : `${value.maker} ${value.model}`} icon={<Cpu size={18} className="text-indigo-600" />} onClose={onClose} busy={busy}
      footer={<>{!isNew && <button className={`${btnDanger} mr-auto`} onClick={del}>삭제</button>}
        <button className={btnGhost} onClick={onClose} disabled={busy}>취소</button>
        <button className={btnPrimary} onClick={save} disabled={busy || (dateChanged && !f.reason.trim())}>{busy && <Loader2 size={14} className="animate-spin" />}저장</button></>}>
      <div className="grid grid-cols-3 gap-3">
        <Field label="분류"><select className={input} value={f.category} onChange={set('category')}>{opts.model_categories.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
        <Field label="제조사 *"><input className={input} value={f.maker || ''} onChange={set('maker')} placeholder="HPE, Dell, NetApp" /></Field>
        <Field label="모델 *"><input className={input} value={f.model || ''} onChange={set('model')} /></Field>
        <Field label="EOL (판매 종료)"><input type="date" className={input} value={f.eol_date || ''} onChange={set('eol_date')} /></Field>
        <Field label="EOSL (기술지원 종료)"><input type="date" className={input} value={f.eosl_date || ''} onChange={set('eosl_date')} /></Field>
        <Field label="발표 상태" hint="날짜를 넣으면 '발표됨'"><select className={input} value={f.announce} onChange={set('announce')}>{opts.announce.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
        <Field label="대체 모델" className="col-span-2"><select className={input} value={f.successor_id || ''} onChange={set('successor_id')}>
          <option value="">(없음)</option>
          {all.filter(x => x.id !== f.id).map(x => <option key={x.id} value={x.id}>{x.label}</option>)}</select></Field>
        <Field label="마지막 확인일"><input type="date" className={input} value={f.checked_on || ''} onChange={set('checked_on')} /></Field>
        <Field label="출처 (제조사 공지 링크·문서)" className="col-span-3"><input className={input} value={f.source || ''} onChange={set('source')} /></Field>
        <Field label="메모" className="col-span-3"><textarea rows={2} className={input} value={f.note || ''} onChange={set('note')} /></Field>
      </div>
      {dateChanged && (
        <Field label="변경 사유 * (날짜를 바꿨습니다)" hint="예: 제조사 EOSL 연장 공지 (2026-12-09)">
          <input className={`${input} border-amber-300`} value={f.reason} onChange={set('reason')} autoFocus />
        </Field>
      )}
    </Modal>
  );
}

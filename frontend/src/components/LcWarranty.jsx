import { Fragment, useEffect, useState } from 'react';
import { Plus, Search, Loader2, ShieldCheck, ChevronDown, ChevronRight, Trash2 } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { Badge, Dday, Field, Modal } from './lifecycleUi';
import { STATUS_STYLE, WARRANTY_LABEL, btnGhost, btnPrimary, btnSmall, fmtDate, input, td, th } from './lifecycleStyle';

/*
 * 장비별 워런티 (2026-12-09): 최초·연장마다 기간을 한 줄씩 쌓고, 지금 종료일 = 가장 늦은 줄.
 * 장비 표 통합 결정 전이라 제조사 S/N 글자로 묶는다. H/W 현황의 '워런티 종료' 칸은 'monday 이관'에서 첫 줄로 옮긴다.
 */
export default function LcWarranty({ opts, showToast }) {
  const [q, setQ] = useState('');
  const [rows, setRows] = useState(null);
  const [open, setOpen] = useState({});
  const [form, setForm] = useState(null);

  const load = () => apiJson(`/api/lifecycle/warranties/?${new URLSearchParams(q ? { q } : {})}`)
    .then(r => setRows(r.warranties)).catch(e => showToast(e.message, 'error'));
  useEffect(() => { const t = setTimeout(load, q ? 250 : 0); return () => clearTimeout(t); }, [q]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = () => apiJson('/api/lifecycle/warranties/', jsonBody('POST', form))
    .then(() => { showToast('워런티 기간을 추가했습니다.'); setForm(null); load(); }).catch(e => showToast(e.message, 'error'));
  const del = (p) => { if (window.confirm(`${p.start || ''} ~ ${p.end} 워런티 줄을 지울까요? (잘못 넣은 줄만 지우세요)`)) apiJson(`/api/lifecycle/warranties/${p.id}/`, { method: 'DELETE' }).then(() => { showToast('지웠습니다.'); load(); }).catch(e => showToast(e.message, 'error')); };

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative w-72">
          <Search size={14} className="absolute left-2.5 top-2.5 text-slate-400" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="S/N·호스트명·모델" className={`${input} pl-8 py-1.5`} />
        </div>
        <span className="text-xs text-slate-400">연장할 때는 고치지 말고 같은 S/N으로 새 기간을 추가하세요.</span>
        <button className={`${btnPrimary} ml-auto`} onClick={() => setForm({ serial_number: '', hostname: '', maker: '', model_name: '', start: '', end: '', grade: '', reason: 'initial', contract_no: '' })}>
          <Plus size={16} /> 워런티 추가
        </button>
      </div>
      <div className="bg-white border border-slate-200 rounded-xl overflow-auto">
        <table className="min-w-full">
          <thead className="bg-slate-50 border-b border-slate-200">
            <tr><th className={th} /><th className={th}>S/N</th><th className={th}>호스트명</th><th className={th}>모델</th><th className={th}>워런티 종료</th><th className={th}>등급</th><th className={th}>상태</th><th className={th}>기간 줄</th><th className={th} /></tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows === null && <tr><td colSpan={9} className="p-6 text-center text-slate-400"><Loader2 className="inline animate-spin" size={18} /></td></tr>}
            {rows?.length === 0 && <tr><td colSpan={9} className="p-6 text-center text-sm text-slate-400">워런티 기록이 없습니다. <b>monday 이관 → H/W 현황 워런티</b>로 기존 종료일을 옮기거나 직접 추가해 주세요.</td></tr>}
            {rows?.map(w => (
              <Fragment key={w.serial_number}>
                <tr className="hover:bg-indigo-50/40">
                  <td className={td}><button onClick={() => setOpen(o => ({ ...o, [w.serial_number]: !o[w.serial_number] }))} className="text-slate-400">
                    {open[w.serial_number] ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button></td>
                  <td className={`${td} font-mono text-xs`}>{w.serial_number}</td><td className={td}>{w.hostname || '-'}</td>
                  <td className={td}>{[w.maker, w.model_name].filter(Boolean).join(' ') || '-'}</td>
                  <td className={td}>{w.end} <Dday days={w.days_left} /></td><td className={td}>{w.grade || '-'}</td>
                  <td className={td}><Badge className={STATUS_STYLE[w.status]}>{WARRANTY_LABEL[w.status]}</Badge></td>
                  <td className={td}>{w.periods.length}</td>
                  <td className={td}><button className={btnSmall} onClick={() => setForm({ serial_number: w.serial_number, hostname: w.hostname, maker: w.maker, model_name: w.model_name, start: w.end, end: '', grade: w.grade, reason: 'extend', contract_no: '' })}>
                    <Plus size={12} /> 연장</button></td>
                </tr>
                {open[w.serial_number] && w.periods.map((p, i) => (
                  <tr key={p.id} className={`bg-slate-50/60 ${i ? 'text-slate-400' : ''}`}>
                    <td /><td className={`${td} text-xs`} colSpan={2}>{p.reason_label}{p.contract_no ? ` · ${p.contract_no}` : ''}</td>
                    <td className={`${td} text-xs`} colSpan={2}>{fmtDate(p.start)} ~ {p.end}</td><td className={`${td} text-xs`}>{p.grade || '-'}</td>
                    <td className={`${td} text-xs`} colSpan={2}>{p.note || ''} {p.created_by && <span className="text-slate-400">({p.created_by})</span>}</td>
                    <td className={td}><button className="text-slate-300 hover:text-red-500" onClick={() => del(p)}><Trash2 size={13} /></button></td>
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      {form && (
        <Modal title={form.reason === 'extend' ? `워런티 연장 · ${form.serial_number}` : '워런티 추가'} icon={<ShieldCheck size={18} className="text-indigo-600" />} onClose={() => setForm(null)}
          footer={<><button className={btnGhost} onClick={() => setForm(null)}>취소</button><button className={btnPrimary} onClick={save}>저장</button></>}>
          <div className="grid grid-cols-2 gap-3">
            <Field label="장비 S/N *"><input className={input} value={form.serial_number} onChange={e => setForm({ ...form, serial_number: e.target.value })} /></Field>
            <Field label="호스트명"><input className={input} value={form.hostname} onChange={e => setForm({ ...form, hostname: e.target.value })} /></Field>
            <Field label="제조사"><input className={input} value={form.maker} onChange={e => setForm({ ...form, maker: e.target.value })} /></Field>
            <Field label="모델"><input className={input} value={form.model_name} onChange={e => setForm({ ...form, model_name: e.target.value })} /></Field>
            <Field label="시작일"><input type="date" className={input} value={form.start || ''} onChange={e => setForm({ ...form, start: e.target.value })} /></Field>
            <Field label="종료일 *"><input type="date" className={input} value={form.end} onChange={e => setForm({ ...form, end: e.target.value })} /></Field>
            <Field label="등급" hint="예: 3년 NBD, 5년 4H"><input className={input} value={form.grade} onChange={e => setForm({ ...form, grade: e.target.value })} /></Field>
            <Field label="워런티 품목 (CIS)"><select className={input} value={form.part_id || ''} onChange={e => setForm({ ...form, part_id: e.target.value })}>
              <option value="">(선택 안 함)</option>{opts.warranty_parts.map(p => <option key={p.id} value={p.id}>{p.name}{p.vendor ? ` · ${p.vendor}` : ''}</option>)}</select></Field>
            <Field label="사유"><select className={input} value={form.reason} onChange={e => setForm({ ...form, reason: e.target.value })}>{opts.warranty_reasons.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></Field>
            <Field label="계약 번호"><input className={input} value={form.contract_no} onChange={e => setForm({ ...form, contract_no: e.target.value })} /></Field>
          </div>
        </Modal>
      )}
    </div>
  );
}

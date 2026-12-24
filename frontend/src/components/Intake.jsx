import { useCallback, useEffect, useRef, useState } from 'react';
import {
  Boxes, Plus, Loader2, X, Upload, Download, Trash2, ClipboardPaste, FileSpreadsheet, Server, Network, Database,
  AlertTriangle, ExternalLink, Save, Eye, Wand2, Cpu, Monitor, Send, PackageCheck, History,
} from 'lucide-react';
import { apiJson, apiFetch, jsonBody, API_BASE_URL } from '../api/client';
import ModelPicker from './ModelPicker';
import { useAutoSize, sizeHint } from './modelChoices';
import RackDiagram from './RackDiagram';
import { PjtPicker } from './Receiving';
import RearPanel from './RearPanel';
import { btnGhost, btnPrimary, input, fmtDate } from './receivingUi';
import MenuIcon from './MenuIcon';
import IntakeTransfer from './IntakeTransfer';
import { ToCorpStockModal } from './CorpIT';
import MemoryFields from './MemoryFields';
import { memLabel } from './memSpec';

/*
 * 유지보수 › 사내 입고 (2026-12-15 박동인)
 *  회사 셋업실의 '사내 입고 전용 랙'(사이트 현황과 따로)에 장비를 올려 셋업하는 동안의 기록.
 *  랙마다 용도·프로젝트(PJT, 기준정보에서 고름).
 *  첨부: 표준 셋업 구성(프로젝트마다) · 랙 셋업 정보(랙마다) · Parts 정보(장비마다) · 납품확인서(프로젝트마다,
 *        발주·납품 비교에 같은 PJT로 올린 납품확인서도 함께 보여 줌)
 *  MAC: 장비마다 포트별 여러 줄, 엑셀·표 붙여넣기로 한꺼번에 (호스트명 또는 S/N로 장비를 찾음)
 *  랙 그림 색: 초록 = 필요정보 충족(S/N·MAC·Parts·메모리 확정), 노랑 = 필요정보 부족
 *  (2026-12-18 강민수) 발주·납품 비교에서 확정한 입고 장비는 같은 PJT 랙 빈 자리에 자동 등록 (intake/flow.py)
 *                     셋업 끝난 장비는 「사이트 현황으로 넘기기」 → 캠퍼스·건물·랙 고르고 사이트 현황 + H/W 현황(서버/스토리지)
 */

const TYPES = [['server', '서버', Server], ['storage', '스토리지', Database], ['switch', '스위치', Network], ['kvm', 'KVM', Monitor]];
const fmtSize = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)}MB` : `${Math.max(1, Math.round(n / 1024))}KB`);
const hasParts = (s) => !!(s.parts.length || s.files.length);
// 종류별로 갖춰야 할 것 (2026-12-15): 서버 = S/N·MAC·Parts, 스토리지·스위치 = S/N·Parts (MAC 받지 않음), KVM = S/N
const NEEDS = { server: ['S/N', 'MAC', 'Parts', '메모리 확정'], storage: ['S/N', 'Parts'], switch: ['S/N', 'Parts'], kvm: ['S/N'] };
const needsMac = (s) => (NEEDS[s.asset_type] || NEEDS.server).includes('MAC');
const missing = (s) => (NEEDS[s.asset_type] || NEEDS.server).filter((k) => (
  k === 'S/N' ? !s.serial_number : k === 'MAC' ? !s.macs.length
    : k === '메모리 확정' ? s.memory.required && !s.memory.confirmed : !hasParts(s)));   // 기존 장비(required=false)는 요구하지 않음
const ready = (s) => missing(s).length === 0;
const label = 'block text-xs font-semibold text-slate-600 mb-1';

function Modal({ title, onClose, children, wide }) {
  return (
    <div className="fixed inset-0 bg-slate-900/40 z-50 flex items-center justify-center p-4" onMouseDown={onClose}>
      <div className={`bg-white rounded-xl shadow-xl w-full ${wide ? 'max-w-3xl' : 'max-w-lg'} max-h-[90vh] flex flex-col`} onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b shrink-0">
          <h3 className="font-bold text-slate-800">{title}</h3>
          <button onClick={onClose} className="p-1 rounded hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
        </div>
        <div className="p-5 overflow-auto">{children}</div>
      </div>
    </div>
  );
}

// 첨부 파일 묶음: 목록(내려받기·지우기) + 올리기
const isXlsx = (n) => /\.(xlsx|xlsm)$/i.test(n || '');

function FileBox({ title, hint, files, onUpload, onDelete, busy, disabled, disabledText, onView, extra }) {
  const ref = useRef(null);
  return (
    <section className="border border-slate-200 rounded-xl p-3">
      <div className="flex items-center justify-between gap-2">
        <div className="min-w-0">
          <h4 className="text-sm font-bold text-slate-800 flex items-center gap-1.5"><FileSpreadsheet size={15} className="text-emerald-600" />{title}</h4>
          {hint && <p className="text-xs text-slate-500 mt-0.5">{hint}</p>}
        </div>
        <input ref={ref} type="file" className="hidden" accept=".xlsx,.xlsm,.xls,.csv,.pdf,.txt,.docx,.zip,.png,.jpg,.jpeg"
          onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) onUpload(f); }} />
        <button className={btnGhost} disabled={disabled || busy} title={disabled ? disabledText : ''} onClick={() => ref.current?.click()}>
          {busy ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />} 올리기
        </button>
      </div>
      {disabled && disabledText && <p className="text-xs text-amber-700 mt-2">{disabledText}</p>}
      <ul className="mt-2 divide-y divide-slate-100">
        {files.map((f) => (
          <li key={f.id} className="py-1.5 flex items-center gap-2 text-sm">
            {onView && isXlsx(f.file_name)
              ? <button className="text-blue-700 hover:underline truncate flex-1 min-w-0 text-left" onClick={() => onView(f)} title="엑셀 보기">{f.label || f.file_name}</button>
              : <a className="text-blue-700 hover:underline truncate flex-1 min-w-0" href={`${API_BASE_URL}${f.url}`} title="내려받기">{f.label || f.file_name}</a>}
            {extra && extra(f)}
            {onView && isXlsx(f.file_name) && <button className="p-1 rounded hover:bg-slate-100 text-slate-500" onClick={() => onView(f)} aria-label="엑셀 보기"><Eye size={14} /></button>}
            <span className="text-xs text-slate-400 whitespace-nowrap">{fmtSize(f.size)} · {f.uploaded_by || '—'} · {fmtDate(f.uploaded_at).slice(5)}</span>
            <a className="p-1 rounded hover:bg-slate-100 text-slate-500" href={`${API_BASE_URL}${f.url}`} aria-label="내려받기"><Download size={14} /></a>
            {onDelete && <button className="p-1 rounded hover:bg-red-50 text-slate-400 hover:text-red-600" onClick={() => onDelete(f)} aria-label="지우기"><Trash2 size={14} /></button>}
          </li>
        ))}
        {!files.length && <li className="py-2 text-xs text-slate-400">올린 파일이 없습니다.</li>}
      </ul>
    </section>
  );
}

function RackForm({ rack, onSave, onClose, saving }) {
  const [f, setF] = useState({ name: rack?.name || '', purpose: rack?.purpose || '', location: rack?.location || '', total_u: rack?.total_u || 42, note: rack?.note || '' });
  const [pjt, setPjt] = useState(rack?.pjt_code ? { code: rack.pjt_code } : null);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  return (
    <Modal title={rack ? '랙 정보 고치기' : '새 사내 입고 랙'} onClose={onClose}>
      <div className="space-y-3">
        <div className="grid grid-cols-3 gap-3">
          <div className="col-span-2"><label className={label}>랙 이름 *</label><input className={`${input} w-full`} value={f.name} autoFocus={!rack} onChange={(e) => set('name', e.target.value)} placeholder="예: 셋업실-RACK-01" /></div>
          <div><label className={label}>총 U</label><input className={`${input} w-full`} type="number" min="1" max="60" value={f.total_u} onChange={(e) => set('total_u', e.target.value)} /></div>
        </div>
        <div><label className={label}>용도 (무슨 목적의 랙인지)</label><input className={`${input} w-full`} value={f.purpose} onChange={(e) => set('purpose', e.target.value)} placeholder="예: P2 ADC60 신규 납품 셋업" /></div>
        <div><label className={label}>프로젝트 (PJT 코드 · 비워도 됨)</label>
          <PjtPicker value={pjt} onPick={setPjt} />
          {pjt && <button type="button" className="text-xs text-slate-500 underline mt-1" onClick={() => setPjt(null)}>프로젝트 빼기</button>}
        </div>
        <div><label className={label}>위치</label><input className={`${input} w-full`} value={f.location} onChange={(e) => set('location', e.target.value)} placeholder="예: 본사 3층 셋업실 Row A" /></div>
        <div><label className={label}>메모</label><textarea className={`${input} w-full`} rows={2} value={f.note} onChange={(e) => set('note', e.target.value)} /></div>
        <div className="flex justify-end gap-2 pt-1">
          <button className={btnGhost} onClick={onClose}>취소</button>
          <button className={btnPrimary} disabled={saving || !f.name.trim()} onClick={() => onSave({ ...f, pjt_code: pjt?.code || '' })}>
            {saving && <Loader2 size={14} className="animate-spin" />} 저장
          </button>
        </div>
      </div>
    </Modal>
  );
}

function ServerFields({ value, onChange }) {
  const set = (k, v) => onChange({ ...value, [k]: v });
  // 모델을 고르면 그 모델 높이로 크기 자동 입력 (2026-12-24 강민수)
  const autoSize = useAutoSize(value.model_name || '', (u) => set('size_u', u));
  const hint = sizeHint(autoSize.size, value.size_u);
  return (
    <div className="space-y-3">
      <div className="flex gap-1.5">
        {TYPES.map(([k, t, Icon]) => (
          <button key={k} type="button" onClick={() => set('asset_type', k)}
            className={`flex-1 inline-flex items-center justify-center gap-1 py-1.5 rounded-lg border text-sm ${value.asset_type === k ? 'bg-slate-900 text-white border-slate-900' : 'bg-white text-slate-600 border-slate-300'}`}>
            <Icon size={14} /> {t}
          </button>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-3">
        <div className="col-span-2"><label className={label}>호스트명</label><input className={`${input} w-full font-mono`} value={value.hostname} onChange={(e) => set('hostname', e.target.value)} placeholder="예: T1-ADC-DB-A" /></div>
        <div className="col-span-2"><label className={label}>제조사 S/N (겹치면 저장 안 됨)</label><input className={`${input} w-full font-mono`} value={value.serial_number} onChange={(e) => set('serial_number', e.target.value)} /></div>
        <div><label className={label}>제조사</label><input className={`${input} w-full`} value={value.maker} onChange={(e) => set('maker', e.target.value)} /></div>
        <div><label className={label}>모델</label><ModelPicker className={`${input} w-full`} value={value.model_name} onChange={(v) => { autoSize.onModel(); set('model_name', v); }} type={value.asset_type || 'server'} /></div>
        <div><label className={label}>시작 U</label><input className={`${input} w-full`} type="number" min="1" value={value.start_u} onChange={(e) => set('start_u', e.target.value)} /></div>
        <div><label className={label}>크기 (U)</label><input className={`${input} w-full`} type="number" min="1" value={value.size_u} onChange={(e) => set('size_u', e.target.value)} />{hint && <div className="mt-1 text-[11px] text-slate-500">{hint}</div>}</div>
        <div className="col-span-2"><label className={label}>메모</label><textarea className={`${input} w-full`} rows={2} value={value.note} onChange={(e) => set('note', e.target.value)} /></div>
      </div>
    </div>
  );
}

const blankServer = (u) => ({ asset_type: 'server', hostname: '', serial_number: '', maker: '', model_name: '', start_u: u, size_u: 1, note: '' });

// 장비 MAC 표 (포트별 여러 줄)
function MacTable({ server, onSave, saving }) {
  const [rows, setRows] = useState(() => server.macs.map((m) => ({ ...m })));   // 부모가 key로 새로 그림
  const set = (i, k, v) => setRows((r) => r.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  const dirty = JSON.stringify(rows.map(({ port, mac }) => [port, mac])) !== JSON.stringify(server.macs.map(({ port, mac }) => [port, mac]));
  return (
    <div>
      <table className="w-full text-sm">
        <thead><tr className="text-xs text-slate-500 text-left"><th className="py-1 font-semibold w-2/5">포트</th><th className="py-1 font-semibold">MAC 주소</th><th className="w-8" /></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td className="pr-2 py-0.5"><input className={`${input} w-full py-1`} value={r.port} onChange={(e) => set(i, 'port', e.target.value)} placeholder="NIC1-1, iLO" /></td>
              <td className="pr-1 py-0.5"><input className={`${input} w-full py-1 font-mono`} value={r.mac} onChange={(e) => set(i, 'mac', e.target.value)} placeholder="AA:BB:CC:DD:EE:FF" /></td>
              <td><button className="p-1 text-slate-400 hover:text-red-600" onClick={() => setRows((x) => x.filter((_, j) => j !== i))} aria-label="줄 지우기"><X size={14} /></button></td>
            </tr>
          ))}
          {!rows.length && <tr><td colSpan={3} className="py-2 text-xs text-slate-400">MAC이 없습니다. 줄을 더하거나 랙 위 '붙여넣기'로 한꺼번에 넣으세요.</td></tr>}
        </tbody>
      </table>
      <div className="flex justify-between mt-2">
        <button className={btnGhost} onClick={() => setRows((r) => [...r, { port: '', mac: '' }])}><Plus size={14} /> 줄 더하기</button>
        <button className={btnPrimary} disabled={!dirty || saving} onClick={() => onSave(rows)}>{saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} MAC 저장</button>
      </div>
    </div>
  );
}

function PasteMacs({ rack, onClose, onDone, showToast }) {
  const [text, setText] = useState('');
  const [rows, setRows] = useState(null);
  const [replace, setReplace] = useState(false);
  const [busy, setBusy] = useState(false);
  const url = `/api/intake/racks/${rack.id}/macs/paste/`;
  const preview = () => {
    setBusy(true);
    apiJson(url, jsonBody('POST', { text })).then((r) => setRows(r.rows)).catch((e) => showToast(e.message, 'error')).finally(() => setBusy(false));
  };
  const apply = () => {
    setBusy(true);
    apiJson(url, jsonBody('POST', { text, apply: true, replace }))
      .then((d) => { showToast(`MAC ${d.result.added}개를 장비 ${d.result.servers}대에 넣었습니다.${d.result.skipped ? ` (이미 있는 ${d.result.skipped}개 건너뜀)` : ''}`); onDone(d); })
      .catch((e) => showToast(e.message, 'error')).finally(() => setBusy(false));
  };
  const bad = rows?.filter((r) => r.error).length || 0;
  return (
    <Modal title={`MAC 붙여넣기 · ${rack.name}`} onClose={onClose} wide>
      <p className="text-sm text-slate-600">엑셀에서 <b>호스트명(또는 S/N) · 포트 · MAC</b> 칸을 복사해 붙여 넣으세요. 장비 칸이 비어 있으면 위 줄 장비로 봅니다(병합 칸). 머리글 줄은 건너뜁니다.</p>
      <textarea className={`${input} w-full mt-3 font-mono text-xs`} rows={8} value={text} onChange={(e) => { setText(e.target.value); setRows(null); }}
        placeholder={'T1-ADC-DB-A\tiLO\tAA:BB:CC:00:00:01\n\tNIC1-1\tAA:BB:CC:00:00:02\nSGH222\tNIC1-1\taabb.cc00.0003'} autoFocus />
      {rows && (
        <div className="mt-3 max-h-64 overflow-auto border rounded-lg">
          <table className="w-full text-xs">
            <thead className="bg-slate-50 sticky top-0"><tr className="text-left text-slate-500"><th className="px-2 py-1">줄</th><th className="px-2 py-1">장비</th><th className="px-2 py-1">포트</th><th className="px-2 py-1">MAC</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.line} className={r.error ? 'bg-red-50' : ''}>
                  <td className="px-2 py-1 text-slate-400">{r.line}</td>
                  {r.error ? <td colSpan={3} className="px-2 py-1 text-red-700">{r.error}</td> : <>
                    <td className="px-2 py-1 font-mono">{r.server}</td><td className="px-2 py-1">{r.port || '—'}</td><td className="px-2 py-1 font-mono">{r.mac}</td>
                  </>}
                </tr>
              ))}
              {!rows.length && <tr><td colSpan={4} className="px-2 py-2 text-slate-500">MAC 주소가 있는 줄을 찾지 못했습니다.</td></tr>}
            </tbody>
          </table>
        </div>
      )}
      <label className="flex items-center gap-2 text-sm mt-3"><input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} /> 붙여 넣은 장비의 기존 MAC은 지우고 새로 넣기 (끄면 뒤에 덧붙임)</label>
      <div className="flex justify-end gap-2 mt-4">
        <button className={btnGhost} onClick={onClose}>취소</button>
        <button className={btnGhost} disabled={busy || !text.trim()} onClick={preview}>{busy && !rows ? <Loader2 size={14} className="animate-spin" /> : null} 미리 보기</button>
        <button className={btnPrimary} disabled={busy || !rows?.length || bad > 0} title={bad ? '빨간 줄을 고친 뒤 넣을 수 있습니다' : ''} onClick={apply}>넣기{rows?.length ? ` (${rows.length - bad}줄)` : ''}</button>
      </div>
    </Modal>
  );
}

// 메모리 확정 (2026-12-22): 납품확인서·견적 값을 미리 채워 주고, 실물 확인 뒤 저장하면 S/N의 확정 값이 된다
function MemorySection({ server, onSave, saving }) {
  const m = server.memory;
  const blank = { gen: 'DDR5', gb: null, mts: null, rank: null, width: null, type: 'RDIMM', qty: 1 };
  const [edit, setEdit] = useState(!m.confirmed);
  const [rows, setRows] = useState(() => m.rows.map((r) => ({ ...r })));   // 부모가 key로 새로 그림
  const set = (i, v) => setRows((x) => x.map((r, j) => (j === i ? v : r)));
  const lack = rows.some((r) => !r.gb || !r.mts || !r.rank || !r.qty);
  const total = rows.reduce((a, r) => a + (r.gb || 0) * (r.qty || 0), 0);
  return (
    <section className={`border rounded-xl p-3 ${m.confirmed ? 'border-slate-200' : 'border-amber-300 bg-amber-50/30'}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-sm font-bold text-slate-800">메모리 <span className={`ml-1 text-xs font-semibold px-2 py-0.5 rounded-full border ${m.confirmed ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-amber-50 text-amber-700 border-amber-200'}`}>{m.confirmed ? '확정' : '확정 전'}</span></h4>
        {m.confirmed && !edit && <button className={btnGhost} onClick={() => setEdit(true)}>고치기 (교체)</button>}
      </div>
      {!edit ? (
        <div className="mt-1.5 text-sm">
          {m.rows.map((r, i) => <div key={i} className="font-semibold text-slate-800">{memLabel(r)} × {r.qty}</div>)}
          <p className="text-xs text-slate-500 mt-0.5">총 {total}GB · {m.by} · {fmtDate(m.at)} 확정</p>
        </div>
      ) : <>
        <p className="text-xs text-slate-500 mt-0.5">{m.confirmed ? '바꾸기 전 값은 변경 이력에 남습니다.' : m.source ? `미리 채운 값: ${m.source}. 모듈 라벨과 같은지 보고 확정하세요.` : '미리 채울 값이 없습니다. 모듈 라벨(예: 2Rx4 PC5-6400B)을 보고 넣어 주세요.'}</p>
        <div className="mt-2 space-y-1.5">
          {rows.map((r, i) => (
            <div key={i} className="flex flex-wrap items-center gap-1.5">
              <MemoryFields value={r} onChange={(v) => set(i, v)} />
              <span className="whitespace-nowrap text-sm">× <input aria-label="수량" type="number" min="1" className="border border-slate-300 rounded px-1.5 py-1 w-14 text-right" value={r.qty ?? ''} onChange={(e) => set(i, { ...r, qty: e.target.value === '' ? null : Number(e.target.value) })} /></span>
              <button className="p-1 text-slate-400 hover:text-red-600" onClick={() => setRows((x) => x.filter((_, j) => j !== i))} aria-label="메모리 줄 지우기"><X size={14} /></button>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap items-center justify-between gap-2 mt-2">
          <button className={btnGhost} onClick={() => setRows((x) => [...x, blank])}><Plus size={14} /> 줄 더하기</button>
          <div className="flex items-center gap-2">
            {lack && <span className="text-xs text-amber-700">노란 칸을 채워 주세요</span>}
            {m.confirmed && <button className={btnGhost} onClick={() => { setRows(m.rows.map((r) => ({ ...r }))); setEdit(false); }}>취소</button>}
            <button className={btnPrimary} disabled={saving || lack || !rows.length} onClick={() => onSave(rows)}>{saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} 메모리 확정</button>
          </div>
        </div>
      </>}
    </section>
  );
}

// 장비의 부품 목록 (Parts 정보에서 읽음) + 짝지어진 원본 파일
function PartsList({ server }) {
  const [open, setOpen] = useState(null);
  return (
    <section className="border border-slate-200 rounded-xl p-3">
      <h4 className="text-sm font-bold text-slate-800 flex items-center gap-1.5"><FileSpreadsheet size={15} className="text-emerald-600" />Parts 정보</h4>
      <p className="text-xs text-slate-500 mt-0.5">랙 탭에서 랙 전체 Parts 파일을 올리면 이 장비와 짝지어져 여기에 부품이 들어옵니다.</p>
      {server.parts.length > 0 && (
        <table className="w-full text-sm mt-2">
          <thead><tr className="text-xs text-slate-500 text-left"><th className="py-1 font-semibold">구분</th><th className="py-1 font-semibold">모델</th><th className="py-1 font-semibold">Part No</th><th className="py-1 font-semibold text-right">수량</th></tr></thead>
          <tbody className="divide-y divide-slate-100">
            {server.parts.map((p) => (
              <tr key={p.id} className="align-top">
                <td className="py-1.5 pr-2 whitespace-nowrap text-slate-600">{p.category}</td>
                <td className="py-1.5 pr-2">
                  <div>{p.model || '—'}</div>
                  {p.serials.length > 0 && (open === p.id
                    ? <div className="text-[11px] font-mono text-slate-500 mt-0.5 break-all">{p.serials.join(' · ')} <button className="underline" onClick={() => setOpen(null)}>접기</button></div>
                    : <button className="text-[11px] text-blue-700 underline" onClick={() => setOpen(p.id)}>S/N {p.serials.length}개 보기</button>)}
                </td>
                <td className="py-1.5 pr-2 font-mono text-xs text-slate-600 whitespace-nowrap">{p.part_no}</td>
                <td className="py-1.5 text-right font-semibold">{p.qty}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ul className="mt-2 text-xs space-y-1">
        {server.files.map((f) => (
          <li key={f.id} className="flex items-center gap-2"><Download size={12} className="text-slate-400" /><a className="text-blue-700 hover:underline truncate" href={`${API_BASE_URL}${f.url}`}>{f.file_name}</a><span className="text-slate-400">{fmtDate(f.uploaded_at).slice(5)}</span></li>
        ))}
        {!server.parts.length && !server.files.length && <li className="text-slate-400">아직 짝지어진 Parts 정보가 없습니다.</li>}
      </ul>
    </section>
  );
}

// Parts 파일 읽기 → 장비 짝짓기 미리 보기 → 저장
function PartsImport({ rack, file, onClose, onDone, showToast }) {
  const [p, setP] = useState(null);
  const [map, setMap] = useState({});
  const [fill, setFill] = useState(true);
  const [busy, setBusy] = useState(true);
  const post = (extra) => {
    const fd = new FormData();
    fd.append('file', file);
    Object.entries(extra || {}).forEach(([k, v]) => fd.append(k, v));
    return apiFetch(`/api/intake/racks/${rack.id}/parts/`, { method: 'POST', body: fd })
      .then(async (r) => { const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.error || `서버 오류 (${r.status})`); return d; });
  };
  useEffect(() => {
    post().then((d) => {
      setP(d);
      if (d.kind === 'table') setMap(Object.fromEntries(d.devices.map((x) => [x.idx, x.server_id || ''])));
      else setMap(Object.fromEntries(d.matched.map((id) => [id, true])));
    }).catch((e) => { showToast(e.message, 'error'); onClose(); }).finally(() => setBusy(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const save = () => {
    setBusy(true);
    const mapping = p.kind === 'table' ? Object.fromEntries(Object.entries(map).map(([k, v]) => [k, v ? Number(v) : null]))
      : Object.keys(map).filter((k) => map[k]).map(Number);
    post({ apply: '1', mapping: JSON.stringify(mapping), fill: fill ? '1' : '0' })
      .then((d) => { showToast(`장비 ${d.result.servers}대에 Parts 정보를 넣었습니다.${d.result.parts ? ` (부품 ${d.result.parts}줄)` : ''}${d.result.rear_cards ? ` · 후면에 NIC·HBA 카드 ${d.result.rear_cards}장을 넣었습니다.` : ''}`); onDone(d); })
      .catch((e) => showToast(e.message, 'error')).finally(() => setBusy(false));
  };
  const picked = p?.kind === 'table' ? Object.values(map).filter(Boolean) : [];
  const dup = picked.length !== new Set(picked).size;
  const unmatched = p?.kind === 'table' ? p.servers.filter((s) => !picked.map(String).includes(String(s.id))) : [];
  const summary = (parts) => Object.entries(parts.reduce((a, x) => ({ ...a, [x.category]: (a[x.category] || 0) + x.qty }), {})).map(([k, n]) => `${k} ${n}`).join(' · ');
  return (
    <Modal title={`Parts 정보 읽기 · ${file.name}`} onClose={onClose} wide>
      {!p ? <div className="py-10 text-center text-slate-400"><Loader2 className="animate-spin inline" /> 파일을 읽는 중…</div> : p.kind === 'text' ? (
        <div>
          <p className="text-sm text-slate-600">{p.has_text ? '표로 읽을 수 없는 파일이라, 파일 글자 안에 호스트명·S/N이 나오는 장비를 골라 두었습니다. 이 파일을 붙일 장비를 확인해 주세요.' : '파일에서 글자를 꺼내지 못했습니다(스캔본 등). 이 파일을 붙일 장비를 직접 골라 주세요.'}</p>
          <ul className="mt-3 grid grid-cols-2 gap-1.5">
            {p.servers.map((s) => (
              <li key={s.id}><label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!map[s.id]} onChange={(e) => setMap({ ...map, [s.id]: e.target.checked })} /> <span className="font-mono">{s.label}</span></label></li>
            ))}
          </ul>
        </div>
      ) : (
        <div>
          {Object.keys(p.meta).length > 0 && <p className="text-sm text-slate-600 mb-2">{Object.entries(p.meta).map(([k, v]) => `${k}: ${v}`).join(' · ')}</p>}
          <div className="border rounded-lg overflow-auto max-h-[50vh]">
            <table className="w-full text-sm">
              <thead className="bg-slate-50 sticky top-0"><tr className="text-left text-xs text-slate-500"><th className="px-2 py-1.5">파일 장비</th><th className="px-2 py-1.5">모델 · S/N</th><th className="px-2 py-1.5">부품</th><th className="px-2 py-1.5 w-64">랙 장비</th></tr></thead>
              <tbody className="divide-y divide-slate-100">
                {p.devices.map((d) => (
                  <tr key={d.idx} className={map[d.idx] ? '' : 'bg-slate-50/60 text-slate-500'}>
                    <td className="px-2 py-1.5 font-semibold whitespace-nowrap">{d.name}</td>
                    <td className="px-2 py-1.5"><div className="truncate max-w-[16rem]">{d.model || d.part_no}</div><div className="font-mono text-[11px] text-slate-500">{d.serials.join(', ')}</div></td>
                    <td className="px-2 py-1.5 text-xs">{summary(d.parts) || '—'}</td>
                    <td className="px-2 py-1.5">
                      <select className={`${input} w-full py-1`} value={map[d.idx] || ''} onChange={(e) => setMap({ ...map, [d.idx]: e.target.value })}>
                        <option value="">{d.is_rack ? '랙 자체 (건너뜀)' : '건너뛰기'}</option>
                        {p.servers.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
                      </select>
                      {d.match && String(map[d.idx]) === String(d.server_id) && <div className="text-[11px] text-emerald-700 mt-0.5">{d.match}로 찾음</div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {dup && <p className="text-sm text-red-600 mt-2">한 랙 장비에 파일 장비가 두 개 골라져 있습니다.</p>}
          {unmatched.length > 0 && <p className="text-xs text-amber-700 mt-2">짝이 없는 랙 장비: {unmatched.map((s) => s.label).join(', ')}</p>}
          <label className="flex items-center gap-2 text-sm mt-3"><input type="checkbox" checked={fill} onChange={(e) => setFill(e.target.checked)} /> 랙 장비의 빈 S/N·제조사·모델을 파일 값으로 채우기</label>
          <p className="text-xs text-slate-500 mt-1">짝지은 장비의 부품 목록은 이 파일 것으로 바뀝니다. 원본 파일은 랙에 보관됩니다.</p>
        </div>
      )}
      <div className="flex justify-end gap-2 mt-4">
        <button className={btnGhost} onClick={onClose}>취소</button>
        <button className={btnPrimary} disabled={busy || !p || dup || (p.kind === 'table' ? !picked.length : !Object.values(map).some(Boolean))} onClick={save}>
          {busy && p && <Loader2 size={14} className="animate-spin" />} 저장{p?.kind === 'table' ? ` (장비 ${picked.length}대)` : ''}
        </button>
      </div>
    </Modal>
  );
}

// 엑셀 칸 모양: 원본의 배경·글자색·굵게·정렬·테두리 (2026-12-15)
const BORDER = ['', '1px solid #64748b', '2px solid #334155', '3px double #334155'];
function cellStyle(st, num) {
  const o = { verticalAlign: 'middle', textAlign: num ? 'right' : 'left' };
  if (!st) return o;
  if (st.bg) { o.background = st.bg; o.fontWeight = 600; }
  if (st.b) o.fontWeight = 700;
  if (st.i) o.fontStyle = 'italic';
  if (st.fc) o.color = st.fc;
  if (st.h) o.textAlign = st.h;
  if (st.va) o.verticalAlign = st.va;
  if (st.bd) ['Top', 'Right', 'Bottom', 'Left'].forEach((side, k) => { if (st.bd[k]) o[`border${side}`] = BORDER[st.bd[k]] || BORDER[1]; });
  return o;
}

// 엑셀 팝업 보기 (병합 칸·원본 모양 그대로)
function ExcelViewer({ file, onClose, showToast }) {
  const [d, setD] = useState(null);
  const [i, setI] = useState(0);
  useEffect(() => {
    apiJson(`/api/intake/files/${file.id}/preview/`).then(setD).catch((e) => { showToast(e.message, 'error'); onClose(); });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    const h = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [onClose]);
  const sh = d?.sheets[i];
  return (
    <div className="fixed inset-0 bg-slate-900/50 z-50 flex items-start justify-center px-3 pt-[116px] pb-3" onMouseDown={onClose}>
      <div className="bg-white rounded-xl shadow-xl w-full max-w-[96vw] h-[calc(100vh-128px)] flex flex-col" onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between gap-3 px-4 py-2.5 border-b shrink-0">
          <h3 className="font-bold text-slate-800 truncate flex items-center gap-2"><FileSpreadsheet size={16} className="text-emerald-600" />{file.file_name}</h3>
          <div className="flex items-center gap-2">
            <a className={btnGhost} href={`${API_BASE_URL}${file.url}`}><Download size={14} /> 내려받기</a>
            <button onClick={onClose} className="p-1 rounded hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
          </div>
        </div>
        {d && d.sheets.length > 1 && (
          <div className="flex gap-1 px-3 pt-2 border-b shrink-0 overflow-x-auto">
            {d.sheets.map((x, k) => <button key={x.name} onClick={() => setI(k)} className={`px-3 py-1.5 text-sm rounded-t-lg border border-b-0 whitespace-nowrap ${k === i ? 'bg-white font-semibold text-emerald-700' : 'bg-slate-50 text-slate-500'}`}>{x.name}</button>)}
          </div>
        )}
        <div className="flex-1 overflow-auto p-3">
          {!d ? <div className="py-10 text-center text-slate-400"><Loader2 className="animate-spin inline" /> 여는 중…</div> : !sh ? <p className="text-sm text-slate-500">보이는 시트가 없습니다.</p> : (
            <>
              <table className="border-collapse text-[13px] text-slate-800 bg-white">
                <colgroup><col style={{ width: 36 }} />{sh.widths.map((w, k) => <col key={k} style={{ minWidth: Math.max(40, Math.min(w, 320)) }} />)}</colgroup>
                <tbody>
                  {sh.rows.map((row, r) => (
                    <tr key={r}>
                      <td className="border border-slate-200 bg-slate-100 text-slate-400 text-[11px] text-center px-1 select-none sticky left-0">{r + 1}</td>
                      {row.map((c, k) => (c === null ? null : (
                        <td key={k} rowSpan={c.rs || 1} colSpan={c.cs || 1} className="border border-slate-100 px-2 py-1 whitespace-pre-wrap"
                          style={cellStyle(c.s != null ? sh.styles?.[c.s] : null, c.n)}>{c.v}</td>
                      )))}
                    </tr>
                  ))}
                </tbody>
              </table>
              {sh.cut && <p className="text-xs text-amber-700 mt-2">표가 커서 앞부분만 보여 줍니다. 전체는 내려받아 보세요.</p>}
            </>
          )}
        </div>
      </div>
    </div>
  );
}

// 셋업 자료로 랙 채우기: 계획 보기 → 반영
function SetupImport({ rack, file, onClose, onDone, showToast, onView }) {
  const [p, setP] = useState(null);
  const [skip, setSkip] = useState({});
  const [busy, setBusy] = useState(true);
  const url = `/api/intake/racks/${rack.id}/setup/`;
  useEffect(() => {
    apiJson(url, jsonBody('POST', { file_id: file.id })).then(setP)
      .catch((e) => { showToast(e.message, 'error'); onClose(); }).finally(() => setBusy(false));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const apply = () => {
    setBusy(true);
    apiJson(url, jsonBody('POST', { file_id: file.id, apply: true, skip: Object.keys(skip).filter((k) => skip[k]).map(Number) }))
      .then((d) => { showToast(`장비 ${d.result.made}대를 올리고 ${d.result.updated}대의 셋업 정보를 고쳤습니다.`); onDone(d); })
      .catch((e) => showToast(e.message, 'error')).finally(() => setBusy(false));
  };
  const TYPE = { server: '서버', storage: '스토리지', switch: '스위치', kvm: 'KVM' };
  const n = p ? p.devices.filter((d) => !skip[d.idx]).length : 0;
  return (
    <Modal title={`셋업 자료로 랙 채우기 · ${rack.name}`} onClose={onClose} wide>
      {!p ? <div className="py-10 text-center text-slate-400"><Loader2 className="animate-spin inline" /> 셋업 자료를 읽는 중…</div> : <>
        <p className="text-sm text-slate-600">
          <button className="text-blue-700 hover:underline" onClick={() => onView(file)}>{file.file_name}</button> ({p.sheet} 시트)에서 장비 {p.devices.length}대를 찾았습니다.
          같은 호스트명이 이미 랙에 있으면 위치는 그대로 두고 셋업 정보만 고칩니다. 위치는 반영한 뒤 랙 그림에서 끌어 옮기면 됩니다.
        </p>
        <div className="border rounded-lg overflow-auto max-h-[52vh] mt-3">
          <table className="w-full text-sm">
            <thead className="bg-slate-50 sticky top-0"><tr className="text-left text-xs text-slate-500"><th className="px-2 py-1.5 w-8" /><th className="px-2 py-1.5">장비</th><th className="px-2 py-1.5">종류</th><th className="px-2 py-1.5">위치</th><th className="px-2 py-1.5">IP · iDRAC</th><th className="px-2 py-1.5">VM · 비고</th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {p.devices.map((d) => (
                <tr key={d.idx} className={skip[d.idx] ? 'opacity-40' : ''}>
                  <td className="px-2 py-1.5"><input type="checkbox" checked={!skip[d.idx]} onChange={(e) => setSkip({ ...skip, [d.idx]: !e.target.checked })} aria-label="반영" /></td>
                  <td className="px-2 py-1.5 font-mono font-semibold whitespace-nowrap">{d.hostname}</td>
                  <td className="px-2 py-1.5 whitespace-nowrap">{TYPE[d.asset_type]} {d.size_u}U{d.gpu && <span className="ml-1 text-[11px] text-violet-700"><Cpu size={11} className="inline" /> GPU</span>}</td>
                  <td className="px-2 py-1.5 whitespace-nowrap">{d.action === 'update' ? <span className="text-slate-600">U{d.start_u} · 정보만 고침</span>
                    : d.start_u ? <span className="text-emerald-700 font-semibold">U{d.start_u}{d.size_u > 1 ? `~U${d.start_u + d.size_u - 1}` : ''} 새로</span> : <span className="text-red-600">빈자리 없음</span>}</td>
                  <td className="px-2 py-1.5 font-mono text-xs whitespace-nowrap">{d.ip || '—'}<div className="text-slate-500">{d.bmc}</div></td>
                  <td className="px-2 py-1.5 text-xs">{d.vms.length ? `VM ${d.vms.length}: ${d.vms.map((v) => v.name).join(', ')}` : '—'}{d.note && <div className="text-slate-500">{d.note}</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="text-xs text-slate-500 mt-2">S/N은 셋업 자료에 있으면 넣고, 없으면 나중에 넣습니다. 계정·비밀번호 칸은 가져오지 않습니다.</p>
      </>}
      <div className="flex justify-end gap-2 mt-4">
        <button className={btnGhost} onClick={onClose}>취소</button>
        <button className={btnPrimary} disabled={busy || !n} onClick={apply}>{busy && p && <Loader2 size={14} className="animate-spin" />} 랙에 반영 ({n}대)</button>
      </div>
    </Modal>
  );
}

// 장비 셋업 정보 (셋업 자료에서 읽음)
function SetupInfo({ setup }) {
  if (!setup || !Object.keys(setup).length) return null;
  const vols = (v) => Object.entries(v.volumes || {}).map(([k, x]) => `${k}:${x}`).join(' ');
  return (
    <section className="border border-slate-200 rounded-xl p-3">
      <h4 className="text-sm font-bold text-slate-800 flex items-center gap-1.5"><Wand2 size={14} className="text-emerald-600" /> 셋업 정보 <span className="text-xs font-normal text-slate-500">· {setup.file_name}</span></h4>
      <div className="grid grid-cols-3 gap-2 mt-2 text-sm">
        <div><div className="text-xs text-slate-500">미래로 IP</div><div className="font-mono">{setup.ip || '—'}</div></div>
        <div><div className="text-xs text-slate-500">iDRAC · iLO</div><div className="font-mono">{setup.bmc || '—'}</div></div>
        <div><div className="text-xs text-slate-500">GPU · 비고</div><div>{setup.gpu || setup.note || '—'}</div></div>
      </div>
      {setup.vms?.length > 0 && (
        <div className="overflow-x-auto mt-2">
          <table className="w-full text-xs">
            <thead><tr className="text-left text-slate-500"><th className="py-1 pr-2 font-semibold">VM · OS</th><th className="py-1 pr-2 font-semibold text-right">Core</th><th className="py-1 pr-2 font-semibold text-right">MEM</th><th className="py-1 pr-2 font-semibold">볼륨(GB)</th><th className="py-1 pr-2 font-semibold">Private IP</th><th className="py-1 font-semibold">Public IP</th></tr></thead>
            <tbody className="divide-y divide-slate-100">
              {setup.vms.map((v, k) => (
                <tr key={k}>
                  <td className="py-1 pr-2"><div className="font-mono font-semibold">{v.name}</div><div className="text-slate-500">{v.os}</div></td>
                  <td className="py-1 pr-2 text-right">{v.core}</td><td className="py-1 pr-2 text-right">{v.mem}</td>
                  <td className="py-1 pr-2 font-mono">{vols(v)}</td>
                  <td className="py-1 pr-2 font-mono whitespace-nowrap">{v.private_ip}</td><td className="py-1 font-mono whitespace-nowrap">{v.public_ip}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function ServerPanel({ server, busy, onSave, onDelete, onSaveMacs, onSaveMemory, onToStock, showToast }) {
  const [draft, setDraft] = useState(() => ({ ...server }));   // 부모가 key로 새로 그림
  return <>
    <div className="flex items-start justify-between gap-2">
      <div>
        <div className="text-xs text-slate-500">U{server.start_u}{server.size_u > 1 ? `~U${server.start_u + server.size_u - 1}` : ''} · {TYPES.find((t) => t[0] === server.asset_type)?.[1]}</div>
        <h3 className="text-xl font-bold font-mono text-slate-800">{server.hostname || server.model_name || '(이름 없음)'}</h3>
        {!ready(server) && <p className="text-xs text-amber-700 mt-0.5">{missing(server).join(' · ')} 없음</p>}
        {server.receiving_unit && <p className="text-[11px] text-blue-700 mt-0.5 inline-flex items-center gap-1"><PackageCheck size={12} /> 발주·납품 비교 확정에서 자동 등록</p>}
      </div>
      <div className="flex gap-1.5">
        {/* 납품되지 않은 장비 → 사내 전산 재고 (2026-12-21 박정식) */}
        <button className={btnGhost} onClick={onToStock} title="납품하지 않는 장비를 사내 전산 › 입출고·재고로 돌립니다">사내 전산 재고로</button>
        <button className={`${btnGhost} text-red-600`} onClick={onDelete}><Trash2 size={14} /> 지우기</button>
      </div>
    </div>
    <section className="border border-slate-200 rounded-xl p-3">
      <ServerFields value={draft} onChange={setDraft} />
      <div className="flex justify-end mt-3"><button className={btnPrimary} disabled={busy === 'server' || JSON.stringify(draft) === JSON.stringify(server)} onClick={() => onSave(draft)}>{busy === 'server' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} 장비 정보 저장</button></div>
    </section>
    {server.asset_type === 'server' && <MemorySection server={server} onSave={onSaveMemory} saving={busy === 'memory'} />}
    <SetupInfo setup={server.setup} />
    {(needsMac(server) || server.macs.length > 0) && (
      <section className="border border-slate-200 rounded-xl p-3">
        <h4 className="text-sm font-bold text-slate-800 mb-2">MAC 주소 (포트별)</h4>
        <MacTable server={server} onSave={onSaveMacs} saving={busy === 'mac'} />
      </section>
    )}
    {['server', 'switch'].includes(server.asset_type) && <RearPanel scope="intake" deviceId={server.id} showToast={showToast} />}
    <PartsList server={server} />
  </>;
}

export default function Intake({ showToast, onOpenReview, onSiteChanged }) {
  const [racks, setRacks] = useState(null);
  const [rack, setRack] = useState(null);
  const [selId, setSelId] = useState(null);
  const [tabRaw, setTab] = useState('rack');
  const [form, setForm] = useState(null);         // {kind:'rack'|'newRack'|'server', ...}
  const [paste, setPaste] = useState(false);
  const [partsFile, setPartsFile] = useState(null);   // 읽어서 짝짓기 미리 보기 중인 Parts 파일
  const [viewFile, setViewFile] = useState(null);     // 엑셀 팝업 보기
  const [setupFile, setSetupFile] = useState(null);   // 셋업 자료로 랙 채우기
  const [busy, setBusy] = useState('');
  const [transferring, setTransferring] = useState(false);   // 사이트 현황으로 넘기기 창
  const [toStock, setToStock] = useState(null);   // 사내 전산 재고로 돌리기 창 (2026-12-21)
  const dragRef = useRef(null);

  const take = useCallback((d) => {
    if (d.racks) setRacks(d.racks);
    if (d.rack) setRack(d.rack);
    if (d.selected) { setSelId(d.selected); setTab('server'); }
    if (d.registered) {
      const n = d.registered.placed.length, w = d.registered.waiting;
      if (n || w) showToast(`납품 확정 장비 ${n}대를 빈 자리에 올렸습니다.${w ? ` (자리가 없어 ${w}대는 대기)` : ''}`, w ? 'warning' : 'success');
    }
    (d.warnings || []).forEach((w) => showToast(w, 'warning'));
  }, [showToast]);
  const fail = (e) => showToast(e.message, 'error');
  const call = (key, p) => { setBusy(key); return p.then(take).catch(fail).finally(() => setBusy('')); };

  useEffect(() => {
    apiJson('/api/intake/').then((d) => {
      setRacks(d.racks);
      if (d.racks.length) apiJson(`/api/intake/racks/${d.racks[0].id}/`).then(take).catch(fail);
    }).catch(fail);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const server = rack?.servers.find((s) => s.id === selId) || null;

  const openRack = (id) => { setSelId(null); setTab('rack'); apiJson(`/api/intake/racks/${id}/`).then(take).catch(fail); };
  const saveRack = (data) => call('rack', apiJson(form.kind === 'newRack' ? '/api/intake/racks/' : `/api/intake/racks/${rack.id}/`,
    jsonBody(form.kind === 'newRack' ? 'POST' : 'PUT', data))).then(() => setForm(null));
  const deleteRack = () => {
    if (!window.confirm(`'${rack.name}' 랙을 지울까요? (랙 셋업 정보 파일도 함께 지워집니다)`)) return;
    apiJson(`/api/intake/racks/${rack.id}/`, { method: 'DELETE' })
      .then((d) => { setRacks(d.racks); setRack(null); setSelId(null); if (d.racks.length) openRack(d.racks[0].id); })
      .catch(fail);
  };
  const addServer = (data) => call('server', apiJson(`/api/intake/racks/${rack.id}/servers/`, jsonBody('POST', data))).then(() => setForm(null));
  const saveServer = (draft) => call('server', apiJson(`/api/intake/servers/${server.id}/`, jsonBody('PUT', draft)));
  const deleteServer = () => {
    if (!window.confirm(`'${server.hostname || server.model_name || `U${server.start_u}`}' 장비를 지울까요? MAC·Parts 파일도 함께 지워집니다.`)) return;
    call('server', apiJson(`/api/intake/servers/${server.id}/`, { method: 'DELETE' })).then(() => setSelId(null));
  };
  const saveMacs = (rows) => call('mac', apiJson(`/api/intake/servers/${server.id}/macs/`, jsonBody('PUT', { macs: rows })))
    .then(() => showToast('MAC을 저장했습니다.'));
  const saveMemory = (rows) => call('memory', apiJson(`/api/intake/servers/${server.id}/memory/`, jsonBody('PUT', { rows })))
    .then(() => showToast('메모리를 확정했습니다.'));
  const upload = (kind, target, file) => {
    const fd = new FormData();
    fd.append('kind', kind); fd.append('target', target); fd.append('file', file); fd.append('rack', rack.id);
    setBusy(`file-${kind}`);
    apiFetch('/api/intake/files/', { method: 'POST', body: fd })
      .then(async (r) => {
        const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.error || `서버 오류 (${r.status})`);
        take(d); showToast(`${file.name}을(를) 올렸습니다.`);
        if (kind === 'RACK_SETUP' && isXlsx(file.name) && d.file) setSetupFile(d.file);   // 셋업 자료 → 랙 채우기 계획
      })
      .catch(fail).finally(() => setBusy(''));
  };
  const delFile = (f) => {
    if (!window.confirm(`${f.file_name}을(를) 지울까요?`)) return;
    call('file', apiJson(`/api/intake/files/${f.id}/?rack=${rack.id}`, { method: 'DELETE' }));
  };
  // 랙 그림에서 끌어 옮기기 (같은 랙 안)
  const onDrop = (e, u) => {
    e.preventDefault();
    const s = dragRef.current; dragRef.current = null;
    if (!s || s.start_u === u) return;
    call('server', apiJson(`/api/intake/servers/${s.id}/`, jsonBody('PUT', { ...s, start_u: u })));
  };

  if (racks === null) return <div className="flex-1 flex items-center justify-center text-slate-400"><Loader2 className="animate-spin" /></div>;

  const pj = rack?.project;
  const diagramServers = (rack?.servers || []).map((s) => ({ ...s, status: ready(s) ? 'OPER' : 'WAIT', specs: { asset_type: s.asset_type } }));
  const TABS = [['rack', '랙'], ['project', '프로젝트'], ...(server ? [['server', '장비']] : [])];
  const tab = tabRaw === 'server' && !server ? 'rack' : tabRaw;   // 장비를 안 고르면 장비 탭은 숨기고 랙 탭

  return (
    <div className="flex-1 flex flex-col min-h-0 p-4 gap-3 overflow-auto">
      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div>
          <h2 className="text-xl font-bold text-slate-800 flex items-center gap-2"><MenuIcon view="intake" size={22} /> 사내 입고</h2>
          <p className="text-sm text-slate-500">회사 셋업실의 사내 입고 전용 랙입니다. 랙 칸을 눌러 장비를 올리고, 셋업 정보·MAC·Parts·납품확인서를 붙여 둡니다.</p>
        </div>
        <button className={btnPrimary} onClick={() => setForm({ kind: 'newRack' })}><Plus size={15} /> 랙 추가</button>
      </div>

      {!racks.length ? (
        <div className="flex-1 flex items-center justify-center">
          <div className="text-center bg-white border border-slate-200 rounded-xl px-8 py-10 max-w-md">
            <Boxes className="mx-auto text-slate-300" size={32} />
            <p className="mt-3 font-bold text-slate-700">아직 사내 입고 랙이 없습니다</p>
            <p className="text-sm text-slate-500 mt-1">셋업실 랙을 추가하고 용도·프로젝트를 적어 두세요.</p>
            <button className={`${btnPrimary} mt-4`} onClick={() => setForm({ kind: 'newRack' })}><Plus size={15} /> 첫 랙 추가</button>
          </div>
        </div>
      ) : (
        <div className="flex gap-4 min-h-0 flex-1 flex-col xl:flex-row">
          {/* 랙 목록 */}
          <div className="xl:w-64 shrink-0 flex xl:flex-col gap-2 overflow-auto">
            {racks.map((r) => (
              <button key={r.id} onClick={() => openRack(r.id)}
                className={`text-left rounded-xl border p-3 min-w-[200px] transition ${rack?.id === r.id ? 'bg-slate-900 text-white border-slate-900' : 'bg-white border-slate-200 hover:border-emerald-400'}`}>
                <div className="font-bold font-mono text-sm truncate">{r.name}</div>
                <div className={`text-xs mt-0.5 truncate ${rack?.id === r.id ? 'text-emerald-300' : 'text-emerald-700'}`}>{r.purpose || '용도 미입력'}</div>
                <div className={`text-[11px] mt-1 flex justify-between gap-2 ${rack?.id === r.id ? 'text-slate-300' : 'text-slate-500'}`}>
                  <span className="font-mono truncate">{r.pjt_code || 'PJT 없음'}</span><span className="whitespace-nowrap">장비 {r.server_count}</span>
                </div>
              </button>
            ))}
          </div>

          {rack && (
            <>
              {/* 랙 그림 */}
              <div className="flex flex-col gap-2 min-h-[600px]">
                <div className="flex items-center justify-between gap-2">
                  <div className="text-xs text-slate-500 flex items-center gap-3">
                    <span className="flex items-center gap-1" title="서버 S/N·MAC·Parts, 스토리지·스위치 S/N·Parts, KVM S/N"><span className="w-2 h-2 rounded-full bg-emerald-500" /> 필요정보 충족</span>
                    <span className="flex items-center gap-1" title="S/N·MAC·Parts 중 빠진 정보가 있음"><span className="w-2 h-2 rounded-full bg-amber-400" /> 필요정보 부족</span>
                  </div>
                  <button className={btnGhost} disabled={!rack.servers.length} onClick={() => setPaste(true)}><ClipboardPaste size={14} /> MAC 붙여넣기</button>
                </div>
                <RackDiagram rack={{ ...rack, total_u_space: rack.total_u }} servers={diagramServers} selectedServerId={selId}
                  onEmptyUClick={(u) => setForm({ kind: 'server', value: blankServer(u) })}
                  onServerClick={(s) => { setSelId(s.id); setTab('server'); }}
                  onDragStart={(e, s) => { dragRef.current = rack.servers.find((x) => x.id === s.id); e.dataTransfer.effectAllowed = 'move'; }}
                  onDragOver={(e) => e.preventDefault()} onDrop={onDrop}
                  onRackNameClick={() => setTab('rack')} onCopyImage={() => showToast('사내 입고 랙은 그림 복사를 지원하지 않습니다.', 'warning')} />
              </div>

              {/* 오른쪽: 랙 · 프로젝트 · 장비 */}
              <div className="flex-1 min-w-0 bg-white rounded-2xl border border-slate-200 flex flex-col">
                <div className="flex border-b border-slate-200 px-3 pt-2 gap-1">
                  {TABS.map(([k, t]) => (
                    <button key={k} onClick={() => setTab(k)} disabled={k === 'server' && !server}
                      className={`px-3 py-2 text-sm font-semibold border-b-2 -mb-px disabled:opacity-40 ${tab === k ? 'border-emerald-600 text-emerald-700' : 'border-transparent text-slate-500 hover:text-slate-800'}`}>{t}</button>
                  ))}
                </div>
                <div className="p-4 space-y-4 overflow-auto">
                  {tab === 'rack' && <>
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <div className="text-xs text-slate-500">사내 입고 랙 · {rack.total_u}U{rack.location ? ` · ${rack.location}` : ''}</div>
                        <h3 className="text-2xl font-bold font-mono text-slate-800">{rack.name}</h3>
                        <p className="text-emerald-700 font-semibold mt-1">{rack.purpose || <span className="text-slate-400 font-normal">용도를 적어 주세요</span>}</p>
                        {rack.note && <p className="text-sm text-slate-600 mt-1 whitespace-pre-wrap">{rack.note}</p>}
                      </div>
                      <div className="flex gap-2 shrink-0">
                        <button className={`${btnPrimary} !bg-emerald-600 hover:!bg-emerald-700`} disabled={!rack.servers.length} onClick={() => setTransferring(true)}
                          title="셋업이 끝난 장비를 사이트 현황 랙과 H/W 현황으로"><Send size={14} /> 사이트 현황으로 넘기기</button>
                        <button className={btnGhost} onClick={() => setForm({ kind: 'rack' })}>고치기</button>
                        <button className={`${btnGhost} text-red-600`} onClick={deleteRack} disabled={rack.servers.length > 0} title={rack.servers.length ? '장비가 있으면 지울 수 없습니다' : ''}><Trash2 size={14} /></button>
                      </div>
                    </div>
                    <div className="grid grid-cols-3 gap-2 text-center">
                      {[['장비', rack.servers.length], ['준비 끝', rack.servers.filter(ready).length], ['빠진 것 있음', rack.servers.filter((s) => !ready(s)).length]].map(([t, n]) => (
                        <div key={t} className="rounded-xl bg-slate-50 border border-slate-200 py-2"><div className="text-xl font-bold text-slate-800">{n}</div><div className="text-xs text-slate-500">{t}</div></div>
                      ))}
                    </div>
                    {rack.receiving && (
                      <section className="border border-blue-200 bg-blue-50/40 rounded-xl p-3">
                        <div className="flex items-center justify-between gap-2">
                          <h4 className="text-sm font-bold text-slate-800 flex items-center gap-1.5"><PackageCheck size={15} className="text-blue-600" /> 발주·납품 비교 확정 장비 <span className="font-normal text-slate-500">({rack.pjt_code})</span></h4>
                          {rack.receiving.waiting.length > 0 && <button className={btnGhost} disabled={busy === 'recv'}
                            onClick={() => call('recv', apiJson(`/api/intake/racks/${rack.id}/receiving/`, jsonBody('POST', {})))}>{busy === 'recv' && <Loader2 size={13} className="animate-spin" />} 남은 장비 다시 올리기</button>}
                        </div>
                        {!rack.receiving.total ? <p className="text-xs text-slate-500 mt-1">발주·납품 비교에서 이 PJT 의 납품확인서 비교를 확정하면, 입고 장비가 이 랙 빈 자리에 자동으로 올라옵니다.</p> : <>
                          <div className="grid grid-cols-4 gap-2 mt-2 text-center">
                            {[['확정', rack.receiving.total, 'text-slate-800'], ['이 랙', rack.receiving.here, 'text-blue-700'], ['다른 랙', rack.receiving.other, 'text-slate-600'],
                              ['대기 (자리 없음)', rack.receiving.waiting.length, rack.receiving.waiting.length ? 'text-amber-600' : 'text-slate-400']].map(([t, n, c]) => (
                              <div key={t} className="rounded-lg bg-white border border-blue-100 py-1.5"><div className={`text-lg font-bold ${c}`}>{n}</div><div className="text-[11px] text-slate-500">{t}</div></div>
                            ))}
                          </div>
                          {rack.receiving.waiting.length > 0 && (
                            <ul className="mt-2 text-xs text-amber-800 space-y-0.5">
                              {rack.receiving.waiting.slice(0, 8).map((u) => <li key={u.id}>· {TYPES.find((t) => t[0] === u.type)?.[1]} {u.model} #{u.seq}{u.serial_number ? ` (${u.serial_number})` : ''}</li>)}
                              {rack.receiving.waiting.length > 8 && <li>… 외 {rack.receiving.waiting.length - 8}대</li>}
                            </ul>
                          )}
                          {rack.receiving.moved > 0 && <p className="text-[11px] text-slate-500 mt-1.5">사이트 현황으로 넘긴 장비 {rack.receiving.moved}대</p>}
                        </>}
                      </section>
                    )}
                    <FileBox title="랙 셋업 정보" hint="셋업 자료 엑셀을 올리면 장비를 랙에 자동으로 놓고 IP·iDRAC·VM 정보를 넣습니다 (스위치 맨 위 · 그 아래 KVM, 스토리지 맨 아래, 서버는 그 위에 문서 순서대로 · GPU 서버 2U)"
                      files={rack.files} busy={busy === 'file-RACK_SETUP'} onUpload={(f) => upload('RACK_SETUP', rack.id, f)} onDelete={delFile} onView={setViewFile}
                      extra={(f) => isXlsx(f.file_name) && <button className="text-xs text-emerald-700 hover:underline whitespace-nowrap inline-flex items-center gap-0.5" onClick={() => setSetupFile(f)}><Wand2 size={12} /> 랙에 반영</button>} />
                    <FileBox title="Parts 정보" hint="랙 전체 Parts 파일(엑셀·PDF)을 올리면 호스트명·S/N으로 장비와 짝지어 부품 목록을 넣습니다."
                      files={rack.parts_files.map((f) => ({ ...f, label: `${f.file_name} — 장비 ${f.matched.length}대` }))}
                      busy={!!partsFile} onUpload={(f) => setPartsFile(f)} onDelete={delFile} onView={setViewFile} />
                    {rack.servers.some((s) => !ready(s)) && (
                      <section className="border border-amber-200 bg-amber-50/60 rounded-xl p-3">
                        <h4 className="text-sm font-bold text-amber-800 flex items-center gap-1.5"><AlertTriangle size={15} /> 빠진 것 있는 장비</h4>
                        <ul className="mt-1 text-sm">
                          {rack.servers.filter((s) => !ready(s)).map((s) => (
                            <li key={s.id}><button className="hover:underline font-mono" onClick={() => { setSelId(s.id); setTab('server'); }}>U{s.start_u} {s.hostname || s.model_name || '(이름 없음)'}</button> <span className="text-amber-700 text-xs">— {missing(s).join(' · ')} 없음</span></li>
                          ))}
                        </ul>
                      </section>
                    )}
                    {rack.transferred.length > 0 && (
                      <section className="border border-slate-200 rounded-xl p-3">
                        <h4 className="text-sm font-bold text-slate-800 flex items-center gap-1.5"><History size={15} className="text-emerald-600" /> 넘긴 장비 (사이트 현황·사내 전산) <span className="font-normal text-slate-500">{rack.transferred.length}대</span></h4>
                        <ul className="mt-1 divide-y divide-slate-100 text-sm">
                          {rack.transferred.map((t) => (
                            <li key={t.id} className="py-1.5 flex items-center gap-2">
                              <span className="text-[11px] px-1.5 py-0.5 rounded border border-slate-200 text-slate-600 whitespace-nowrap">{TYPES.find((x) => x[0] === t.asset_type)?.[1]}</span>
                              <span className="font-mono font-semibold truncate">{t.hostname || t.model_name}</span>
                              <span className="flex-1 min-w-0 text-xs text-slate-500 truncate">→ {t.where}</span>
                              <span className="text-[11px] text-slate-400 whitespace-nowrap">{fmtDate(t.at).slice(0, 10)}</span>
                            </li>
                          ))}
                        </ul>
                      </section>
                    )}
                  </>}

                  {tab === 'project' && (!pj ? (
                    <div className="text-sm text-slate-500 py-6 text-center">이 랙에 프로젝트(PJT)가 없습니다. <button className="underline text-emerald-700" onClick={() => setForm({ kind: 'rack' })}>랙 정보 고치기</button>에서 PJT 코드를 골라 주세요.</div>
                  ) : <>
                    <div>
                      <div className="text-xs text-slate-500">프로젝트 (기준정보 PJT)</div>
                      <h3 className="text-lg font-bold font-mono text-slate-800">{pj.code}</h3>
                      <p className="text-sm text-slate-600">{[pj.customer && `고객사 ${pj.customer}`, pj.line && `라인 ${pj.line}`, pj.product && `제품 ${pj.product}`].filter(Boolean).join(' · ')}</p>
                    </div>
                    <section className="border border-blue-200 bg-blue-50/40 rounded-xl p-3">
                      <h4 className="text-sm font-bold text-slate-800">같은 PJT의 심의건 (ADB 심의)</h4>
                      <ul className="mt-1 divide-y divide-blue-100">
                        {pj.reviews.map((r) => (
                          <li key={r.id} className="py-1.5 text-sm flex items-center gap-2">
                            <span className="text-[11px] px-1.5 py-0.5 rounded bg-white border border-slate-200 text-slate-600 whitespace-nowrap">{r.status_label}</span>
                            <span className="flex-1 min-w-0 truncate font-semibold">{r.title}</span>
                            <span className="text-xs text-slate-500 whitespace-nowrap">서버 {r.counts.server} · 스토리지 {r.counts.storage} · NW {r.counts.nw}</span>
                            {onOpenReview && <button className="text-xs text-blue-700 hover:underline whitespace-nowrap inline-flex items-center gap-0.5" onClick={() => onOpenReview(r.id)}><ExternalLink size={12} /> 열기</button>}
                          </li>
                        ))}
                        {!pj.reviews.length && <li className="py-1.5 text-xs text-slate-500">이 PJT 코드가 붙은 심의건이 없습니다. (ADB 심의 › 견적서에서 심의건에 PJT 코드를 붙이면 여기에 보입니다)</li>}
                      </ul>
                    </section>
                    <FileBox title="표준 셋업 구성" hint="이 프로젝트의 표준 셋업 구성 (같은 PJT의 모든 랙에서 함께 보임)"
                      files={pj.files.filter((f) => f.kind === 'STD_SETUP')} busy={busy === 'file-STD_SETUP'} onUpload={(f) => upload('STD_SETUP', pj.code, f)} onDelete={delFile} onView={setViewFile} />
                    <FileBox title="납품확인서" hint="PDF 원본. 발주·납품 비교에서 올린 것은 아래에 함께 보입니다."
                      files={pj.files.filter((f) => f.kind === 'DELIVERY')} busy={busy === 'file-DELIVERY'} onUpload={(f) => upload('DELIVERY', pj.code, f)} onDelete={delFile} onView={setViewFile} />
                    <section className="border border-slate-200 rounded-xl p-3">
                      <h4 className="text-sm font-bold text-slate-800 flex items-center gap-1.5"><ExternalLink size={14} className="text-blue-600" /> 발주·납품 비교에서 가져온 납품확인서</h4>
                      {!pj.receiving_project ? <p className="text-xs text-slate-500 mt-1">발주·납품 비교에 이 PJT 프로젝트가 아직 없습니다. 그곳에서 납품확인서를 올리면 여기에도 보입니다.</p> : (
                        <ul className="mt-1 divide-y divide-slate-100">
                          {pj.receiving_docs.map((d) => (
                            <li key={d.id} className="py-1.5 text-sm flex items-center gap-2">
                              <span className="flex-1 truncate">{d.doc_no || '번호 없음'} · {d.vendor || '공급사 미입력'}</span>
                              <span className="text-xs text-slate-400">{fmtDate(d.created_at).slice(0, 10)}</span>
                              {d.has_file ? <a className="text-blue-700 hover:underline text-xs inline-flex items-center gap-1" href={`${API_BASE_URL}${d.url}`}><Download size={13} /> {d.file_name || '원본'}</a> : <span className="text-xs text-slate-400">원본 파일 없음</span>}
                            </li>
                          ))}
                          {!pj.receiving_docs.length && <li className="py-1.5 text-xs text-slate-500">아직 납품확인서가 없습니다.</li>}
                        </ul>
                      )}
                    </section>
                  </>)}

                  {tab === 'server' && server && <ServerPanel key={JSON.stringify(server)} server={server} busy={busy}
                    onSave={saveServer} onDelete={deleteServer} onSaveMacs={saveMacs} onSaveMemory={saveMemory} onToStock={() => setToStock(server)} showToast={showToast} />}
                </div>
              </div>
            </>
          )}
        </div>
      )}

      {(form?.kind === 'newRack' || form?.kind === 'rack') && (
        <RackForm rack={form.kind === 'rack' ? rack : null} saving={busy === 'rack'} onClose={() => setForm(null)} onSave={saveRack} />
      )}
      {form?.kind === 'server' && (
        <Modal title={`U${form.value.start_u}에 장비 올리기 · ${rack.name}`} onClose={() => setForm(null)}>
          <ServerFields value={form.value} onChange={(v) => setForm({ ...form, value: v })} />
          <div className="flex justify-end gap-2 mt-4">
            <button className={btnGhost} onClick={() => setForm(null)}>취소</button>
            <button className={btnPrimary} disabled={busy === 'server'} onClick={() => addServer(form.value)}>{busy === 'server' && <Loader2 size={14} className="animate-spin" />} 올리기</button>
          </div>
        </Modal>
      )}
      {viewFile && <ExcelViewer file={viewFile} onClose={() => setViewFile(null)} showToast={showToast} />}
      {setupFile && rack && <SetupImport rack={rack} file={setupFile} showToast={showToast} onView={setViewFile}
        onClose={() => setSetupFile(null)} onDone={(d) => { take(d); setSetupFile(null); }} />}
      {partsFile && rack && <PartsImport rack={rack} file={partsFile} showToast={showToast} onClose={() => setPartsFile(null)}
        onDone={(d) => { take(d); setPartsFile(null); }} />}
      {transferring && rack && <IntakeTransfer rack={rack} showToast={showToast} onClose={() => setTransferring(false)}
        onDone={(d) => { take(d); setTransferring(false); setSelId(null); onSiteChanged?.();
          const c = d.plan.counts; showToast(`${d.plan.rows.length}대를 넘겼습니다 → ${d.plan.where} · ${d.plan.target.name} (서버 H/W ${c.server} · 스토리지 H/W ${c.storage} · 랙에만 ${c.rack_only})`); }} />}
      {toStock && rack && <ToCorpStockModal server={toStock} showToast={showToast} onClose={() => setToStock(null)}
        onDone={() => { setToStock(null); setSelId(null); apiJson(`/api/intake/racks/${rack.id}/`).then(take).catch(() => {}); }} />}
      {paste && rack && <PasteMacs rack={rack} showToast={showToast} onClose={() => setPaste(false)} onDone={(d) => { take(d); setPaste(false); }} />}
    </div>
  );
}

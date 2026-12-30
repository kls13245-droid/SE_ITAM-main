import { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Plus, Search, FileText, Loader2, X, Save, Trash2, Pencil, ArrowUp, ArrowDown, Copy, EyeOff, RefreshCw, Paperclip, Download, ChevronRight, ChevronsUpDown } from 'lucide-react';
import { API_BASE_URL, apiJson, jsonBody } from '../api/client';
import MenuIcon from './MenuIcon';

// (2026-12-29 박정식) 유형별 날짜 이름, 접수·취소, 내용 4칸(현상·원인·조치·재발방지대책), 서비스 레포트 첨부

/*
 * 장애·유지보수 보고
 *  - 장애 / PM(후속 조치) / 유지 보수 건을 입력하고 날짜별 진행 기록을 쌓는다.
 *  - '주간보고 글'은 주간보고의 [장애 및 유지보수] 섹션에 붙여 넣을 글을 만들어 준다 (복사해서 붙여 넣기).
 *  - 올해 건수 표(IncidentCountsTable)는 2026-12-09부터 대시보드에 있다 (처리율 카드의 「건수 수정」 창).
 */

const KINDS = [['FAULT', '장애'], ['PM', 'PM (후속 조치)'], ['MAINT', '유지 보수']];
const KIND_LABEL = Object.fromEntries(KINDS);
const KIND_STYLE = {
  FAULT: 'bg-red-50 text-red-700 border-red-200',
  PM: 'bg-sky-50 text-sky-700 border-sky-200',
  MAINT: 'bg-amber-50 text-amber-700 border-amber-200',
};
const STATUSES = [['RECEIVED', '접수'], ['IN_PROGRESS', '진행 중'], ['WAIT', '대기'], ['HOLD', '보류'], ['DONE', '완료'], ['CANCELED', '취소']];
const OPEN = ['RECEIVED', 'IN_PROGRESS', 'WAIT', 'HOLD'];
// 날짜 칸은 같고 이름만 다르다 (서버 Incident.DATE_LABELS)
const dateLabels = (kind) => (kind === 'MAINT' ? ['접수일', '진행일', '완료일'] : ['발생일', '조치일', '완료일']);
// (2026-12-30 박정식) 이전 유지보수 웹페이지의 마크다운 양식을 합침: 완료조건·접수 정보 표·접수 내용·결과
const WORK = [['symptom', '현상', '예: 7F 서버 PSU 1번 LED 적색 점등'], ['cause_text', '원인', '예: PSU 노후로 인한 전원부 불량'], ['action_text', '조치', '예: PSU 교체'], ['result_text', '결과', '예: 이중화 복구, 정상 동작 확인']];
const PREVENTION = ['prevention', '재발방지대책', '예: 예비 PSU 확보, 분기 PM 때 전원부 점검 추가'];
// 장애·PM = 현상·원인·조치·결과·재발방지대책, 유지보수 = 조치 내용만. 유지보수로 바꿔도 이미 적은 다른 칸은 숨기지 않는다
const workFields = (x) => (x.kind !== 'MAINT' ? [...WORK, PREVENTION]
  : [['action_text', '조치 내용', '예: 디스크 4개 증설 후 용량 확인'], ...[...WORK, PREVENTION].filter(([k]) => k !== 'action_text' && (x[k] || '').trim())]);
const checkList = (kind) => (kind === 'MAINT' ? [['RECEIVE', '유지보수 접수'], ['ACTION', '유지보수 조치'], ['RESULT', '결과정리']]
  : [['RECEIVE', '장애 접수'], ['CAUSE', '원인 분석'], ['ACTION', '장애 조치'], ['RESULT', '결과정리']]);
const CHARGES = [['PAID', '유상'], ['FREE', '무상']];
const overdue = (i) => !!i.due_on && OPEN.includes(i.status) && i.due_on < today();

// 접수 정보 | 대상 정보 표 (입력 창과 상세가 같은 모양). rows: [[이름, 내용, 이름, 내용], …]
function InfoTable({ rows }) {
  const th = 'break-keep bg-slate-50 px-3 py-2 font-bold text-slate-700 flex items-center border-b border-slate-200';
  const td = 'px-2 py-1.5 min-w-0 flex items-center border-b border-slate-200 md:border-r';
  return (
    <div className="border border-slate-200 rounded-lg overflow-hidden text-sm">
      <div className="hidden md:grid grid-cols-2 bg-slate-100 text-slate-600 font-bold border-b border-slate-200"><div className="px-3 py-1.5 border-r border-slate-200">접수 정보</div><div className="px-3 py-1.5">대상 정보</div></div>
      <div className="grid grid-cols-[7.5rem_minmax(0,1fr)] md:grid-cols-[7.5rem_minmax(0,1fr)_7.5rem_minmax(0,1fr)] -mb-px">
        {rows.flatMap(([a, x, b, y], i) => [<div key={`${i}a`} className={th}>{a}</div>, <div key={`${i}x`} className={td}>{x}</div>, <div key={`${i}b`} className={th}>{b}</div>, <div key={`${i}y`} className={`${td} md:border-r-0`}>{y}</div>])}
      </div>
    </div>
  );
}

// 프로젝트 코드: 기준정보 PJT 코드에서 찾아 주고, 목록에 없는 코드도 직접 적을 수 있다
function PjtInput({ value, onChange }) {
  const [list, setList] = useState([]);
  useEffect(() => {
    const w = value.trim();
    if (w.length < 2) return undefined;
    let on = true;
    const t = setTimeout(() => apiJson(`/api/core/pjt-codes/search/?all=1&q=${encodeURIComponent(w)}`).then((d) => on && setList(d.codes || [])).catch(() => {}), 200);
    return () => { on = false; clearTimeout(t); };
  }, [value]);
  return (
    <>
      <input aria-label="프로젝트 코드" required list="incident-pjt" className={`${input} font-mono ${value.trim() ? '' : 'border-red-300 bg-red-50/40'}`} value={value} onChange={(e) => onChange(e.target.value)} placeholder="반드시 입력" />
      <datalist id="incident-pjt">{list.map((c) => <option key={c.code} value={c.code}>{[c.site, c.line, c.product].filter(Boolean).join(' · ')}</option>)}</datalist>
    </>
  );
}

const FILE_TYPES = '.pdf,.jpg,.jpeg,.png,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.hwp,.hwpx,.txt,.zip,.msg,.eml';   // 서버 incidents/storage.py 와 같게
const MAX_MB = 19;
const fmtSize = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)}MB` : `${Math.max(1, Math.round(n / 1024))}KB`);

// 서비스 레포트를 하나씩 올린다. 돌려주는 값: { inc: 마지막 응답, failed: [이유] }
async function uploadReports(id, files) {
  let inc = null;
  const failed = [];
  for (const file of files) {
    const body = new FormData();
    body.append('file', file);
    try { inc = await apiJson(`/api/incidents/${id}/files/`, { method: 'POST', body }); }
    catch (err) { failed.push(err.status === 413 ? `${file.name}: 파일이 너무 큽니다` : err.message); }
  }
  return { inc, failed };
}

function FilePick({ onPick, busy, showToast }) {
  const ref = useRef(null);
  const pick = (e) => {
    const all = [...e.target.files], ok = all.filter((f) => f.size <= MAX_MB * 1048576);
    if (ok.length < all.length) showToast(`한 파일은 ${MAX_MB}MB까지 올릴 수 있습니다: ${all.filter((f) => !ok.includes(f)).map((f) => f.name).join(', ')}`, 'error');
    e.target.value = '';
    if (ok.length) onPick(ok);
  };
  return (
    <>
      <input ref={ref} type="file" multiple accept={FILE_TYPES} className="hidden" onChange={pick} aria-label="서비스 레포트 파일" />
      <button type="button" className={btnGhost} onClick={() => ref.current.click()} disabled={busy}>{busy ? <Loader2 size={14} className="animate-spin" /> : <Paperclip size={14} />} 파일 고르기</button>
    </>
  );
}
const STATUS_LABEL = Object.fromEntries(STATUSES);
const STATUS_STYLE = {
  RECEIVED: 'bg-cyan-50 text-cyan-800 border-cyan-200',
  CANCELED: 'bg-white text-slate-500 border-slate-300 line-through',
  IN_PROGRESS: 'bg-blue-50 text-blue-700 border-blue-200',
  WAIT: 'bg-slate-100 text-slate-600 border-slate-200',
  HOLD: 'bg-slate-100 text-slate-600 border-slate-200',
  DONE: 'bg-emerald-50 text-emerald-700 border-emerald-200',
};

const btn = 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium border transition-colors disabled:opacity-50';
const btnGhost = `${btn} bg-white border-slate-200 text-slate-600 hover:bg-slate-50`;
const btnPrimary = `${btn} bg-blue-600 border-blue-600 text-white hover:bg-blue-700`;
const input = 'w-full border border-slate-200 rounded-lg px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-blue-500';

const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};
const md = (v) => (v ? `${v.slice(5, 7)}/${v.slice(8, 10)}` : '');
const EMPTY = { kind: 'FAULT', title: '', status: 'IN_PROGRESS', occurred_on: today(), action_on: '', done_on: '', checks: [], receiver: '', received_on: '', pjt_code: '', requester: '', charge: '', due_on: '', intake_text: '', symptom: '', cause_text: '', action_text: '', result_text: '', prevention: '', asset_name: '', field_asset_id: '', hide_in_report: false, cause: '', parts: [] };
// 원인 (2026-12-17): H/W 현황 장비와 연결되면 진행 중 동안 장비 상태를 바꾼다 (서버 incidents/sync.py)
const CAUSES = [['HW', 'H/W Parts 불량'], ['FW', 'F/W(펌웨어)'], ['OS', 'OS 문제'], ['SW', '제품·SW'], ['NET', '네트워크'], ['ETC', '기타']];
const CAUSE_LABEL = Object.fromEntries(CAUSES);
const HW_PARTS = [['cpu', 'CPU'], ['memory', 'Memory'], ['network', 'Network'], ['disk', 'Disk'], ['fans', 'Fan'], ['cache_battery', 'Cache Battery']];
const willStatus = (cause) => (cause === 'HW' ? 'Parts 교체 필요' : '확인 필요');

function Badge({ cls, children }) {
  return <span className={`inline-block px-2 py-0.5 rounded-full text-xs font-medium border whitespace-nowrap ${cls}`}>{children}</span>;
}

function Modal({ title, onClose, children, wide }) {
  // body 에 그린다: 화면 안에 그리면 긴 창의 제목·닫기 버튼이 상단 메뉴에 가려짐 (2026-12-29)
  return createPortal(
    <div className="fixed inset-0 bg-slate-900/40 z-50 flex items-center justify-center p-4" onMouseDown={onClose}>
      <div className={`bg-white rounded-xl shadow-xl w-full ${wide ? 'max-w-4xl' : 'max-w-xl'} max-h-[90vh] flex flex-col`} onMouseDown={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-5 py-3 border-b">
          <h3 className="font-bold text-slate-800">{title}</h3>
          <button onClick={onClose} aria-label="닫기" className="p-1 rounded hover:bg-slate-100"><X size={18} /></button>
        </div>
        <div className="overflow-y-auto p-5">{children}</div>
      </div>
    </div>, document.body);
}

const COUNT_COLS = [['in_progress', '진행 중'], ['done', '완료'], ['waiting', '보류 및 대기']];

// 건수 표 (대시보드에 둔다). '표 수정'을 누르면 칸을 직접 고칠 수 있다 (총 건수 = 세 칸의 합)
export function IncidentCountsTable({ counts, year, onSaved, showToast }) {
  const [edit, setEdit] = useState(null); // {FAULT: {in_progress, done, waiting}, ...}
  const [saving, setSaving] = useState(false);
  const start = () => setEdit(Object.fromEntries(counts.map((r) => [r.kind, { in_progress: r.in_progress, done: r.done, waiting: r.waiting }])));
  const setCell = (kind, key, v) => setEdit((e) => ({ ...e, [kind]: { ...e[kind], [key]: v } }));
  const num = (v) => Math.max(0, parseInt(v, 10) || 0);
  const save = () => {
    setSaving(true);
    const values = Object.fromEntries(Object.entries(edit).map(([k, v]) => [k, { in_progress: num(v.in_progress), done: num(v.done), waiting: num(v.waiting) }]));
    apiJson('/api/incidents/baseline/', jsonBody('PUT', { year, values }))
      .then(() => { showToast('건수 표를 저장했습니다.'); setEdit(null); onSaved(); })
      .catch((err) => showToast(err.message, 'error'))
      .finally(() => setSaving(false));
  };
  const adjusted = (r, key) => r.adjust?.[key] ? `ITAM 입력 ${r.itam[key]}건 ${r.adjust[key] > 0 ? '+' : ''}${r.adjust[key]} (직접 고친 값)` : '';

  return (
    <div>
      <table className="w-full text-sm border border-slate-200 rounded-lg overflow-hidden">
        <thead className="bg-slate-50 text-slate-600">
          <tr>
            <th className="text-left px-3 py-2">{year}년 장애 및 유지보수</th>
            <th className="px-3 py-2">총 건수</th>
            {COUNT_COLS.map(([k, label]) => <th key={k} className="px-3 py-2">{label}</th>)}
          </tr>
        </thead>
        <tbody>
          {counts.map((r) => {
            const e = edit?.[r.kind];
            return (
              <tr key={r.kind} className="border-t border-slate-100 text-center">
                <td className="text-left px-3 py-2 font-medium">{r.label}</td>
                <td className="px-3 py-2 font-bold">{e ? COUNT_COLS.reduce((t, [k]) => t + num(e[k]), 0) : r.total}</td>
                {COUNT_COLS.map(([k]) => (
                  <td key={k} className="px-3 py-1.5" title={adjusted(r, k)}>
                    {e ? (
                      <input type="number" min="0" value={e[k]} onChange={(ev) => setCell(r.kind, k, ev.target.value)}
                        className="w-20 border border-slate-300 rounded px-2 py-1 text-center text-sm outline-none focus:ring-2 focus:ring-blue-500" />
                    ) : (
                      <span className={r.adjust?.[k] ? 'border-b border-dotted border-slate-400 cursor-help' : ''}>{r[k]}</span>
                    )}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
      <div className="flex items-center justify-end gap-2 mt-2">
        {edit ? (
          <>
            <span className="text-xs text-slate-500 mr-auto flex-1 min-w-0">고친 숫자와 ITAM에 입력된 건수의 차이가 보정값으로 저장됩니다. 나중에 건을 추가·완료하면 표도 그만큼 따라 바뀝니다.</span>
            <button className={`${btnGhost} shrink-0 whitespace-nowrap`} onClick={() => setEdit(null)}>취소</button>
            <button className={`${btnPrimary} shrink-0 whitespace-nowrap`} onClick={save} disabled={saving}>{saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} 저장</button>
          </>
        ) : (
          <button className="text-xs text-slate-500 hover:text-blue-600 inline-flex items-center gap-1" onClick={start} disabled={!counts.length}>
            <Pencil size={12} /> 표 수정
          </button>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------------------
// 건 입력·수정
// ---------------------------------------------------------------------------
function IncidentForm({ initial, fieldAssets, onClose, onSaved, showToast }) {
  const [form, setForm] = useState(initial);
  const [saving, setSaving] = useState(false);
  const isNew = !initial.id;
  const [files, setFiles] = useState([]);   // 저장할 때 함께 올릴 서비스 레포트
  const [firstDate, actionDate, doneDate] = dateLabels(form.kind);
  const toggleCheck = (k) => setForm((f) => ({ ...f, checks: f.checks.includes(k) ? f.checks.filter((c) => c !== k) : [...f.checks, k] }));
  const left = checkList(form.kind).filter(([k]) => !form.checks.includes(k));
  // 유지보수는 위쪽 접수일과 같은 값, 장애·PM 은 발생일과 따로
  const receivedKey = form.kind === 'MAINT' ? 'occurred_on' : 'received_on';
  const cell = (k, label, props = {}) => <input aria-label={label} className={input} value={form[k] || ''} onChange={set(k)} {...props} />;
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }));

  // 관련 장비: 서버는 서버끼리, 스토리지는 스토리지끼리 (2026-12-18 강민수)
  const [assetType, setAssetType] = useState(() => fieldAssets.find((a) => a.id === Number(initial.field_asset_id))?.hw_type || 'server');
  const typeCount = (t) => fieldAssets.filter((a) => (a.hw_type || 'server') === t).length;
  const typedAssets = fieldAssets.filter((a) => (a.hw_type || 'server') === assetType);
  const pickAsset = (e) => {
    const name = e.target.value;
    const hit = typedAssets.find((a) => a.hostname === name);
    setForm((f) => ({ ...f, asset_name: name, field_asset_id: hit ? hit.id : '' }));
  };
  const switchType = (t) => {
    if (t === assetType) return;
    setAssetType(t);
    // 고른 장비가 다른 종류면 연결을 풀고 다시 고르게
    setForm((f) => (fieldAssets.find((a) => a.id === Number(f.field_asset_id) && (a.hw_type || 'server') !== t) ? { ...f, asset_name: '', field_asset_id: '' } : f));
  };

  const togglePart = (k) => setForm((f) => ({ ...f, parts: (f.parts || []).includes(k) ? f.parts.filter((p) => p !== k) : [...(f.parts || []), k] }));
  const linked = fieldAssets.find((a) => a.id === Number(form.field_asset_id));
  const noCause = !form.cause && form.kind === 'MAINT';
  const syncNote = !form.field_asset_id ? '' : noCause ? '유지보수 건은 원인을 고를 때만 H/W 현황 상태가 바뀝니다'
    : !OPEN.includes(form.status) ? `저장하면 ${linked?.hostname || '장비'} 상태를 원래대로(가동) 되돌립니다 (다른 진행 중 건이 없을 때)`
    : `저장하면 ${linked?.hostname || '장비'} 상태 → ${willStatus(form.cause)}${!form.cause ? ` (원인이 비어 있어 ${/F\s*\/\s*W|펌웨어|firmware/i.test(form.title) ? 'F/W(펌웨어)' : '기타'}로 저장)` : ''}${form.cause === 'HW' && form.parts?.length ? `, ${form.parts.map((p) => HW_PARTS.find(([k]) => k === p)?.[1]).join('·')} → Fault` : ''}`;

  const save = () => {
    setSaving(true);
    const payload = { ...form };
    delete payload.logs;
    apiJson(isNew ? '/api/incidents/' : `/api/incidents/${form.id}/`, jsonBody(isNew ? 'POST' : 'PUT', payload))
      .then(async (d) => {
        const { failed } = await uploadReports(d.id, files);
        if (failed.length) showToast(`건은 저장했지만 서비스 레포트 ${failed.length}개를 올리지 못했습니다. ${failed.join(' / ')}`, 'error');
        else showToast(`${isNew ? '건을 추가했습니다.' : '저장했습니다.'}${files.length ? ` 서비스 레포트 ${files.length}개를 올렸습니다.` : ''}`);
        onSaved(d);
      })
      .catch((err) => showToast(err.message, 'error'))
      .finally(() => setSaving(false));
  };

  return (
    <Modal title={isNew ? '새 장애·유지보수 건' : '건 수정'} onClose={onClose} wide>
      {/* 2026-12-09: 창을 넓히고(max-w-4xl) 유형·상태·발생일·완료일을 한 줄에, 첫 진행 기록 칸을 크게 */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3">
        <label className="text-sm text-slate-600">유형
          <select className={input} value={form.kind} onChange={set('kind')}>{KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        </label>
        <label className="text-sm text-slate-600">상태
          <select className={input} value={form.status} onChange={set('status')}>{STATUSES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        </label>
        <label className="text-sm text-slate-600">{firstDate}
          <input type="date" className={input} value={form.occurred_on || ''} onChange={set('occurred_on')} />
        </label>
        <label className="text-sm text-slate-600">{actionDate}
          <input type="date" className={input} value={form.action_on || ''} onChange={set('action_on')} />
        </label>
        <label className="text-sm text-slate-600">{doneDate}
          <input type="date" className={input} value={form.done_on || ''} onChange={set('done_on')} disabled={form.status !== 'DONE'} />
        </label>
        <label className="text-sm text-slate-600 col-span-2 md:col-span-5">제목 <span className="text-slate-400">(주간보고에 '[{{ FAULT: '장애', PM: 'PM', MAINT: '유지보수' }[form.kind]}] 제목 | 상태'로 나갑니다)</span>
          <input className={input} value={form.title} onChange={set('title')} placeholder="예: 7F 서버 PSU 불량" autoFocus />
        </label>
        <fieldset className="col-span-2 md:col-span-5 text-sm text-slate-600">
          <legend className="mb-1">완료조건</legend>
          <div className="flex flex-wrap gap-1.5">
            {checkList(form.kind).map(([k, l]) => (
              <label key={k} className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg border cursor-pointer ${form.checks.includes(k) ? 'bg-emerald-50 border-emerald-300 text-emerald-800 font-bold' : 'bg-white border-slate-200'}`}>
                <input type="checkbox" checked={form.checks.includes(k)} onChange={() => toggleCheck(k)} /> {l}</label>
            ))}
          </div>
          {form.status === 'DONE' && left.length > 0 && <p className="mt-1.5 text-xs text-amber-800">완료로 저장되지만 완료조건 {left.length}개가 남아 있습니다: {left.map(([, l]) => l).join(', ')}</p>}
        </fieldset>
        <div className="col-span-2 md:col-span-5">
          <div className="text-sm text-slate-600 mb-1">{form.kind === 'MAINT' ? '유지보수' : '장애'} 접수 정보</div>
          <InfoTable rows={[
            ['접수자', cell('receiver', '접수자'), '요청자', cell('requester', '요청자', { placeholder: '고객 담당자 또는 PM' })],
            ['접수일', cell(receivedKey, '접수일 (표)', { type: 'date' }), '유무상', (
              <div className="flex gap-1.5" role="radiogroup" aria-label="유무상">{CHARGES.map(([v, l]) => (
                <button type="button" key={v} role="radio" aria-checked={form.charge === v} onClick={() => setForm((f) => ({ ...f, charge: f.charge === v ? '' : v }))}
                  className={`px-4 py-1.5 rounded-lg border ${form.charge === v ? 'bg-blue-600 border-blue-600 text-white font-bold' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}>{l}</button>))}</div>)],
            [<span key="p">프로젝트 코드 <span className="text-red-600">*</span></span>, <PjtInput key="i" value={form.pjt_code} onChange={(v) => setForm((f) => ({ ...f, pjt_code: v }))} />, '납기일', cell('due_on', '납기일', { type: 'date' })],
          ]} />
        </div>
        <div className="text-sm text-slate-600 col-span-2 md:col-span-5">관련 장비 <span className="text-slate-400">(종류를 고르고 H/W 현황의 호스트명을 고르면 연결됩니다)</span>
          <div className="flex gap-2 mt-1">
            <div className="flex shrink-0 rounded-lg border border-slate-200 bg-slate-100 p-0.5" role="radiogroup" aria-label="장비 종류">
              {[['server', '서버'], ['storage', '스토리지']].map(([t, l]) => (
                <button type="button" key={t} role="radio" aria-checked={assetType === t} onClick={() => switchType(t)}
                  className={`px-3 rounded-md text-sm ${assetType === t ? 'bg-white shadow-sm font-bold text-slate-800' : 'text-slate-500 hover:text-slate-700'}`}>
                  {l} <span className="text-xs text-slate-400">{typeCount(t)}</span>
                </button>
              ))}
            </div>
            <input aria-label="관련 장비 호스트명" className={input} list="incident-field-assets" value={form.asset_name || ''} onChange={pickAsset}
              placeholder={assetType === 'storage' ? '스토리지 호스트명 또는 자유 입력' : '서버 호스트명 또는 자유 입력'} />
          </div>
          <datalist id="incident-field-assets">
            {typedAssets.map((a) => <option key={a.id} value={a.hostname}>{[a.site_group, a.model_name].filter(Boolean).join(' · ')}</option>)}
          </datalist>
          {form.field_asset_id ? <span className="text-xs text-emerald-600">H/W 현황과 연결됨{linked ? ` · 지금 상태: ${linked.status || '-'}` : ''}</span> : null}
        </div>
        <div className="col-span-2 md:col-span-5 border border-slate-200 rounded-lg p-3 bg-slate-50/60">
          <div className="text-sm text-slate-600 mb-1.5">원인 구분 <span className="text-slate-400">(H/W 현황의 장비 상태와 연결됩니다)</span></div>
          <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="원인 구분">
            {[['', '선택 안 함'], ...CAUSES].map(([v, l]) => (
              <button type="button" key={v || 'none'} role="radio" aria-checked={(form.cause || '') === v}
                onClick={() => setForm((f) => ({ ...f, cause: v, parts: v === 'HW' ? f.parts || [] : [] }))}
                className={`px-2.5 py-1 rounded-lg text-sm border ${(form.cause || '') === v ? 'bg-blue-600 border-blue-600 text-white font-bold' : 'bg-white border-slate-200 text-slate-600 hover:bg-slate-50'}`}>{l}</button>
            ))}
          </div>
          {form.cause === 'HW' && (
            <div className="mt-2.5">
              <div className="text-sm text-slate-600 mb-1.5">불량 부품</div>
              <div className="flex flex-wrap gap-1.5">
                {HW_PARTS.map(([k, l]) => (
                  <label key={k} className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-sm border cursor-pointer ${(form.parts || []).includes(k) ? 'bg-red-50 border-red-300 text-red-700 font-bold' : 'bg-white border-slate-200 text-slate-600'}`}>
                    <input type="checkbox" checked={(form.parts || []).includes(k)} onChange={() => togglePart(k)} /> {l}
                  </label>
                ))}
              </div>
            </div>
          )}
          {syncNote && <p className="mt-2 text-xs text-blue-700">↻ {syncNote}</p>}
        </div>
        <label className="text-sm text-slate-600 col-span-2 md:col-span-5"><b className="text-slate-700">접수 내용</b>
          <textarea className={`${input} mt-1 resize-y`} rows={3} value={form.intake_text} onChange={set('intake_text')} placeholder="예: 고객 담당자가 전원 경고 메일 확인 후 점검 요청" />
        </label>
        <div className="col-span-2 md:col-span-5 grid md:grid-cols-2 gap-3">
          {form.kind !== 'MAINT' && <div className="md:col-span-2 text-sm font-bold text-slate-700 -mb-1">작업 내용</div>}
          {workFields(form).map(([k, l, ph], i) => {
            const wide = k === 'prevention' || l === '조치 내용';
            return (
              <label key={k} className={`text-sm text-slate-600 ${wide ? 'md:col-span-2' : ''}`}><b className="text-slate-700">{form.kind === 'MAINT' ? '' : `${i + 1}. `}{l}</b>
                <textarea className={`${input} mt-1 resize-y`} rows={k === 'prevention' ? 2 : 4} value={form[k]} onChange={set(k)} placeholder={ph} />
              </label>
            );
          })}
        </div>
        <div className="col-span-2 md:col-span-5 border border-slate-200 rounded-lg p-3">
          <div className="flex flex-wrap items-center gap-2 text-sm text-slate-600">서비스 레포트 <span className="text-slate-400">(여러 개 가능, 한 파일 {MAX_MB}MB까지)</span>
            <span className="ml-auto"><FilePick busy={saving} showToast={showToast} onPick={(fs) => setFiles((x) => [...x, ...fs])} /></span></div>
          {files.length > 0 && <ul className="mt-2 space-y-1">{files.map((f, i) => (
            <li key={i} className="flex items-center gap-2 text-sm bg-slate-50 rounded px-2 py-1"><Paperclip size={13} className="text-slate-400 shrink-0" /><span className="truncate">{f.name}</span><span className="text-xs text-slate-500 shrink-0">{fmtSize(f.size)}</span>
              <button type="button" className="ml-auto p-1 rounded hover:bg-slate-200" aria-label={`${f.name} 빼기`} onClick={() => setFiles((x) => x.filter((_, j) => j !== i))}><X size={14} /></button></li>))}</ul>}
          {!isNew && initial.files?.length > 0 && <p className="mt-2 text-xs text-slate-500">이미 올린 파일 {initial.files.length}개는 건 상세에서 받거나 지울 수 있습니다.</p>}
        </div>
        <label className="text-sm text-slate-600 col-span-2 md:col-span-5 flex items-center gap-2">
          <input type="checkbox" checked={!!form.hide_in_report} onChange={set('hide_in_report')} /> 주간보고에 넣지 않기
        </label>
      </div>
      <div className="flex justify-end gap-2 mt-5">
        <button className={btnGhost} onClick={onClose}>취소</button>
        <button className={btnPrimary} onClick={save} disabled={saving || !form.title.trim() || !form.pjt_code.trim()} title={!form.title.trim() ? '제목을 입력해 주세요' : !form.pjt_code.trim() ? '프로젝트 코드를 입력해 주세요' : undefined}>
          {saving ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} 저장
        </button>
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
// 건 상세 (후속 조치 = 예전 '진행 기록', 2026-12-30)
// ---------------------------------------------------------------------------
function IncidentDetail({ id, meName = '', askDelete, onClose, onChanged, onEdit, onDelete, showToast, onOpenQuote, onNewQuote }) {
  const [inc, setInc] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    apiJson(`/api/incidents/${id}/`).then(setInc).catch((err) => showToast(err.message, 'error'));
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps

  const run = (p) => { setBusy(true); return p.then((d) => { setInc(d); onChanged(); return d; }).catch((err) => showToast(err.message, 'error')).finally(() => setBusy(false)); };
  const [uploading, setUploading] = useState(false);
  const addFiles = async (files) => {
    setUploading(true);
    const { inc: d, failed } = await uploadReports(id, files);
    setUploading(false);
    if (d) { setInc(d); onChanged(); }
    if (failed.length) showToast(failed.join(' / '), 'error'); else showToast(`서비스 레포트 ${files.length}개를 올렸습니다.`);
  };
  const delFile = (f) => askDelete({
    title: '서비스 레포트 삭제', target: f.name, url: `/api/incidents/files/${f.id}/`, warnings: ['서버 보관소의 파일도 함께 지워집니다.'],
    onDone: (d) => { setInc(d); onChanged(); showToast('서비스 레포트를 삭제했습니다.'); },
  });
  const toggleCheck = (k) => run(apiJson(`/api/incidents/${id}/`, jsonBody('PUT', { checks: inc.checks.includes(k) ? inc.checks.filter((c) => c !== k) : [...inc.checks, k] })));
  const setStatus = (status) => run(apiJson(`/api/incidents/${id}/`, jsonBody('PUT', { status })));

  if (!inc) return <Modal title="불러오는 중" onClose={onClose}><Loader2 className="animate-spin text-slate-400" /></Modal>;
  return (
    <Modal title={inc.title} onClose={onClose} wide>
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <Badge cls={KIND_STYLE[inc.kind]}>{KIND_LABEL[inc.kind]}</Badge>
        <select className="border border-slate-200 rounded-lg px-2 py-1 text-sm" value={inc.status} onChange={(e) => setStatus(e.target.value)} disabled={busy}>
          {STATUSES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <span className="text-sm text-slate-500">{[inc.occurred_on, inc.action_on, inc.done_on].map((v, i) => v && `${dateLabels(inc.kind)[i]} ${v}`).filter(Boolean).join(' · ')}</span>
        {inc.asset_name && <span className="text-sm text-slate-500">· 장비 {inc.asset_name}{inc.field_asset_id && inc.asset_status ? ` (H/W 현황: ${inc.asset_status})` : ''}</span>}
        {inc.cause && <Badge cls="bg-violet-50 text-violet-700 border-violet-200">{CAUSE_LABEL[inc.cause]}{inc.parts?.length ? ` · ${inc.parts.map((p) => HW_PARTS.find(([k]) => k === p)?.[1] || p).join('·')}` : ''}</Badge>}
        {inc.auto_created && <Badge cls="bg-slate-100 text-slate-600 border-slate-200">H/W 현황에서 자동 등록</Badge>}
        {inc.hide_in_report && <Badge cls="bg-slate-100 text-slate-500 border-slate-200">주간보고 제외</Badge>}
        <div className="ml-auto flex gap-2">
          <button className={btnGhost} onClick={() => onEdit(inc)}><Pencil size={14} /> 수정</button>
          <button className={`${btn} bg-white border-red-200 text-red-600 hover:bg-red-50`} onClick={() => onDelete(inc)}><Trash2 size={14} /> 삭제</button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mb-3 text-sm" role="group" aria-label="완료조건">
        <span className="text-xs font-semibold text-slate-500">완료조건 {checkList(inc.kind).filter(([k]) => inc.checks.includes(k)).length}/{checkList(inc.kind).length}</span>
        {checkList(inc.kind).map(([k, l]) => (
          <label key={k} className={`flex items-center gap-1.5 cursor-pointer ${inc.checks.includes(k) ? 'text-emerald-800 font-bold' : 'text-slate-600'}`}><input type="checkbox" checked={inc.checks.includes(k)} disabled={busy} onChange={() => toggleCheck(k)} /> {l}</label>
        ))}
      </div>
      <div className="mb-4"><InfoTable rows={[
        ['접수자', inc.receiver || '-', '요청자', inc.requester || '-'],
        ['접수일', inc.received_on || '-', '유무상', CHARGES.find(([v]) => v === inc.charge)?.[1] || '-'],
        ['프로젝트 코드', inc.pjt_code ? <span className="font-mono break-all">{inc.pjt_code}</span> : <span className="font-bold text-amber-800">없음 · 수정에서 입력해 주세요</span>,
          '납기일', inc.due_on ? <span className={overdue(inc) ? 'font-bold text-red-700' : ''}>{inc.due_on}{overdue(inc) ? ' (지남)' : ''}</span> : '-'],
      ]} /></div>

      <div className="flex flex-wrap items-center gap-2 mb-4 text-sm">
        <span className="text-xs font-semibold text-slate-500">파츠 견적</span>
        {inc.part_quotes.map((p) => (
          <button key={p.id} onClick={() => onOpenQuote?.(p.id)} title="견적서 열기" className="px-2.5 py-1 rounded-lg border border-slate-200 hover:bg-slate-50 text-left">
            <b className="text-slate-800">{p.title}</b> <span className="text-slate-500">{p.state.label}{p.adopted ? ` · ${p.adopted.vendor} ${Math.round(p.adopted.total).toLocaleString('ko-KR')}원 (VAT 별도)` : ''}</span></button>
        ))}
        <button className="text-xs text-blue-700 hover:underline inline-flex items-center gap-1" onClick={() => onNewQuote?.({ id: inc.id, title: inc.title })}><Plus size={12} /> 파츠 견적 등록</button>
      </div>

      <div className="flex flex-wrap items-center gap-2 mb-4 text-sm">
        <span className="text-xs font-semibold text-slate-500">서비스 레포트</span>
        {inc.files.map((f) => (
          <span key={f.id} className="inline-flex items-center rounded-lg border border-slate-200 max-w-full">
            <a href={`${API_BASE_URL}/api/incidents/files/${f.id}/`} title={`내려받기${f.created_by ? ` · 올린 사람 ${f.created_by}` : ''}`} className="px-2.5 py-1 inline-flex items-center gap-1.5 hover:bg-slate-50 rounded-l-lg min-w-0">
              <Download size={13} className="text-blue-600 shrink-0" /><b className="text-slate-800 truncate">{f.name}</b><span className="text-xs text-slate-500 shrink-0">{fmtSize(f.size)}</span></a>
            <button onClick={() => delFile(f)} aria-label={`${f.name} 삭제`} className="p-1.5 text-slate-400 hover:text-red-600 hover:bg-red-50 rounded-r-lg"><Trash2 size={13} /></button>
          </span>
        ))}
        <FilePick busy={uploading} showToast={showToast} onPick={addFiles} />
      </div>

      <dl className="grid md:grid-cols-2 gap-2 mb-4">
        <div className="md:col-span-2 border border-slate-200 rounded-lg p-3 text-sm"><dt className="font-bold text-slate-700 mb-1">접수 내용</dt>
          <dd className={`whitespace-pre-wrap ${inc.intake_text ? 'text-slate-800' : 'text-slate-500'}`}>{inc.intake_text || '아직 적지 않았습니다.'}</dd></div>
        {workFields(inc).map(([k, l], i) => (
          <div key={k} className={`border border-slate-200 rounded-lg p-3 text-sm ${k === 'prevention' || l === '조치 내용' ? 'md:col-span-2' : ''}`}><dt className="font-bold text-slate-700 mb-1">{inc.kind === 'MAINT' ? '' : `${i + 1}. `}{l}</dt>
            <dd className={`whitespace-pre-wrap ${inc[k] ? 'text-slate-800' : 'text-slate-500'}`}>{inc[k] || '아직 적지 않았습니다.'}</dd></div>
        ))}
      </dl>

      <div className="text-xs font-semibold text-slate-500 mb-2">후속 조치 <span className="font-normal">(주간보고에서 최근 7일 기록은 초록 배경으로 표시됩니다)</span></div>
      <FollowUps id={id} logs={inc.logs} meName={meName} showToast={showToast} onChanged={(d) => { setInc(d); onChanged(); }} alwaysAdd />
    </Modal>
  );
}

// 후속 조치 보기·추가·고치기·순서·지우기. 건 상세와 목록에서 펼친 자리가 같이 쓴다 (2026-12-31 박정식)
//  - alwaysAdd: 입력 줄을 늘 보인다(상세). 목록에서는 [후속 조치 추가]를 누르면 보이고, startAdding 이면 바로 보인다
function FollowUps({ id, logs, meName = '', showToast, onChanged, alwaysAdd = false, startAdding = false }) {
  const [draft, setDraft] = useState({ date: today(), text: '', level: 1, assignee: null });   // assignee null = 아직 안 고침 → 내 이름
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(alwaysAdd || startAdding);
  // 실패하면 undefined 를 돌려주어 쓰던 글이 그대로 남는다
  const run = (p) => { setBusy(true); return p.then((d) => { onChanged(d); return d; }).catch((err) => { showToast(err.message, 'error'); }).finally(() => setBusy(false)); };
  const add = () => !busy && draft.text.trim() && run(apiJson(`/api/incidents/${id}/logs/`, jsonBody('POST', { ...draft, assignee: draft.assignee ?? meName }))).then((d) => d && setDraft((x) => ({ ...x, text: '' })));
  const save = () => !busy && editing.text.trim() && run(apiJson(`/api/incidents/logs/${editing.id}/`, jsonBody('PUT', editing))).then((d) => d && setEditing(null));
  const remove = (log) => window.confirm(`후속 조치를 지울까요?\n${log.text}`) && run(apiJson(`/api/incidents/logs/${log.id}/`, { method: 'DELETE' }));
  const move = (i, dir) => {
    const ids = logs.map((l) => l.id);
    [ids[i], ids[i + dir]] = [ids[i + dir], ids[i]];
    run(apiJson(`/api/incidents/${id}/logs/reorder/`, jsonBody('POST', { ids })));
  };
  const small = 'border border-slate-200 rounded-lg px-2 py-1.5 text-sm bg-white';
  const icon = 'p-1 rounded text-slate-500 hover:bg-slate-100 disabled:opacity-30';
  // 날짜 · 들여쓰기 · 담당자 · 내용 (추가와 고치기가 같은 모양)
  const fields = (v, set, submit, suffix = '') => (
    <>
      <input type="date" className={small} aria-label={`날짜${suffix}`} value={v.date || ''} onChange={(e) => set({ ...v, date: e.target.value })} />
      <select className={small} aria-label={`들여쓰기${suffix}`} value={v.level} onChange={(e) => set({ ...v, level: Number(e.target.value) })}>
        {[1, 2, 3].map((n) => <option key={n} value={n}>들여쓰기 {n}</option>)}
      </select>
      <input className={`${small} w-24`} aria-label={`담당자${suffix}`} maxLength={50} value={v.assignee ?? meName} placeholder="담당자" onChange={(e) => set({ ...v, assignee: e.target.value })} />
      <textarea className={`${small} flex-1 min-w-48 outline-none focus:ring-2 focus:ring-blue-500`} aria-label={`후속 조치 내용${suffix}`} rows={2} value={v.text} placeholder="후속 조치 내용 (예: 교체 부품 입고, 금일 교체 예정)"
        onChange={(e) => set({ ...v, text: e.target.value })}
        onKeyDown={(e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) submit(); }} />
    </>
  );
  return (
    <div>
      <div className="border border-slate-200 rounded-lg divide-y divide-slate-100 bg-white">
        {logs.length === 0 && <div className="p-3 text-sm text-slate-500">아직 후속 조치가 없습니다.</div>}
        {logs.map((log, i) => (editing?.id === log.id ? (
          <div key={log.id} className="p-2 flex flex-wrap gap-2 items-start bg-blue-50/40">
            {fields(editing, setEditing, save, ' 고치기')}
            <button className={btnPrimary} onClick={save} disabled={busy || !editing.text.trim()}><Save size={14} /> 저장</button>
            <button className={btnGhost} onClick={() => setEditing(null)}>취소</button>
          </div>
        ) : (
          <div key={log.id} className="p-2 flex items-start gap-2 text-sm">
            <span className="text-slate-500 w-12 shrink-0 tabular-nums">{md(log.date)}</span>
            <span className="flex-1 min-w-0 whitespace-pre-wrap break-words" style={{ paddingLeft: `${(log.level - 1) * 1.25}rem` }}>{log.level > 1 ? '└ ' : ''}{log.text}</span>
            <span className="text-xs text-slate-600 shrink-0 max-w-32 truncate" title={`담당자 ${log.assignee || '-'}${log.created_by && log.created_by !== log.assignee ? ` · 작성 ${log.created_by}` : ''}`}>{log.assignee && <><span className="text-slate-400">담당</span> {log.assignee}</>}</span>
            <span className="flex gap-0.5 shrink-0">
              <button className={icon} onClick={() => move(i, -1)} disabled={busy || i === 0} title="위로" aria-label="위로"><ArrowUp size={14} /></button>
              <button className={icon} onClick={() => move(i, 1)} disabled={busy || i === logs.length - 1} title="아래로" aria-label="아래로"><ArrowDown size={14} /></button>
              <button className={icon} onClick={() => setEditing({ ...log })} disabled={busy} title="고치기" aria-label={`${log.text} 고치기`}><Pencil size={14} /></button>
              <button className="p-1 rounded text-red-500 hover:bg-red-50 disabled:opacity-30" onClick={() => remove(log)} disabled={busy} title="지우기" aria-label={`${log.text} 지우기`}><Trash2 size={14} /></button>
            </span>
          </div>
        )))}
      </div>
      {adding ? (
        <div className="mt-2 flex flex-wrap gap-2 items-start">
          {fields(draft, setDraft, add)}
          <button className={btnPrimary} onClick={add} disabled={busy || !draft.text.trim()}><Plus size={14} /> 추가</button>
          {!alwaysAdd && <button className={btnGhost} onClick={() => { setAdding(false); setDraft((x) => ({ ...x, text: '' })); }}>닫기</button>}
        </div>
      ) : <button className={`${btnGhost} mt-2`} onClick={() => setAdding(true)}><Plus size={14} /> 후속 조치 추가</button>}
    </div>
  );
}

// ---------------------------------------------------------------------------
// 주간보고 글 (복사해서 붙여 넣기)
// ---------------------------------------------------------------------------
function ReportTextPanel({ onClose, showToast }) {
  const [date, setDate] = useState(today());
  const [res, setRes] = useState(null);
  const load = (d) => apiJson('/api/incidents/report/text/', jsonBody('POST', { date: d })).then(setRes).catch((err) => showToast(err.message, 'error'));
  useEffect(() => { load(date); }, [date]); // eslint-disable-line react-hooks/exhaustive-deps
  const copy = () => navigator.clipboard?.writeText(res.text).then(() => showToast('복사했습니다.'));

  return (
    <Modal title="주간보고 글" onClose={onClose} wide>
      <p className="text-sm text-slate-600 mb-3">주간보고의 「장애 및 유지보수」 섹션에 붙여 넣을 글입니다. 끝나지 않은 건 전부와 최근 7일 안에 끝난 건이 들어갑니다 ('주간보고에 넣지 않기' 건 제외).</p>
      <div className="flex items-end gap-2 mb-3">
        <label className="text-sm text-slate-600">보고 기준일
          <input type="date" className={input} value={date} onChange={(e) => setDate(e.target.value)} />
        </label>
        <button className={btnGhost} onClick={() => load(date)}><RefreshCw size={14} /> 다시 만들기</button>
        {res && <span className="text-sm text-slate-500 ml-2">{res.week} · {res.incident_count}건</span>}
        <button className={`${btnPrimary} ml-auto`} onClick={copy} disabled={!res}><Copy size={14} /> 복사</button>
      </div>
      <pre className="text-xs bg-slate-50 border rounded-lg p-3 whitespace-pre-wrap max-h-[60vh] overflow-y-auto">{res ? res.text : '불러오는 중…'}</pre>
    </Modal>
  );
}

// ---------------------------------------------------------------------------
export default function IncidentReports({ showToast, askDelete, focusId = null, onOpenQuote, onNewQuote }) {
  const [data, setData] = useState({ items: [], counts: [], year: new Date().getFullYear() });
  const [loading, setLoading] = useState(true);
  const [year, setYear] = useState(String(new Date().getFullYear()));
  const [kind, setKind] = useState('');
  const [status, setStatus] = useState('OPEN');
  const [q, setQ] = useState('');
  const [form, setForm] = useState(null);
  const [detailId, setDetailId] = useState(focusId); // 전체 검색에서 고른 건이면 바로 연다
  const [panel, setPanel] = useState(null); // 'report'
  const [fieldAssets, setFieldAssets] = useState([]);

  const load = () => {
    const p = new URLSearchParams({ year });
    if (kind) p.set('kind', kind);
    if (status) p.set('status', status === 'OPEN' ? OPEN.join(',') : status);
    if (q.trim()) p.set('q', q.trim());
    return apiJson(`/api/incidents/?${p}`).then(setData).catch((err) => showToast(err.message, 'error')).finally(() => setLoading(false));
  };
  useEffect(() => { const t = setTimeout(load, q ? 250 : 0); return () => clearTimeout(t); }, [year, kind, status, q]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { apiJson('/api/field-assets/').then((d) => setFieldAssets(d.items || [])).catch(() => {}); }, []);

  // 목록에서 후속 조치 펼치기 (2026-12-30). 없는 건도 펼쳐서 바로 넣을 수 있다 (12-31)
  const [opened, setOpened] = useState(() => new Set());
  const [justOpened, setJustOpened] = useState(null);   // 하나만 펼쳤을 때 후속 조치가 없으면 입력 줄을 바로 연다
  const allOpen = data.items.length > 0 && data.items.every((i) => opened.has(i.id));
  const toggleRow = (rowId) => { setJustOpened(rowId); setOpened((x) => { const n = new Set(x); if (!n.delete(rowId)) n.add(rowId); return n; }); };
  const toggleAll = () => { setJustOpened(null); setOpened(allOpen ? new Set() : new Set(data.items.map((i) => i.id))); };
  // 목록을 다시 부르지 않고 그 건의 후속 조치만 바꾼다 (펼친 자리·스크롤 유지)
  const setLogs = (d) => setData((x) => ({ ...x, items: x.items.map((i) => (i.id === d.id
    ? { ...i, logs: d.logs, log_count: d.logs.length, last_log_date: d.logs.map((l) => l.date || '').sort().at(-1) || null } : i)) }));

  const years = useMemo(() => { const y = new Date().getFullYear(); return [y, y - 1, y - 2].map(String); }, []);

  const del = (inc) => askDelete({
    title: '장애·유지보수 건 삭제', target: inc.title,
    warnings: ['후속 조치와 서비스 레포트 파일도 함께 지워집니다.'],
    url: `/api/incidents/${inc.id}/`,
    onDone: () => { setDetailId(null); load(); showToast('삭제했습니다.'); },
  });

  return (
    <div className="w-full max-w-6xl mx-auto">
      <div className="flex flex-wrap items-center gap-2 mb-4">
        <h2 className="text-xl font-bold text-slate-800 mr-auto flex items-center gap-2"><MenuIcon view="incidents" size={22} /> 장애·유지보수 보고</h2>
        <button className={btnGhost} onClick={() => setPanel('report')}><FileText size={14} /> 주간보고 글</button>
        <button className={btnPrimary} onClick={() => setForm({ ...EMPTY, occurred_on: today(), received_on: today(), receiver: data.me || '' })}><Plus size={14} /> 새 건</button>
      </div>

      <div className="flex flex-wrap gap-2 mb-3">
        <select className="border border-slate-200 rounded-lg px-2 py-1.5 text-sm bg-white" value={year} onChange={(e) => setYear(e.target.value)}>
          {years.map((y) => <option key={y} value={y}>{y}년</option>)}<option value="0">전체 연도</option>
        </select>
        <select className="border border-slate-200 rounded-lg px-2 py-1.5 text-sm bg-white" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">모든 유형</option>{KINDS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <select className="border border-slate-200 rounded-lg px-2 py-1.5 text-sm bg-white" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="OPEN">안 끝난 건</option><option value="">모든 상태</option>
          {STATUSES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
        <div className="relative flex-1 min-w-48">
          <Search size={14} className="absolute left-2.5 top-2.5 text-slate-400" />
          <input className="w-full border border-slate-200 rounded-lg pl-8 pr-3 py-1.5 text-sm bg-white" placeholder="제목·장비·프로젝트 코드·후속 조치·담당자 검색" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <button className={btnGhost} disabled={!data.items.length} onClick={toggleAll}><ChevronsUpDown size={14} /> {allOpen ? '모두 접기' : '모두 펼치기'}</button>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-slate-50 text-slate-500 text-xs">
            <tr><th className="w-9"><span className="sr-only">펼치기</span></th><th className="text-left px-3 py-2 w-24">유형</th><th className="text-left px-3 py-2">제목</th><th className="text-left px-3 py-2 w-40">장비</th>
              <th className="px-3 py-2 w-20">상태</th><th className="px-3 py-2 w-24">발생·접수</th><th className="px-3 py-2 w-28">후속 조치</th></tr>
          </thead>
          <tbody>
            {loading && <tr><td colSpan={7} className="p-6 text-center"><Loader2 className="animate-spin inline text-slate-400" /></td></tr>}
            {!loading && data.items.length === 0 && (
              <tr><td colSpan={7} className="p-6 text-center text-slate-400">건이 없습니다. '새 건'으로 추가하세요.</td></tr>
            )}
            {data.items.map((i) => (
              <Fragment key={i.id}>
              <tr className="border-t border-slate-100 hover:bg-blue-50/40 cursor-pointer" onClick={() => setDetailId(i.id)}>
                <td className="pl-2" onClick={(e) => { e.stopPropagation(); toggleRow(i.id); }}>
                  <button aria-expanded={opened.has(i.id)} aria-label={`${i.title} 후속 조치 ${opened.has(i.id) ? '접기' : '펼치기'}`} className="p-1.5 rounded hover:bg-slate-200 text-slate-600">
                    <ChevronRight size={16} className={`transition-transform ${opened.has(i.id) ? 'rotate-90' : ''}`} /></button>
                </td>
                <td className="px-3 py-2"><Badge cls={KIND_STYLE[i.kind]}>{KIND_LABEL[i.kind]}</Badge></td>
                <td className="px-3 py-2 font-medium text-slate-800">{i.title} {i.hide_in_report && <EyeOff size={12} className="inline text-slate-400" title="주간보고 제외" />}
                  {i.cause && <span className="ml-1.5 text-[11px] font-bold text-violet-600">{CAUSE_LABEL[i.cause]}</span>}
                  {i.auto_created && <span className="ml-1.5 text-[11px] text-slate-400" title="H/W 현황에서 자동 등록">↻ 자동</span>}
                  {i.file_count > 0 && <span className="ml-1.5 text-[11px] text-slate-500 whitespace-nowrap" title="서비스 레포트"><Paperclip size={11} className="inline" /> {i.file_count}</span>}
                  {(i.pjt_code || i.due_on) && <div className="text-xs font-normal text-slate-500"><span className="font-mono">{i.pjt_code}</span>{i.due_on && <span className={`${i.pjt_code ? 'ml-2' : ''} ${overdue(i) ? 'text-red-700 font-bold' : ''}`}>납기 {md(i.due_on)}{overdue(i) ? ' 지남' : ''}</span>}</div>}</td>
                <td className="px-3 py-2 text-slate-500 truncate max-w-40">{i.asset_name}</td>
                <td className="px-3 py-2 text-center"><Badge cls={STATUS_STYLE[i.status]}>{STATUS_LABEL[i.status]}</Badge></td>
                <td className="px-3 py-2 text-center text-slate-500 tabular-nums">{md(i.occurred_on)}</td>
                <td className="px-3 py-2 text-center text-slate-500 tabular-nums">{i.log_count > 0 ? <>{md(i.last_log_date)} <span className="text-xs text-slate-400">({i.log_count})</span></>
                  : <button className="text-xs text-blue-700 hover:underline" aria-label={`${i.title} 후속 조치 넣기`} onClick={(e) => { e.stopPropagation(); if (!opened.has(i.id)) toggleRow(i.id); }}>없음 · 넣기</button>}</td>
              </tr>
              {opened.has(i.id) && (
                <tr className="bg-slate-50"><td /><td colSpan={6} className="px-3 pt-1 pb-3">
                  <div className="text-xs font-semibold text-slate-500 mb-1">후속 조치</div>
                  <FollowUps id={i.id} logs={i.logs || []} meName={data.me} showToast={showToast} onChanged={setLogs} startAdding={justOpened === i.id && !i.logs?.length} />
                </td></tr>
              )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>

      {form && <IncidentForm initial={form} fieldAssets={fieldAssets} showToast={showToast} onClose={() => setForm(null)}
        onSaved={(d) => { setForm(null); load(); setDetailId(d.id); }} />}
      {detailId && !form && <IncidentDetail meName={data.me} askDelete={askDelete} onOpenQuote={onOpenQuote} onNewQuote={onNewQuote} id={detailId} showToast={showToast} onClose={() => setDetailId(null)} onChanged={load}
        onEdit={(inc) => setForm({ ...EMPTY, ...inc, field_asset_id: inc.field_asset_id || '', received_on: inc.received_on || '', due_on: inc.due_on || '', action_on: inc.action_on || '', done_on: inc.done_on || '' })} onDelete={del} />}
      {panel === 'report' && <ReportTextPanel showToast={showToast} onClose={() => setPanel(null)} />}
    </div>
  );
}

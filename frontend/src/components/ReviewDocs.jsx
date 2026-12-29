import { useCallback, useEffect, useRef, useState } from 'react';
import { Plus, Upload, Download, Presentation, FileSpreadsheet, Trash2, Save, Search, AlertTriangle, CheckCircle, ChevronDown, ChevronUp, Loader2, X, Pencil, CheckCircle2, RotateCcw, Eye, CopyPlus, Receipt, FileUp, GitCompare } from 'lucide-react';
import { apiFetch, apiJson, jsonBody, API_BASE_URL } from '../api/client';
import RevisionDiff from './RevisionDiff';
import GenerateConfirm from './GenerateConfirm';
import DiagramEditor from './DiagramEditor';
import QuoteEditor from './QuoteEditor';
import ReviewQuoteStatus, { MissingConfirm } from './ReviewQuoteStatus';
import { btn, btnGhost, btnPrimary, input, upload, projectColor, pickLabel } from './reviewUi';
import FileButton from './FileButton';
import SpecEditor from './SpecEditor';
import PjtMulti from './PjtMulti';
import LinePicker from './LinePicker';
import MenuIcon from './MenuIcon';

/*
 * ADB 심의 (ADB-Doc)
 *  - 심의건: 전체 현황판(ReviewStatusBoard)은 2026-12-10 대시보드에서 뺐다 (대시보드는 연도별 요약 카드). 지금 쓰는 곳 없음.
 *    대시보드에서 칸을 누르면 여기로 와서 그 칸의 심의건만 보인다 (위에 걸러 보기 표시, ✕로 해제). 구매 사양을 화면에서 입력하거나(SpecEditor) 엑셀을 올리고
 *    'PPT·엑셀 만들기'를 누르면 서버가 PPT와 배포용 엑셀을 만든다 (PC용 InvestPPT.exe와 같은 엔진)
 *  - CIS 코드·Part·PCIe 슬롯·선택 목록 같은 기준정보는 별도 '기준정보' 메뉴(MasterData.jsx)
 *  - PJT 코드 (2026-12-15): 설계의 주 키. monday PJT 표(끝 01)에서 여러 개 고른다. 견적서 메뉴와 같은 심의건이라 한쪽에서 넣으면 양쪽에 보인다
 */

// 서버에는 영문 코드로 저장되고, 화면에는 한글로 보여 준다
const STATUSES = [
  ['DRAFT', '작성중'], ['REVIEW', '심의중'], ['APPROVED', '승인'],
  ['PURCHASE', '구매중'], ['RECEIVED', '입고완료'], ['REJECTED', '반려'], ['DONE', '완료'],
];
// 완료로 보는 상태 (그 밖은 모두 작성 중으로 보고 '완료' 버튼을 보여 준다)
const DONE_STATUSES = ['DONE', 'RECEIVED'];
const STATUS_LABEL = Object.fromEntries(STATUSES);
const STATUS_STYLE = {
  DRAFT: 'bg-slate-100 text-slate-600 border-slate-200',
  REVIEW: 'bg-blue-50 text-blue-700 border-blue-200',
  APPROVED: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  PURCHASE: 'bg-amber-50 text-amber-700 border-amber-200',
  RECEIVED: 'bg-violet-50 text-violet-700 border-violet-200',
  REJECTED: 'bg-red-50 text-red-600 border-red-200',
  DONE: 'bg-emerald-50 text-emerald-700 border-emerald-200',
};
const EMPTY_FORM = { title: '', line: '', product: '', year: String(new Date().getFullYear()), file: null, excel: null, pjts: [] };

// PJT 코드 칩 (목록·상세)
function PjtChips({ codes, small = false }) {
  if (!codes?.length) return null;
  return (
    <div className={`flex flex-wrap gap-1 ${small ? 'mt-1' : 'mt-2'}`}>
      {codes.map(p => <span key={p} className={`rounded-full bg-violet-50 border border-violet-200 text-violet-700 font-mono ${small ? 'px-1.5 text-[10px]' : 'px-2 py-0.5 text-xs'}`}>{p}</span>)}
    </div>
  );
}

const fmtDateTime = (v) => (v ? new Date(v).toLocaleString('ko-KR', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'Asia/Seoul' }) : '-');



export default function ReviewDocs({ showToast, askDelete, pick = null, onPick = () => {}, focusId = null }) {
  return (
    <div className="flex-1 flex flex-col min-w-0 animate-in fade-in duration-300">
      <div className="flex items-center justify-between mb-5">
        <h2 className="text-2xl font-bold text-slate-800 flex items-center"><MenuIcon view="reviews" size={24} className="mr-2" /> ADB 심의</h2>
      </div>
      <Cases showToast={showToast} askDelete={askDelete} pick={pick} onPick={onPick} focusId={focusId} />
    </div>
  );
}

// ---------------------------------------------------------------------------
// 심의건
// ---------------------------------------------------------------------------
function Cases({ showToast, askDelete, pick, onPick, focusId }) {
  const [items, setItems] = useState([]);
  const [template, setTemplate] = useState('');
  const [loading, setLoading] = useState(true);
  const [selectedId, setSelectedId] = useState(null);
  const [detail, setDetail] = useState(null);
  const [creating, setCreating] = useState(false);
  const [q, setQ] = useState('');
  const [board, setBoard] = useState(null);
  const [importNote, setImportNote] = useState(null); // PPT로 만든 직후 보여 줄 확인 사항 { id, warnings }

  const load = () => apiJson('/api/reviews/')
    .then(d => { setItems(d.items); setTemplate(d.template); setBoard(d.board); return d; })
    .catch(err => showToast(err.message, 'error'))
    .finally(() => setLoading(false));

  const select = (id) => {
    setSelectedId(id); setCreating(false); setDetail(null);
    if (id) apiJson(`/api/reviews/${id}/`).then(setDetail).catch(err => showToast(err.message, 'error'));
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load().then(() => { if (focusId) select(focusId); }); }, []); // 전체 검색에서 고른 심의건이면 바로 연다

  const onChanged = (c) => { setDetail(c); load(); };
  const filtered = items.filter(c => (!q || [c.title, c.line, c.product, c.year, ...(c.pjts || [])].join(' ').toLowerCase().includes(q.toLowerCase()))
    && (!pick || ((pick.year === null || c.year === pick.year) && (!pick.stage || c.stage === pick.stage))));

  return (
    <div className="flex-1 flex flex-col gap-4 min-h-0">
    {pick && board && (
      <div className="flex items-center gap-2 text-sm text-slate-600">
        대시보드에서 고른 심의건만 보는 중:
        <button onClick={() => onPick(null)} className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-violet-100 text-violet-700 hover:bg-violet-200" title="전체 심의건 보기">
          {pickLabel(board, pick)} <X size={12} />
        </button>
      </div>
    )}
    <div className="flex-1 flex flex-col lg:flex-row gap-5 min-h-0">
      <div className="lg:w-96 shrink-0 bg-white rounded-2xl border border-slate-200 shadow-sm flex flex-col min-h-0">
        <div className="p-4 border-b border-slate-100 flex gap-2">
          <div className="relative flex-1">
            <Search size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input value={q} onChange={e => setQ(e.target.value)} placeholder="업무명, PJT 코드, 라인, 제품 검색" className={`${input} pl-8 py-1.5`} />
          </div>
          <button onClick={() => { select(null); setCreating(true); }} className={btnPrimary}><Plus size={14} /> 새 심의건</button>
        </div>
        <div className="overflow-y-auto flex-1">
          {loading ? <div className="p-6 text-center text-sm text-slate-400">불러오는 중...</div>
            : filtered.length === 0 ? <div className="p-6 text-center text-sm text-slate-400">등록된 심의건이 없습니다.<br />'새 심의건'을 눌러 시작하세요.</div>
            : filtered.map(c => (
              <button key={c.id} onClick={() => select(c.id)}
                className={`w-full text-left px-4 py-3 border-b border-slate-50 hover:bg-violet-50 ${selectedId === c.id ? 'bg-violet-50 border-l-4 border-l-violet-500' : ''}`}>
                <div className="flex justify-between items-center gap-2">
                  <span className="font-bold text-slate-800 truncate">{c.title}</span>
                  <span className={`text-[10px] px-1.5 py-0.5 rounded border font-bold shrink-0 ${STATUS_STYLE[c.status]}`}>{STATUS_LABEL[c.status] || c.status}</span>
                </div>
                <div className="text-xs text-slate-500 mt-1 flex justify-between">
                  <span className="truncate">{[c.year, c.line, c.product].filter(Boolean).join(' · ') || '-'}</span>
                  <span className="shrink-0">산출물 {c.output_count ?? 0}건</span>
                </div>
                {c.quote?.round && <div className="text-xs mt-1 truncate">{c.quote.adopted
                  ? <span className="text-emerald-700">견적 {c.quote.adopted.round}차 · {c.quote.adopted.vendor} {Math.round(c.quote.adopted.total).toLocaleString('ko-KR')}원 (VAT 별도)</span>
                  : <span className="text-amber-700">견적 {c.quote.round.no}차 · {c.quote.quotes.length ? `${c.quote.quotes.length}건 · 채택 전` : '견적서 없음'}</span>}</div>}
                {c.pjts?.length ? <PjtChips codes={c.pjts} small /> : <div className="text-[10px] text-amber-600 mt-1">PJT 코드 없음</div>}
              </button>
            ))}
        </div>
      </div>

      <div className="flex-1 min-w-0 overflow-y-auto">
        <TemplateBar template={template} onChanged={(name) => { setTemplate(name); showToast('PPT 템플릿을 바꿨습니다.'); }} showToast={showToast} />
        {creating ? (
          <CreateCase showToast={showToast} onCancel={() => setCreating(false)}
            onCreated={(c) => {
              setImportNote(c.import_warnings ? { id: c.id, warnings: c.import_warnings } : null);
              load(); select(c.id);
              showToast(c.notice || (c.import_warnings ? `PPT에서 구매 사양 ${c.item_count}줄을 읽어 심의건을 만들었습니다.` : '심의건을 만들었습니다.'));
            }} />
        ) : detail ? (
          <CaseDetail key={detail.id} c={detail} hasTemplate={!!template} showToast={showToast} onChanged={onChanged}
            onCopied={(n) => { load(); select(n.id); showToast(`'${n.title}' 심의건을 만들었습니다. 구매 사양 ${n.item_count}줄을 옮겼습니다.`); }}
            initialWarnings={importNote?.id === detail.id ? importNote.warnings : null}
            onDelete={() => askDelete({
              title: '심의건 삭제', target: detail.title, url: `/api/reviews/${detail.id}/`,
              warnings: ['올린 구매 사양 엑셀과 지금까지 만든 PPT·배포용 엑셀이 모두 함께 삭제됩니다.'],
              onDone: () => { select(null); load(); showToast('심의건을 삭제했습니다.'); },
            })} />
        ) : (
          <div className="bg-white rounded-2xl border border-dashed border-slate-300 p-10 text-center text-slate-400">
            <Presentation size={36} className="mx-auto mb-3 text-slate-300" />
            왼쪽에서 심의건을 고르거나 '새 심의건'을 눌러 주세요.
          </div>
        )}
      </div>
    </div>
    </div>
  );
}

// 심의 전체 현황판 (장애·유지보수 보고의 건수 표와 같은 모양). 대시보드에 둔다.
// 칸을 누르면 onPick({ year: null(전체) | '2026' | ''(연도 없음), stage: null(총 건수) | 'WAIT' ... }) — 같은 칸을 다시 누르면 null
const STAGE_STYLE = { WAIT: 'text-slate-700', PROGRESS: 'text-blue-700', DONE: 'text-emerald-700' };

export function ReviewStatusBoard({ board, pick = null, onPick, hint = '숫자를 누르면 아래 목록이 그 심의건만 보이고, 마우스를 올리면 상태별 건수가 보입니다.' }) {
  if (!board) return null;
  const rows = [{ ...board.all, all: true }, ...board.years];
  const same = (year, stage) => pick && pick.year === year && pick.stage === stage;
  const click = (year, stage) => onPick(same(year, stage) ? null : { year, stage });
  const tip = (r, st) => st.statuses.map(s => `${board.status_labels[s]} ${r.by_status[s] || 0}건`).join(' · ');
  const cell = (r, stage, value, extra = '', title = '') => {
    const year = r.all ? null : r.year;
    return (
      <td key={stage || 'total'} className="px-1 py-1" title={title}>
        <button onClick={() => click(year, stage)} disabled={!value && !same(year, stage)}
          className={`w-full rounded-md px-2 py-1 tabular-nums hover:bg-violet-50 disabled:hover:bg-transparent disabled:text-slate-300 ${same(year, stage) ? 'bg-violet-100 ring-1 ring-violet-400' : ''} ${extra}`}>
          {value}
        </button>
      </td>
    );
  };

  return (
    <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4">
      <table className="w-full text-sm border border-slate-200 rounded-lg overflow-hidden">
        <thead className="bg-slate-50 text-slate-600">
          <tr>
            <th className="text-left px-3 py-2">심의 전체 현황</th>
            <th className="px-3 py-2 w-28">총 건수</th>
            {board.stages.map(st => (
              <th key={st.key} className="px-3 py-2 w-28" title={st.statuses.map(s => board.status_labels[s]).join(' · ')}>
                {st.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map(r => (
            <tr key={r.all ? 'all' : `y${r.year}`} className={`border-t border-slate-100 text-center ${r.all ? 'bg-violet-50/40' : ''}`}>
              <td className={`text-left px-3 py-1.5 ${r.all ? 'font-bold' : 'font-medium'}`}>{r.all ? '전체' : r.year ? `${r.year}년` : '연도 없음'}</td>
              {cell(r, null, r.total, 'font-bold')}
              {board.stages.map(st => cell(r, st.key, r[st.key], `font-medium ${STAGE_STYLE[st.key]}`, tip(r, st)))}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex items-center gap-2 mt-2 text-xs text-slate-500">
        <span className="mr-auto">
          {/* 예전 상태(심의중·승인 등)는 그 건이 있을 때만 적는다 */}
          {board.stages.map(st => `${st.label} = ${st.statuses.filter(s => ['DRAFT', 'DONE'].includes(s) || board.all.by_status[s])
            .map(s => board.status_labels[s]).join('·')}`).join(' / ')}
          <span className="ml-2 text-slate-400">{hint}</span>
        </span>
        {pick && (
          <button onClick={() => onPick(null)} className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-violet-100 text-violet-700 hover:bg-violet-200">
            {pickLabel(board, pick)} <X size={12} />
          </button>
        )}
      </div>
    </div>
  );
}

function TemplateBar({ template, onChanged, showToast }) {
  const [busy, setBusy] = useState(false);
  const pick = (f) => {
    setBusy(true);
    upload('/api/reviews/template/', f).then(d => onChanged(d.name))
      .catch(err => showToast(err.message, 'error')).finally(() => setBusy(false));
  };
  return (
    <div className={`mb-4 px-4 py-3 rounded-xl border flex items-center justify-between gap-3 text-sm ${template ? 'bg-white border-slate-200' : 'bg-amber-50 border-amber-200'}`}>
      <div className="flex items-center gap-2 min-w-0">
        {template ? <CheckCircle size={16} className="text-emerald-500 shrink-0" /> : <AlertTriangle size={16} className="text-amber-500 shrink-0" />}
        <span className="text-slate-500 shrink-0">PPT 템플릿</span>
        <span className="font-medium text-slate-800 truncate">{template || '아직 없음. 템플릿(.pptx)을 한 번 올려 주세요.'}</span>
      </div>
      <div className="flex gap-2 shrink-0">
        {template && <a download href={`${API_BASE_URL}/api/reviews/template/file/`} className={btnGhost}><Download size={14} /> 내려받기</a>}
        <FileButton accept=".pptx" onPick={pick} disabled={busy} className={btnGhost}>
          {busy ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />} {template ? '바꾸기' : '템플릿 올리기'}
        </FileButton>
      </div>
    </div>
  );
}

function CreateCase({ onCreated, onCancel, showToast }) {
  const [form, setForm] = useState(EMPTY_FORM);
  const [busy, setBusy] = useState(false);
  const isPpt = /\.pptx$/i.test(form.file?.name || '');
  const set = (k) => (e) => setForm(f => ({ ...f, [k]: e.target.value }));
  // 파일 고르기: 하나, 또는 PPT 1개 + 엑셀 1개 (2026-12-16)
  const pickFiles = (fs) => {
    const ppt = fs.find(f => /\.pptx$/i.test(f.name));
    const xl = fs.find(f => !/\.pptx$/i.test(f.name));
    if (fs.length > 2 || (fs.length === 2 && !(ppt && xl))) { showToast('PPT 1개와 엑셀 1개를 함께 고르거나, 파일 하나만 골라 주세요.', 'error'); return; }
    setForm(s => ({ ...s, file: ppt || xl, excel: ppt && xl ? xl : null }));
  };
  // 첫 PJT 코드를 고르면 연도를 코드에서, 제품은 비어 있을 때만 채운다. 라인은 PJT 코드에서 자동 (PPT를 고른 경우 라인·제품은 PPT에서 읽도록 비워 둠)
  const fromPjt = (p) => setForm(f => ({
    ...f, year: p.sales_year || f.year,
    ...(/\.pptx$/i.test(f.file?.name || '') ? {} : { product: f.product || p.code.split('-')[2] || p.product || '' }),
  }));
  const submit = (e) => {
    e.preventDefault();
    setBusy(true);
    const { file, excel, projects, pjts, ...fields } = form;
    if (excel) fields.excel = excel;   // PPT와 함께 고른 엑셀 (둘을 합쳐 읽음)
    // 과제가 2개 이상일 때만 보낸다 (multipart라 JSON 글자로)
    if ((projects || []).length >= 2) fields.projects = JSON.stringify(projects.map(({ name, product }) => ({ name, product })));
    if (pjts.length) fields.pjts = JSON.stringify(pjts);
    upload('/api/reviews/', file, fields).then(onCreated)
      .catch(err => { showToast(err.message, 'error'); setBusy(false); });
  };
  return (
    <form onSubmit={submit} className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 space-y-4">
      <div className="flex justify-between items-center">
        <h3 className="text-lg font-bold text-slate-800">새 심의건</h3>
        <button type="button" onClick={onCancel} className="text-slate-400 hover:text-slate-700"><X size={18} /></button>
      </div>
      <div className="p-4 rounded-xl bg-violet-50 border border-violet-100">
        <div className="text-sm font-bold text-violet-800 mb-2">구매 사양 엑셀 (.xlsm / .xlsx) 또는 완성된 심의 PPT (.pptx), 선택</div>
        <div className="flex items-center gap-3">
          <FileButton accept=".xlsm,.xlsx,.pptx" multiple onPick={pickFiles} className={btnGhost}><Upload size={14} /> 파일 고르기</FileButton>
          <span className="text-sm text-slate-600 truncate">{[form.file?.name, form.excel?.name].filter(Boolean).join(' + ') || '선택한 파일 없음'}</span>
        </div>
        <p className="text-xs text-violet-700/80 mt-2">
          {form.excel
            ? 'PPT와 엑셀을 합쳐 구매 사양을 채웁니다: CPU·메모리 표기·License·NW 유형은 PPT, NIC·HBA·코어·VM 수·스토리지 가용률 등 PPT에 없는 칸은 엑셀에서. 두 파일 모두 원본으로 보관합니다.'
            : isPpt
            ? "PPT의 비용 내역·HW/SW 자원 현황 표에서 구매 사양(서버·스토리지·ETC·NW·License)을 채웁니다. 업무명·라인명·제품을 비워 두면 PPT에서 읽어 옵니다. 만든 뒤 구매 사양 화면에서 확인하고 '구매 사양 엑셀'로 내려받을 수 있습니다. 올린 PPT는 보관해 두었다가, PPT를 만들 때 ITAMS가 만드는 표·구성도만 바꿔 끼우고 다른 쪽은 그대로 둡니다."
            : "파일 없이 만들면 심의건 화면에서 구매 사양을 직접 입력합니다. 엑셀을 고르면 업무명을 비워 둬도 엑셀의 '구매 사양' 시트에서 읽어 옵니다. 완성된 심의 PPT를 고르면 PPT 표에서 구매 사양을 채웁니다. PPT와 엑셀을 함께 고르면(Ctrl+클릭) 둘을 합쳐 읽습니다."}
        </p>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        <div className="text-sm text-slate-600 md:col-span-2">PJT 코드 <span className="text-xs text-slate-400">(monday에서 발급된 코드, 여러 개 가능 · 견적서 메뉴와 같이 씀)</span>
          <div className="mt-1"><PjtMulti value={form.pjts} onChange={v => setForm(f => ({ ...f, pjts: v }))} onFirst={fromPjt} /></div>
        </div>
        <label className="text-sm text-slate-600 md:col-span-2">업무명<input className={input} value={form.title} onChange={set('title')} placeholder={isPpt ? '비우면 PPT에서 자동으로' : '비우면 엑셀에서 자동으로'} /></label>
        <div className="text-sm text-slate-600">라인명<LinePicker value={form.line_code} pjts={form.pjts} onChange={v => setForm(f => ({ ...f, line_code: v }))} placeholder={isPpt ? '비우면 PPT에서 자동으로' : '라인 고르기'} /></div>
        <ProjectsField edit={form} setEdit={setForm} placeholder={isPpt ? '비우면 PPT에서 자동으로' : ''} />
        <label className="text-sm text-slate-600">심의 연도<input className={input} value={form.year} onChange={set('year')} maxLength={4} /></label>
      </div>
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} className={btnGhost}>취소</button>
        <button disabled={busy || (!form.title.trim() && !form.file)} className={btnPrimary}>
          {busy ? <Loader2 size={14} className="animate-spin" /> : <Plus size={14} />} 만들기
        </button>
      </div>
    </form>
  );
}

// 제품(과제) 칸: 처음에는 제품 하나. '＋ 제품 추가'를 누르면 과제 목록(그룹 1·2…)이 되고, 구매 사양 화면에서 줄마다 과제를 고른다
//   과제가 2개 이상이면 모든 줄은 과제 하나에 속한다 ('공용' 없음). 1개로 줄이면 다시 제품 하나로 돌아간다
//   새 심의건 창과 수정 화면이 같이 씀. 새 심의건은 과제 id 없이 보낸다
function ProjectsField({ edit, setEdit, placeholder = '' }) {
  const list = edit.projects || [];
  const multi = list.length >= 2;
  const setRow = (i, k, v) => setEdit(s => ({ ...s, projects: s.projects.map((p, j) => (j === i ? { ...p, [k]: v } : p)) }));
  const addFirst = () => setEdit(s => ({ ...s, projects: [{ name: s.title || '과제 1', product: s.product }, { name: '', product: s.product }] }));
  const addRow = () => setEdit(s => ({ ...s, projects: [...s.projects, { name: '', product: s.projects[s.projects.length - 1]?.product || '' }] }));
  const removeRow = (i) => setEdit(s => {
    const rest = s.projects.filter((_, j) => j !== i);
    return rest.length >= 2 ? { ...s, projects: rest } : { ...s, projects: [], product: rest[0]?.product ?? s.product };
  });
  if (!multi) {
    return (
      <label className="text-sm text-slate-600">제품
        <div className="flex gap-2">
          <input className={input} value={edit.product} placeholder={placeholder} onChange={e => setEdit(s => ({ ...s, product: e.target.value }))} />
          <button type="button" onClick={addFirst} className={`${btnGhost} shrink-0`} title="과제(PJT) 여러 개를 이 심의 문서 하나로 묶습니다">
            <Plus size={14} /> 제품 추가</button>
        </div>
      </label>
    );
  }
  return (
    <div className="text-sm text-slate-600 md:col-span-2">
      <div className="mb-1">제품 (과제) <span className="text-xs text-slate-400">· {list.length}개를 한 문서로 묶음</span></div>
      <div className="space-y-2">
        {list.map((p, i) => (
          <div key={p.id ?? `new-${i}`} className="flex items-center gap-2">
            <span className={`shrink-0 w-16 text-center text-xs font-bold border rounded-md py-2 ${projectColor(i)}`}>그룹 {i + 1}</span>
            <input className={`${input} flex-[2]`} value={p.name} placeholder="과제명 (예: AMADEUS 가상화)" onChange={e => setRow(i, 'name', e.target.value)} />
            <input className={`${input} flex-1`} value={p.product} placeholder="제품" onChange={e => setRow(i, 'product', e.target.value)} />
            <button type="button" onClick={() => removeRow(i)} title="과제 빼기 (이 과제의 구매 사양 줄은 첫 과제로 옮겨집니다)"
              className="p-2 text-slate-400 hover:text-red-600"><Trash2 size={14} /></button>
          </div>
        ))}
      </div>
      <div className="flex items-center gap-3 mt-2">
        <button type="button" onClick={addRow} className={btnGhost}><Plus size={14} /> 과제 추가</button>
        <span className="text-xs text-slate-400">구매 사양 화면에서 줄마다 과제를 고릅니다. 새 줄은 첫 과제에 들어가고, 뺀 과제의 줄은 첫 과제로 옮겨집니다.</span>
      </div>
    </div>
  );
}

function ProjectChips({ projects }) {
  if (!projects?.length) return null;
  return (
    <div className="flex flex-wrap gap-1.5 mt-2">
      {projects.map((p, i) => (
        <span key={p.id} className={`text-xs border rounded-md px-2 py-0.5 ${projectColor(i)}`}>
          그룹 {i + 1} · {p.name}{p.product ? ` (${p.product})` : ''}</span>
      ))}
    </div>
  );
}

function CaseDetail({ c, hasTemplate, showToast, onChanged, onDelete, onCopied, initialWarnings }) {
  const [copying, setCopying] = useState(null);   // 심의건 복사 창 {title, as_existing} (2026-12-09)
  const [edit, setEdit] = useState(null);
  const [busy, setBusy] = useState('');
  const [openLog, setOpenLog] = useState(c.outputs?.[0]?.id ?? null);
  const editorRef = useRef(null);
  const formMode = c.input_mode !== 'EXCEL';
  // 수정본 올리기 (2026-12-11): 만든 자료를 고친 PPT·엑셀을 같은 심의건의 바탕으로 두고, 바뀐 값은 골라서 ITAM에 반영
  const [revision, setRevision] = useState(null);   // {output, report}
  const [specKey, setSpecKey] = useState(0);        // 반영 뒤 구매 사양 표를 다시 불러옴
  // files: PPT·배포용 엑셀 1~2개 (함께 고르면 한 세트, 하나만 올리면 짝이 빈 최근 수정본에 묶임)
  // 2026-12-15: 고르면 먼저 '올리기 전 확인'(저장 없음) → 확인 창에서 '올리기'를 눌러야 기준 파일이 바뀜
  const postFiles = (url, files, force, extra = {}) => {
    const fd = new FormData();
    files.forEach(f => fd.append('file', f));
    if (force) fd.append('force', '1');
    Object.entries(extra).forEach(([k, v]) => { if (v !== undefined && v !== '') fd.append(k, v); });
    return apiFetch(url, { method: 'POST', body: fd }).then(async res => {
      const d = await res.json().catch(() => ({}));
      if (!res.ok) { const e = new Error(d.error || `서버 오류 (${res.status})`); e.status = res.status; e.mismatch = d.mismatch; throw e; }
      return d;
    });
  };
  const uploadRevision = async (files, force = false) => {
    if (files.length > 2) { showToast('PPT와 배포용 엑셀을 한 개씩, 최대 두 개까지 올릴 수 있습니다.', 'error'); return; }
    setBusy('revision');
    try {
      if (formMode && editorRef.current?.isDirty()) await editorRef.current.save();
      const d = await postFiles(`/api/reviews/${c.id}/revision/check/`, files, force);
      const what = files.map(f => (f.name.toLowerCase().endsWith('.xlsx') ? '엑셀' : 'PPT')).join('·');
      setRevision({
        report: d.report,
        check: {
          plan: d.plan,
          reload: (base) => postFiles(`/api/reviews/${c.id}/revision/check/`, files, force, { base }).then(r => r.report),
          commit: async (keys, base) => {
            const r = await postFiles(`/api/reviews/${c.id}/revision/`, files, force,
              { keys: keys.length ? JSON.stringify(keys) : '', base });
            onChanged(r.case);
            setOpenLog(r.output.id);
            setSpecKey(k => k + 1);
            setRevision(null);
            showToast(`수정본(${what})을 올렸습니다${r.paired ? ' (먼저 올린 수정본과 한 세트)' : ''}${r.applied ? ` · ${r.applied}건 ITAM에 반영` : ''}.`);
          },
        },
      });
    } catch (err) {
      if (err.status === 409 && err.mismatch) {
        setBusy('');
        if (window.confirm(`${err.message}`)) uploadRevision(files, true);
        return;
      }
      showToast(err.message, 'error');
    } finally { setBusy(''); }
  };
  const closeRevision = useCallback(() => setRevision(null), []);
  // 반영하지 않은 수정본 값 (2026-12-21): 수정본을 올렸어도 고른 값만 ITAM에 들어가므로, 화면과 문서가 다르면 구매 사양 위에 계속 알림
  const [pendingRev, setPendingRev] = useState([]);
  const outSig = (c.outputs || []).map(o => o.id).join(',');
  useEffect(() => {
    let alive = true;
    const req = formMode && outSig ? apiJson(`/api/reviews/${c.id}/revision/pending/`).then(d => d.pending || []) : Promise.resolve([]);
    req.then(p => { if (alive) setPendingRev(p); }).catch(() => {});
    return () => { alive = false; };
  }, [c.id, c.updated_at, outSig, formMode, specKey, revision]);
  const pendingCount = pendingRev.reduce((n, p) => n + p.count, 0);
  const afterApply = useCallback((d) => { onChanged(d); setSpecKey(k => k + 1); }, [onChanged]);
  const dropBaseExcel = () => {
    if (!window.confirm('기준 엑셀을 해제할까요? 다음 만들기부터 배포용 엑셀을 처음부터 새로 만듭니다 (이 파일에서 사람이 더한 시트·노란 칸 값은 이어지지 않음).')) return;
    setBusy('dropExcel');
    apiJson(`/api/reviews/${c.id}/base-excel/`, { method: 'DELETE' })
      .then(d => { onChanged(d); showToast('기준 엑셀을 해제했습니다.'); })
      .catch(err => showToast(err.message, 'error')).finally(() => setBusy(''));
  };

  // 만든 자료 지우기 (2026-12-08): 파일·실행 기록이 모두 지워지고 되돌릴 수 없음
  const removeOutput = (o) => {
    if (!window.confirm(`${fmtDateTime(o.created_at)}에 만든 자료(PPT·배포용 엑셀·실행 기록)를 지울까요? 되돌릴 수 없습니다.`)) return;
    apiJson(`/api/reviews/outputs/${o.id}/`, { method: 'DELETE' })
      .then(d => { onChanged(d); showToast('만든 자료를 지웠습니다.'); })
      .catch(err => showToast(err.message, 'error'));
  };
  const startEdit = () => setEdit({ title: c.title, line: c.line, line_code: c.line_code, product: c.product, year: c.year, note: c.note, purpose: c.purpose || '',
    projects: (c.projects || []).map(p => ({ ...p })), pjts: [...(c.pjts || [])] });
  const save = () => {
    setBusy('save');
    const projects = (edit.projects || []).length >= 2 ? edit.projects.map(({ id, name, product }) => ({ id, name, product })) : [];
    apiJson(`/api/reviews/${c.id}/`, jsonBody('PUT', { ...edit, projects }))
      .then(d => { setEdit(null); onChanged(d); showToast('저장했습니다.'); })
      .catch(err => showToast(err.message, 'error')).finally(() => setBusy(''));
  };
  const setStatus = (status, msg) => apiJson(`/api/reviews/${c.id}/`, jsonBody('PUT', { status }))
    .then(d => { onChanged(d); if (msg) showToast(msg); }).catch(err => showToast(err.message, 'error'));
  // 완료 신호는 사용자가 직접 준다 (PPT를 만들어도 상태는 바뀌지 않음)
  const isDone = DONE_STATUSES.includes(c.status);
  const finish = () => {
    if (!window.confirm(`'${c.title}' 심의건을 완료로 바꿀까요? 현황판에서 완료로 셉니다.`)) return;
    setStatus('DONE', '완료로 바꿨습니다.');
  };
  const reopen = () => {
    if (!window.confirm(`'${c.title}' 심의건을 다시 작성중으로 돌릴까요?`)) return;
    setStatus('DRAFT', '작성중으로 돌렸습니다.');
  };
  const uploadExcel = (f) => {
    setBusy('upload');
    // 2024 양식이면 서버가 화면 표로 옮기고 '화면에서 입력'으로 바꿈 → notice 안내, 구매 사양 표 다시 불러옴 (2026-12-14)
    upload(`/api/reviews/${c.id}/upload/`, f).then(d => {
      onChanged(d);
      if (d.notice) { setSpecKey(k => k + 1); showToast(d.notice); } else showToast('구매 사양 엑셀을 올렸습니다.');
    })
      .catch(err => showToast(err.message, 'error')).finally(() => setBusy(''));
  };
  const setMode = (input_mode) => apiJson(`/api/reviews/${c.id}/`, jsonBody('PUT', { input_mode }))
    .then(onChanged).catch(err => showToast(err.message, 'error'));
  const dropPpt = () => {
    if (!window.confirm('기준 PPT를 해제할까요? 다음 PPT 만들기부터는 템플릿으로 처음부터 새로 만듭니다 (이 파일에서 사람이 고친 쪽은 이어지지 않음).')) return;
    setBusy('dropPpt');
    apiJson(`/api/reviews/${c.id}/source-ppt/`, { method: 'DELETE' })
      .then(d => { onChanged(d); showToast('기준 PPT를 해제했습니다. 이제 템플릿으로 만듭니다.'); })
      .catch(err => showToast(err.message, 'error')).finally(() => setBusy(''));
  };
  // 미리 보기: 저장하지 않은 입력이 있으면 먼저 저장하고 만든다
  const [preview, setPreview] = useState(false);
  const beforePreview = useCallback(async () => {
    if (formMode && editorRef.current?.isDirty()) await editorRef.current.save();
  }, [formMode]);
  const closePreview = useCallback(() => setPreview(false), []);
  // 구성도 편집 (랙 실장도, 2026-12-08): 화면 입력 구매 사양으로 자동 배치하고 고친 값만 저장
  const [diagram, setDiagram] = useState(false);
  const closeDiagram = useCallback(() => setDiagram(false), []);
  // 견적 비교 (2026-12-11): 업체 견적서를 심의 구조로 나눠 비교·채택 → 비용 표 단가·금액
  const [quotes, setQuotes] = useState(false);
  const refresh = useCallback(() => apiJson(`/api/reviews/${c.id}/`).then(d => { onChanged(d); return d; }), [c.id, onChanged]);
  const closeQuotes = () => { setQuotes(false); setSpecKey(k => k + 1); refresh().catch(() => {}); };   // 채택·회차·구매 사양(견적에서 스토리지 추가)이 바뀌었을 수 있어 다시 읽음
  const [missingGen, setMissingGen] = useState(null);   // 만들기 전 확인: 채택 견적에 단가가 없는 줄 (2026-12-22)
  // 만들기 전 확인 (2026-12-11): 마지막으로 만든 뒤 올린 수정본에 ITAM과 다른 값이 있으면 먼저 보여 줌
  const [pendingGen, setPendingGen] = useState(null);
  const generate = async (skipCheck = false, skipMissing = false) => {
    setBusy('generate');
    // 화면 입력: 저장하지 않은 변경이 있으면 먼저 저장
    if (formMode && editorRef.current?.isDirty()) {
      try { await editorRef.current.save(); } catch (err) { showToast(err.message, 'error'); setBusy(''); return; }
    }
    if (formMode && !skipCheck && !skipMissing) {
      const miss = await apiJson(`/api/reviews/${c.id}/`).then(d => d.quote?.missing || []).catch(() => []);
      if (miss.length) { setMissingGen(miss); setBusy(''); return; }
    }
    setMissingGen(null);
    if (!skipCheck) {
      const p = await apiJson(`/api/reviews/${c.id}/revision/pending/`).then(d => d.pending).catch(() => []);
      if (p.length) { setPendingGen(p); setBusy(''); return; }
    }
    setPendingGen(null);
    apiJson(`/api/reviews/${c.id}/generate/`, { method: 'POST' })
      .then(d => {
        onChanged(d.case); setOpenLog(d.output.id);
        showToast(d.output.ok ? 'PPT와 배포용 엑셀을 만들었습니다.' : '만들었지만 일부 표에서 오류가 났습니다. 실행 기록을 확인해 주세요.', d.output.ok ? 'success' : 'error');
      })
      .catch(err => { showToast(err.message, 'error'); apiJson(`/api/reviews/${c.id}/`).then(onChanged).catch(() => {}); })
      .finally(() => setBusy(''));
  };

  return (
    <div className="space-y-4">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6">
        <div className="flex justify-between items-start gap-4">
          {edit ? (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 flex-1">
              <div className="text-sm text-slate-600 md:col-span-2">PJT 코드 <span className="text-xs text-slate-400">(monday에서 발급된 코드, 여러 개 가능)</span>
                <div className="mt-1"><PjtMulti value={edit.pjts} onChange={v => setEdit(s => ({ ...s, pjts: v }))} /></div>
              </div>
              {[['title', '업무명'], ['line', '라인명'], ['product', '제품'], ['year', '심의 연도']].map(([k, label]) => (k === 'product'
                ? <ProjectsField key={k} edit={edit} setEdit={setEdit} />
                : k === 'line' ? <div key={k} className="text-sm text-slate-600">{label}<LinePicker value={edit.line_code} text={edit.line} pjts={edit.pjts} onChange={v => setEdit(s => ({ ...s, line_code: v, line: '' }))} /></div>
                : <label key={k} className={`text-sm text-slate-600 ${k === 'title' ? 'md:col-span-2' : ''}`}>{label}
                  <input className={input} value={edit[k]} onChange={e => setEdit(s => ({ ...s, [k]: e.target.value }))} /></label>
              ))}
              <label className="text-sm text-slate-600 md:col-span-2">추진 구분 <span className="text-xs text-slate-400">(과제 상세 '추진 배경' 끝 문구 · 추진 내용 첫 줄. 비우면 자동: {c.purpose_auto || '-'})</span>
                <input className={input} list="purpose-options" value={edit.purpose} placeholder={c.purpose_auto || ''}
                  onChange={e => setEdit(s => ({ ...s, purpose: e.target.value }))} />
                <datalist id="purpose-options">{['HW 신규 납품', 'HW 증설', 'S/W 신규 도입', 'S/W 업그레이드', '변경 사항 없음'].map(o => <option key={o} value={o} />)}</datalist>
              </label>
              <label className="text-sm text-slate-600 md:col-span-2">메모
                <textarea className={input} rows={2} value={edit.note} onChange={e => setEdit(s => ({ ...s, note: e.target.value }))} /></label>
              <div className="md:col-span-2 flex justify-end gap-2">
                <button onClick={() => setEdit(null)} className={btnGhost}>취소</button>
                <button onClick={save} disabled={busy === 'save'} className={btnPrimary}><Save size={14} /> 저장</button>
              </div>
            </div>
          ) : (
            <div className="min-w-0">
              <h3 className="text-xl font-bold text-slate-800">{c.title}</h3>
              <p className="text-sm text-slate-500 mt-1">{[c.year, c.line, c.product].filter(Boolean).join(' · ') || '연도·라인·제품 미입력'}
                {(c.purpose || c.purpose_auto) && <span className="ml-2 text-xs rounded bg-indigo-50 text-indigo-700 px-1.5 py-0.5" title={c.purpose ? '직접 고친 추진 구분' : '구매 사양으로 정한 추진 구분 (편집에서 고칠 수 있음)'}>
                  {c.purpose || c.purpose_auto}{c.purpose ? '' : ' (자동)'}</span>}</p>
              {c.pjts?.length ? <PjtChips codes={c.pjts} />
                : <button onClick={() => startEdit()} className="mt-2 text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-full px-2 py-0.5 hover:bg-amber-100 inline-flex items-center gap-1">
                  <AlertTriangle size={11} /> PJT 코드가 없습니다 · 넣기</button>}
              <ProjectChips projects={c.projects} />
              {c.note && <p className="text-sm text-slate-600 mt-2 whitespace-pre-wrap">{c.note}</p>}
              <p className="text-xs text-slate-400 mt-2">작성 {c.created_by || '-'} · {fmtDateTime(c.created_at)}</p>
            </div>
          )}
          {!edit && (
            <div className="flex items-center gap-2 shrink-0">
              <span className={`text-sm border rounded-lg px-2 py-1.5 font-bold ${STATUS_STYLE[c.status]}`}>{STATUS_LABEL[c.status] || c.status}</span>
              {isDone
                ? <button onClick={reopen} className={btnGhost} title="다시 작성중으로 돌립니다"><RotateCcw size={14} /> 다시 작성</button>
                : <button onClick={finish} className={`${btn} bg-emerald-600 border-emerald-600 text-white hover:bg-emerald-700`}><CheckCircle2 size={14} /> 완료</button>}
              <button onClick={startEdit} className={btnGhost}><Pencil size={14} /> 수정</button>
              <button onClick={() => setCopying({ title: `${c.title} (복사)`, as_existing: true })} className={btnGhost}
                title="이 심의건의 구매 사양·과제·구성도 편집값을 복사해 새 심의건을 만듭니다 (다음 심의 시작)"><CopyPlus size={14} /> 복사</button>
              <button onClick={onDelete} className={`${btn} bg-white border-red-200 text-red-600 hover:bg-red-50`}><Trash2 size={14} /></button>
            </div>
          )}
        </div>
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6">
        <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
          <div className="text-sm font-bold text-slate-700">구매 사양</div>
          <div className="flex bg-slate-100 rounded-lg p-1">
            {[['FORM', '화면에서 입력'], ['EXCEL', '엑셀 올리기']].map(([k, label]) => (
              <button key={k} onClick={() => k !== c.input_mode && setMode(k)}
                className={`px-3 py-1 rounded-md text-xs font-bold ${c.input_mode === k ? 'bg-white text-violet-700 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}>{label}</button>
            ))}
          </div>
        </div>
        {formMode && pendingRev.length > 0 && (
          <div className="mb-4 flex flex-wrap items-center gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3" role="status">
            <AlertTriangle size={18} className="text-amber-600 shrink-0" />
            <div className="flex-1 min-w-0 text-sm text-amber-900">
              <b>{pendingCount > 0 ? `올린 수정본에 아직 ITAM에 반영하지 않은 값이 ${pendingCount}건 있습니다.` : '아직 비교하지 못한 수정본이 있습니다.'}</b>
              <span className="block text-xs text-amber-800/90 mt-0.5">
                아래 구매 사양은 수정본 내용과 다릅니다{pendingRev[0]?.changes?.length ? ` (${pendingRev[0].changes.slice(0, 3).map(x => `${x.target} ${x.label}`).join(', ')}${pendingCount > 3 ? ' 등' : ''})` : ''}.
                이대로 'PPT·엑셀 만들기'를 누르면 지금 ITAM 값으로 다시 만들어집니다.
              </span>
            </div>
            <button onClick={() => setRevision({ output: { id: pendingRev[0].output_id, version: pendingRev[0].version }, report: null })}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-amber-400 bg-white text-amber-800 text-sm font-medium hover:bg-amber-100 shrink-0">
              <GitCompare size={14} /> 바뀐 값 보기·반영
            </button>
          </div>
        )}
        <ReviewQuoteStatus q={c.quote} onOpen={formMode && c.item_count ? () => setQuotes(true) : null} />
        {formMode ? (
          <SpecEditor key={specKey} ref={editorRef} c={c} showToast={showToast} onCaseChanged={onChanged} initialWarnings={initialWarnings} />
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            <FileSpreadsheet size={20} className={c.has_source ? 'text-emerald-600' : 'text-slate-300'} />
            <div className="min-w-0 flex-1">
              <div className="text-sm font-medium text-slate-800 truncate">{c.source_name || '아직 올리지 않았습니다.'}</div>
              {c.source_uploaded_at && <div className="text-xs text-slate-400">{fmtDateTime(c.source_uploaded_at)}</div>}
            </div>
            {c.has_source && <a download href={`${API_BASE_URL}/api/reviews/${c.id}/source/`} className={btnGhost}><Download size={14} /> 내려받기</a>}
            <FileButton accept=".xlsm,.xlsx" onPick={uploadExcel} disabled={!!busy} className={btnGhost}>
              {busy === 'upload' ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />} {c.has_source ? '다시 올리기' : '올리기'}
            </FileButton>
          </div>
        )}
        {c.source_ppt_name && (
          <div className="mt-5 p-3 rounded-lg bg-orange-50 border border-orange-100 flex items-start gap-3">
            <Presentation size={18} className="text-orange-500 shrink-0 mt-0.5" />
            <div className="min-w-0 flex-1">
              <div className="text-sm font-medium text-slate-800 truncate">기준 PPT (다음 만들기에 이어 씀): {c.source_ppt_name}</div>
              <div className="text-xs text-slate-500">다음 'PPT·엑셀 만들기'는 이 파일을 그대로 이어 받아, ITAMS가 만드는 표와 구성도만 새 값으로 바꿉니다. 사람이 고친 다른 쪽·단가·금액은 그대로 남습니다. 고친 파일이 또 생기면 '만든 자료'의 '수정본 올리기'로 기준을 바꿔 주세요.</div>
            </div>
            <button onClick={dropPpt} disabled={!!busy} className="text-xs text-slate-400 hover:text-slate-600 underline shrink-0"
              title="이 파일을 이어 쓰지 않고 템플릿으로 처음부터 새로 만듭니다">기준 해제 (템플릿으로 새로)</button>
          </div>
        )}
        {c.base_excel_name && (
          <div className="mt-3 p-3 rounded-lg bg-emerald-50 border border-emerald-100 flex items-start gap-3">
            <FileSpreadsheet size={18} className="text-emerald-600 shrink-0 mt-0.5" />
            <div className="min-w-0 flex-1">
              <div className="text-sm font-medium text-slate-800 truncate">기준 엑셀 (다음 만들기에 이어 씀): {c.base_excel_name}</div>
              <div className="text-xs text-slate-500">다음 배포용 엑셀은 이 파일을 이어 받아, ITAMS 시트(구매 사양·SW-수량산정·리소스 산정)만 새 값으로 바꿉니다. 사람이 더한 시트와 리소스 산정 아래 표(디스크·스토리지·DB)의 노란 칸 값은 그대로 남습니다.</div>
            </div>
            <a download href={`${API_BASE_URL}/api/reviews/${c.id}/base-excel/`} className="text-xs text-slate-400 hover:text-slate-600 underline shrink-0">내려받기</a>
            <button onClick={dropBaseExcel} disabled={!!busy} className="text-xs text-slate-400 hover:text-slate-600 underline shrink-0"
              title="이 파일을 이어 쓰지 않고 배포용 엑셀을 처음부터 새로 만듭니다">기준 해제 (처음부터 새로)</button>
          </div>
        )}
        <div className="mt-5 pt-5 border-t border-slate-100 flex items-center justify-between gap-3">
          <p className="text-xs text-slate-500">
            {formMode
              ? (!c.item_count ? '구매 사양을 입력하고 저장해 주세요.' : !hasTemplate ? '위에서 PPT 템플릿을 먼저 올려 주세요.'
                : '화면에서 입력한 구매 사양으로 PPT와 배포용 엑셀을 만듭니다. 저장하지 않은 변경은 먼저 저장합니다.')
              : (!c.has_source ? '구매 사양 엑셀을 먼저 올려 주세요.' : !hasTemplate ? '위에서 PPT 템플릿을 먼저 올려 주세요.'
                : 'PC용 InvestPPT와 같은 방식으로 PPT와 배포용 엑셀(매크로 제거)을 만듭니다.')}
          </p>
          <div className="flex items-center gap-2 shrink-0">
          <button onClick={() => setQuotes(true)} disabled={!!busy || !formMode || !c.item_count}
            title={formMode ? '업체 견적서를 올려 심의 기준(CIS 부품 + Mainboard)으로 나눠 비교하고 채택합니다 (PPT 비용 표 단가·금액에 반영)' : '화면에서 입력한 구매 사양에서만 쓸 수 있습니다'}
            className={`${btn} px-4 py-2.5 bg-white border-slate-300 text-slate-700 hover:bg-slate-50 text-base font-bold`}>
            <Receipt size={18} /> 견적
          </button>
          {/* 구성도 편집 + 미리 보기 한 버튼 (2026-12-15, 한 창으로 합친 뒤 버튼도 하나로) */}
          <button onClick={() => (formMode ? setDiagram(true) : setPreview(true))} disabled={!!busy || (formMode ? !c.item_count : (!c.has_source || !hasTemplate))}
            title={formMode ? 'DBMS 구성·SW/HW 아키텍처·리소스 산정·랙 실장도·PPT 문구를 쪽마다 고칩니다. 실제 PPT는 안에서 \'전체 문서 검토\''
              : '만든 자료에 남기지 않고 올린 엑셀로 PPT 슬라이드·엑셀을 봅니다'}
            className={`${btn} px-4 py-2.5 bg-white border-violet-300 text-violet-700 hover:bg-violet-50 text-base font-bold`}>
            <Eye size={18} /> {formMode ? '구성도 편집' : '전체 문서 검토'}
          </button>
          <button onClick={() => generate()} disabled={!!busy || !hasTemplate || (formMode ? false : !c.has_source)}
            className={`${btn} px-5 py-2.5 bg-violet-600 border-violet-600 text-white hover:bg-violet-700 text-base font-bold shrink-0`}>
            {busy === 'generate' ? <Loader2 size={18} className="animate-spin" /> : <Presentation size={18} />} PPT·엑셀 만들기
          </button>
          </div>
        </div>
        {copying && <CopyCase c={c} v={copying} setV={setCopying} showToast={showToast} onDone={(n) => { setCopying(null); onCopied?.(n); }} />}
        {(preview || diagram) && (   // 구성도 편집 + 미리 보기 한 창 (2026-12-15). 엑셀을 올린 심의건은 미리 보기만
          <DiagramEditor c={c} beforeLoad={beforePreview} onClose={preview ? closePreview : closeDiagram} showToast={showToast}
            editable={formMode && !!c.item_count} />
        )}
        {quotes && <QuoteEditor c={c} beforeLoad={beforePreview} onClose={closeQuotes} showToast={showToast} />}
        {missingGen && <MissingConfirm rows={missingGen} onClose={() => setMissingGen(null)} onProceed={() => generate(false, true)}
          onOpenQuotes={() => { setMissingGen(null); setQuotes(true); }} />}
        {pendingGen && <GenerateConfirm pending={pendingGen} onClose={() => setPendingGen(null)} onProceed={() => generate(true)}
          onOpenDiff={(p) => { setPendingGen(null); setRevision({ output: { id: p.output_id, version: p.version }, report: null }); }} />}
        {revision && <RevisionDiff caseId={c.id} output={revision.output} initialReport={revision.report} onClose={closeRevision}
          onApplied={afterApply} showToast={showToast} beforeApply={beforePreview} check={revision.check} />}
      </div>

      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm">
        <div className="px-6 py-4 border-b border-slate-100 flex flex-wrap items-center justify-between gap-3">
          <div className="text-sm font-bold text-slate-700">만든 자료 ({c.outputs?.length || 0})</div>
          <div className="flex items-center gap-2">
            <span className="text-xs text-slate-400 hidden md:inline">내려받은 PPT·배포용 엑셀을 고쳤으면 함께 골라 →</span>
            <FileButton accept=".pptx,.xlsx" multiple onPick={(fs) => uploadRevision(fs)} disabled={!!busy}
              className={`${btn} bg-amber-50 border-amber-300 text-amber-800 hover:bg-amber-100`}>
              {busy === 'revision' ? <Loader2 size={14} className="animate-spin" /> : <FileUp size={14} />} 수정본 올리기
            </FileButton>
          </div>
        </div>
        {(c.outputs || []).length === 0 ? <div className="p-6 text-center text-sm text-slate-400">아직 만든 자료가 없습니다.</div>
          : c.outputs.map(o => (
            <div key={o.id} className="px-6 py-3 border-b border-slate-50">
              <div className="flex flex-wrap items-center gap-2">
                {o.ok ? <CheckCircle size={16} className="text-emerald-500" /> : <AlertTriangle size={16} className="text-amber-500" />}
                {(o.file_version || o.version) && <span className="text-xs font-bold text-violet-700 bg-violet-50 border border-violet-200 rounded px-1.5 py-0.5"
                  title={o.file_version ? `파일 이름의 버전 (ITAM 원본 v${o.version || '?'}에서 이어 고친 파일)` : undefined}>v{o.file_version || o.version}</span>}
                {o.kind === 'edit' && <span className="text-xs font-bold text-amber-800 bg-amber-50 border border-amber-300 rounded px-1.5 py-0.5"
                  title={o.file_version
                    ? `직접 고친 v${o.file_version} 문서 (원본 v${o.version || '?'}에서 이어짐)${o.edit_no > 1 ? ` · 같은 버전 ${o.edit_no}번째` : ''}`
                    : `${o.version ? `v${o.version}을 고친 ` : ''}${o.edit_no || 1}번째 수정본 (다음 'PPT·엑셀 만들기'가 새 버전)`}>
                  {o.file_version ? (o.edit_no > 1 ? `수정본 ${o.edit_no}` : '수정본') : o.version ? `수정 ${o.edit_no || 1}` : '수정본'}</span>}
                {o.file_version && o.version && <span className="text-xs text-slate-400">원본 v{o.version}</span>}
                {o.kind === 'edit' && c.outputs[0]?.id === o.id && c.next_version && (
                  <span className="text-xs text-slate-400">→ 다음 만들기 v{c.next_version}</span>)}
                <span className="text-sm text-slate-700">{fmtDateTime(o.created_at)}</span>
                <span className="text-xs text-slate-400">{o.created_by}</span>
                <div className="ml-auto flex gap-2">
                  {o.pptx_name && <a download href={`${API_BASE_URL}/api/reviews/outputs/${o.id}/pptx/`} className={btnGhost} title={o.pptx_name}><Presentation size={14} className="text-orange-500" /> PPT</a>}
                  {o.xlsx_name && <a download href={`${API_BASE_URL}/api/reviews/outputs/${o.id}/xlsx/`} className={btnGhost} title={o.xlsx_name}><FileSpreadsheet size={14} className="text-emerald-600" /> 배포용 엑셀</a>}
                  {o.kind === 'edit' && <button onClick={() => setRevision({ output: o, report: null })} className={btnGhost}
                    title="원본과 비교해 사람이 바꾼 값을 보고, 골라서 ITAM에 반영합니다"><GitCompare size={14} className="text-amber-600" /> 바뀐 값</button>}
                  <button onClick={() => setOpenLog(openLog === o.id ? null : o.id)} className={btnGhost}>
                    실행 기록 {openLog === o.id ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                  </button>
                  <button onClick={() => removeOutput(o)} className="p-2 rounded-lg text-slate-400 hover:text-red-600 hover:bg-red-50" title="이 자료 지우기 (PPT·배포용 엑셀·실행 기록)" aria-label="만든 자료 지우기"><Trash2 size={14} /></button>
                </div>
              </div>
              {openLog === o.id && <pre className="mt-3 p-3 bg-slate-900 text-slate-200 text-xs rounded-lg whitespace-pre-wrap max-h-64 overflow-y-auto">{o.log || '(기록 없음)'}</pre>}
            </div>
          ))}
      </div>
    </div>
  );
}

// 심의건 복사 (2026-12-09): PPT를 다시 올리지 않고 이전 심의건으로 다음 심의를 시작 (NIC·HBA·구성도 편집값까지 그대로)
function CopyCase({ c, v, setV, showToast, onDone }) {
  const [busy, setBusy] = useState(false);
  const go = async (e) => {
    e.preventDefault();
    setBusy(true);
    try {
      onDone(await apiJson(`/api/reviews/${c.id}/copy/`, jsonBody('POST', v)));
    } catch (err) { showToast(err.message, 'error'); } finally { setBusy(false); }
  };
  return (
    <div className="fixed inset-0 z-[90] bg-slate-900/40 flex items-center justify-center p-4" role="dialog" aria-modal="true" aria-label="심의건 복사">
      <form onSubmit={go} className="bg-white rounded-2xl shadow-2xl w-full max-w-md p-6 space-y-4">
        <div className="text-lg font-bold text-slate-800">심의건 복사</div>
        <p className="text-sm text-slate-500">'{c.title}'의 구매 사양 {c.item_count}줄, 과제, 구성도 편집값(랙 실장도·리소스 산정·HW·SW 아키텍처)을 새 심의건으로 옮깁니다. 만든 자료와 올린 파일은 옮기지 않습니다.</p>
        <label className="block text-sm text-slate-600">새 업무명
          <input autoFocus value={v.title} onChange={e => setV({ ...v, title: e.target.value })} maxLength={200} required
            className="mt-1 w-full border border-slate-300 rounded-lg px-3 py-2 text-base" /></label>
        <label className="flex items-start gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={v.as_existing} onChange={e => setV({ ...v, as_existing: e.target.checked })} className="mt-1 w-4 h-4 accent-violet-600" />
          <span>이전 심의에서 산 장비·라이선스를 모두 <b>기존</b>으로 바꾸기<br /><span className="text-xs text-slate-500">다음 심의에서는 이미 보유한 장비입니다. 새로 살 장비는 줄을 추가하거나 '신규'로 바꾸세요.</span></span>
        </label>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={() => setV(null)} className="px-4 py-2 rounded-lg border border-slate-300 text-slate-600 text-sm">취소</button>
          <button disabled={busy || !v.title.trim()} className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-violet-600 text-white text-sm font-bold disabled:opacity-50">
            {busy ? <Loader2 size={14} className="animate-spin" /> : <CopyPlus size={14} />} 복사해서 만들기</button>
        </div>
      </form>
    </div>
  );
}

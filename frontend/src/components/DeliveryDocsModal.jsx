import { useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { X, FileText, Download, ExternalLink, Trash2, Plus, Loader2, Upload, FileSpreadsheet, Image as ImageIcon } from 'lucide-react';
import { apiJson, apiFetch, API_BASE_URL } from '../api/client';

/*
 * 랙 화면 › 납품확인서 (2026-12-28 강민수, 시안 1: 화면 위에 크게 뜨는 창)
 *  왼쪽: 이 랙 장비와 연결된 프로젝트의 납품확인서 + 첨부한 파일 / 아래 「＋ 납품확인서 첨부」
 *  오른쪽: 고른 파일을 창 안에서 보기 (엑셀은 서버에서 PDF 로 바꿔서)
 *  첨부: 프로젝트를 고르면 그 프로젝트 장비가 있는 다른 랙에서도 보이고, 고르지 않으면 이 랙에서만 보인다.
 *  GET·POST /api/racks/<id>/delivery-docs/, 보기 /api/receiving/files/<doc|att>/<id>/, 지우기(관리자 확인) /api/receiving/attachments/<id>/
 */
const MAX_MB = 30;
const fileUrl = (f, download) => `${API_BASE_URL}/api/receiving/files/${f.kind}/${f.id}/${download ? '?download=1' : ''}`;
const iconOf = (ext) => (['.xlsx', '.xlsm', '.xls'].includes(ext) ? FileSpreadsheet : ['.png', '.jpg', '.jpeg'].includes(ext) ? ImageIcon : FileText);

function AttachForm({ rack, linked, onDone, onCancel, showToast }) {
  const [file, setFile] = useState(null);
  const [code, setCode] = useState(linked[0]?.project_code || '');
  const [note, setNote] = useState('');
  const [all, setAll] = useState(null);      // 다른 프로젝트 고르기용 전체 목록
  const [busy, setBusy] = useState(false);
  const linkedCodes = new Set(linked.map((p) => p.project_code));
  useEffect(() => {
    apiJson('/api/receiving/projects/').then((r) => setAll(r.projects || [])).catch(() => setAll([]));
  }, []);
  const send = () => {
    if (!file) return;
    if (file.size > MAX_MB * 1024 * 1024) { showToast(`파일이 너무 큽니다. (최대 ${MAX_MB}MB)`, 'error'); return; }
    const fd = new FormData();
    fd.append('file', file);
    fd.append('project_code', code);
    fd.append('note', note);
    setBusy(true);
    apiJson(`/api/racks/${rack.id}/delivery-docs/`, { method: 'POST', body: fd })
      .then((r) => { showToast('납품확인서를 첨부했습니다.'); onDone(r); })
      .catch((e) => showToast(e.message, 'error'))
      .finally(() => setBusy(false));
  };
  return (
    <div className="mt-2 rounded-xl border border-blue-200 bg-blue-50/50 p-3 space-y-2 text-xs">
      <div className="font-bold text-blue-800">납품확인서 첨부</div>
      <input type="file" aria-label="첨부할 파일" accept=".pdf,.xlsx,.xlsm,.xls,.png,.jpg,.jpeg" onChange={(e) => setFile(e.target.files?.[0] || null)} className="w-full text-xs" />
      <label className="block">
        <span className="text-slate-600 font-semibold">프로젝트</span>
        <select aria-label="첨부할 프로젝트" value={code} onChange={(e) => setCode(e.target.value)} className="mt-0.5 w-full border border-slate-300 rounded-lg px-2 py-1.5 bg-white">
          {linked.length > 0 && (
            <optgroup label="이 랙 장비와 연결된 프로젝트">
              {linked.map((p) => <option key={p.project_code} value={p.project_code}>{p.project_code} {p.name}</option>)}
            </optgroup>
          )}
          <option value="">프로젝트 없이 이 랙에만</option>
          {all?.some((p) => !linkedCodes.has(p.project_code)) && (
            <optgroup label="다른 프로젝트">
              {all.filter((p) => !linkedCodes.has(p.project_code)).map((p) => <option key={p.project_code} value={p.project_code}>{p.project_code} {p.name}</option>)}
            </optgroup>
          )}
        </select>
      </label>
      <input aria-label="메모" value={note} onChange={(e) => setNote(e.target.value)} maxLength={200} placeholder="메모 (예: 고객 서명본)" className="w-full border border-slate-300 rounded-lg px-2 py-1.5 bg-white" />
      <p className="text-[11px] text-slate-500 leading-relaxed">{code ? '이 프로젝트 장비가 있는 다른 랙에서도 함께 보입니다.' : '이 랙에서만 보입니다.'} PDF·엑셀·그림, 최대 {MAX_MB}MB</p>
      <div className="flex justify-end gap-1.5">
        <button onClick={onCancel} disabled={busy} className="px-2.5 py-1.5 rounded-lg border border-slate-300 bg-white text-slate-600">취소</button>
        <button onClick={send} disabled={busy || !file} className="px-2.5 py-1.5 rounded-lg bg-blue-600 text-white font-bold disabled:bg-slate-300 inline-flex items-center gap-1">
          {busy ? <Loader2 size={12} className="animate-spin" /> : <Upload size={12} />} 첨부
        </button>
      </div>
    </div>
  );
}

export default function DeliveryDocsModal({ rack, onClose, showToast, askDelete }) {
  const [data, setData] = useState(null);
  const [selKey, setSelKey] = useState(null);
  const [adding, setAdding] = useState(false);
  const [view, setView] = useState({ key: null, url: '', error: '' });   // 고른 파일을 받아 만든 blob 주소
  const closeRef = useRef(null);

  const load = useCallback((pick) => apiJson(`/api/racks/${rack.id}/delivery-docs/`)
    .then((r) => { setData(r); setSelKey((k) => pick || (r.files.some((f) => f.key === k) ? k : r.files[0]?.key || null)); })
    .catch((e) => { showToast(e.message, 'error'); setData({ projects: [], files: [] }); }), [rack.id, showToast]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    closeRef.current?.focus();
    const onEsc = (e) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onEsc);
    return () => window.removeEventListener('keydown', onEsc);
  }, [onClose]);

  const files = data?.files || [];
  const sel = files.find((f) => f.key === selKey) || null;
  // 파일을 받아 blob 주소로 띄운다 (Django 가 iframe 으로 서버 주소를 직접 띄우는 걸 막아서 · 심의 미리 보기와 같은 방식)
  useEffect(() => {
    if (!sel) return undefined;
    let live = true, url = '';
    apiFetch(`/api/receiving/files/${sel.kind}/${sel.id}/`).then(async (res) => {
      if (!res.ok) {
        let msg = `서버 오류 (${res.status})`;
        try { msg = (await res.json()).error || msg; } catch { /* 본문 없음 */ }
        throw new Error(msg);
      }
      const blob = await res.blob();
      url = URL.createObjectURL(blob);
      if (live) setView({ key: sel.key, url, error: '' }); else URL.revokeObjectURL(url);
    }).catch((e) => live && setView({ key: sel.key, url: '', error: e.message }));
    return () => { live = false; if (url) URL.revokeObjectURL(url); };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sel?.key]);
  const shown = sel && view.key === sel.key ? view : { url: '', error: '' };   // 다른 파일을 고르면 받을 때까지 '여는 중'
  const byProject = [];
  for (const f of files) {
    const k = f.project_code || '';
    let g = byProject.find((x) => x.code === k);
    if (!g) { g = { code: k, name: f.project_name, items: [] }; byProject.push(g); }
    g.items.push(f);
  }
  const remove = () => askDelete({
    title: '첨부한 납품확인서 삭제', target: sel.file_name, url: `/api/receiving/attachments/${sel.id}/`,
    warnings: sel.project_code ? [`${sel.project_code} 프로젝트 장비가 있는 다른 랙에서도 사라집니다.`] : [],
    onDone: (r) => { showToast(r.message); setSelKey(null); load(); },
  });

  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-center justify-center p-2 sm:p-5">
      <div className="absolute inset-0 bg-slate-900/50 backdrop-blur-[2px]" onClick={onClose} />
      <div role="dialog" aria-modal="true" aria-label="납품확인서" className="relative w-full max-w-[1500px] h-[min(980px,96vh)] bg-white rounded-2xl shadow-2xl flex flex-col overflow-hidden">
        <div className="px-5 py-3 border-b border-slate-200 flex items-center gap-3">
          <FileText className="text-red-600" size={20} />
          <h2 className="text-base font-bold text-slate-900">납품확인서 · {rack.name}</h2>
          {sel?.project_code && <span className="text-xs font-bold px-2 py-0.5 rounded-md bg-blue-50 text-blue-700 border border-blue-200">{sel.project_code} {sel.project_name}</span>}
          <div className="ml-auto flex items-center gap-2">
            {sel && <>
              <a href={fileUrl(sel, true)} className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-bold text-slate-700 hover:bg-slate-50 inline-flex items-center gap-1"><Download size={13} /> 내려받기</a>
              <a href={fileUrl(sel)} target="_blank" rel="noreferrer" className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-bold text-slate-700 hover:bg-slate-50 inline-flex items-center gap-1"><ExternalLink size={13} /> 새 탭</a>
              {sel.deletable && <button onClick={remove} className="px-3 py-1.5 rounded-lg border border-red-200 text-xs font-bold text-red-600 hover:bg-red-50 inline-flex items-center gap-1"><Trash2 size={13} /> 첨부 삭제</button>}
            </>}
            <button ref={closeRef} onClick={onClose} className="p-2 rounded-xl text-slate-400 hover:text-slate-800 hover:bg-slate-100" aria-label="닫기"><X size={20} /></button>
          </div>
        </div>
        <div className="flex-1 min-h-0 flex">
          <aside className="w-72 shrink-0 border-r border-slate-200 p-3 overflow-y-auto" aria-label="납품확인서 목록">
            {!data ? <p className="text-sm text-slate-400 p-2 inline-flex items-center gap-1"><Loader2 size={14} className="animate-spin" /> 찾는 중…</p> : <>
              <div className="text-[11px] font-bold text-slate-500 px-1 mb-1">
                {data.projects.length ? `이 랙 장비와 연결된 프로젝트 ${data.projects.length}개` : '이 랙 장비와 연결된 프로젝트가 없습니다'}
              </div>
              {data.projects.filter((p) => !byProject.some((g) => g.code === p.project_code)).map((p) => (
                <div key={p.project_code} className="px-2 py-1.5 text-xs text-slate-500"><b className="text-slate-700">{p.project_code}</b> {p.name}<br /><span className="text-[11px]">장비 {p.units_in_rack}대 · 아직 납품확인서 파일 없음</span></div>
              ))}
              {byProject.map((g) => (
                <div key={g.code || '-'} className="mb-1.5">
                  <div className="px-1.5 pt-1.5 pb-0.5 text-[11px] font-semibold text-slate-600">{g.code ? <><b>{g.code}</b> {g.name}</> : '프로젝트 없이 이 랙에 첨부'}</div>
                  {g.items.map((f) => {
                    const Icon = iconOf(f.ext);
                    const on = f.key === selKey;
                    return (
                      <button key={f.key} onClick={() => setSelKey(f.key)} aria-pressed={on}
                        className={`w-full text-left flex items-start gap-2 px-2 py-2 rounded-lg text-xs ${on ? 'bg-blue-50 ring-1 ring-blue-300' : 'hover:bg-slate-50'}`}>
                        <Icon size={15} className={`mt-0.5 shrink-0 ${on ? 'text-blue-600' : 'text-slate-400'}`} />
                        <span className="min-w-0">
                          <span className="block font-semibold text-slate-800 truncate">{f.title}</span>
                          <span className="block text-[11px] text-slate-500 truncate" title={f.file_name}>{f.file_name}</span>
                          <span className="block text-[10.5px] text-slate-400">{f.date} · {f.source}{['.xlsx', '.xlsm', '.xls'].includes(f.ext) ? ' · 엑셀 → PDF로 보기' : ''}</span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              ))}
              <div className="border-t border-dashed border-slate-300 my-2" />
              {adding ? (
                <AttachForm rack={rack} linked={data.projects} showToast={showToast} onCancel={() => setAdding(false)}
                  onDone={(r) => { setAdding(false); setData(r); setSelKey(r.added); }} />
              ) : (
                <button onClick={() => setAdding(true)} className="w-full text-left px-2 py-2 rounded-lg text-xs font-bold text-blue-700 hover:bg-blue-50 inline-flex items-center gap-1"><Plus size={14} /> 납품확인서 첨부</button>
              )}
            </>}
          </aside>
          <section className="flex-1 min-w-0 bg-slate-600 relative" aria-label="납품확인서 보기">
            {sel ? (
              shown.error ? (
                <div className="h-full flex flex-col items-center justify-center text-white text-sm text-center px-8 gap-2">
                  <FileText size={40} className="opacity-40" /> {shown.error}
                  <a href={fileUrl(sel, true)} className="mt-1 px-3 py-1.5 rounded-lg bg-white text-slate-700 text-xs font-bold inline-flex items-center gap-1"><Download size={13} /> 원본 내려받기</a>
                </div>
              ) : !shown.url ? (
                <div className="h-full flex items-center justify-center text-white/80 text-sm gap-2"><Loader2 className="animate-spin" size={18} /> 여는 중… {['.xlsx', '.xlsm', '.xls'].includes(sel.ext) && '(엑셀은 PDF로 바꾸는 데 몇 초 걸립니다)'}</div>
              ) : ['.png', '.jpg', '.jpeg'].includes(sel.ext) ? (
                <div className="h-full overflow-auto p-6 flex justify-center"><img src={shown.url} alt={sel.file_name} className="max-w-full h-auto bg-white shadow-lg" /></div>
              ) : (
                <iframe key={shown.url} title={`${sel.file_name} 보기`} src={`${shown.url}#view=FitH`} className="w-full h-full border-0 bg-slate-600" />
              )
            ) : (
              <div className="h-full flex flex-col items-center justify-center text-white/80 text-sm text-center px-8">
                <FileText size={44} className="mb-3 opacity-40" />
                {data && !files.length ? <>아직 볼 수 있는 납품확인서가 없습니다.<br />왼쪽 아래 「＋ 납품확인서 첨부」로 올려 주세요.</> : '왼쪽에서 납품확인서를 고르세요.'}
              </div>
            )}
          </section>
        </div>
      </div>
    </div>,
    document.body,
  );
}

import { useCallback, useEffect, useState } from 'react';
import {
  Plus, Loader2, X, Download, Trash2, AlertTriangle, Lock, ArrowLeft, CheckCircle2, CircleAlert, Server, Database,
  ScanLine, Send,
} from 'lucide-react';
import { apiJson, apiFetch, jsonBody } from '../api/client';
import { PjtPicker } from './Receiving';
import { btnGhost, input, fmtDate } from './receivingUi';
import MenuIcon from './MenuIcon';
import DeleteConfirmModal from './DeleteConfirmModal';
import { readFacePref, useFaceUrls, writeFacePref } from './rackFaces';

/*
 * 설계 › 셋업 문서 (2026-12-16 강재규 요청, 시안 https://claude.ai/artifact/2npTYU2hvUHX2vBZYx4SXh)
 *  - 심의 기반: 완료된 ADB 심의의 구매 사양·리소스 산정(VM)으로 장비 줄을 만든다 (묶음 hostname A/S·01~03은 대별로 펼침)
 *  - 심의 없음(기타 사이트): 대수만 넣거나 이전 셋업 문서를 복사
 *  - (12/16 수정) 넘기면 심의 기반·심의 없음 모두 → 유지보수 › 사내 입고 (발주를 거치지 않음)
 *  - (12/16 수정) 템플릿은 하나(테일러 Setup 문서 · DM 양식). 제품은 심의에서 추측해 IP 대역 확인에만 씀
 *  - (12/16 수정) 장비 줄 더하기·지우기·문서 지우기 = 관리자 아이디·비밀번호 확인 (추가 구매 막기). VM 줄은 자유
 *  - (12/16 수정) 볼륨은 한 줄에 하나 (볼륨 편집 창: Linux 마운트 경로 / Windows 드라이브), 같은 스토리지는 같은 바탕색
 *  - PJT 코드: 회사 발급 전사 코드만 (기준정보). 없으면 경고를 띄운 채 다음 단계로 넘길 수 있고, 목록 'PJT 코드 없음'으로 계속 확인
 *  - 장비 줄 키: 입고 전 PJT코드+HOSTNAME → 넘길 때 hostname 잠금 → 입고 때 S/N을 채우면 S/N이 키 (줄 id 그대로)
 *  - 칸은 테일러 Setup 문서 템플릿 (방화벽 포트 제외). MGMT·Private IP는 제품 대역 밖이면 경고만
 *  - 색: 회색 바탕 = 심의 값 그대로, 노랑 바탕 = 심의와 다르게 고침, 주황 테두리 = 제품 대역 밖
 */

const ACCENT = '#1F57D6';
const btnBlue = 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-semibold border transition-colors disabled:opacity-50 disabled:cursor-not-allowed text-white';
const label = 'block text-xs font-semibold text-slate-600 mb-1';
const STATUS_CLS = { DRAFT: 'text-blue-700', HANDED: 'text-violet-700', RECEIVING: 'text-cyan-700', DONE: 'text-emerald-700' };
const KIND_ICON = { server: Server, storage: Database };
const NEXT_LABEL = { po: '설계 › 발주', intake: '유지보수 › 사내 입고' };
const FIELD_LABEL = { hostname: 'Hostname', core: 'Core', mem: 'MEM', os: 'OS', usable: 'Usable 용량', used_by: '사용 제품' };
// 같은 스토리지 색 (setupdocs/services.py STORAGE_COLORS와 같은 순서 — 엑셀도 같은 색)
const SG_BG = ['#DBEAFE', '#DCFCE7', '#FEF3C7', '#FCE7F3', '#EDE9FE', '#CFFAFE'];
const SG_BD = ['#60A5FA', '#4ADE80', '#F59E0B', '#F472B6', '#A78BFA', '#22D3EE'];
const isWin = (os) => /win/i.test(os || '');

/* 볼륨 글 ↔ 줄 목록. 저장은 한 줄에 '경로 : 크기' (예전 '·'·',' 구분도 읽음) */
function parseVolumes(text) {
  return (text || '').split(/\n|\s*[·,]\s*/).map((x) => x.trim()).filter(Boolean).map((x) => {
    const i = x.indexOf(' : ');
    if (i >= 0) return { path: x.slice(0, i).trim(), size: x.slice(i + 3).trim() };
    const m = /^([A-Za-z]:)\s*(.*)$/.exec(x) || /^(\S+)\s*:\s*(.*)$/.exec(x) || /^(\S+)\s+(.*)$/.exec(x);
    return m ? { path: m[1], size: m[2] } : { path: x, size: '' };
  });
}
// Windows 드라이브(C:)는 'C: 100GB', Linux 경로는 '/home : 100GB'
const joinVolumes = (rows) => rows.filter((r) => r.path.trim() || r.size.trim())
  .map((r) => (/^[A-Za-z]:$/.test(r.path.trim()) ? `${r.path.trim()} ${r.size.trim()}` : `${r.path.trim()} : ${r.size.trim()}`).trim()).join('\n');
const COUNT_KINDS = [['server', '서버'], ['storage', '스토리지'], ['san', 'SAN 스위치'], ['switch', '스위치'], ['kvm', 'KVM']];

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

function SourceBadge({ doc }) {
  return doc.source === 'review'
    ? <span className="text-xs font-semibold text-green-700 bg-green-50 rounded px-1.5 py-0.5">심의 기반</span>
    : <span className="text-xs font-semibold text-orange-700 bg-orange-50 rounded px-1.5 py-0.5">심의 없음</span>;
}

function PjtCell({ doc }) {
  return doc.pjt_code
    ? <span className="font-mono font-semibold">{doc.pjt_code}</span>
    : <span className="inline-flex items-center gap-1 font-bold text-orange-700"><AlertTriangle size={13} /> PJT 코드 없음</span>;
}

/* ---------------- 새 셋업 문서 ---------------- */
function NewDoc({ onClose, onCreated, showToast }) {
  const [src, setSrc] = useState(null);
  const [f, setF] = useState({ source: 'review', case: '', review_project: '', product: '', title: '', site: '', kind: '', copy_from: '', counts: { server: 1 } });
  const [pjt, setPjt] = useState(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { apiJson('/api/setup-docs/sources/').then(setSrc).catch((e) => showToast(e.message, 'error')); }, [showToast]);
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }));
  const cs = src?.cases.find((c) => String(c.id) === String(f.case));
  const pickCase = (id) => {
    const c = src.cases.find((x) => String(x.id) === String(id));
    setF((x) => ({ ...x, case: id, review_project: '', product: c?.template || '' }));
    if (c?.pjt_codes?.length === 1) setPjt({ code: c.pjt_codes[0] });   // 심의건에 코드가 하나면 바로 채움
  };
  const submit = async () => {
    setBusy(true);
    try {
      const payload = { ...f, pjt_code: pjt?.code || '' };
      const r = await apiJson('/api/setup-docs/', jsonBody('POST', payload));
      showToast(r.doc.pjt_missing ? '셋업 문서를 만들었습니다. PJT 코드가 없어 경고가 표시됩니다.' : '셋업 문서를 만들었습니다.');
      onCreated(r.doc);
    } catch (e) { showToast(e.message, 'error'); } finally { setBusy(false); }
  };
  const card = (on) => `text-left rounded-xl p-3 border ${on ? 'border-2 border-blue-600 bg-blue-50/50' : 'border-slate-200 bg-white hover:bg-slate-50'}`;
  return (
    <Modal title="새 셋업 문서" onClose={onClose} wide>
      {!src ? <Loader2 className="animate-spin text-slate-400" /> : (
        <div className="space-y-5">
          <section>
            <p className="text-sm font-bold text-slate-800 mb-2"><span style={{ color: ACCENT }}>1</span> 시작 방법</p>
            <div className="grid grid-cols-2 gap-3">
              <button type="button" className={card(f.source === 'review')} onClick={() => set('source', 'review')}>
                <b className="text-sm">심의에서 가져오기</b>
                <p className="text-xs text-slate-500 mt-1">완료된 ADB 심의의 구매 사양·리소스 산정(VM)으로 채웁니다. 묶음 hostname(A/S·01~03)은 대별로 펼칩니다. 넘기면 → 사내 입고</p>
              </button>
              <button type="button" className={card(f.source === 'none')} onClick={() => set('source', 'none')}>
                <b className="text-sm">심의 없이 만들기 · 기타 사이트</b>
                <p className="text-xs text-slate-500 mt-1">고객 직접 구매·DEMO·교체 등. 넘기면 → 사내 입고 (발주는 구매부서)</p>
              </button>
            </div>
            {f.source === 'review' ? (
              <div className="grid grid-cols-2 gap-3 mt-3">
                <div><label className={label}>심의건 (승인·완료)</label>
                  <select className={`${input} w-full`} value={f.case} onChange={(e) => pickCase(e.target.value)}>
                    <option value="">고르세요</option>
                    {src.cases.map((c) => <option key={c.id} value={c.id}>{c.title}{c.line ? ` · ${c.line}` : ''} ({c.status})</option>)}
                  </select>
                  {!src.cases.length && <p className="text-xs text-slate-500 mt-1">승인·완료된 심의건이 없습니다.</p>}
                </div>
                <div><label className={label}>과제 (심의에 과제가 2개 이상일 때)</label>
                  <select className={`${input} w-full`} value={f.review_project} onChange={(e) => set('review_project', e.target.value)} disabled={!cs?.projects.length}>
                    <option value="">{cs?.projects.length ? '심의건 전체' : '과제 1개 — 심의건 전체'}</option>
                    {cs?.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select>
                </div>
              </div>
            ) : (
              <div className="mt-3 space-y-3">
                <div className="grid grid-cols-3 gap-3">
                  <div className="col-span-2"><label className={label}>문서 이름</label><input className={`${input} w-full`} value={f.title} onChange={(e) => set('title', e.target.value)} placeholder="예: IRIS 15L 장비 교체" /></div>
                  <div><label className={label}>구분</label><input className={`${input} w-full`} value={f.kind} onChange={(e) => set('kind', e.target.value)} placeholder="교체 · DEMO · 증설" /></div>
                  <div><label className={label}>사이트</label><input className={`${input} w-full`} value={f.site} onChange={(e) => set('site', e.target.value)} placeholder="예: SEC 15L" /></div>
                  <div className="col-span-2"><label className={label}>시작값</label>
                    <select className={`${input} w-full`} value={f.copy_from} onChange={(e) => set('copy_from', e.target.value)}>
                      <option value="">빈 문서 (아래 대수만큼 장비 줄)</option>
                      {src.docs.map((d) => <option key={d.id} value={d.id}>이전 셋업 문서 복사: {d.title}</option>)}
                    </select>
                  </div>
                </div>
                {!f.copy_from && (
                  <div className="flex flex-wrap gap-3">
                    {COUNT_KINDS.map(([k, t]) => (
                      <label key={k} className="text-xs font-semibold text-slate-600">{t}
                        <input type="number" min="0" max="300" className={`${input} w-20 block mt-1`} value={f.counts[k] ?? 0}
                          onChange={(e) => setF((x) => ({ ...x, counts: { ...x.counts, [k]: e.target.value } }))} />
                      </label>
                    ))}
                  </div>
                )}
              </div>
            )}
          </section>
          <section>
            <p className="text-sm font-bold text-slate-800 mb-1"><span style={{ color: ACCENT }}>2</span> PJT 코드 (회사 발급 전사 코드만)</p>
            {cs?.pjt_codes?.length > 0 && !pjt && (
              <p className="text-xs text-slate-500">심의건에 등록된 코드: {cs.pjt_codes.map((c) => <button key={c} type="button" className="font-mono underline mr-2" onClick={() => setPjt({ code: c })}>{c}</button>)}</p>
            )}
            <PjtPicker value={pjt} onPick={setPjt} />
            {pjt ? (
              <p className="text-xs mt-1.5 flex items-center gap-2">
                <span className="inline-flex items-center gap-1 rounded-md bg-emerald-50 border border-emerald-300 px-2 py-0.5 text-emerald-800">
                  <CheckCircle2 size={12} /> 고른 코드 <b className="font-mono">{pjt.code}</b></span>
                <button type="button" className="text-slate-500 underline" onClick={() => setPjt(null)}>코드 빼기</button>
              </p>
            )
              : <p className="text-xs text-orange-700 mt-1 flex items-center gap-1"><AlertTriangle size={12} /> 아직 발급 전이면 비워 두세요. 'PJT 코드 없음' 경고를 띄운 채 다음 단계로 넘길 수 있고, 목록에서 계속 확인합니다.</p>}
          </section>
          <div className="flex items-center justify-between gap-3 bg-slate-900 text-slate-200 rounded-xl px-4 py-3">
            <p className="text-xs leading-5">양식: 테일러 Setup 문서 (DM 양식) · 장비 줄 키 = <b className="text-white">PJT코드 + HOSTNAME</b> (임시). 입고 때 S/N을 채우면 S/N이 키가 됩니다.<br />넘긴 뒤 다음 단계: <b className="text-white">{NEXT_LABEL.intake}</b></p>
            <button className="px-4 py-2 rounded-lg bg-white text-slate-900 text-sm font-bold disabled:opacity-50 shrink-0" disabled={busy || (f.source === 'review' ? !f.case : !f.title.trim())} onClick={submit}>
              {busy ? <Loader2 size={15} className="animate-spin" /> : '셋업 문서 만들기'}
            </button>
          </div>
        </div>
      )}
    </Modal>
  );
}

/* ---------------- 편집 칸 ---------------- */
// 칸 하나: 값이 바뀌면 blur 때 저장. review = 심의 값(있으면 같을 때 회색, 다르면 노랑), warn = 대역 밖
function Cell({ value, onSave, review, warn, readOnly, w = 'w-28', mono, placeholder, bg }) {
  const [v, setV] = useState(value || '');
  const [prev, setPrev] = useState(value);
  if (value !== prev) { setPrev(value); setV(value || ''); }   // 서버 값이 바뀌면 칸도 따라감
  const hasReview = review !== undefined && review !== null && review !== '';
  const changed = hasReview && (review || '') !== (v || '');
  const cls = warn ? 'border-2 border-orange-500 bg-white' : changed ? 'bg-amber-200 border border-amber-300 font-semibold'
    : hasReview ? 'bg-slate-200/70 border border-transparent' : 'border border-dashed border-amber-600/60 bg-amber-50/60';
  const style = bg && !warn && !changed ? { background: bg.bg, borderColor: bg.bd, borderStyle: 'solid' } : undefined;
  if (readOnly) return <span style={style} className={`block ${w} px-1.5 py-0.5 rounded text-xs ${mono ? 'font-mono' : ''} ${v ? '' : 'text-slate-400'}`}>{v || '–'}</span>;
  return (
    <input style={style} className={`${w} ${cls} rounded px-1.5 py-0.5 text-xs focus:outline-none focus:ring-2 focus:ring-blue-400 placeholder:text-slate-300 placeholder:italic ${mono ? 'font-mono' : ''}`}
      value={v} placeholder={placeholder} title={changed ? `심의 값: ${review}` : (warn || undefined)}
      onChange={(e) => setV(e.target.value)} onBlur={() => { if ((v || '') !== (value || '')) onSave(v); }}
      onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); if (e.key === 'Escape') { setV(value || ''); } }} />
  );
}

/* 볼륨 칸: 한 줄에 볼륨 하나로 보여 주고, 누르면 볼륨 편집 창 (12/16 수정 요청: 한 줄에 몰아 쓰면 읽기 어려움) */
function VolumeCell({ value, onSave, readOnly, os, bg, title, storage, isStorage }) {
  const [open, setOpen] = useState(false);
  const rows = parseVolumes(value);
  const style = bg ? { background: bg.bg, borderColor: bg.bd } : undefined;
  const hint = isWin(os) ? 'C: · D:' : '/ · /home';
  const box = (
    <span className="block min-w-[150px] max-w-[190px] text-left">
      {rows.length ? rows.map((r, i) => (
        <span key={i} className="flex justify-between gap-2 font-mono text-[11px] leading-[18px]"><span className="truncate">{r.path}</span><span className="text-slate-600 shrink-0">{r.size}</span></span>
      )) : <span className="text-[11px] text-slate-300 italic">{readOnly ? '–' : `+ 볼륨 (${isStorage ? (isWin(os) ? '예: E:' : '예: /appdata') : hint})`}</span>}
    </span>
  );
  if (readOnly) return <div style={style} className={`rounded px-1.5 py-0.5 ${bg ? 'border' : ''}`}>{box}</div>;
  return (
    <>
      <button type="button" style={style} title="눌러서 볼륨 편집" onClick={() => setOpen(true)}
        className={`rounded px-1.5 py-0.5 hover:ring-2 hover:ring-blue-300 ${bg ? 'border' : rows.length ? 'border border-slate-200 bg-white' : 'border border-dashed border-amber-600/60 bg-amber-50/60'}`}>{box}</button>
      {open && <VolumeEditor title={title} rows={rows} os={os} storage={storage} isStorage={isStorage} bg={bg} onClose={() => setOpen(false)}
        onSave={(t) => { setOpen(false); if (t !== (value || '')) onSave(t); }} />}
    </>
  );
}

function VolumeEditor({ title, rows: initial, os, storage, isStorage, bg, onClose, onSave }) {
  const [rows, setRows] = useState(initial.length ? initial : [{ path: '', size: '' }]);
  const set = (i, k, v) => setRows((x) => x.map((r, j) => (j === i ? { ...r, [k]: v } : r)));
  const preset = (list) => setRows(list.map(([path, size]) => ({ path, size })));
  const win = isWin(os);
  return (
    <Modal title={title} onClose={onClose}>
      {isStorage && !storage && <p className="text-xs mb-2 text-orange-700">Storage Group(스토리지)을 먼저 고르면 같은 스토리지 볼륨이 같은 색으로 보입니다.</p>}
      {storage && <p className="text-xs mb-2 flex items-center gap-1.5">스토리지 <span className="font-semibold rounded px-1.5 py-0.5 border" style={bg ? { background: bg.bg, borderColor: bg.bd } : undefined}>{storage}</span>에서 받는 볼륨</p>}
      <p className="text-xs text-slate-500 mb-3">한 줄에 볼륨 하나. <b>Linux</b>는 마운트 경로(<span className="font-mono">/</span>, <span className="font-mono">/home</span>, <span className="font-mono">/data</span>), <b>Windows</b>는 드라이브 문자(<span className="font-mono">C:</span>, <span className="font-mono">D:</span>)로 적습니다. 크기는 GB·TB 또는 '나머지'.</p>
      <table className="w-full text-sm">
        <thead><tr className="text-xs text-slate-500"><th className="text-left font-semibold pb-1 w-1/2">{win ? '드라이브' : '마운트 경로'}</th><th className="text-left font-semibold pb-1">크기</th><th /></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td className="pr-2 py-0.5"><input className={`${input} w-full font-mono`} value={r.path} autoFocus={i === rows.length - 1} placeholder={win ? 'C:' : '/home'} onChange={(e) => set(i, 'path', e.target.value)} /></td>
              <td className="pr-2 py-0.5"><input className={`${input} w-full font-mono`} value={r.size} placeholder="100GB · 나머지" onChange={(e) => set(i, 'size', e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter') setRows((x) => [...x, { path: '', size: '' }]); }} /></td>
              <td><button type="button" className="text-slate-400 hover:text-red-600 p-1" aria-label="볼륨 줄 빼기" onClick={() => setRows((x) => x.filter((_, j) => j !== i))}><X size={14} /></button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex flex-wrap items-center gap-3 mt-2 text-xs">
        <button type="button" className="text-blue-700 underline" onClick={() => setRows((x) => [...x, { path: '', size: '' }])}>+ 볼륨 줄</button>
        {!isStorage && <>
          <span className="text-slate-300">|</span><span className="text-slate-500">기본값:</span>
          <button type="button" className="underline text-slate-700" onClick={() => preset([['/', '50GB'], ['/home', '나머지']])}>Linux (/ · /home)</button>
          <button type="button" className="underline text-slate-700" onClick={() => preset([['C:', '100GB'], ['D:', '나머지']])}>Windows (C: · D:)</button>
        </>}
      </div>
      <div className="flex justify-end gap-2 mt-4">
        <button className={btnGhost} onClick={onClose}>취소</button>
        <button className={btnBlue} style={{ background: ACCENT, borderColor: ACCENT }} onClick={() => onSave(joinVolumes(rows))}>적용</button>
      </div>
    </Modal>
  );
}

/* Storage Group 칸: 이 문서의 스토리지 장비 중에서 고름 (같은 색으로 표시) */
function GroupCell({ value, storages, colorOf, onSave, readOnly }) {
  const bg = colorOf(value);
  const style = bg ? { background: bg.bg, borderColor: bg.bd } : undefined;
  if (!storages.length) return <Cell w="w-24" value={value} readOnly={readOnly} placeholder="스토리지" onSave={onSave} />;
  if (readOnly) return <span style={style} className={`block w-24 px-1.5 py-0.5 rounded text-xs ${bg ? 'border' : ''}`}>{value || '–'}</span>;
  const known = storages.some((x) => x.toUpperCase() === (value || '').toUpperCase());
  return (
    <select style={style} className={`w-28 rounded px-1 py-0.5 text-xs border ${bg ? '' : 'border-dashed border-amber-600/60 bg-amber-50/60'}`}
      value={value || ''} onChange={(e) => onSave(e.target.value)} aria-label="Storage Group">
      <option value="">– 없음 –</option>
      {!known && value && <option value={value}>{value}</option>}
      {storages.map((x) => <option key={x} value={x}>{x}</option>)}
    </select>
  );
}

/* ---------------- 편집 화면 ---------------- */
function Editor({ docId, onBack, onListChange, showToast, user }) {
  const [doc, setDoc] = useState(null);
  const [confirm, setConfirm] = useState(null);   // 관리자 확인 창 (장비 줄 더하기·지우기, 문서 지우기)
  const [rename, setRename] = useState(null);   // {unit, value, reason}
  const [pjtEdit, setPjtEdit] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => apiJson(`/api/setup-docs/${docId}/`).then((r) => setDoc(r.doc)).catch((e) => showToast(e.message, 'error')), [docId, showToast]);
  useEffect(() => { load(); }, [load]);
  const apply = (r) => { setDoc(r.doc); if (r.docs) onListChange(r.docs); };
  const call = async (path, method, payload, ok) => {
    try { const r = await apiJson(path, jsonBody(method, payload || {})); apply(r); if (ok) showToast(ok); return r; } catch (e) { showToast(e.message, 'error'); load(); return null; }
  };
  const saveUnit = (u, data) => call(`/api/setup-docs/units/${u.id}/`, 'PUT', data);
  const saveHost = (u, value) => {
    if (u.hostname && value !== u.hostname) setRename({ unit: u, value, reason: '' });
    else saveUnit(u, { hostname: value });
  };
  const saveGuest = (u, gi, field, value) => saveUnit(u, { guests: u.guests.map((g, i) => (i === gi ? { ...g, [field]: value } : g)) });
  const addGuest = (u) => saveUnit(u, { guests: [...u.guests, { hostname: '' }] });
  const delGuest = (u, gi) => saveUnit(u, { guests: u.guests.filter((_, i) => i !== gi) });
  const handOver = async () => {
    setBusy(true);
    await call(`/api/setup-docs/${docId}/hand-over/`, 'POST', {}, doc.pjt_missing
      ? `넘겼습니다 → ${NEXT_LABEL[doc.next_step]}. PJT 코드 없음 경고는 코드를 넣을 때까지 계속 표시됩니다.`
      : `넘겼습니다 → ${NEXT_LABEL[doc.next_step]} (hostname 잠금)`);
    setBusy(false);
  };
  // 확인 없이 바로 지워지던 것 → 관리자 아이디·비밀번호 확인 창 (12/16 수정 요청)
  const removeDoc = () => setConfirm({
    title: '셋업 문서 지우기', target: doc.title,
    warnings: [`장비 줄 ${doc.units}개와 VM·IP·볼륨 계획, hostname 변경 이력이 함께 지워집니다.`],
    onConfirm: (cred) => apiJson(`/api/setup-docs/${docId}/`, jsonBody('DELETE', cred)).then((r) => { onListChange(r.docs); onBack(); showToast('셋업 문서를 지웠습니다.'); }),
  });
  // 장비 줄 더하기 = 추가 구매와 같음 → 관리자 확인. VM 줄(+ VM)은 확인 없이
  const addUnit = (kind, kindLabel) => setConfirm({
    title: `${kindLabel} 장비 줄 더하기`, target: doc.title, tone: 'blue', confirmLabel: '더하기',
    warnings: ['심의 구매 사양에 없는 장비를 더하는 것은 추가 구매와 같아 관리자 확인이 필요합니다.', 'VM(Guest) 줄은 확인 없이 「+ VM」으로 더할 수 있습니다.'],
    onConfirm: (cred) => apiJson(`/api/setup-docs/${docId}/units/`, jsonBody('POST', { kind, ...cred })).then((r) => { apply(r); showToast(`${kindLabel} 줄을 더했습니다.`); }),
  });
  const removeUnit = (u) => setConfirm({
    title: '장비 줄 지우기', target: `${u.hostname || `#${u.id}`} · ${u.kind_label}`,
    warnings: ['이 장비의 IP·VM·볼륨 계획이 함께 지워집니다.', '심의 대수와 달라지므로 관리자 확인이 필요합니다.'],
    onConfirm: (cred) => apiJson(`/api/setup-docs/units/${u.id}/`, jsonBody('DELETE', cred)).then((r) => { apply(r); showToast('장비 줄을 지웠습니다.'); }),
  });
  const refillVms = async () => {
    const r = await call(`/api/setup-docs/${docId}/refill-vms/`, 'POST', {});
    if (r) showToast(r.added ? `VM ${r.added}개를 가져왔습니다.` : '가져올 VM이 없습니다. 심의의 리소스 산정 VM 줄, SW 아키텍처 VM, SW 수량 산정 VM 수 중 하나를 채워 주세요.', r.added ? undefined : 'error');
  };
  const download = async () => {
    try {
      const res = await apiFetch(`/api/setup-docs/${docId}/excel/`);
      if (!res.ok) throw new Error('엑셀을 만들지 못했습니다.');
      const blob = await res.blob();
      const m = /filename\*=UTF-8''([^;]+)/.exec(res.headers.get('Content-Disposition') || '');
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob); a.download = m ? decodeURIComponent(m[1]) : `setup-${docId}.xlsx`; a.click();
      URL.revokeObjectURL(a.href);
    } catch (e) { showToast(e.message, 'error'); }
  };
  if (!doc) return <div className="flex-1 flex items-center justify-center"><Loader2 className="animate-spin text-slate-400" /></div>;
  const draft = doc.status === 'DRAFT';
  const done = doc.status === 'DONE';
  const afterHand = !draft;
  const servers = doc.unit_rows.filter((u) => u.kind === 'server');
  const others = doc.unit_rows.filter((u) => u.kind !== 'server');
  const errs = doc.checks.filter((c) => c.level === 'error');
  const storages = doc.unit_rows.filter((u) => u.kind === 'storage' && u.hostname).map((u) => u.hostname);
  const colorOf = (name) => {
    const i = (doc.storage_colors || {})[(name || '').toUpperCase()];
    return i === undefined ? null : { bg: SG_BG[i], bd: SG_BD[i] };
  };
  const th = 'px-1.5 py-1.5 text-[11px] font-semibold text-slate-600 text-left whitespace-nowrap align-bottom bg-slate-50 border-b border-slate-200';
  const td = 'px-1.5 py-1 align-top border-b border-slate-100 whitespace-nowrap';
  const grp = (t, c) => <span className="block text-[10px] font-bold" style={{ color: c }}>{t}</span>;
  return (
    <div className="flex-1 min-h-0 p-4 space-y-3 overflow-auto">
      <div className="flex items-end justify-between gap-3 flex-wrap">
        <div className="min-w-0">
          <button className="text-xs text-slate-500 hover:text-slate-800 flex items-center gap-1 mb-1" onClick={onBack}><ArrowLeft size={13} /> 셋업 문서 목록</button>
          <h2 className="text-xl font-bold text-slate-800 flex items-center gap-2"><MenuIcon view="setupdocs" size={22} /> {doc.title}</h2>
          <p className="text-xs text-slate-500 mt-1 flex flex-wrap items-center gap-x-2 gap-y-1">
            <SourceBadge doc={doc} />{doc.case_title && <span>{doc.case_title}</span>}
            <span>· 양식 <b>테일러 Setup 문서 (DM 양식)</b></span><span>· 장비 {doc.units}대</span>
            <span className={`font-semibold ${STATUS_CLS[doc.status]}`}>· {doc.status_label}</span>
            {afterHand && <span>· 다음 단계 {NEXT_LABEL[doc.next_step]}</span>}
          </p>
        </div>
        <div className="flex gap-2 flex-wrap">
          {draft && <button className={btnGhost} onClick={removeDoc}><Trash2 size={14} /> 문서 지우기</button>}
          {doc.source === 'review' && !done && (
            <button className={btnGhost} onClick={refillVms} title="VM 줄이 없는 VM 호스트에만 심의의 VM(리소스 산정 → SW 아키텍처 → SW 수량 산정 VM 수)을 넣습니다. 있는 VM 줄은 그대로">
              <Server size={14} /> 심의에서 VM 다시 가져오기</button>
          )}
          <button className={btnGhost} onClick={download} title="셋업 인원에게 줄 인쇄용 엑셀 (A3 가로 · 한 장 너비 · 머리글 반복)"><Download size={14} /> 인쇄용 엑셀 받기</button>
          {draft && (
            <button className={btnBlue} style={{ background: ACCENT, borderColor: ACCENT }} disabled={busy || errs.length > 0} onClick={handOver}
              title={errs.map((c) => c.text).join(' · ') || undefined}>
              <Send size={14} /> 사내 입고로 넘기기 · hostname 잠금
            </button>
          )}
        </div>
      </div>

      {doc.pjt_missing ? (
        <div role="alert" className="flex flex-wrap items-center gap-3 bg-orange-50 border border-orange-300 rounded-xl px-4 py-3">
          <AlertTriangle className="text-orange-700 shrink-0" size={20} />
          <p className="flex-1 min-w-[280px] text-sm text-orange-900"><b>PJT 코드가 없습니다.</b> 회사에서 전사 코드가 발급되면 넣어 주세요. 다음 단계로는 넘길 수 있지만, 코드를 넣을 때까지 이 경고와 목록의 'PJT 코드 없음'으로 계속 확인합니다.</p>
          {pjtEdit ? <div className="w-72"><PjtPicker value={null} onPick={(p) => { setPjtEdit(false); call(`/api/setup-docs/${docId}/`, 'PUT', { pjt_code: p.code }, 'PJT 코드를 넣었습니다.'); }} /></div>
            : <button className="px-3 py-1.5 rounded-lg border border-orange-600 text-orange-800 bg-white text-sm font-bold" onClick={() => setPjtEdit(true)}>PJT 코드 고르기</button>}
        </div>
      ) : (
        <p className="text-sm text-slate-600">PJT 코드 <b className="font-mono">{doc.pjt_code}</b></p>
      )}

      <div className="grid grid-cols-4 gap-2">
        {[['설계 › 셋업 문서', '키 = PJT코드 + HOSTNAME', draft], ['넘기기', 'HOSTNAME 잠금', doc.status === 'HANDED'],
          ['유지보수 › 사내 입고', 'S/N 채움 → 키 교체', doc.status === 'RECEIVING'], ['재고 ~ 운영', '키 = S/N', done]].map(([a, b, on]) => (
          <div key={a} className={`rounded-xl px-3 py-2 bg-white ${on ? 'border-2 border-blue-600' : 'border border-slate-200'}`}>
            <div className={`text-[11px] font-bold ${on ? 'text-blue-700' : 'text-slate-500'}`}>{on ? '지금 · ' : ''}{a}</div>
            <div className="text-sm font-bold text-slate-800">{b}</div>
          </div>
        ))}
      </div>

      <section className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-2.5 flex flex-wrap items-center gap-3 border-b border-slate-200">
          <h3 className="font-bold text-sm text-slate-800">서버 · VM</h3>
          <span className="flex flex-wrap gap-3 text-[11px] text-slate-500">
            <span className="flex items-center gap-1"><i className="w-3 h-2.5 bg-slate-200 rounded-sm" />심의 값</span>
            <span className="flex items-center gap-1"><i className="w-3 h-2.5 border border-dashed border-amber-600 bg-amber-50 rounded-sm" />직접 입력</span>
            <span className="flex items-center gap-1"><i className="w-3 h-2.5 bg-amber-200 rounded-sm" />심의와 다르게 고침</span>
            <span className="flex items-center gap-1"><i className="w-3 h-2.5 border-2 border-orange-500 rounded-sm" />제품 대역 밖 (경고만)</span>
            {storages.length > 0 && <span className="flex items-center gap-1">{storages.slice(0, 6).map((x) => <i key={x} className="w-3 h-2.5 rounded-sm border" style={{ background: colorOf(x)?.bg, borderColor: colorOf(x)?.bd }} />)}같은 스토리지 볼륨</span>}
          </span>
          <span className="ml-auto text-[11px] text-slate-600 bg-slate-100 rounded px-2 py-1 flex items-center gap-1.5">
            IP 대역 확인
            <select className="bg-white border border-slate-300 rounded px-1 py-0 text-[11px]" value={doc.product || ''} disabled={done} aria-label="IP 대역 확인 제품"
              onChange={(e) => call(`/api/setup-docs/${docId}/`, 'PUT', { product: e.target.value })}>
              <option value="">안 함</option>{(doc.products || []).map((p) => <option key={p} value={p}>{p}</option>)}
            </select>
            {doc.bands && <span>· MGMT {doc.bands.mgmt} · Private {doc.bands.private}</span>}
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1400px] border-separate border-spacing-0">
            <thead><tr>
              <th className={th}><span className="block text-[10px] text-slate-400">키</span>장비 줄</th>
              <th className={th}>{grp('Physical', '#1F57D6')}Hostname</th><th className={th}>S/N</th><th className={th}>MGMT IP</th>
              <th className={th}>{grp('Storage', '#0e7490')}Group</th><th className={th}>volume</th>
              <th className={th}>{grp('OS INFO', '#6d28d9')}Hypervisor IP</th><th className={th}>Guest OS Hostname</th><th className={th} title="서버 줄 = 물리 코어 (CPU 코어 × CPU 수) · VM 줄 = vCore">Core</th><th className={th} title="GB · 서버 줄 = 메모리 합 · VM 줄 = VM 메모리">MEM(GB)</th><th className={th}>OS</th>
              <th className={th}>Local Volume</th><th className={th}>Storage Volume</th><th className={th}>HA(GB)</th>
              <th className={th}>{grp('Network', '#15803d')}Public IP</th><th className={th}>Private IP (VIP)</th><th className={th}>비고</th><th className={th} />
            </tr></thead>
            <tbody>
              {servers.map((u) => {
                const w = u.ip_warnings;
                const mw = w.find((x) => x.startsWith(u.mgmt_ip?.match(/\d+\.\d+\.\d+\.\d+/)?.[0] || '#'));
                const pw = w.find((x) => x.includes('Private') && !x.includes(':'));
                return [
                  <tr key={u.id} className={u.review?.hostname && u.review.hostname !== u.hostname ? 'bg-amber-50/50' : ''}>
                    <td className={td}><div className="text-[11px] text-slate-500">#{u.id}{u.locked && <Lock size={11} className="inline ml-1 text-violet-600" />}</div>
                      <div className={`text-[10px] font-semibold max-w-[150px] truncate ${u.key_is_sn ? 'text-cyan-700' : 'text-slate-600'}`} title={u.key}>{u.key}</div></td>
                    <td className={td}><Cell w="w-36" value={u.hostname} review={u.review?.hostname} readOnly={u.locked || done} onSave={(v) => saveHost(u, v)} />
                      {u.review_name && u.review_name !== u.hostname && <div className="text-[10px] text-slate-400 px-1">심의 {u.review_name}</div>}</td>
                    <td className={td}>{afterHand ? <SnCell u={u} onSave={(v) => call(`/api/setup-docs/units/${u.id}/sn/`, 'POST', { serial_number: v })} /> : <span className="text-xs text-slate-400">입고 때</span>}</td>
                    <td className={td}><Cell value={u.mgmt_ip} warn={mw} readOnly={done} onSave={(v) => saveUnit(u, { mgmt_ip: v })} /></td>
                    <td className={td}><GroupCell value={u.storage_group} storages={storages} colorOf={colorOf} readOnly={done} onSave={(v) => saveUnit(u, { storage_group: v })} /></td>
                    <td className={td}><Cell w="w-24" value={u.volume} bg={colorOf(u.storage_group)} readOnly={done} onSave={(v) => saveUnit(u, { volume: v })} /></td>
                    <td className={td}><Cell value={u.hypervisor_ip} readOnly={done} placeholder={u.guests.length ? '' : 'N/A'} onSave={(v) => saveUnit(u, { hypervisor_ip: v })} /></td>
                    <td className={td}><Cell w="w-32" value={u.guest_name} readOnly={done} placeholder={u.guests.length ? 'vCenter 등' : 'N/A'} onSave={(v) => saveUnit(u, { guest_name: v })} /></td>
                    <td className={td}><Cell w="w-12" value={u.core} review={u.review?.core} readOnly={done} onSave={(v) => saveUnit(u, { core: v })} /></td>
                    <td className={td}><Cell w="w-12" value={u.mem} review={u.review?.mem} readOnly={done} onSave={(v) => saveUnit(u, { mem: v })} /></td>
                    <td className={td}><Cell w="w-32" value={u.os} review={u.review?.os} readOnly={done} onSave={(v) => saveUnit(u, { os: v })} /></td>
                    <td className={td}><VolumeCell title={`Local Volume — ${u.hostname || `#${u.id}`}`} value={u.local_volume} os={u.os} readOnly={done} onSave={(v) => saveUnit(u, { local_volume: v })} /></td>
                    <td className={td}><VolumeCell title={`Storage Volume — ${u.hostname || `#${u.id}`}`} value={u.storage_volume} os={u.os} storage={u.storage_group} isStorage bg={colorOf(u.storage_group)} readOnly={done} onSave={(v) => saveUnit(u, { storage_volume: v })} /></td>
                    <td className={td}><Cell w="w-12" value={u.ha_volume} readOnly={done} onSave={(v) => saveUnit(u, { ha_volume: v })} /></td>
                    <td className={td}><Cell value={u.public_ip} readOnly={done} onSave={(v) => saveUnit(u, { public_ip: v })} /></td>
                    <td className={td}><Cell w="w-36" value={u.private_ip} warn={pw} readOnly={done} placeholder="IP (VIP)" onSave={(v) => saveUnit(u, { private_ip: v })} /></td>
                    <td className={td}><Cell w="w-24" value={u.note} readOnly={done} onSave={(v) => saveUnit(u, { note: v })} /></td>
                    <td className={`${td} whitespace-nowrap`}>
                      {!done && <button className="text-[11px] text-blue-700 underline mr-2" onClick={() => addGuest(u)}>+ VM</button>}
                      {draft && <button className="text-slate-400 hover:text-red-600" aria-label="장비 줄 지우기 (관리자 확인)" title="장비 줄 지우기 (관리자 확인)" onClick={() => removeUnit(u)}><Lock size={10} className="inline" /><Trash2 size={13} className="inline" /></button>}
                    </td>
                  </tr>,
                  ...(u.vm_host && !u.guests.length ? [
                    <tr key={`${u.id}-novm`}>
                      <td className={td} />
                      <td className={`${td} text-[11px] text-orange-700`} colSpan={17}>
                        <span className="inline-flex items-center gap-1"><AlertTriangle size={12} /> VM 호스트({u.os})인데 VM 줄이 없습니다 — 심의에 VM 정보(리소스 산정 VM 줄 · SW 아키텍처 VM · SW 수량 산정 VM 수)가 없었습니다.
                          {!done && <> 오른쪽 「+ VM」으로 넣거나, 심의를 채운 뒤 위의 「심의에서 VM 다시 가져오기」를 눌러 주세요.</>}</span>
                      </td>
                    </tr>,
                  ] : []),
                  ...u.guests.map((g, gi) => {
                    const gw = w.find((x) => x.startsWith(`${g.hostname}:`));
                    return (
                      <tr key={`${u.id}-g${g.id || gi}`}>
                        <td className={`${td} text-[11px] text-slate-400`}>
                          <span className="flex items-center gap-1">└ VM
                            {g.id && !done && servers.length > 1 ? (
                              <select className="text-[11px] border border-slate-300 rounded px-0.5 py-0 bg-white text-slate-700 max-w-[120px]" value={u.id} aria-label="VM 호스트" title="이 VM이 올라갈 서버 (옮기기)"
                                onChange={(e) => call(`/api/setup-docs/guests/${g.id}/move/`, 'POST', { unit: Number(e.target.value) }, 'VM을 옮겼습니다.')}>
                                {servers.map((x) => <option key={x.id} value={x.id}>{x.hostname || `#${x.id}`}</option>)}
                              </select>
                            ) : null}
                          </span>
                        </td>
                        <td className={td} colSpan={6} />
                        <td className={td}><Cell w="w-32" value={g.hostname} review={g.review?.hostname} readOnly={done} placeholder="VM 이름" onSave={(v) => saveGuest(u, gi, 'hostname', v)} /></td>
                        <td className={td}><Cell w="w-12" value={g.core} review={g.review?.core} readOnly={done} onSave={(v) => saveGuest(u, gi, 'core', v)} /></td>
                        <td className={td}><Cell w="w-12" value={g.mem} review={g.review?.mem} readOnly={done} onSave={(v) => saveGuest(u, gi, 'mem', v)} /></td>
                        <td className={td}><Cell w="w-32" value={g.os} review={g.review?.os} readOnly={done} placeholder="Windows · RHEL" onSave={(v) => saveGuest(u, gi, 'os', v)} /></td>
                        <td className={td}><VolumeCell title={`Local Volume — ${g.hostname || 'VM'}`} value={g.local_volume} os={g.os} readOnly={done} onSave={(v) => saveGuest(u, gi, 'local_volume', v)} /></td>
                        <td className={td}><VolumeCell title={`Storage Volume — ${g.hostname || 'VM'}`} value={g.storage_volume} os={g.os} storage={u.storage_group} isStorage bg={colorOf(u.storage_group)} readOnly={done} onSave={(v) => saveGuest(u, gi, 'storage_volume', v)} /></td>
                        <td className={td} />
                        <td className={td}><Cell value={g.public_ip} readOnly={done} onSave={(v) => saveGuest(u, gi, 'public_ip', v)} /></td>
                        <td className={td}><Cell w="w-36" value={g.private_ip} warn={gw} readOnly={done} onSave={(v) => saveGuest(u, gi, 'private_ip', v)} /></td>
                        <td className={td}><Cell w="w-24" value={g.note} readOnly={done} onSave={(v) => saveGuest(u, gi, 'note', v)} /></td>
                        <td className={td}>{!done && <button className="text-slate-400 hover:text-red-600" aria-label="VM 지우기" onClick={() => delGuest(u, gi)}><X size={13} /></button>}</td>
                      </tr>
                    );
                  }),
                ];
              })}
            </tbody>
          </table>
          {!servers.length && <p className="text-sm text-slate-400 p-4">서버 줄이 없습니다.</p>}
        </div>
        {draft && <div className="px-4 py-2 border-t border-slate-100 flex items-center gap-3 text-xs">
          <button className="text-blue-700 underline inline-flex items-center gap-1" onClick={() => addUnit('server', '서버')}><Lock size={11} /> + 서버 줄</button>
          <span className="text-slate-400">장비 줄 더하기·지우기는 관리자 확인 (추가 구매) · VM 줄은 각 서버의 「+ VM」으로 자유롭게 · 심의에서 호스트가 정해지지 않은 VM은 첫 대에 붙으니 VM 줄 앞 칸에서 옮겨 주세요</span>
        </div>}
      </section>

      <section className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-2.5 flex flex-wrap items-center gap-3 border-b border-slate-200">
          <h3 className="font-bold text-sm text-slate-800">스토리지 · 네트워크 장비</h3>
          <span className="text-[11px] text-slate-500">스토리지 · SAN · 스위치 · KVM도 장비 줄 하나씩 (입고 때 S/N). 서버 표의 Storage Group · volume이 이 스토리지를 가리킵니다.</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[1100px] border-separate border-spacing-0">
            <thead><tr>
              <th className={th}>장비 줄</th><th className={th}>Hostname</th><th className={th}>종류 · 모델</th><th className={th}>S/N</th><th className={th}>MGMT IP</th>
              <th className={th}>Usable 용량</th><th className={th}>사용 제품</th><th className={th}>Public</th><th className={th}>Private (VIP)</th><th className={th}>비고</th><th className={th} />
            </tr></thead>
            <tbody>
              {others.map((u) => {
                const Icon = KIND_ICON[u.kind];
                return (
                  <tr key={u.id}>
                    <td className={td}><div className="text-[11px] text-slate-500">#{u.id}{u.locked && <Lock size={11} className="inline ml-1 text-violet-600" />}</div>
                      <div className={`text-[10px] font-semibold max-w-[150px] truncate ${u.key_is_sn ? 'text-cyan-700' : 'text-slate-600'}`} title={u.key}>{u.key}</div></td>
                    <td className={td}><div className="flex items-center gap-1">{colorOf(u.hostname) && <i className="w-2.5 h-4 rounded-sm border shrink-0" title="이 스토리지 볼륨의 색" style={{ background: colorOf(u.hostname).bg, borderColor: colorOf(u.hostname).bd }} />}
                      <Cell w="w-40" value={u.hostname} review={u.review?.hostname} readOnly={u.locked || done} onSave={(v) => saveHost(u, v)} /></div></td>
                    <td className={td}><span className="text-xs text-slate-700 flex items-center gap-1">{Icon && <Icon size={12} />}{u.kind_label}{u.model_name && <span className="text-slate-400"> · {u.model_name}</span>}</span></td>
                    <td className={td}>{afterHand ? <SnCell u={u} onSave={(v) => call(`/api/setup-docs/units/${u.id}/sn/`, 'POST', { serial_number: v })} /> : <span className="text-xs text-slate-400">입고 때</span>}</td>
                    <td className={td}><Cell w="w-40" value={u.mgmt_ip} readOnly={done} onSave={(v) => saveUnit(u, { mgmt_ip: v })} /></td>
                    <td className={td}><Cell w="w-24" value={u.usable} review={u.review?.usable} readOnly={done} placeholder={u.kind === 'storage' ? '예) 40.4TB' : '–'} onSave={(v) => saveUnit(u, { usable: v })} /></td>
                    <td className={td}><Cell w="w-40" value={u.used_by} review={u.review?.used_by} readOnly={done} placeholder="예) DM · ADC" onSave={(v) => saveUnit(u, { used_by: v })} /></td>
                    <td className={td}><Cell value={u.public_ip} readOnly={done} onSave={(v) => saveUnit(u, { public_ip: v })} /></td>
                    <td className={td}><Cell w="w-40" value={u.private_ip} readOnly={done} onSave={(v) => saveUnit(u, { private_ip: v })} /></td>
                    <td className={td}><Cell w="w-24" value={u.note} readOnly={done} onSave={(v) => saveUnit(u, { note: v })} /></td>
                    <td className={td}>{draft && <button className="text-slate-400 hover:text-red-600" aria-label="장비 줄 지우기 (관리자 확인)" title="장비 줄 지우기 (관리자 확인)" onClick={() => removeUnit(u)}><Lock size={10} className="inline" /><Trash2 size={13} className="inline" /></button>}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {!others.length && <p className="text-sm text-slate-400 p-4">스토리지·네트워크 장비 줄이 없습니다.</p>}
        </div>
        {draft && (
          <div className="px-4 py-2 border-t border-slate-100 flex gap-3">
            {COUNT_KINDS.slice(1).map(([k, t]) => <button key={k} className="text-xs text-blue-700 underline inline-flex items-center gap-1" onClick={() => addUnit(k, t)}><Lock size={11} /> + {t}</button>)}
          </div>
        )}
      </section>

      <RackSection docId={docId} stamp={doc.updated_at} showToast={showToast} />

      <div className="grid md:grid-cols-3 gap-3">
        <section className="bg-white border border-slate-200 rounded-xl p-4">
          <h3 className="font-bold text-sm mb-2">심의와 차이 {doc.diffs.length}건</h3>
          {doc.diffs.length ? doc.diffs.slice(0, 20).map((d) => (
            <p key={`${d.unit}-${d.guest || ''}-${d.field}`} className="text-xs text-slate-700"><b>{d.name || `#${d.unit}`} {FIELD_LABEL[d.field] || d.field}</b> {d.review || '(빈 값)'} → {d.now || '(빈 값)'}</p>
          )) : <p className="text-xs text-slate-400">{doc.source === 'review' ? '심의 값 그대로입니다.' : '심의 없는 문서입니다.'}</p>}
          <p className="text-[11px] text-slate-400 mt-2">심의 원본은 고치지 않습니다.</p>
        </section>
        <section className="bg-white border border-slate-200 rounded-xl p-4">
          <h3 className="font-bold text-sm mb-2">hostname 변경 이력</h3>
          {doc.changes.length ? doc.changes.slice(0, 20).map((c) => (
            <div key={c.id} className="text-xs mb-1.5"><span className="text-slate-500 line-through">{c.old}</span> → <b>{c.new}</b>
              <div className="text-[11px] text-slate-500">{c.reason || '사유 없음'} · v{c.version} · {fmtDate(c.at)} · {c.by}</div></div>
          )) : <p className="text-xs text-slate-400">아직 없습니다.</p>}
        </section>
        <section className="bg-white border border-slate-200 rounded-xl p-4">
          <h3 className="font-bold text-sm mb-2">{draft ? '넘기기 전 확인' : '확인'}</h3>
          {doc.checks.map((c) => (
            <p key={c.text} className={`text-xs flex items-start gap-1 mb-1 ${c.level === 'error' ? 'text-red-700 font-semibold' : c.level === 'warn' ? 'text-orange-700' : 'text-emerald-700'}`}>
              {c.level === 'ok' ? <CheckCircle2 size={13} className="shrink-0 mt-px" /> : <CircleAlert size={13} className="shrink-0 mt-px" />}{c.text}</p>
          ))}
          {afterHand && <p className="text-[11px] text-slate-500 mt-2 flex items-center gap-1"><ScanLine size={12} /> S/N 칸에 스캔(또는 입력) 후 Enter → 그 줄의 키가 S/N으로 바뀝니다. S/N {doc.sn_filled} / {doc.units}</p>}
        </section>
      </div>

      {confirm && <DeleteConfirmModal request={confirm} defaultUsername={user?.isAdmin ? user.username : ''} onClose={() => setConfirm(null)} />}

      {rename && (
        <Modal title="hostname 바꾸기" onClose={() => { setRename(null); load(); }}>
          <p className="text-sm text-slate-700"><span className="line-through text-slate-400">{rename.unit.hostname}</span> → <b>{rename.value || '(빈 값)'}</b></p>
          <p className="text-xs text-slate-500 mt-1">같은 장비 줄에서 바뀌므로 키(PJT코드 + HOSTNAME)도 함께 바뀌고, 이력에 남습니다.</p>
          <label className={`${label} mt-3`}>사유</label>
          <input className={`${input} w-full`} autoFocus value={rename.reason} onChange={(e) => setRename((x) => ({ ...x, reason: e.target.value }))} placeholder="예: 고객 요청 — 웹 전용 서버로 역할 변경"
            onKeyDown={(e) => { if (e.key === 'Enter') { saveUnit(rename.unit, { hostname: rename.value, reason: rename.reason }); setRename(null); } }} />
          <div className="flex justify-end gap-2 mt-4">
            <button className={btnGhost} onClick={() => { setRename(null); load(); }}>취소</button>
            <button className={btnBlue} style={{ background: ACCENT, borderColor: ACCENT }} onClick={() => { saveUnit(rename.unit, { hostname: rename.value, reason: rename.reason }); setRename(null); }}>바꾸기</button>
          </div>
        </Modal>
      )}
    </div>
  );

}

/* 랙 실장도 (2026-12-21 요청) — 심의 PPT '[별첨] Rack 실장도'의 랙 그림 + 실장 표(No·Product·HOST·전기·LAN·P.IP·V.IP·Private·합계).
 *  그 오른쪽 요약표·SPEC 표는 넣지 않음. 배치는 심의 '구성도 편집 › 랙 실장도'에 저장한 값 그대로, HOST는 셋업 문서 hostname.
 *  장비 앞면: 유지보수 랙 실장도와 같은 Visio 스텐실 그림이 있으면 그 그림(켜고 끄기는 유지보수 화면과 같은 설정),
 *  없으면 벤더 모양 (PPT 엔진 VENDORS와 같은 색): 몸체 색 + 양쪽 귀 = 벤더 색 + 벤더 이름 + 베이·포트 무늬 */
const U_PX = 18;
const PATTERN = {
  bays: 'repeating-linear-gradient(90deg, #9AA0A8 0 9px, transparent 9px 11px)',
  ports: 'repeating-linear-gradient(90deg, #C9CDD3 0 4px, transparent 4px 6px)',
};

function RackFace({ d, url }) {
  if (url) {
    return (
      <div className="absolute inset-0 bg-slate-900 overflow-hidden" style={{ filter: d.existing ? 'grayscale(0.7) brightness(0.85)' : undefined }}>
        <img src={url} alt="" draggable={false} className="absolute inset-0 w-full h-full object-fill select-none" />
        {d.existing && <span className="absolute right-1 top-1/2 -translate-y-1/2 text-[9px] font-bold text-white bg-black/70 rounded px-1">기존</span>}
      </div>
    );
  }
  const bay = ['server', 'gpu', 'ctr', 'storage', 'shelf'].includes(d.kind) ? 'bays' : d.kind === 'switch' ? 'ports' : null;
  const body = d.existing ? '#8A8F9C' : `#${d.vendor_body}`;
  const accent = d.existing ? '#B8BEC6' : `#${d.vendor_color}`;
  return (
    <div className="absolute inset-0 flex items-center gap-1.5 px-1.5 overflow-hidden" style={{ background: body, borderLeft: `5px solid ${accent}`, borderRight: `5px solid ${accent}` }}>
      {d.vendor_label && <span className="text-[9px] font-black tracking-wide shrink-0" style={{ color: accent }}>{d.vendor_label}</span>}
      <span className="text-[9.5px] text-white/90 truncate flex-1">{d.face_model || d.kind_label}{d.existing ? ' (기존)' : ''}</span>
      {bay && <span className="shrink-0 self-stretch my-[3px] w-[30%]" style={{ background: PATTERN[bay], opacity: 0.9,
        maskImage: bay === 'ports' ? 'repeating-linear-gradient(0deg, #000 0 4px, transparent 4px 6px)' : undefined, WebkitMaskImage: bay === 'ports' ? 'repeating-linear-gradient(0deg, #000 0 4px, transparent 4px 6px)' : undefined }} />}
    </div>
  );
}

function RackTable({ rk, hover, setHover, urls }) {
  const n = rk.u;
  const at = {};   // U → 장비
  rk.devs.forEach((d) => { for (let u = d.u; u <= d.top; u += 1) at[u] = d; });
  // Product 칸: 같은 글이 이어지는 장비끼리 합침 (PPT와 같은 규칙)
  const prod = {};   // 시작 U → 줄 수, 합쳐진 U는 0
  for (let u = n; u >= 1;) {
    const d = at[u];
    if (!d || !d.product) { u -= 1; continue; }
    let end = u;
    while (end - 1 >= 1 && at[end - 1] && at[end - 1].product === d.product) end -= 1;
    prod[u] = u - end + 1;
    for (let x = u - 1; x >= end; x -= 1) prod[x] = 0;
    u = end - 1;
  }
  const cell = 'border border-slate-300 text-center text-[11px] px-1';
  const th = 'border border-slate-300 text-[11px] font-bold px-1.5 py-1 bg-[#DDEBF7]';
  const rows = [];
  for (let u = n; u >= 1; u -= 1) {
    const d = at[u];
    const start = d && d.top === u;
    const on = d && hover === d.key;
    const ev = d ? { onMouseEnter: () => setHover(d.key), onMouseLeave: () => setHover(null) } : {};
    const tone = d && !d.mine ? 'text-slate-400' : 'text-slate-800';
    rows.push(
      <tr key={u} style={{ height: U_PX }}>
        <td className={`${cell} text-slate-400 w-8`}>{u}</td>
        {(!d || start) && (
          <td rowSpan={start ? d.size : 1} className="relative p-0 border-x-[3px] border-slate-700" style={{ width: 230, background: '#F4F5F8', borderTop: '1px solid #E2E5EA', outline: on ? '2px solid #2563EB' : undefined, outlineOffset: -2 }} {...ev}
            title={d ? `${d.host} · ${d.vendor_label || '제조사 모름'} ${d.model} · Rack ${d.rack} ${d.position}${d.sn ? ` · S/N ${d.sn}` : ''}${d.face && urls[d.face.file] ? `\n그림: ${d.face.name}${d.face.generic ? ' (같은 제조사 기본 베젤)' : d.face.similar ? ' (비슷한 모델 그림)' : ''}` : ''}` : undefined}>
            {d && <RackFace d={d} url={d.face ? urls[d.face.file] : null} />}
          </td>
        )}
        {prod[u] === undefined ? <td className={cell} /> : prod[u] > 0 ? <td rowSpan={prod[u]} className={`${cell} bg-[#EEF2FF]`}>{at[u].product}</td> : null}
        {(!d || start) && (
          [['host', d?.host], ['w', d?.w ? `${d.w}W` : ''], ['lan', d?.lan || ''], ['pip', d?.pip || ''], ['vip', d?.vip || ''], ['priv', d?.priv || '']].map(([k, v]) => (
            <td key={k} rowSpan={start ? d.size : 1} {...ev} className={`${cell} ${tone} ${k === 'host' ? `font-semibold text-left whitespace-nowrap ${on ? 'bg-blue-50' : ''}` : ''}`}>
              {v}{k === 'host' && d?.sn ? <span className="font-normal text-slate-500 text-[10px]"> · S/N {d.sn}</span> : null}
            </td>
          ))
        )}
      </tr>,
    );
  }
  return (
    <div className="shrink-0">
      <div className="text-xs font-bold text-white text-center rounded-t-md py-1" style={{ background: '#1F3F99' }}>Rack {rk.no} · {rk.size_text}</div>
      <table className="border-collapse">
        <thead><tr>{['No', '', 'Product', 'HOST', '전기', 'LAN', 'P.IP', 'V.IP', 'Private'].map((h, i) => <th key={i} className={`${th} ${i === 1 ? 'border-x-[3px] border-x-slate-700' : ''}`}>{h}</th>)}</tr></thead>
        <tbody>
          {rows}
          <tr className="font-bold text-[11px]">
            <td /><td className="border-t-[3px] border-slate-700" /><td />
            <td className="text-center py-1">합계</td>
            <td className="text-center"><span className="bg-yellow-200 px-1">{rk.total.w}W</span></td>
            {['lan', 'pip', 'vip', 'priv'].map((k) => <td key={k} className="text-center">{rk.total[k]}</td>)}
          </tr>
        </tbody>
      </table>
    </div>
  );
}

function RackSection({ docId, stamp, showToast }) {
  const [rack, setRack] = useState(null);
  const [hover, setHover] = useState(null);
  const [showFaces, setShowFaces] = useState(readFacePref);
  const urls = useFaceUrls(rack?.available ? rack.rows.map((d) => d.face?.file) : [], showFaces);
  const nFaces = rack?.available ? rack.rows.filter((d) => d.face).length : 0;
  useEffect(() => {
    apiJson(`/api/setup-docs/${docId}/rack/`).then((r) => setRack(r.rack)).catch((e) => showToast(e.message, 'error'));
  }, [docId, stamp, showToast]);
  const vendors = rack?.available ? [...new Map(rack.rows.filter((d) => d.vendor_label && !d.existing).map((d) => [d.vendor, d])).values()] : [];
  return (
    <section className="bg-white border border-slate-200 rounded-xl overflow-hidden">
      <div className="px-4 py-2.5 flex flex-wrap items-center gap-3 border-b border-slate-200">
        <h3 className="font-bold text-sm text-slate-800">랙 실장도</h3>
        {rack?.available && <span className="text-[11px] text-slate-500">심의 「{rack.case_title}」 구성도 편집 › 랙 실장도 배치 기준 · HOST는 이 문서 hostname · 회색 = 이 문서 밖 장비(기존·다른 과제)</span>}
        {rack?.available && (
          <label className="ml-auto flex items-center gap-1.5 text-[11px] text-slate-600 cursor-pointer" title="유지보수 랙 실장도와 같은 Visio 스텐실 그림. 그림이 없는 모델은 벤더 색·이름으로 그립니다">
            <input type="checkbox" checked={showFaces} onChange={() => { writeFacePref(!showFaces); setShowFaces(!showFaces); }} />
            장비 앞면 그림 ({nFaces}/{rack.rows.length}대)
          </label>
        )}
        {vendors.length > 0 && (
          <span className="flex flex-wrap gap-2">
            {vendors.map((d) => <span key={d.vendor} className="text-[10px] font-black px-1.5 py-0.5 rounded" style={{ background: `#${d.vendor_body}`, color: `#${d.vendor_color}`, borderLeft: `4px solid #${d.vendor_color}` }}>{d.vendor_label}</span>)}
          </span>
        )}
      </div>
      {!rack ? <div className="p-6 flex justify-center"><Loader2 className="animate-spin text-slate-400" size={18} /></div>
        : !rack.available ? <p className="text-sm text-slate-400 p-4">{rack.reason}</p> : (
          <div className="p-4 space-y-3">
            <div className="flex gap-8 overflow-x-auto pb-1">
              {rack.racks.map((rk) => <RackTable key={rk.no} rk={rk} hover={hover} setHover={setHover} urls={urls} />)}
            </div>
            {rack.unplaced.length > 0 && (
              <p className="text-xs text-orange-700 flex items-start gap-1"><CircleAlert size={13} className="shrink-0 mt-px" />
                랙 위치 없음 {rack.unplaced.length}대 (심의 랙 실장도에 없는 장비 줄): {rack.unplaced.map((x) => x.host || '(hostname 없음)').join(', ')}</p>
            )}
            {rack.warnings.map((w) => <p key={w} className="text-xs text-orange-700">{w}</p>)}
            <p className="text-[11px] text-slate-400">위치·전기·LAN·IP 값은 심의 ‘구성도 편집 › 랙 실장도’에서 고치면 이 표와 심의 PPT 별첨이 함께 바뀝니다. 인쇄용 엑셀의 ‘Rack 실장도’ 시트에도 같은 그림·표가 들어갑니다.</p>
          </div>
        )}
    </section>
  );
}

function SnCell({ u, onSave }) {
  const [v, setV] = useState(u.serial_number || '');
  const [prev, setPrev] = useState(u.serial_number);
  if (u.serial_number !== prev) { setPrev(u.serial_number); setV(u.serial_number || ''); }
  const filled = !!u.serial_number;
  return (
    <input className={`w-28 rounded px-1.5 py-0.5 text-xs font-mono focus:outline-none focus:ring-2 focus:ring-cyan-400 ${filled ? 'bg-cyan-50 border border-cyan-300 font-semibold' : 'border border-dashed border-amber-600/60 bg-amber-50/60'}`}
      value={v} placeholder="스캔 대기" aria-label={`${u.hostname} S/N`}
      onChange={(e) => setV(e.target.value)} onBlur={() => { if (v !== (u.serial_number || '')) onSave(v); }}
      onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }} />
  );
}

/* ---------------- 목록 ---------------- */
export default function SetupDocs({ showToast, user }) {
  const [docs, setDocs] = useState(null);
  const [open, setOpen] = useState(null);
  const [creating, setCreating] = useState(false);
  const [filter, setFilter] = useState('all');
  const [q, setQ] = useState('');
  const load = useCallback(() => apiJson('/api/setup-docs/').then((r) => setDocs(r.docs)).catch((e) => showToast(e.message, 'error')), [showToast]);
  useEffect(() => { load(); }, [load]);
  if (open) return <Editor docId={open} user={user} onBack={() => { setOpen(null); load(); }} onListChange={setDocs} showToast={showToast} />;
  const list = docs || [];
  const count = (fn) => list.filter(fn).length;
  const shown = list.filter((d) => (filter === 'all' || (filter === 'nopjt' ? d.pjt_missing : d.source === filter))
    && (!q.trim() || [d.title, d.pjt_code, d.case_title, d.site].join(' ').toLowerCase().includes(q.trim().toLowerCase())));
  const pill = (k, t, n, warn) => (
    <button key={k} onClick={() => setFilter(k)} className={`px-3 py-1 rounded-full text-[13px] border ${filter === k ? 'bg-slate-900 text-white border-slate-900' : warn ? 'bg-orange-50 text-orange-800 border-orange-300 font-semibold' : 'bg-white text-slate-700 border-slate-300'}`}>{t} {n}</button>
  );
  return (
    <div className="flex-1 min-h-0 p-4 space-y-3 overflow-auto">
      <div className="flex items-end justify-between gap-3 flex-wrap">
        <div>
          <h2 className="text-xl font-bold text-slate-800 flex items-center gap-2"><MenuIcon view="setupdocs" size={22} /> 셋업 문서</h2>
          <p className="text-sm text-slate-500">심의를 통과한 사양(또는 심의 없는 기타 사이트)으로 대별 hostname·IP·VM·스토리지 계획을 만들고, 넘길 때 hostname을 잠급니다.</p>
        </div>
        <button className={btnBlue} style={{ background: ACCENT, borderColor: ACCENT }} onClick={() => setCreating(true)}><Plus size={15} /> 새 셋업 문서</button>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
        {[['작성 중', count((d) => d.status === 'DRAFT'), ''], ['넘김 · hostname 잠금', count((d) => d.status === 'HANDED'), ''],
          ['입고 중 (S/N 채우는 중)', count((d) => d.status === 'RECEIVING'), 'text-cyan-700'], ['PJT 코드 없음 (발급 대기)', count((d) => d.pjt_missing), 'text-orange-700']].map(([t, n, c], i) => (
          <button key={t} onClick={() => i === 3 && setFilter('nopjt')} className={`text-left bg-white rounded-xl px-4 py-3 border ${i === 3 && n ? 'border-orange-300' : 'border-slate-200'}`}>
            <div className={`text-xs ${i === 3 ? 'text-orange-800' : 'text-slate-500'}`}>{t}</div><div className={`text-2xl font-bold ${c}`}>{n}건</div>
          </button>
        ))}
      </div>
      <section className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-2.5 flex flex-wrap items-center gap-2 border-b border-slate-200">
          {pill('all', '전체', list.length)}{pill('review', '심의 기반', count((d) => d.source === 'review'))}
          {pill('none', '심의 없음 · 기타 사이트', count((d) => d.source === 'none'))}
          {pill('nopjt', 'PJT 코드 없음', count((d) => d.pjt_missing), count((d) => d.pjt_missing) > 0)}
          <input className={`${input} ml-auto w-64`} value={q} onChange={(e) => setQ(e.target.value)} placeholder="PJT 코드 · 이름 · 심의건" aria-label="셋업 문서 찾기" />
        </div>
        {docs === null ? <div className="p-6"><Loader2 className="animate-spin text-slate-400" /></div> : !shown.length ? (
          <p className="p-8 text-center text-sm text-slate-400">{list.length ? '조건에 맞는 문서가 없습니다.' : '아직 셋업 문서가 없습니다. 「새 셋업 문서」로 시작하세요.'}</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[960px] text-sm">
              <thead><tr className="text-left text-xs text-slate-500 bg-slate-50">
                <th className="px-3 py-2">PJT 코드 · 문서</th><th className="px-3 py-2">출처</th><th className="px-3 py-2">템플릿</th><th className="px-3 py-2">대수</th>
                <th className="px-3 py-2">장비 줄 키</th><th className="px-3 py-2">상태</th><th className="px-3 py-2">수정</th>
              </tr></thead>
              <tbody>
                {shown.map((d) => (
                  <tr key={d.id} className={`border-t border-slate-100 hover:bg-slate-50 cursor-pointer ${d.pjt_missing ? 'bg-orange-50/50' : ''}`} onClick={() => setOpen(d.id)}>
                    <td className="px-3 py-2.5"><PjtCell doc={d} /><div><button className="text-[13px] hover:underline" style={{ color: ACCENT }}>{d.title}</button></div></td>
                    <td className="px-3 py-2.5"><SourceBadge doc={d} /><div className="text-xs text-slate-500 mt-0.5">{d.case_title || d.site || d.kind}</div></td>
                    <td className="px-3 py-2.5 text-slate-700">{d.product || '–'}</td>
                    <td className="px-3 py-2.5">{d.units}</td>
                    <td className="px-3 py-2.5">
                      {d.sn_filled > 0 ? (
                        <span className="flex items-center gap-2"><span className="w-16 h-1.5 rounded bg-slate-200 overflow-hidden"><span className="block h-1.5 bg-cyan-600" style={{ width: `${Math.round(d.sn_filled / Math.max(1, d.units) * 100)}%` }} /></span>
                          <span className="text-xs font-semibold text-cyan-700">S/N {d.sn_filled} / {d.units}</span></span>
                      ) : <span className={`text-xs rounded px-2 py-0.5 ${d.pjt_missing ? 'bg-orange-100 text-orange-800' : 'bg-slate-100 text-slate-700'}`}>{d.pjt_missing ? 'PJT 코드 대기' : '임시'} + HOSTNAME</span>}
                    </td>
                    <td className="px-3 py-2.5"><span className={`text-xs font-semibold ${STATUS_CLS[d.status]}`}>{d.status_label}</span>
                      {d.status !== 'DRAFT' && d.status !== 'DONE' && <div className="text-[11px] text-slate-500">→ {NEXT_LABEL[d.next_step]}</div>}</td>
                    <td className="px-3 py-2.5 text-xs text-slate-500">{fmtDate(d.updated_at)}<div>{d.created_by}</div></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {creating && <NewDoc onClose={() => setCreating(false)} showToast={showToast} onCreated={(doc) => { setCreating(false); load(); setOpen(doc.id); }} />}
    </div>
  );
}

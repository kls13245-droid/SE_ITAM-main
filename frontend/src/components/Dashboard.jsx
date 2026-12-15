import { useEffect, useMemo, useState } from 'react';
import { createPortal } from 'react-dom';
import { primaryIp, serverIps } from '../utils/server';
import { apiJson } from '../api/client';
import { IncidentCountsTable } from './IncidentReports';
import {
  ArrowUpRight, ArrowRight, MapPin, ChevronRight, X, CheckCircle2, CircleDot, Circle, Server, Wrench, FileText, Sparkles, Pencil,
} from 'lucide-react';

/*
 * 대시보드 (2026-12-10 시안: 생애주기 흐름)
 *  ① 생애주기 리본 5단계: ADB 심의 → 발주·납품 비교 → 셋업 대기·유휴 → 정상 운영 → 장애·점검
 *  ② 왼쪽 집중 관리 대상(장애·점검 / 셋업 대기 / 자동 배치) — 줄을 누르면 오른쪽 드로어에서 상세
 *  ③ 오른쪽 자산 운영 분포 · 올해 장애·유지보수 처리율 · 연도별 ADB 심의
 *  (예전 아래쪽 상세 표 2개는 오른쪽 카드와 겹쳐 뺌: 건수 표 '표 수정'은 처리율 카드의 「건수 수정」 창으로,
 *   심의 현황판의 진행·완료 숫자 누르기는 연도별 줄의 숫자로 옮김)
 */

const STATUS = {
  OPER: { label: '정상 운영', badge: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  MAINT: { label: '장애·점검', badge: 'bg-rose-50 text-rose-600 border-rose-200' },
  WAIT: { label: '셋업 대기', badge: 'bg-amber-50 text-amber-700 border-amber-200' },
  IDLE: { label: '유휴', badge: 'bg-slate-100 text-slate-600 border-slate-200' },
  SETUP: { label: '셋업 진행', badge: 'bg-sky-50 text-sky-700 border-sky-200' },
  HOLD: { label: '셋업 보류', badge: 'bg-orange-50 text-orange-700 border-orange-200' },
};
const SETUP_STAGE = ['WAIT', 'SETUP', 'HOLD'];
const isAuto = (s) => /자동\s*배치/.test(s.description || '');
const uRange = (s) => {
  const a = Number(s.start_u) || 0; const n = Number(s.size_u) || 1;
  return n > 1 ? `U${a}–U${a + n - 1} (${n}U)` : `U${a} (1U)`;
};
const pct = (a, b) => (b > 0 ? Math.round((a / b) * 1000) / 10 : 0);
const today = () => { const d = new Date(); return `${d.getFullYear()}.${String(d.getMonth() + 1).padStart(2, '0')}.${String(d.getDate()).padStart(2, '0')}`; };

const card = 'bg-white rounded-2xl border border-slate-200/80 shadow-[0_1px_2px_rgba(15,23,42,0.04)]';
const num = 'font-mono tabular-nums';

function Stage({ no, title, value, unit, sub, subCls = 'text-slate-500', tone = 'slate', onClick, children, live }) {
  const tones = {
    slate: 'border-slate-200/80 bg-slate-50/50 hover:bg-white hover:border-slate-400',
    amber: 'border-slate-200/80 bg-slate-50/50 hover:bg-white hover:border-amber-400',
    indigo: 'border-slate-200/80 bg-slate-50/50 hover:bg-white hover:border-indigo-400',
    emerald: 'border-emerald-200/80 bg-emerald-50/40 hover:bg-emerald-50/70',
    rose: 'border-rose-200 bg-rose-50/40 hover:bg-rose-50/80',
  };
  const head = { emerald: 'text-emerald-700', rose: 'text-rose-700' }[tone] || 'text-slate-500';
  return (
    <button onClick={onClick} className={`text-left p-4 rounded-xl border transition-all group ${tones[tone]}`}>
      <div className={`flex items-center justify-between text-xs font-semibold mb-2 ${head}`}>
        <span>{no}. {title}</span>
        {live ? <span className="w-2 h-2 rounded-full bg-rose-500 animate-pulse" />
          : <ArrowUpRight size={14} className="text-slate-300 group-hover:text-slate-700" />}
      </div>
      <div className="flex items-baseline gap-1.5">
        <span className={`text-2xl font-extrabold ${num} ${tone === 'rose' ? 'text-rose-600' : 'text-slate-900'}`}>{value ?? '–'}</span>
        <span className="text-xs text-slate-500">{unit}</span>
      </div>
      {children || <div className={`mt-2 text-[11px] font-medium ${subCls}`}>{sub}</div>}
    </button>
  );
}

// ADB 심의 연도 줄을 펼치면 나오는 심의건 한 줄 (2026-12-10). 누르면 ADB 심의 화면에서 그 심의건을 연다
const REVIEW_BADGE = {
  DRAFT: 'bg-slate-100 text-slate-600 border-slate-200', REVIEW: 'bg-blue-50 text-blue-700 border-blue-200',
  APPROVED: 'bg-emerald-50 text-emerald-700 border-emerald-200', PURCHASE: 'bg-amber-50 text-amber-700 border-amber-200',
  REJECTED: 'bg-rose-50 text-rose-600 border-rose-200', RECEIVED: 'bg-violet-50 text-violet-700 border-violet-200',
  DONE: 'bg-violet-50 text-violet-700 border-violet-200',
};
const shortDate = (iso) => { if (!iso) return ''; const d = new Date(iso); return `${d.getMonth() + 1}/${d.getDate()}`; };

function CaseRow({ c, onOpen }) {
  const done = c.stage === 'DONE';
  return (
    <button onClick={() => onOpen(c.id)} className="w-full text-left px-3 py-2.5 hover:bg-white flex items-center gap-3 group">
      <span className={`shrink-0 w-16 text-center px-1.5 py-0.5 rounded-md border text-[11px] font-semibold ${REVIEW_BADGE[c.status] || REVIEW_BADGE.DRAFT}`}>{c.status_label}</span>
      <span className="min-w-0 flex-1">
        <span className={`block font-semibold truncate group-hover:text-violet-700 ${done ? 'text-slate-500' : 'text-slate-800'}`}>{c.title}</span>
        <span className="block text-[11px] text-slate-400 truncate">
          {[c.line, c.product, c.projects?.length ? `과제 ${c.projects.length}개` : ''].filter(Boolean).join(' · ') || '\u00a0'}
        </span>
      </span>
      <span className="hidden sm:block shrink-0 text-[11px] text-slate-500">구매 사양 <span className={num}>{c.item_count}</span>줄</span>
      <span className="hidden md:block shrink-0 text-[11px] text-slate-400 w-24 text-right">{shortDate(c.updated_at)}{c.created_by ? ` · ${c.created_by}` : ''}</span>
      <ChevronRight size={14} className="shrink-0 text-slate-300 group-hover:text-slate-700" />
    </button>
  );
}

function Drawer({ item, open, onClose, onOpenServer, onOpenIncidents }) {
  const [tab, setTab] = useState('info');
  const s = item || {};
  const st = STATUS[s.status] || STATUS.IDLE;
  const specs = Object.entries(s.specs || {}).filter(([k, v]) => v && !/ip$/i.test(k) && k !== 'serial_number');
  const steps = [
    ['랙 실장', 'done'],
    ['셋업', SETUP_STAGE.includes(s.status) ? 'now' : 'done'],
    ['정상 운영', s.status === 'OPER' ? 'now' : SETUP_STAGE.includes(s.status) ? 'todo' : s.status === 'MAINT' ? 'warn' : 'todo'],
  ];
  const row = (k, v, cls = 'text-slate-800 font-semibold') => (
    <div className="flex justify-between gap-4 p-3.5"><span className="text-slate-500 shrink-0">{k}</span><span className={`text-right break-all ${cls}`}>{v || <span className="text-slate-300 font-normal">—</span>}</span></div>
  );
  // body로 띄운다 (main의 z-0 쌓임 맥락에 갇히면 상단 바 아래로 깔림)
  return createPortal(
    <>
      <div onClick={onClose} className={`fixed inset-0 z-40 bg-slate-900/25 backdrop-blur-[2px] transition-opacity ${open ? 'opacity-100' : 'opacity-0 pointer-events-none'}`} />
      <aside className={`fixed top-0 right-0 z-50 h-full w-full max-w-lg bg-white border-l border-slate-200 shadow-2xl flex flex-col transition-transform duration-300 ease-[cubic-bezier(0.16,1,0.3,1)] ${open ? 'translate-x-0' : 'translate-x-full'}`}>
        {item && <>
          <div className="px-6 py-5 border-b border-slate-100 flex items-start justify-between">
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <span className={`px-2 py-0.5 rounded-md text-[11px] font-bold border ${st.badge}`}>{st.label}</span>
                {isAuto(s) && <span className="px-2 py-0.5 rounded-md text-[11px] font-bold bg-rose-500 text-white">자동 배치</span>}
                <span className="font-mono text-xs text-slate-400">{s.serial_number || s.specs?.serial_number || 'S/N 없음'}</span>
              </div>
              <h2 className="text-xl font-extrabold text-slate-900 mt-1.5 tracking-tight font-mono truncate">{s.hostname}</h2>
              <p className="text-xs text-slate-500 mt-0.5">{s.locationPath} · {uRange(s)}</p>
            </div>
            <button onClick={onClose} className="p-2 rounded-xl text-slate-400 hover:text-slate-800 hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
          </div>

          <div className="px-6 py-3 bg-slate-50/80 border-b border-slate-100 flex items-center gap-2 text-[11px] font-semibold">
            {steps.map(([label, state], i) => (
              <span key={label} className="flex items-center gap-2">
                {i > 0 && <span className="text-slate-300">→</span>}
                <span className={`flex items-center gap-1 ${{ done: 'text-emerald-600', now: 'text-orange-600 font-bold', warn: 'text-rose-600 font-bold', todo: 'text-slate-400' }[state]}`}>
                  {state === 'done' ? <CheckCircle2 size={13} /> : state === 'todo' ? <Circle size={13} /> : <CircleDot size={13} />}
                  {state === 'warn' ? '장애·점검' : label}
                </span>
              </span>
            ))}
          </div>

          <div className="px-6 border-b border-slate-100 flex gap-6 text-xs font-semibold">
            {[['info', '자산·위치 정보'], ['spec', '사양'], ['note', '설명·메모']].map(([k, l]) => (
              <button key={k} onClick={() => setTab(k)} className={`py-3 -mb-px border-b-2 ${tab === k ? 'border-slate-900 text-slate-900' : 'border-transparent text-slate-400 hover:text-slate-700'}`}>{l}</button>
            ))}
          </div>

          <div className="p-6 overflow-y-auto flex-1 space-y-5 text-xs">
            {tab === 'info' && <>
              {(s.status === 'MAINT' || SETUP_STAGE.includes(s.status)) && (
                <div className={`p-4 rounded-xl border leading-relaxed ${s.status === 'MAINT' ? 'bg-rose-50/70 border-rose-200/80 text-rose-800' : 'bg-amber-50/70 border-amber-200/80 text-amber-800'}`}>
                  <strong className="block font-bold mb-1">{s.status === 'MAINT' ? '장애·점검 대상' : st.label}</strong>
                  {s.description || (s.status === 'MAINT' ? '등록된 장애 내용이 없습니다.' : '랙에 실장되었고 셋업을 기다리는 장비입니다.')}
                </div>
              )}
              <div className="rounded-xl border border-slate-200/80 divide-y divide-slate-100">
                {row('호스트명', s.hostname, 'font-mono font-bold text-slate-900')}
                {row('모델', s.model_name)}
                {row('시리얼 번호', s.serial_number || s.specs?.serial_number, 'font-mono text-slate-800')}
                {row('IP', serverIps(s).join(', '), 'font-mono font-bold text-blue-600')}
                {row('OS', s.os_version)}
                {row('도입 연도', s.setup_year)}
                {row('랙 위치', s.locationPath)}
                {row('랙 유닛', uRange(s), 'font-mono font-bold text-orange-600')}
              </div>
            </>}
            {tab === 'spec' && (specs.length ? (
              <div className="rounded-xl border border-slate-200/80 divide-y divide-slate-100">
                {specs.map(([k, v]) => <div key={k}>{row(k.toUpperCase(), String(v), 'font-mono text-slate-800')}</div>)}
              </div>
            ) : <p className="text-slate-400 text-center py-10">등록된 사양이 없습니다.</p>)}
            {tab === 'note' && (
              <div className="p-4 rounded-xl bg-slate-50 border border-slate-200/80 whitespace-pre-wrap leading-relaxed text-slate-700">{s.description || '설명이 없습니다.'}</div>
            )}
          </div>

          <div className="p-4 border-t border-slate-100 bg-slate-50/70 flex items-center gap-3">
            <button onClick={() => { onClose(); onOpenIncidents(); }} className="px-4 py-2.5 rounded-xl bg-white border border-slate-200 hover:bg-slate-50 text-slate-700 font-semibold text-xs">
              장애·유지보수 보고
            </button>
            <button onClick={() => { onClose(); onOpenServer(s); }} className="flex-1 py-2.5 px-4 rounded-xl bg-slate-900 hover:bg-orange-600 text-white font-semibold text-xs flex items-center justify-center gap-1.5 transition-colors">
              <Server size={14} /> 랙 실장도에서 열기
            </button>
          </div>
        </>}
      </aside>
    </>,
    document.body,
  );
}

export default function Dashboard({ stats, onOpenStatus, onOpenReviews, onOpenReview, onOpenIncidents, onOpenReceiving, onOpenServer, showToast }) {
  const [board, setBoard] = useState(null);
  const [boardError, setBoardError] = useState('');
  const [cases, setCases] = useState([]);
  const [openYear, setOpenYear] = useState(undefined); // undefined = 처음엔 가장 최근 연도를 펼쳐 둠
  useEffect(() => {
    apiJson('/api/reviews/').then(d => { setBoard(d.board); setCases(d.items || []); }).catch(err => setBoardError(err.message));
  }, []);
  const [inc, setInc] = useState(null); // { year, counts }
  const [incError, setIncError] = useState('');
  const loadInc = () => apiJson('/api/incidents/baseline/').then(setInc).catch(err => setIncError(err.message));
  useEffect(() => { loadInc(); }, []);
  const [projects, setProjects] = useState(null);
  useEffect(() => { apiJson('/api/receiving/projects/').then(d => setProjects(d.projects || [])).catch(() => setProjects([])); }, []);

  const [editInc, setEditInc] = useState(false);
  const [filter, setFilter] = useState('all');
  const [picked, setPicked] = useState(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  const queue = useMemo(() => {
    const all = [...stats.maintList, ...(stats.waitList || [])];
    return {
      all, maint: stats.maintList, wait: stats.waitList || [], auto: all.filter(isAuto),
    };
  }, [stats]);
  const shown = queue[filter];

  // 리본 숫자
  const revProgress = board?.all?.PROGRESS ?? null;
  const latestYear = board?.years?.find(y => y.year);
  const recvOpen = projects ? projects.filter(p => p.status !== 'DONE').length : null;
  const recvDone = projects ? projects.length - recvOpen : 0;
  const incSum = inc ? inc.counts.reduce((t, r) => ({ total: t.total + r.total, done: t.done + r.done, in_progress: t.in_progress + r.in_progress, waiting: t.waiting + r.waiting }), { total: 0, done: 0, in_progress: 0, waiting: 0 }) : null;
  const total = stats.totalServers;
  const operPct = pct(stats.operCount, total);

  const pills = [['all', '전체', queue.all.length], ['maint', '장애·점검', queue.maint.length], ['wait', '셋업 대기', queue.wait.length], ['auto', '자동 배치', queue.auto.length]];
  const dist = [
    ['OPER', '정상 운영 (OPER)', stats.operCount, 'bg-emerald-500'],
    ['MAINT', '장애·점검 (MAINT)', stats.maintCount, 'bg-rose-500'],
    ['IDLE', '유휴 자산 (IDLE)', stats.idleCount, 'bg-slate-400'],
    ['WAIT', '셋업 대기 (WAIT)', stats.waitCount, 'bg-amber-400'],
  ];

  return (
    <div className="flex-1 max-w-[1440px] mx-auto w-full space-y-6 pb-6">
      {/* ① 생애주기 리본 */}
      <section className={`${card} p-5 sm:p-6`}>
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-5">
          <div>
            <h1 className="text-base font-bold text-slate-900">인프라 생애주기 현황 <span className="font-medium text-slate-400">· 심의부터 유지보수까지</span></h1>
            <p className="text-xs text-slate-500 mt-0.5">ADB 심의 → 발주·납품 비교 → 랙 실장·셋업 → 운영 → 장애·유지보수 흐름을 한 화면에서 봅니다. 카드를 누르면 해당 화면으로 갑니다.</p>
          </div>
          <span className="px-2.5 py-1 rounded-lg bg-slate-100 text-slate-600 font-medium text-xs self-start sm:self-auto whitespace-nowrap">기준일 {today()}</span>
        </div>
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
          <Stage no="01" title="ADB 심의" value={revProgress} unit="건 진행중" onClick={() => onOpenReviews(null)}
            sub={latestYear ? `${latestYear.year}년 ${latestYear.total}건 (진행 ${latestYear.PROGRESS})` : '심의 현황 불러오는 중'} subCls="text-violet-600" />
          <Stage no="02" title="발주·납품 비교" tone="amber" value={recvOpen} unit="건 대조중" onClick={onOpenReceiving}
            sub={projects ? `완료 ${recvDone}건 · 전체 ${projects.length}건` : '불러오는 중'} subCls="text-amber-600" />
          <Stage no="03" title="셋업 대기·유휴" tone="indigo" value={stats.waitCount + stats.idleCount} unit="대"
            onClick={() => onOpenStatus(stats.waitCount > 0 ? 'WAIT' : 'IDLE')}
            sub={`셋업 대기 ${stats.waitCount} · 유휴 ${stats.idleCount}`} />
          <Stage no="04" title="정상 운영 (OPER)" tone="emerald" value={stats.operCount} unit={`/ ${total} 대`} onClick={() => onOpenStatus('OPER')}>
            <div className="flex items-center gap-2 mt-2.5">
              <div className="flex-1 bg-emerald-200/60 h-1.5 rounded-full overflow-hidden"><div className="bg-emerald-500 h-full rounded-full" style={{ width: `${operPct}%` }} /></div>
              <span className={`text-[11px] font-bold text-emerald-700 ${num}`}>{Math.round(operPct)}%</span>
            </div>
          </Stage>
          <div className="col-span-2 lg:col-span-1 grid">
            <Stage no="05" title="장애·점검" tone="rose" live={stats.maintCount > 0} value={stats.maintCount} unit="대 관리대상"
              onClick={() => (stats.maintCount > 0 ? onOpenStatus('MAINT') : onOpenIncidents())}
              sub={incSum ? `${inc.year}년 장애·유지보수 진행 ${incSum.in_progress} · 보류 ${incSum.waiting}` : '건수 불러오는 중'} subCls="text-rose-600" />
          </div>
        </div>
      </section>

      {/* ② 요약: 자산 운영 분포 · 장애·유지보수 처리율 / ADB 심의(연도별 + 진행 중 목록)는 전체 폭 (2026-12-10) */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-stretch">
        <div className={`${card} p-5 sm:p-6 h-full`}>
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-sm font-bold text-slate-900">자산 운영 분포</h3>
            <span className={`${num} text-xs font-semibold text-slate-500`}>TOTAL {total}</span>
          </div>
          <div className="h-3 w-full bg-slate-100 rounded-full overflow-hidden flex gap-0.5 mb-5">
            {total > 0 && dist.map(([k, l, n, c]) => n > 0 && <div key={k} className={`${c} h-full`} style={{ width: `${pct(n, total)}%` }} title={`${l} ${n}대`} />)}
          </div>
          <div className="text-xs divide-y divide-slate-100">
            {dist.map(([k, l, n, c]) => (
              <button key={k} onClick={() => n > 0 && onOpenStatus(k)} disabled={!n}
                className="w-full flex items-center justify-between py-2 hover:bg-slate-50 -mx-1 px-1 rounded disabled:hover:bg-transparent">
                <span className="flex items-center gap-2 font-medium text-slate-600"><span className={`w-2.5 h-2.5 rounded-sm ${c}`} />{l}</span>
                <span className={`${num} font-bold ${k === 'MAINT' && n ? 'text-rose-600' : n ? 'text-slate-900' : 'text-slate-300'}`}>
                  {n} <span className="font-sans font-normal text-slate-400">대 · {pct(n, total)}%</span>
                </span>
              </button>
            ))}
          </div>
        </div>
        <div className={`${card} p-5 sm:p-6 h-full`}>
            <div>
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-sm font-bold text-slate-900 flex items-center gap-1.5"><Wrench size={14} className="text-rose-500" />{inc ? `${inc.year}년 ` : ''}장애·유지보수 처리율</h3>
                <span className="flex items-center gap-2">
                  {incSum && <span className={`text-xs font-bold text-emerald-600 ${num}`}>{pct(incSum.done, incSum.total)}% 완료</span>}
                  {inc && <button onClick={() => setEditInc(true)} className="text-xs font-semibold text-slate-500 hover:text-slate-900 inline-flex items-center gap-1" title="건수 표를 직접 고칩니다"><Pencil size={12} />건수 수정</button>}
                </span>
              </div>
              {incError ? <p className="text-xs text-rose-600">불러오지 못했습니다: {incError}</p>
                : !inc ? <p className="text-xs text-slate-400">불러오는 중...</p>
                : (
                  <div className={`grid gap-2 text-center`} style={{ gridTemplateColumns: `repeat(${Math.min(inc.counts.length, 3)}, minmax(0,1fr))` }}>
                    {inc.counts.map(r => {
                      const left = r.total - r.done;
                      return (
                        <button key={r.kind} onClick={onOpenIncidents} className="p-3 rounded-xl bg-slate-50 border border-slate-100 hover:border-slate-300 transition-colors">
                          <div className="text-[11px] text-slate-500 mb-1 truncate">{r.label}</div>
                          <div className={`${num} text-base font-extrabold ${left ? 'text-slate-900' : 'text-emerald-600'}`}>{r.done}<span className="text-xs font-normal text-slate-400">/{r.total}</span></div>
                          <div className={`text-[10px] font-semibold mt-0.5 ${left ? 'text-amber-600' : 'text-emerald-600'}`}>
                            {left ? `진행 ${r.in_progress} · 보류 ${r.waiting}` : r.total ? '100% 완료' : '건 없음'}
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
            </div>
        </div>
        <div className={`${card} p-5 sm:p-6 h-full lg:col-span-2`}>
            <div>
              <div className="flex items-center justify-between mb-3">
                <h3 className="text-sm font-bold text-slate-900 flex items-center gap-1.5"><FileText size={14} className="text-violet-500" />ADB 심의 (연도별)</h3>
                <button onClick={() => onOpenReviews(null)} className="text-xs font-semibold text-violet-600 hover:underline">전체 보기</button>
              </div>
              {boardError ? <p className="text-xs text-rose-600">불러오지 못했습니다: {boardError}</p>
                : !board ? <p className="text-xs text-slate-400">불러오는 중...</p>
                : board.years.length === 0 ? <p className="text-xs text-slate-400">심의건이 없습니다.</p>
                : (
                  <div className="space-y-2 text-xs">
                    {board.years.slice(0, 4).map((y, i) => {
                      const key = y.year || 'none';
                      const isOpen = openYear === undefined ? i === 0 : openYear === key;
                      const list = cases.filter(c => (c.year || '') === (y.year || ''))
                        .sort((a, b) => (a.stage === b.stage ? String(b.updated_at || '').localeCompare(String(a.updated_at || '')) : a.stage === 'PROGRESS' ? -1 : 1));
                      const stageBtn = (stage, label, n, cls) => (
                        <button onClick={() => onOpenReviews({ year: y.year, stage })} disabled={!n}
                          className={`px-1.5 py-0.5 rounded-md hover:bg-white disabled:hover:bg-transparent disabled:text-slate-300 ${cls}`}
                          title={`ADB 심의 화면에서 ${y.year || '연도 없음'} ${label} 심의건만 보기`}>{label} <span className={num}>{n}</span></button>
                      );
                      return (
                        <div key={key} className={`rounded-xl border ${isOpen ? 'border-violet-200 bg-violet-50/40' : i === 0 ? 'bg-violet-50/50 border-violet-100' : 'bg-slate-50 border-slate-100'}`}>
                          <div className="flex items-center justify-between gap-2 p-1.5 pl-1.5">
                            <button onClick={() => setOpenYear(isOpen ? null : key)} aria-expanded={isOpen}
                              className="flex items-center gap-1.5 flex-1 min-w-0 text-left px-1 py-0.5 rounded-md font-semibold text-slate-800 hover:text-violet-700">
                              <ChevronRight size={14} className={`shrink-0 text-slate-400 transition-transform ${isOpen ? 'rotate-90 text-violet-500' : ''}`} />
                              {y.year ? `${y.year}년` : '연도 없음'}
                              {!isOpen && list.length > 0 && <span className="font-normal text-slate-400 truncate">· {list.filter(c => c.stage === 'PROGRESS').length ? `진행 중 ${list.filter(c => c.stage === 'PROGRESS').length}건 보기` : '목록 보기'}</span>}
                            </button>
                            <span className="flex items-center gap-0.5">
                              {stageBtn('PROGRESS', '진행', y.PROGRESS, 'text-blue-600')}
                              {stageBtn('DONE', '완료', y.DONE, 'text-emerald-600')}
                            </span>
                            <span className={`${num} font-bold px-1.5 ${i === 0 ? 'text-violet-600' : 'text-slate-700'}`}>{y.total} 건</span>
                          </div>
                          {isOpen && (
                            <div className="mx-1.5 mb-1.5 rounded-lg border border-slate-100 bg-slate-50/60 divide-y divide-slate-100 max-h-[360px] overflow-y-auto">
                              {list.length ? list.map(c => <CaseRow key={c.id} c={c} onOpen={onOpenReview} />)
                                : <p className="px-3 py-4 text-center text-slate-400">이 연도의 심의건이 없습니다.</p>}
                            </div>
                          )}
                        </div>
                      );
                    })}
                    <p className="text-[11px] text-slate-400 pt-0.5">연도를 누르면 그 해 심의건이 펼쳐지고, 한 건을 누르면 바로 열립니다. 진행·완료 숫자는 ADB 심의 화면에서 그 심의건만 보여 줍니다.</p>
                  </div>
                )}
            </div>
        </div>
      </div>

      {/* ③ 집중 관리 대상 */}
      <section className={`${card} overflow-hidden`}>
        <div className="p-5 sm:p-6 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <h2 className="text-base font-bold text-slate-900">집중 관리 대상</h2>
              <span className={`px-2 py-0.5 rounded-full text-xs font-bold bg-rose-50 text-rose-600 border border-rose-200/70 ${num}`}>{queue.all.length}</span>
            </div>
            <p className="text-xs text-slate-500 mt-1">장애·점검과 셋업 대기 장비입니다. 줄을 누르면 오른쪽에서 상세를 보고 랙 실장도로 바로 갈 수 있습니다.</p>
          </div>
          <div className="flex items-center gap-1 bg-slate-100 p-1 rounded-xl text-xs font-semibold self-start shrink-0">
            {pills.map(([k, l, n]) => (
              <button key={k} onClick={() => setFilter(k)}
                className={`px-3 py-1.5 rounded-lg transition-all whitespace-nowrap ${filter === k ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-900'}`}>
                {l}{k !== 'all' && <span className={`ml-1 ${num} text-slate-400`}>{n}</span>}
              </button>
            ))}
          </div>
        </div>

        <div className="divide-y divide-slate-100 max-h-[460px] overflow-y-auto">
          {shown.length === 0 ? (
            <div className="p-12 text-center text-xs text-slate-400">
              <CheckCircle2 size={22} className="mx-auto mb-2 text-emerald-400" />
              {filter === 'all' ? '지금 관리할 장비가 없습니다.' : '이 조건에 맞는 장비가 없습니다.'}
            </div>
          ) : shown.map(s => {
            const st = STATUS[s.status] || STATUS.IDLE;
            return (
              <button key={s.id} onClick={() => { setPicked(s); setDrawerOpen(true); }} className="w-full text-left p-4 sm:px-6 hover:bg-slate-50/90 transition-colors group flex flex-col sm:flex-row sm:items-center justify-between gap-3">
                <div className="space-y-1.5 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="font-bold text-sm text-slate-900 group-hover:text-orange-600 transition-colors font-mono">{s.hostname}</span>
                    {primaryIp(s) && <span className={`${num} text-[11px] text-slate-500 bg-slate-100 px-2 py-0.5 rounded-md`}>{primaryIp(s)}</span>}
                    <span className="text-xs text-slate-400">{s.model_name}</span>
                  </div>
                  <div className="flex items-center gap-1.5 text-xs text-slate-500 min-w-0">
                    <MapPin size={13} className="text-slate-400 shrink-0" />
                    <span className="truncate">{s.locationPath} · <strong className={`${num} text-slate-700`}>{uRange(s)}</strong></span>
                  </div>
                  <div className="flex items-center gap-1.5 flex-wrap pt-0.5">
                    <span className={`text-[11px] font-semibold px-2 py-0.5 rounded-md border ${st.badge}`}>{st.label}</span>
                    {isAuto(s) && <span className="text-[11px] font-semibold px-2 py-0.5 rounded-md bg-rose-500 text-white inline-flex items-center gap-1"><Sparkles size={11} />자동 배치</span>}
                    {s.description && <span className="text-[11px] text-slate-500 truncate max-w-[420px]">{s.description}</span>}
                  </div>
                </div>
                <span className="text-xs font-semibold text-slate-400 group-hover:text-slate-900 transition-colors flex items-center gap-0.5 self-end sm:self-center shrink-0">
                  상세 <ChevronRight size={15} />
                </span>
              </button>
            );
          })}
        </div>

        <div className="px-6 py-3.5 bg-slate-50/70 border-t border-slate-100 flex items-center justify-between gap-3 text-xs">
          <span className="text-slate-500">
            {queue.auto.length > 0 ? `현장 장비에서 자동 배치된 장비 ${queue.auto.length}대 — 실제 위치를 랙 실장도에서 확인해 주세요.` : '자동 배치로 들어온 장비는 없습니다.'}
          </span>
          {stats.maintCount > 0 && (
            <button onClick={() => onOpenStatus('MAINT')} className="font-semibold text-slate-900 hover:text-orange-600 flex items-center gap-1 transition-colors shrink-0">
              장애·점검 목록 전체 <ArrowRight size={14} />
            </button>
          )}
        </div>
      </section>

      {editInc && inc && createPortal(
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4">
          <div onClick={() => setEditInc(false)} className="absolute inset-0 bg-slate-900/25 backdrop-blur-[2px]" />
          <div className="relative w-full max-w-2xl bg-white rounded-2xl border border-slate-200 shadow-2xl p-5 sm:p-6">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-sm font-bold text-slate-900">{inc.year}년 장애·유지보수 건수 수정</h3>
              <button onClick={() => setEditInc(false)} className="p-1.5 rounded-lg text-slate-400 hover:text-slate-800 hover:bg-slate-100" aria-label="닫기"><X size={16} /></button>
            </div>
            <IncidentCountsTable counts={inc.counts} year={inc.year} onSaved={loadInc} showToast={showToast} />
          </div>
        </div>,
        document.body,
      )}
      <Drawer key={picked?.id ?? 'none'} item={picked} open={drawerOpen} onClose={() => setDrawerOpen(false)} onOpenServer={onOpenServer} onOpenIncidents={onOpenIncidents} />
    </div>
  );
}

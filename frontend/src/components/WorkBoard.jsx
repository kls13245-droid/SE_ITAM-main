import { useEffect, useMemo, useState } from 'react';
import { SquareKanban, Search, X, ExternalLink, AlertTriangle, RefreshCw, Clock, MapPin, ArrowRight } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';

/*
 * 작업 보드.
 * MiSM 현황은 카드를 다른 칸으로 끌어 놓으면 원래 메뉴의 상태가 바뀐다 (2026-12-11, /api/workboard/move/).
 * 카드마다 옮길 수 있는 칸(moves)은 서버가 정한다 (장애·유지보수 4칸 모두, 셋업 대기↔진행, 심의 진행↔완료).
 * /api/workboard/ 가 돌려주는 칸(columns)·종류(types)·카드(tasks)를 그대로 그린다.
 *  - MiSM 현황 (기본): 장애·유지보수 / 셋업 / 심의건을 대기·진행·보류·완료로. 카드에서 「MiSM에서 열기」로 해당 화면 이동
 *  - 팀 작업 보드: Claude 팀 작업 보드 사본. 서버가 몇 시간마다 새 사본을 받아 온다 (2026-12-16). 새로고침 버튼 = 지금 받기
 * 칸·종류는 서버가 정하므로, 나중에 종류(예: 입고)를 더해도 이 화면은 고치지 않아도 된다.
 */

const COL_STYLE = {
  todo: { dot: 'bg-slate-400', head: 'text-slate-600' },
  wait: { dot: 'bg-amber-500', head: 'text-amber-700' },
  doing: { dot: 'bg-emerald-500', head: 'text-emerald-700' },
  review: { dot: 'bg-amber-500', head: 'text-amber-700' },
  hold: { dot: 'bg-slate-400', head: 'text-slate-600' },
  done: { dot: 'bg-blue-600', head: 'text-blue-700' },
};
const TYPE_STYLE = {
  incident: 'bg-red-50 text-red-700 border-red-200',
  setup: 'bg-amber-50 text-amber-700 border-amber-200',
  review: 'bg-violet-50 text-violet-700 border-violet-200',
  team: 'bg-sky-50 text-sky-700 border-sky-200',
};
const HUES = ['bg-teal-600', 'bg-orange-600', 'bg-indigo-600', 'bg-lime-700', 'bg-fuchsia-700', 'bg-sky-700'];
const DONE_LIMIT = 8;
const SOURCES = [{ key: 'itam', label: 'MiSM 현황' }, { key: 'sample', label: '팀 작업 보드' }];

const ago = (t) => {
  if (!t) return '';
  const m = Math.floor((Date.now() - t) / 60000);
  if (m < 1) return '방금';
  if (m < 60) return `${m}분 전`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}시간 전`;
  return `${Math.floor(h / 24)}일 전`;
};
const dayKey = (ms) => { const d = new Date(ms); return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`; };
// 기록의 날짜: 적힌 날짜(date, 'YYYY-MM-DD')가 있으면 그것, 없으면 입력 시각
const logDay = (l) => (l.date ? (() => { const [y, m, d] = l.date.split('-').map(Number); return new Date(y, m - 1, d).getTime(); })() : l.at);
const dayLabel = (ms) => {
  const d = new Date(ms); d.setHours(0, 0, 0, 0);
  const t = new Date(); t.setHours(0, 0, 0, 0);
  const n = Math.round((t - d) / 864e5);
  return n === 0 ? '오늘' : n === 1 ? '어제' : `${d.getMonth() + 1}월 ${d.getDate()}일`;
};
const hm = (ms) => { const d = new Date(ms); return `${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`; };
const ddayText = (due) => {
  if (!due) return null;
  const [y, m, d] = due.split('-').map(Number);
  if (!y) return null;
  const t = new Date(); t.setHours(0, 0, 0, 0);
  const n = Math.round((new Date(y, m - 1, d) - t) / 864e5);
  return { n, text: n < 0 ? `${-n}일 지남` : n === 0 ? '오늘 마감' : `D-${n}` };
};
const linkLabel = (link) => {
  const m = link.match(/\/(?:issues|pull)\/(\d+)/);
  if (m) return `#${m[1]}`;
  if (/claude\.ai\/artifact/.test(link)) return '시안';
  return '링크';
};

function Avatar({ name, hue, size = 'w-6 h-6 text-[11px]' }) {
  return <span className={`${size} ${hue} rounded-full grid place-items-center text-white font-bold shrink-0`}>{(name || '·').trim()[0] || '·'}</span>;
}

export default function WorkBoard({ onOpen }) {
  const [source, setSource] = useState('itam');
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [who, setWho] = useState('all');
  const [type, setType] = useState('all');
  const [q, setQ] = useState('');
  const [onlyBlk, setOnlyBlk] = useState(false);
  const [allDone, setAllDone] = useState(false);
  const [openId, setOpenId] = useState(null);
  const [drag, setDrag] = useState(null);      // 끌고 있는 카드
  const [over, setOver] = useState(null);      // 놓으려는 칸
  const [toast, setToast] = useState(null);    // {text, error}
  useEffect(() => {
    if (!toast) return undefined;
    const h = setTimeout(() => setToast(null), toast.error ? 5000 : 2500);
    return () => clearTimeout(h);
  }, [toast]);

  const fetchBoard = (src, refresh) => apiJson(`/api/workboard/?source=${src}${refresh ? '&refresh=1' : ''}`)
    .then(d => { setData(d); setError(''); if (refresh && d.sync?.error) setToast({ text: d.sync.error, error: true }); })
    .catch(err => setError(err.message));
  const load = () => { setError(''); fetchBoard(source, source === 'sample'); };
  const switchSource = (src) => {
    if (src === source) return;
    setSource(src); setData(null); setWho('all'); setType('all'); setAllDone(false); setOpenId(null);
    fetchBoard(src);
  };
  useEffect(() => { fetchBoard('itam'); }, []);
  useEffect(() => {
    if (!openId) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') setOpenId(null); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [openId]);

  const members = useMemo(() => data?.members || [], [data]);
  const hue = (n) => { const i = members.indexOf(n); return i < 0 ? 'bg-slate-400' : HUES[i % HUES.length]; };
  const tasks = useMemo(() => data?.tasks || [], [data]);
  const logs = useMemo(() => data?.logs || [], [data]);
  const logsByTask = useMemo(() => {
    const m = {};
    for (const l of logs) if (l.taskId) (m[l.taskId] ||= []).push(l);
    return m;
  }, [logs]);

  const sourceTabs = (
    <div className="flex rounded-lg bg-white/10 p-0.5 text-xs" role="tablist" aria-label="보드 출처">
      {SOURCES.map(s => (
        <button key={s.key} role="tab" aria-selected={source === s.key} onClick={() => switchSource(s.key)}
          className={`px-3 py-1.5 rounded-md font-semibold ${source === s.key ? 'bg-white text-slate-900' : 'text-slate-300 hover:text-white'}`}>{s.label}</button>
      ))}
    </div>
  );

  if (error) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center gap-3 text-sm text-red-600">
        작업 보드를 불러오지 못했습니다: {error}
        <button onClick={load} className="px-3 py-1.5 rounded-lg border border-slate-300 text-slate-600 hover:bg-white inline-flex items-center gap-1"><RefreshCw size={14} /> 다시 불러오기</button>
      </div>
    );
  }
  if (!data) return <div className="flex-1 flex items-center justify-center text-sm text-slate-400">불러오는 중...</div>;

  const columns = data.columns;
  const types = data.types || [];
  const multiType = types.length > 1;
  const query = q.trim().toLowerCase();
  const visible = tasks.filter(t => (who === 'all' || t.who === who) && (type === 'all' || t.type === type)
    && (!onlyBlk || (t.blocked && t.status !== 'done'))
    && (!query || [t.title, t.note, t.link, t.why, t.place, t.sub].join(' ').toLowerCase().includes(query)));
  const visibleIds = new Set(visible.map(t => t.id));
  const filtering = who !== 'all' || type !== 'all' || !!query || onlyBlk;
  const feed = logs.filter(l => (filtering ? visibleIds.has(l.taskId) || (query && l.text.toLowerCase().includes(query)) : true)
    && (who === 'all' || l.who === who)).slice(0, 40);

  const openCount = tasks.filter(t => t.status !== 'done').length;
  const done = tasks.length - openCount;
  const pct = tasks.length ? Math.round((done / tasks.length) * 100) : 0;
  const blkAll = tasks.filter(t => t.blocked && t.status !== 'done').length;
  const opened = openId ? tasks.find(t => t.id === openId) : null;
  const colLabel = (k) => columns.find(c => c.key === k)?.label || k;
  const goOpen = (t) => { if (t.open && onOpen) { setOpenId(null); onOpen(t.open); } };

  // 끌어 놓기: 먼저 화면에서 옮겨 두고, 서버가 돌려준 보드로 바꾼다. 실패하면 되돌리고 이유를 보여 줌
  const canDrop = (t, col) => !!t && !data.readonly && (t.moves || []).includes(col) && t.status !== col;
  const moveCard = (t, col) => {
    if (!canDrop(t, col)) return;
    const before = data;
    setData({ ...data, tasks: data.tasks.map(x => (x.id === t.id ? { ...x, status: col } : x)) });
    apiJson('/api/workboard/move/', jsonBody('POST', { id: t.id, status: col }))
      .then(d => { setData(d); setToast({ text: `'${t.title}' → ${colLabel(col)}` }); })
      .catch(err => { setData(before); setToast({ text: err.message, error: true }); });
  };
  const endDrag = () => { setDrag(null); setOver(null); };

  const card = (t) => {
    const tl = logsByTask[t.id] || [];
    const last = tl[0];
    const dd = t.status === 'done' ? null : ddayText(t.due);
    const blk = t.blocked && t.status !== 'done';
    const movable = !data.readonly && (t.moves || []).length > 1;
    return (
      <button key={t.id} onClick={() => setOpenId(t.id)} draggable={movable}
        onDragStart={movable ? (e) => { setDrag(t); e.dataTransfer.effectAllowed = 'move'; try { e.dataTransfer.setData('text/plain', t.id); } catch { /* 일부 브라우저 */ } } : undefined}
        onDragEnd={endDrag}
        title={movable ? '끌어서 다른 칸에 놓으면 상태가 바뀝니다' : undefined}
        className={`w-full text-left bg-white rounded-xl border p-3 shadow-sm hover:border-blue-300 hover:shadow transition ${movable ? 'cursor-grab active:cursor-grabbing' : ''} ${drag?.id === t.id ? 'opacity-40' : ''} ${blk ? 'border-red-300 border-l-4 border-l-red-500' : 'border-slate-200'}`}>
        {(multiType || t.sub) && (
          <div className="flex flex-wrap items-center gap-1 mb-1.5">
            {multiType && <span className={`text-[10px] font-bold px-1.5 py-0.5 rounded border ${TYPE_STYLE[t.type] || TYPE_STYLE.team}`}>{t.type_label}</span>}
            {t.sub && <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">{t.sub}</span>}
          </div>
        )}
        <h4 className="text-sm font-semibold text-slate-800 leading-snug break-words">{t.title}</h4>
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 mt-2 text-xs text-slate-500">
          {t.who && <span className="inline-flex items-center gap-1.5 text-slate-700 font-medium"><Avatar name={t.who} hue={hue(t.who)} size="w-5 h-5 text-[10px]" />{t.who}</span>}
          {t.place && <span className="inline-flex items-center gap-0.5 min-w-0"><MapPin size={11} className="shrink-0" /><span className="truncate">{t.place}</span></span>}
          {dd && <span className={dd.n < 0 ? 'text-red-600 font-bold' : ''}>{dd.text}</span>}
          {t.link && <span className="text-blue-600 font-semibold">{linkLabel(t.link)}</span>}
        </div>
        {blk && <div className="mt-2 text-xs text-red-600 font-medium">막힘{t.why ? `: ${t.why}` : ''}</div>}
        {!blk && t.why && <div className="mt-2 text-xs text-slate-500">배경: {t.why}</div>}
        {last && (
          <div className="mt-2 text-xs bg-emerald-50 text-slate-700 rounded-lg px-2 py-1.5 leading-snug line-clamp-3">
            <b className="text-emerald-700 mr-1">{last.date ? last.date.slice(5).replace('-', '/') : ago(last.at)}</b>{last.text}
            {tl.length > 1 && <span className="text-slate-400"> · 기록 {tl.length}</span>}
          </div>
        )}
        {(t.date || t.updatedAt) && (
          <div className="mt-2 pt-1.5 border-t border-slate-100 text-[11px] text-slate-400 flex justify-between gap-2">
            <span>{t.date}</span>{t.updatedAt ? <span>{ago(t.updatedAt)} 갱신</span> : null}
          </div>
        )}
      </button>
    );
  };

  return (
    <div className="flex-1 flex flex-col gap-5 max-w-[1600px] mx-auto w-full min-w-0">
      {/* 제목 + 요약 */}
      <div className="bg-slate-900 text-white rounded-2xl p-5 shadow-sm">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <h2 className="text-2xl font-bold tracking-tight flex items-center gap-2"><SquareKanban size={24} className="text-sky-400" /> 작업 보드</h2>
            <p className="text-sm text-slate-300 mt-1">
              {data.source === 'itam'
                ? <>열린 업무 {openCount}건 · 완료 {done}건</>
                : <>전체 {tasks.length}개 중 {done}개 완료{blkAll ? <> · <span className="text-red-300 font-bold">막힘 {blkAll}개</span></> : ' · 막힘 없음'}</>}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            {sourceTabs}
            <span className={`px-2.5 py-1 rounded-full font-semibold border ${data.source === 'sample' ? 'bg-amber-400/15 text-amber-300 border-amber-400/30' : 'bg-emerald-400/15 text-emerald-300 border-emerald-400/30'}`}>{data.source_label}</span>
            <span className="px-2.5 py-1 rounded-full bg-white/10 text-slate-300">{data.readonly ? '읽기 전용' : '카드를 끌어 상태 변경'}</span>
            <button onClick={load} className="p-1.5 rounded-lg hover:bg-white/10 text-slate-300" title={data.source === 'sample' ? '최신 사본 지금 받기' : '다시 불러오기'} aria-label="다시 불러오기"><RefreshCw size={15} /></button>
            {data.sync?.error && <span className="px-2.5 py-1 rounded-full bg-red-500/15 text-red-300 border border-red-400/30" title="인터넷·GitHub 연결을 확인해 주세요. 마지막으로 받은 사본을 보여 줍니다.">{data.sync.error}</span>}
          </div>
        </div>

        {/* 종류 × 칸 건수 (누르면 그 종류만) */}
        {multiType ? (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 mt-4">
            {types.map(ty => {
              const s = data.summary?.[ty.key] || {};
              const on = type === ty.key;
              const total = Object.values(s).reduce((a, b) => a + b, 0);
              return (
                <button key={ty.key} onClick={() => setType(on ? 'all' : ty.key)} aria-pressed={on}
                  className={`text-left rounded-xl px-4 py-3 border transition ${on ? 'bg-sky-400 text-slate-900 border-sky-400' : 'bg-white/5 border-white/15 hover:bg-white/10'}`}>
                  <div className="flex items-baseline justify-between font-semibold text-sm">{ty.label}<span className={`text-xs font-normal ${on ? 'text-slate-800' : 'text-slate-400'}`}>전체 {total}</span></div>
                  <div className="grid gap-1 mt-2" style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(0, 1fr))` }}>
                    {columns.map(c => (
                      <div key={c.key} className="text-center">
                        <div className={`text-2xl font-black leading-none ${!s[c.key] ? 'opacity-30' : ''}`}>{s[c.key] || 0}</div>
                        <div className={`text-[11px] mt-1 ${on ? 'text-slate-800' : 'text-slate-400'}`}>{c.label}</div>
                      </div>
                    ))}
                  </div>
                </button>
              );
            })}
          </div>
        ) : (
          <div className="flex items-center gap-3 mt-4 max-w-2xl">
            <div className="flex-1 h-2.5 rounded-full bg-white/15 overflow-hidden"><div className="h-full bg-sky-400 transition-all" style={{ width: `${pct}%` }} /></div>
            <b className="text-lg">{pct}%</b>
          </div>
        )}

        {/* 팀원별 (사람 정보가 있을 때만) */}
        {members.length > 0 && (
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-2.5 mt-4">
            {members.map(n => {
              const mine = tasks.filter(t => t.who === n);
              const doing = mine.filter(t => t.status === 'doing');
              const on = who === n;
              return (
                <button key={n} onClick={() => setWho(on ? 'all' : n)} aria-pressed={on}
                  className={`text-left rounded-xl px-3.5 py-2.5 border transition ${on ? 'bg-sky-400 text-slate-900 border-sky-400' : 'bg-white/5 border-white/15 hover:bg-white/10'}`}>
                  <div className="flex items-center gap-2 font-semibold text-sm"><Avatar name={n} hue={hue(n)} />{n}
                    <span className={`ml-auto text-xs font-normal ${on ? 'text-slate-800' : 'text-slate-400'}`}>
                      {columns.filter(c => c.key !== 'done').map(c => `${c.label} ${mine.filter(t => t.status === c.key).length}`).join(' · ')}
                    </span>
                  </div>
                  <div className={`text-xs mt-1.5 truncate ${on ? 'text-slate-800' : 'text-slate-300'}`}>{doing.length ? `지금: ${doing[0].title}` : <span className="opacity-60">진행 중인 작업 없음</span>}</div>
                </button>
              );
            })}
          </div>
        )}
      </div>

      {/* 검색·거르기 */}
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[240px] max-w-xl">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input value={q} onChange={e => setQ(e.target.value)} type="search"
            placeholder={data.source === 'itam' ? '검색 (제목, 장비, 라인·제품)' : '작업 검색 (제목, 메모, PR 번호)'}
            className="w-full pl-9 pr-3 py-2 rounded-lg border border-slate-200 bg-white text-sm outline-none focus:ring-2 focus:ring-blue-500" />
        </div>
        {data.source === 'sample' && <label className="flex items-center gap-2 text-sm text-slate-600"><input type="checkbox" checked={onlyBlk} onChange={e => setOnlyBlk(e.target.checked)} className="w-4 h-4" /> 막힌 작업만</label>}
        {type !== 'all' && <button onClick={() => setType('all')} className="text-xs px-2.5 py-1 rounded-full bg-sky-100 text-sky-800 inline-flex items-center gap-1">{types.find(x => x.key === type)?.label}만 보는 중 <X size={12} /></button>}
        {who !== 'all' && <button onClick={() => setWho('all')} className="text-xs px-2.5 py-1 rounded-full bg-sky-100 text-sky-800 inline-flex items-center gap-1">{who} 님만 보는 중 <X size={12} /></button>}
      </div>

      <div className="grid grid-cols-1 2xl:grid-cols-[1fr_340px] gap-5 items-start min-w-0">
        {/* 보드 */}
        <div className="grid gap-3 overflow-x-auto pb-2 min-w-0" style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(240px, 1fr))` }}>
          {columns.map(c => {
            let items = visible.filter(t => t.status === c.key);
            items = items.sort((a, b) => ((b.blocked && c.key !== 'done' ? 1 : 0) - (a.blocked && c.key !== 'done' ? 1 : 0)) || (b.updatedAt || 0) - (a.updatedAt || 0));
            const total = items.length;
            const cut = c.key === 'done' && !allDone && total > DONE_LIMIT;
            if (cut) items = items.slice(0, DONE_LIMIT);
            const st = COL_STYLE[c.key] || COL_STYLE.todo;
            const ok = drag && canDrop(drag, c.key);
            const ring = !drag ? '' : ok ? (over === c.key ? 'ring-2 ring-blue-500 bg-blue-50' : 'ring-2 ring-blue-300') : (drag.status === c.key ? '' : 'opacity-50');
            return (
              <section key={c.key} className={`bg-slate-100 rounded-2xl p-2.5 flex flex-col gap-2 min-h-[200px] transition ${ring}`}
                onDragOver={ok ? (e) => { e.preventDefault(); e.dataTransfer.dropEffect = 'move'; if (over !== c.key) setOver(c.key); } : undefined}
                onDragLeave={ok ? (e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOver(null); } : undefined}
                onDrop={ok ? (e) => { e.preventDefault(); const t = drag; endDrag(); moveCard(t, c.key); } : undefined}>
                <h3 className={`flex items-center gap-2 px-1.5 py-1 font-bold text-sm ${st.head}`}>
                  <span className={`w-2.5 h-2.5 rounded-full ${st.dot}`} />{c.label}
                  <span className="text-xs font-semibold text-slate-500 bg-white rounded-full px-2">{total}</span>
                </h3>
                {items.map(card)}
                {!total && <div className="text-xs text-slate-400 text-center py-6 border border-dashed border-slate-300 rounded-xl">{ok ? '여기에 놓기' : '해당 건 없음'}</div>}
                {drag && !ok && drag.status !== c.key && <div className="text-[11px] text-slate-500 text-center">{drag.type_label} 카드는 이 칸으로 옮길 수 없음</div>}
                {cut && <button onClick={() => setAllDone(true)} className="text-xs text-slate-500 underline py-1.5">완료 {total - DONE_LIMIT}건 더 보기</button>}
              </section>
            );
          })}
        </div>

        {/* 최근 활동 */}
        <aside className="bg-white rounded-2xl border border-slate-200 shadow-sm p-4">
          <h3 className="font-bold text-slate-800 flex items-center gap-1.5"><Clock size={16} className="text-slate-500" /> 최근 {data.source === 'itam' ? '진행 기록' : '활동'}</h3>
          <div className="mt-2 max-h-[70vh] overflow-y-auto pr-1">
            {!feed.length && <p className="text-xs text-slate-400 py-6 text-center">기록이 없습니다.</p>}
            {feed.map((l, i) => {
              const t = tasks.find(x => x.id === l.taskId);
              const head = i === 0 || dayKey(logDay(feed[i - 1])) !== dayKey(logDay(l));
              return (
                <div key={l.id}>
                  {head && <div className="text-xs font-bold text-slate-500 mt-3 mb-1 pb-1 border-b border-slate-100">{dayLabel(logDay(l))}</div>}
                  <div className="grid grid-cols-[auto_1fr_auto] gap-2 py-1.5 items-start">
                    <Avatar name={l.who} hue={hue(l.who)} />
                    <div className="min-w-0">
                      <div className="text-xs text-slate-700 leading-snug">{l.who && <b className="mr-1">{l.who}</b>}{l.text}</div>
                      {t && <button onClick={() => setOpenId(t.id)} className="text-[11px] text-slate-400 underline decoration-slate-200 text-left">{t.title}</button>}
                    </div>
                    <time className="text-[11px] text-slate-400 whitespace-nowrap">{l.date ? '' : hm(l.at)}</time>
                  </div>
                </div>
              );
            })}
          </div>
        </aside>
      </div>

      {toast && (
        <div role="status" className={`fixed left-1/2 -translate-x-1/2 bottom-6 z-50 px-4 py-2.5 rounded-xl shadow-lg text-sm max-w-[90vw] ${toast.error ? 'bg-red-600 text-white' : 'bg-slate-900 text-white'}`}>{toast.text}</div>
      )}

      {/* 카드 자세히 보기 */}
      {opened && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4" onClick={() => setOpenId(null)}>
          <div role="dialog" aria-modal="true" aria-label={opened.title} onClick={e => e.stopPropagation()}
            className="bg-white rounded-2xl shadow-2xl w-full max-w-2xl max-h-[85vh] flex flex-col">
            <div className="p-5 border-b flex items-start gap-3">
              <div className="flex-1 min-w-0">
                <div className="flex flex-wrap items-center gap-2 text-xs text-slate-500 mb-1">
                  {multiType && <span className={`font-bold px-1.5 py-0.5 rounded border ${TYPE_STYLE[opened.type] || TYPE_STYLE.team}`}>{opened.type_label}</span>}
                  <span className={`w-2 h-2 rounded-full ${(COL_STYLE[opened.status] || COL_STYLE.todo).dot}`} />
                  {colLabel(opened.status)}{opened.state_label && opened.state_label !== colLabel(opened.status) ? ` (${opened.state_label})` : ''}
                  {opened.blocked && opened.status !== 'done' && <span className="text-red-600 font-bold inline-flex items-center gap-0.5"><AlertTriangle size={12} /> 막힘</span>}
                </div>
                <h3 className="text-lg font-bold text-slate-800 leading-snug break-words">{opened.title}</h3>
              </div>
              <button onClick={() => setOpenId(null)} className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500" aria-label="닫기"><X size={18} /></button>
            </div>
            <div className="p-5 overflow-y-auto space-y-4 text-sm">
              <dl className="grid grid-cols-[80px_1fr] gap-y-2 text-slate-700">
                {opened.sub && opened.sub !== opened.state_label && <><dt className="text-slate-500">유형</dt><dd>{opened.sub}</dd></>}
                {opened.who && <><dt className="text-slate-500">{data.source === 'itam' ? '등록자' : '담당자'}</dt><dd className="flex items-center gap-1.5"><Avatar name={opened.who} hue={hue(opened.who)} size="w-5 h-5 text-[10px]" />{opened.who}</dd></>}
                {opened.place && <><dt className="text-slate-500">{opened.type === 'review' ? '라인·제품' : opened.type === 'setup' ? '위치' : '관련 장비'}</dt><dd>{opened.place}</dd></>}
                {opened.date && <><dt className="text-slate-500">날짜</dt><dd>{opened.date}</dd></>}
                {opened.due && <><dt className="text-slate-500">마감일</dt><dd>{opened.due}</dd></>}
                {opened.link && <><dt className="text-slate-500">링크</dt><dd className="min-w-0">
                  {/^https:\/\//.test(opened.link)
                    ? <a href={opened.link} target="_blank" rel="noopener noreferrer" className="text-blue-600 hover:underline inline-flex items-center gap-1 break-all">{linkLabel(opened.link)} <ExternalLink size={12} /></a>
                    : opened.link}
                </dd></>}
                {opened.why && <><dt className="text-slate-500">{opened.blocked ? '막힌 이유' : '배경'}</dt><dd>{opened.why}</dd></>}
                {opened.updatedAt && <><dt className="text-slate-500">갱신</dt><dd>{ago(opened.updatedAt)}</dd></>}
              </dl>
              {opened.note && <div><h4 className="text-xs font-bold text-slate-500 mb-1">메모</h4><p className="whitespace-pre-wrap leading-relaxed text-slate-700 bg-slate-50 rounded-lg p-3">{opened.note}</p></div>}
              {(data.source === 'sample' || (logsByTask[opened.id] || []).length > 0) && (
                <div>
                  <h4 className="text-xs font-bold text-slate-500 mb-1">{data.source === 'itam' ? '진행 기록' : '작업 기록'} {(logsByTask[opened.id] || []).length}</h4>
                  <ol className="space-y-2">
                    {(logsByTask[opened.id] || []).map(l => (
                      <li key={l.id} className="grid grid-cols-[auto_1fr] gap-2">
                        <Avatar name={l.who} hue={hue(l.who)} size="w-5 h-5 text-[10px]" />
                        <div className="whitespace-pre-wrap">{l.text}<div className="text-[11px] text-slate-400">{l.who}{l.who ? ' · ' : ''}{l.date || `${dayLabel(l.at)} ${hm(l.at)}`}</div></div>
                      </li>
                    ))}
                    {!(logsByTask[opened.id] || []).length && <li className="text-slate-400 text-xs">기록이 없습니다.</li>}
                  </ol>
                </div>
              )}
            </div>
            {opened.open && onOpen && (
              <div className="p-4 border-t flex justify-end">
                <button onClick={() => goOpen(opened)} className="px-4 py-2 rounded-lg bg-blue-600 text-white text-sm font-semibold hover:bg-blue-500 inline-flex items-center gap-1.5">
                  MiSM에서 열기 <ArrowRight size={14} />
                </button>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

import { useEffect, useMemo, useState } from 'react';
import { X, Loader2, Send, Server, Database, Network, Monitor, MapPin, AlertTriangle, CheckCircle2, Link2 } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { REGIONS, matchSite } from './siteStandard';
import { Elevation } from './RackMoveModal';
import { rackPlace, COORD_RE, cleanCoord } from './rackShared';

/*
 * 사내 입고 → 사이트 현황·H/W 현황으로 넘기기 (2026-12-18 강민수)
 * 왼쪽: 넘길 장비 고르기 (서버 → 서버 H/W, 스토리지 → 스토리지 H/W, 스위치·KVM → 랙에만)
 * 오른쪽: ① 캠퍼스 → 건물 ② 넣을 랙 (새로 만들기: 이름·높이·데이터센터 안 위치 / 있는 랙에 넣기) ③ 넘긴 뒤 상태
 *        + 넣을 랙 구성도 미리 보기 (같은 U 로 들어감)
 * 고를 때마다 서버에서 검사(dry_run)해 문제를 줄마다 보여 주고, 문제가 없을 때만 넘기기.
 */
const TYPE = { server: ['서버', Server, 'text-blue-700 bg-blue-50 border-blue-200'], storage: ['스토리지', Database, 'text-violet-700 bg-violet-50 border-violet-200'],
  switch: ['스위치', Network, 'text-slate-600 bg-slate-50 border-slate-200'], kvm: ['KVM', Monitor, 'text-slate-600 bg-slate-50 border-slate-200'] };
const DEST = { server: '서버 H/W', storage: '스토리지 H/W' };
const input = 'w-full border border-slate-300 rounded-lg px-2.5 py-1.5 text-sm outline-none focus:ring-2 focus:ring-blue-500 bg-white';
const lbl = 'block text-xs font-bold text-slate-600 mb-1';
const regionOf = (c) => c.region || matchSite(c.name)?.region || '';

export default function IntakeTransfer({ rack, onClose, onDone, showToast }) {
  const [site, setSite] = useState(null);
  const [picked, setPicked] = useState(() => new Set(rack.servers.map((s) => s.id)));
  const [campusId, setCampusId] = useState('');
  const [buildingId, setBuildingId] = useState('');
  const [mode, setMode] = useState('new');
  const [nr, setNr] = useState({ name: rack.name, total_u: rack.total_u, floor: '', room: '', x: '', y: '', location: '' });
  const [existingId, setExistingId] = useState('');
  const [status, setStatus] = useState('SETUP');
  const [plan, setPlan] = useState(null);
  const [checking, setChecking] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => { apiJson('/api/site-data/').then(setSite).catch((e) => showToast(e.message, 'error')); }, [showToast]);

  const campuses = useMemo(() => {
    const groups = [...REGIONS, ''].map((r) => ({ region: r, items: (site || []).filter((c) => regionOf(c) === r) }));
    return groups.filter((g) => g.items.length);
  }, [site]);
  const campus = (site || []).find((c) => c.id === Number(campusId));
  const building = campus?.buildings?.find((b) => b.id === Number(buildingId));
  const existing = building?.racks?.find((r) => r.id === Number(existingId));
  const servers = rack.servers.filter((s) => picked.has(s.id));

  const body = useMemo(() => ({
    server_ids: [...picked], building_id: Number(buildingId) || null, status,
    target: mode === 'new' ? { mode, ...nr } : { mode, rack_id: Number(existingId) || null },
  }), [picked, buildingId, status, mode, nr, existingId]);
  const ready = picked.size > 0 && building && (mode === 'new' || existing);

  // 고를 때마다 서버 검사 (0.3초 뒤)
  useEffect(() => {
    if (!ready) return undefined;
    const t = setTimeout(() => {
      setChecking(true);
      apiJson(`/api/intake/racks/${rack.id}/transfer/`, jsonBody('POST', { ...body, dry_run: true }))
        .then((d) => setPlan(d.plan)).catch((e) => setPlan({ problems: [e.message], rows: [], counts: {} })).finally(() => setChecking(false));
    }, 300);
    return () => clearTimeout(t);
  }, [ready, body, rack.id]);
  const shownPlan = ready ? plan : null;
  const rowProblems = Object.fromEntries((shownPlan?.rows || []).map((r) => [r.id, r]));
  const blocked = !shownPlan || shownPlan.problems.length > 0 || shownPlan.rows.some((r) => r.problems.length);

  const toggle = (id) => setPicked((p) => { const n = new Set(p); if (n.has(id)) n.delete(id); else n.add(id); return n; });
  const go = () => {
    const c = shownPlan.counts;
    if (!window.confirm(`${servers.length}대를 ${campus.name} › ${building.name} › ${mode === 'new' ? `새 랙 ${nr.name}` : existing.name}(으)로 넘길까요?\n`
      + `서버 H/W ${c.server}대 · 스토리지 H/W ${c.storage}대 · 랙에만 ${c.rack_only}대\n사내 입고 랙에서는 빠지고 '넘긴 장비' 기록으로 남습니다.`)) return;
    setSaving(true);
    apiJson(`/api/intake/racks/${rack.id}/transfer/`, jsonBody('POST', body))
      .then((d) => { if (d.plan?.done) onDone(d); else setPlan(d.plan); })
      .catch((e) => showToast(e.message, 'error')).finally(() => setSaving(false));
  };

  // 미리 보기 구성도: 넣을 랙 (새 랙이면 빈 랙) + 넘길 장비 자리
  const preview = mode === 'new' ? { id: 0, total_u_space: Number(nr.total_u) || 42, servers: [] } : existing;
  const ghosts = servers.map((s) => ({ start: s.start_u, size: s.size_u, label: s.hostname || s.model_name || s.asset_type,
    tone: 'pending', error: rowProblems[s.id]?.problems.some((p) => /겹칩니다|넘습니다/.test(p)) }));
  const px = preview ? Math.max(6, Math.min(11, Math.floor(520 / (preview.total_u_space || 42)))) : 10;

  return (
    <div className="fixed inset-0 bg-slate-900/50 z-50 flex items-center justify-center p-3">
      <div className="bg-white rounded-2xl shadow-2xl w-full max-w-[1280px] max-h-[95vh] flex flex-col" role="dialog" aria-label="사이트 현황으로 넘기기">
        <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
          <div>
            <h3 className="font-bold text-slate-800 flex items-center gap-2"><Send size={17} className="text-emerald-600" /> 사이트 현황 · H/W 현황으로 넘기기</h3>
            <p className="text-xs text-slate-500 mt-0.5">사내 입고 <b className="font-mono">{rack.name}</b>{rack.pjt_code ? ` · ${rack.pjt_code}` : ''} — 같은 U 위치로 옮기고, 서버는 서버 H/W · 스토리지는 스토리지 H/W 에 등록합니다.</p>
          </div>
          <button onClick={onClose} className="p-1.5 rounded-lg hover:bg-slate-100" aria-label="닫기"><X size={18} /></button>
        </div>

        <div className="flex-1 min-h-0 overflow-auto grid lg:grid-cols-[1.25fr_1fr_auto] gap-4 p-4">
          {/* 넘길 장비 */}
          <section className="min-w-0">
            <div className="flex items-center justify-between mb-1.5">
              <h4 className="text-sm font-bold text-slate-800">넘길 장비 <span className="font-normal text-slate-500">{picked.size}/{rack.servers.length}대</span></h4>
              <div className="flex gap-1 text-[11px]">
                {['server', 'storage'].map((t) => (
                  <button key={t} onClick={() => setPicked(new Set(rack.servers.filter((s) => s.asset_type === t).map((s) => s.id)))} className="px-1.5 py-0.5 rounded hover:bg-slate-100 text-slate-500">{TYPE[t][0]}만</button>
                ))}
                <button onClick={() => setPicked(new Set(rack.servers.map((s) => s.id)))} className="px-1.5 py-0.5 rounded hover:bg-slate-100 text-slate-500">전체</button>
                <button onClick={() => setPicked(new Set())} className="px-1.5 py-0.5 rounded hover:bg-slate-100 text-slate-500">비우기</button>
              </div>
            </div>
            <div className="border border-slate-200 rounded-xl overflow-hidden">
              <table className="w-full text-xs" aria-label="넘길 장비">
                <thead className="bg-slate-50 text-slate-500"><tr>
                  <th className="w-7" /><th className="text-left px-1.5 py-1.5">U</th><th className="text-left px-1.5">종류</th><th className="text-left px-1.5">호스트명 · 모델</th><th className="text-left px-1.5">S/N</th><th className="text-left px-1.5">H/W 현황</th>
                </tr></thead>
                <tbody>
                  {[...rack.servers].sort((a, b) => b.start_u - a.start_u).map((s) => {
                    const [tl, Icon, tc] = TYPE[s.asset_type] || TYPE.server;
                    const pr = rowProblems[s.id];
                    const on = picked.has(s.id);
                    return (
                      <tr key={s.id} className={`border-t border-slate-100 align-top ${on ? '' : 'opacity-45'}`} data-host={s.hostname}>
                        <td className="px-1.5 py-1.5"><input type="checkbox" checked={on} onChange={() => toggle(s.id)} aria-label={`${s.hostname || s.model_name} 넘기기`} /></td>
                        <td className="px-1.5 py-1.5 font-mono text-slate-500 whitespace-nowrap">U{s.start_u}{s.size_u > 1 ? `~${s.start_u + s.size_u - 1}` : ''}</td>
                        <td className="px-1.5 py-1.5"><span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded border text-[11px] font-bold whitespace-nowrap ${tc}`}><Icon size={11} />{tl}</span></td>
                        <td className="px-1.5 py-1.5 min-w-0">
                          <div className={`font-mono font-bold ${s.hostname ? 'text-slate-800' : 'text-slate-400'}`}>{s.hostname || '(호스트명 없음)'}</div>
                          <div className="text-slate-400 truncate max-w-[220px]">{s.model_name}</div>
                          {on && pr?.problems.map((p) => <div key={p} className="text-red-600 font-semibold flex items-start gap-1 mt-0.5"><AlertTriangle size={11} className="mt-0.5 shrink-0" />{p}</div>)}
                        </td>
                        <td className="px-1.5 py-1.5 font-mono text-slate-500">{s.serial_number || '-'}</td>
                        <td className="px-1.5 py-1.5 whitespace-nowrap">
                          {DEST[s.asset_type] ? <span className="font-bold text-emerald-700">{DEST[s.asset_type]}</span> : <span className="text-slate-400">랙에만</span>}
                          {on && pr?.field === 'link' && <div className="text-[10.5px] text-blue-700 flex items-center gap-0.5"><Link2 size={10} />같은 S/N 기존 장비에 연결</div>}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>

          {/* 어디로 */}
          <section className="space-y-3 min-w-0">
            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-sm font-bold text-slate-800 mb-2">① 캠퍼스 · 건물</div>
              {!site ? <Loader2 className="animate-spin text-slate-400" size={18} /> : (
                <div className="grid grid-cols-2 gap-2">
                  <div><label className={lbl}>캠퍼스</label>
                    <select className={input} value={campusId} aria-label="캠퍼스" onChange={(e) => { setCampusId(e.target.value); setBuildingId(''); setExistingId(''); }}>
                      <option value="">캠퍼스 고르기</option>
                      {campuses.map((g) => <optgroup key={g.region || 'none'} label={g.region || '미분류'}>{g.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</optgroup>)}
                    </select></div>
                  <div><label className={lbl}>건물</label>
                    <select className={input} value={buildingId} aria-label="건물" disabled={!campus} onChange={(e) => { setBuildingId(e.target.value); setExistingId(''); }}>
                      <option value="">{campus ? '건물 고르기' : '캠퍼스 먼저'}</option>
                      {(campus?.buildings || []).map((b) => <option key={b.id} value={b.id}>{b.name} (랙 {(b.racks || []).length})</option>)}
                    </select></div>
                </div>
              )}
            </div>

            <div className={`rounded-xl border border-slate-200 p-3 ${building ? '' : 'opacity-50 pointer-events-none'}`}>
              <div className="text-sm font-bold text-slate-800 mb-2">② 넣을 랙</div>
              <div className="flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 mb-2 w-fit" role="radiogroup" aria-label="넣을 랙">
                {[['new', '새 랙 만들기'], ['existing', '있는 랙에 넣기']].map(([k, l]) => (
                  <button key={k} role="radio" aria-checked={mode === k} onClick={() => setMode(k)}
                    className={`px-3 py-1 rounded-md text-sm ${mode === k ? 'bg-white shadow-sm font-bold text-slate-800' : 'text-slate-500'}`}>{l}</button>
                ))}
              </div>
              {mode === 'new' ? (
                <div className="space-y-2">
                  <div className="grid grid-cols-3 gap-2">
                    <div className="col-span-2"><label className={lbl}>랙 이름</label><input className={input} aria-label="새 랙 이름" value={nr.name} onChange={(e) => setNr({ ...nr, name: e.target.value })} /></div>
                    <div><label className={lbl}>높이 (U)</label><input className={input} type="number" value={nr.total_u} onChange={(e) => setNr({ ...nr, total_u: e.target.value })} /></div>
                  </div>
                  <div className="rounded-lg bg-slate-50 border border-slate-200 p-2">
                    <div className="text-xs font-bold text-slate-600 mb-1 flex items-center gap-1"><MapPin size={12} className="text-rose-500" /> 데이터센터 안 위치</div>
                    <div className="grid grid-cols-4 gap-1.5">
                      {[['x', 'X', '12 / s12'], ['y', 'Y', '5 / s5'], ['floor', '층 (선택)', '3F'], ['room', '실·구역 (선택)', '전산실 A']].map(([k, l, ph]) => (
                        <div key={k}><label className="block text-[11px] text-slate-500 mb-0.5">{l}</label>
                          <input className={`${input} ${k === 'x' || k === 'y' ? 'font-mono' : ''} ${(k === 'x' || k === 'y') && cleanCoord(nr[k]) && !COORD_RE.test(cleanCoord(nr[k])) ? 'border-red-400' : ''}`}
                            aria-label={`새 랙 ${l}`} placeholder={ph} value={nr[k]} onChange={(e) => setNr({ ...nr, [k]: e.target.value })} list={`tr-${k}`} />
                          <datalist id={`tr-${k}`}>{[...new Set((building?.racks || []).map((r) => r[k]).filter(Boolean))].map((v) => <option key={v} value={v} />)}</datalist>
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              ) : (
                <div>
                  <label className={lbl}>랙</label>
                  <select className={input} aria-label="있는 랙" value={existingId} onChange={(e) => setExistingId(e.target.value)}>
                    <option value="">랙 고르기</option>
                    {(building?.racks || []).map((r) => <option key={r.id} value={r.id}>{r.name} — {(r.servers || []).length}대{rackPlace(r) ? ` · ${rackPlace(r)}` : ''}</option>)}
                  </select>
                </div>
              )}
            </div>

            <div className="rounded-xl border border-slate-200 p-3">
              <div className="text-sm font-bold text-slate-800 mb-2">③ 넘긴 뒤 상태</div>
              <div className="flex gap-2" role="radiogroup" aria-label="넘긴 뒤 상태">
                {[['SETUP', '셋업 진행', 'H/W 현황: Setup 전'], ['OPER', '납품/운영', 'H/W 현황: 가동']].map(([k, l, d]) => (
                  <button key={k} role="radio" aria-checked={status === k} onClick={() => setStatus(k)}
                    className={`flex-1 text-left rounded-lg border px-3 py-2 ${status === k ? 'border-blue-500 bg-blue-50 ring-2 ring-blue-500/20' : 'border-slate-200 hover:bg-slate-50'}`}>
                    <div className="text-sm font-bold text-slate-800">{l}</div><div className="text-[11px] text-slate-500">{d}</div>
                  </button>
                ))}
              </div>
            </div>
            {shownPlan?.problems.map((p) => <div key={p} className="text-sm text-red-700 bg-red-50 border border-red-200 rounded-lg px-3 py-2 flex gap-1.5"><AlertTriangle size={15} className="mt-0.5 shrink-0" />{p}</div>)}
          </section>

          {/* 미리 보기 */}
          <section className="hidden lg:block">
            <div className="text-xs font-bold text-slate-500 mb-1">{preview ? `${mode === 'new' ? `새 랙 ${nr.name || ''}` : existing.name} · ${preview.total_u_space}U` : '넣을 랙 미리 보기'}</div>
            {preview ? <Elevation rack={preview} px={px} width={210} ghosts={ghosts} />
              : <div className="w-[210px] h-[420px] rounded-md border border-dashed border-slate-300 flex items-center justify-center text-xs text-slate-400 text-center px-4">캠퍼스·건물·랙을 고르면<br />들어갈 자리가 보입니다</div>}
          </section>
        </div>

        <div className="px-5 py-3 border-t border-slate-200 flex items-center gap-3 bg-slate-50 rounded-b-2xl">
          <div className="flex-1 min-w-0 text-sm text-slate-600 truncate">
            {!ready ? '장비 · 캠퍼스 · 건물 · 랙을 골라 주세요.' : checking && !shownPlan ? '검사 중…' : shownPlan && (
              blocked ? <span className="text-red-700 font-semibold">문제를 고쳐야 넘길 수 있습니다 ({shownPlan.problems.length + shownPlan.rows.filter((r) => r.problems.length).length}건)</span>
                : <span className="inline-flex items-center gap-1.5"><CheckCircle2 size={15} className="text-emerald-600" />
                  {shownPlan.where} · 서버 H/W <b>{shownPlan.counts.server}</b> · 스토리지 H/W <b>{shownPlan.counts.storage}</b> · 랙에만(스위치·KVM) <b>{shownPlan.counts.rack_only}</b>
                  {shownPlan.counts.link > 0 && <> · 기존 H/W 현황 장비에 연결 <b>{shownPlan.counts.link}</b></>} · 현장 「{shownPlan.site_group}」</span>)}
          </div>
          <button onClick={onClose} className="px-4 py-2 text-sm font-bold text-slate-600 hover:bg-slate-200 rounded-lg">취소</button>
          <button onClick={go} disabled={!ready || blocked || saving || checking}
            className="px-4 py-2 text-sm font-bold bg-emerald-600 hover:bg-emerald-700 text-white rounded-lg disabled:opacity-40 inline-flex items-center gap-1.5">
            {saving && <Loader2 size={14} className="animate-spin" />}<Send size={14} /> {picked.size}대 넘기기</button>
        </div>
      </div>
    </div>
  );
}

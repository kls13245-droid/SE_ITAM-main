import { useCallback, useEffect, useMemo, useState } from 'react';
import { Loader2, Save, Plus, Trash2, Undo2 } from 'lucide-react';
import { apiJson, jsonBody } from '../api/client';
import { Btn, Center, Warn, Versions } from './diagramUi';
import { clone } from './diagramUtil';

/**
 * 구성도 편집 · 리소스 산정 탭 (2026-12-08)
 *  - 엑셀 '리소스 산정' 시트의 서버 리소스 표(신규 서버만)를 화면에서 채운다 (reviews/resource.py)
 *  - 2026-12-16: 기존 VM 호스트도 VM 이름을 받음(HW 신규 없이 SW만 바뀌는 심의). 원본 엑셀·PPT의 VM 이름이 기본값
 *  - 회색 칸 = 구매 사양으로 ITAM이 채움, 흰 칸 = 직접 입력 (엑셀의 노란 칸). 예상 사용율은 엑셀 수식과 같은 계산
 *  - VM 호스트는 VM 줄이 붙는다 (기본 줄 수 = SW-수량산정 VM 수). VM 이름은 PPT HW 구성도의 VM과 SW 아키텍처 탭 VM 박스가 된다
 */
const LIMIT = 70;   // 사용율 관리 기준 (%)
const n = (v) => (v === '' || v == null || Number.isNaN(Number(v)) ? null : Number(v));
const pct = (a, b, c) => { const x = n(a), y = n(b), z = n(c); return x != null && y != null && z ? (x * y) / z : null; };
// GPU 사양 (2026-12-21, catalog/gpu_spec.py와 같은 맞춤 규칙): 모델 × 장수 → FP32·MEM 합계
const gnorm = (s) => { const t = String(s || '').toUpperCase().replace(/[^A-Z0-9]/g, ''); return t.startsWith('NVIDIA') ? t.slice(6) : t; };
const round2 = (v) => Math.round(v * 100) / 100;
function gpuTotal(specs, model, qty) {
  const s = gnorm(model);
  if (!s || !specs?.length) return null;
  const keys = specs.flatMap(g => g.keys.map(k => [k, g])).sort((a, b) => b[0].length - a[0].length);
  for (const [k, g] of keys) {
    for (let i = s.indexOf(k); i >= 0; i = s.indexOf(k, i + 1)) {
      const j = i + k.length;
      if ((j >= s.length || !/\d/.test(s[j]) || /^\d+GB/.test(s.slice(j))) && (i === 0 || !/\d/.test(s[i - 1]))) {
        const q = n(qty) > 0 ? n(qty) : 1;
        return { fp32: round2(g.fp32 * q), mem: round2(g.mem * q),
          note: `${g.name} 1장 FP32 ${g.fp32} TFLOPS · ${g.mem}GB × ${q}장 (NVIDIA 공식 사양)` };
      }
    }
  }
  return null;
}

export default function ResourcePane({ c, showToast, onDirty, onSaved, onDraft, bindRef }) {
  const [rows, setRows] = useState([]);
  const [vals, setVals] = useState({});
  const [cells, setCells] = useState({});   // 아래 표(디스크·스토리지·DB) 노란 칸 — 엑셀 미리 보기에서 입력 (2026-12-15)
  const [saved, setSaved] = useState('{}');
  const [versions, setVersions] = useState([]);
  const [gpuSpecs, setGpuSpecs] = useState([]);
  const [busy, setBusy] = useState('load');
  const [error, setError] = useState('');
  const url = `/api/reviews/${c.id}/diagrams/res/`;

  const take = useCallback((d) => {
    const v = {};
    d.rows.forEach(r => { v[r.key] = { host: { ...r.host_vals }, guests: clone(r.guests) }; });
    const cl = clone(d.data?.cells);
    setRows(d.rows); setVals(v); setCells(cl); setSaved(JSON.stringify([v, cl])); setVersions(d.versions || []); setGpuSpecs(d.gpu_specs || []);
  }, []);
  useEffect(() => {
    (async () => {
      try { take(await apiJson(url)); } catch (err) { setError(err.message); } finally { setBusy(''); }
    })();
  }, [url, take]);

  const cur = JSON.stringify([vals, cells]);
  const dirty = cur !== saved;
  useEffect(() => { onDirty?.(dirty); }, [dirty, onDirty]);

  const setVal = (key, gi, col, v) => setVals(p => {
    const next = clone(p);
    const tgt = gi == null ? next[key].host : next[key].guests[gi];
    if (String(v).trim() === '') delete tgt[col]; else tgt[col] = v;
    return next;
  });
  const addGuest = (key) => setVals(p => { const next = clone(p); next[key].guests.push({}); return next; });
  const delGuest = (key, gi) => setVals(p => { const next = clone(p); next[key].guests.splice(gi, 1); return next; });
  const payload = () => ({ rows: Object.fromEntries(Object.entries(vals).map(([k, v]) => [k, { host: v.host, guests: v.guests }])), cells });
  const save = async () => {
    setBusy('save');
    try {
      take(await apiJson(url, jsonBody('PUT', { data: payload() })));
      showToast?.('리소스 산정을 저장했습니다. 엑셀 \'리소스 산정\' 시트와 PPT HW 구성도(VM)에 반영됩니다.');
      onSaved?.();
    } catch (err) { showToast?.(err.message, 'error'); } finally { setBusy(''); }
  };
  // 엑셀 미리 보기 노란 칸 입력 → 이 탭 값으로 (키: h|줄|열, g|줄|VM 순번|열, c|줄 이름표|열)
  const applyExcel = (key, value) => {
    const parts = key.split('|');
    if (parts[0] === 'c') {
      const col = parts.pop(); const sig = parts.slice(1).join('|');
      setCells(p => {
        const next = clone(p);
        const row = { ...(next[sig] || {}) };
        if (String(value).trim() === '') delete row[col]; else row[col] = value;
        if (Object.keys(row).length) next[sig] = row; else delete next[sig];
        return next;
      });
      return;
    }
    const [kind, key2, a, b] = parts;
    if (!vals[key2]) return;
    if (kind === 'h') { setVal(key2, null, a, value); return; }
    const gi = Number(a);
    setVals(p => {
      const next = clone(p);
      while (next[key2].guests.length <= gi) next[key2].guests.push({});
      const g = next[key2].guests[gi];
      if (String(value).trim() === '') delete g[b]; else g[b] = value;
      return next;
    });
  };
  useEffect(() => { onDraft?.(dirty ? payload() : null); }, [dirty, cur]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (bindRef) bindRef.current = { save: dirty ? save : null, applyExcel }; });
  const pickVersion = (v) => { setCells(clone(v.data?.cells)); setVals(p => {
    const next = clone(p);
    rows.forEach(r => {
      const s = v.data?.rows?.[r.key] || {};
      next[r.key] = { host: { ...(s.host || {}) }, guests: Array.isArray(s.guests) ? clone(s.guests) : Array.from({ length: r.vm ? Math.max(r.guest_auto, 1) : 0 }, () => ({})) };
    });
    return next;
  }); };
  const named = useMemo(() => Object.values(vals).reduce((a, v) => a + v.guests.filter(g => (g.E || '').trim()).length, 0), [vals]);
  const total = useMemo(() => Object.values(vals).reduce((a, v) => a + v.guests.length, 0), [vals]);

  if (busy === 'load') return <Center><Loader2 className="animate-spin text-violet-500" /> 신규 서버를 읽는 중입니다…</Center>;
  if (error) return <Center><Warn>{error}</Warn></Center>;
  if (!rows.length) return <Center>구매 사양에 신규 서버나 기존 VM 호스트가 없습니다.</Center>;

  return (
    <>
      <div className="flex flex-wrap items-center gap-2 px-5 py-3 border-b border-slate-200">
        <div className="text-xs text-slate-500 mr-auto max-w-[760px]">
          엑셀 '리소스 산정' 시트의 서버 리소스 표입니다. <b>회색</b> = 구매 사양에서 자동, <b>흰 칸</b> = 직접 입력(엑셀 노란 칸), 사용율은 % 숫자로.
          VM 이름은 PPT HW 구성도의 VM과 SW 아키텍처 탭의 VM 박스가 됩니다. 디스크·스토리지·DB 표는 오른쪽 <b>엑셀 미리 보기의 노란 칸</b>에 바로 입력하세요{Object.keys(cells).length ? ` (채운 줄 ${Object.keys(cells).length}개)` : ''}.
          <span className="ml-1 font-bold text-slate-700">VM 이름 {named}/{total}</span>
        </div>
        <Btn onClick={() => { const [v, cl] = JSON.parse(saved); setVals(v); setCells(cl); }} disabled={!dirty}><Undo2 size={14} /> 변경 취소</Btn>
        <button onClick={save} disabled={!dirty || busy === 'save'}
          className={`inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-sm font-bold text-white ${dirty ? 'bg-violet-600 hover:bg-violet-700 ring-2 ring-amber-300' : 'bg-violet-300'}`}>
          {busy === 'save' ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />} {dirty ? '저장' : '저장됨'}</button>
      </div>
      <div className="flex-1 overflow-auto bg-slate-50 p-5 space-y-5">
        {rows.every(r => r.existing) && (   // (2026-12-17 강재규) 신규 서버가 없으면 없다고
          <div className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm text-slate-700"><b>신규 서버 없음</b> — 엑셀 서버 리소스 표·디스크 표에는 '신규 서버 없음'으로 들어가고, 아래 기존 VM 호스트는 VM 이름·VM 외부 스토리지만 씁니다.</div>
        )}
        <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto">
          <table className="text-xs border-collapse min-w-full">
            <thead className="sticky top-0 z-10">
              <tr className="bg-slate-700 text-white">
                <th rowSpan={2} className="px-2 py-1.5 text-left">구분</th>
                <th rowSpan={2} className="px-2 text-left min-w-[190px]">신규 HOST / VM GUEST</th>
                <th rowSpan={2} className="px-2">기준서버 HOST</th>
                <th colSpan={6} className="px-2 border-l border-slate-500">기준서버 CPU</th>
                <th colSpan={5} className="px-2 border-l border-slate-500">신규 CPU</th>
                <th colSpan={3} className="px-2 border-l border-slate-500">기준서버 메모리</th>
                <th colSpan={3} className="px-2 border-l border-slate-500">신규 메모리</th>
                <th colSpan={2} className="px-2 border-l border-slate-500" title="엑셀 'Virtual Machine external storage' 표 · 스토리지 'VM Image' 줄 (2026-12-17)">VM 외부 스토리지</th>
                <th rowSpan={2} className="px-2 border-l border-slate-500" />
              </tr>
              <tr className="bg-slate-600 text-white">
                {['Model & Qty', 'vCore', 'Thread', 'CPU Spec', 'Peak %', 'AVG %'].map((h, i) => <th key={h} className={`px-2 py-1 font-medium ${i === 0 ? 'border-l border-slate-500' : ''}`}>{h}</th>)}
                {['사양 · Core/Thread', 'CPU Spec', 'vCore', 'vCore Spec', '예상 Peak/AVG'].map((h, i) => <th key={h} className={`px-2 font-medium ${i === 0 ? 'border-l border-slate-500' : ''}`}>{h}</th>)}
                {['GB', 'Peak %', 'AVG %'].map((h, i) => <th key={h} className={`px-2 font-medium ${i === 0 ? 'border-l border-slate-500' : ''}`}>{h}</th>)}
                {['물리·VM GB', '예상 Peak', '예상 AVG'].map((h, i) => <th key={h} className={`px-2 font-medium ${i === 0 ? 'border-l border-slate-500' : ''}`}>{h}</th>)}
                {['OS GB', 'Data GB'].map((h, i) => <th key={h} className={`px-2 font-medium ${i === 0 ? 'border-l border-slate-500' : ''}`}>{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map(r => {
                const v = vals[r.key];
                if (!v) return null;
                const h = v.host;
                const R = n(h.R) ?? r.auto.R, Q = r.auto.Q;   // 신규 CPU Spec: 직접 넣은 값 > SPEC 점수 (2026-12-15)
                const hostCpu = r.vm ? [null, null] : [pct(h.L, h.M, R), pct(h.L, h.N, R)];
                const hostMem = r.vm ? [null, null] : [pct(h.W, h.X, r.auto.Z), pct(h.W, h.Y, r.auto.Z)];
                return [
                  <tr key={r.key} className="bg-indigo-50/60 border-t-2 border-slate-300">
                    <td className="px-2 py-1 text-slate-500 whitespace-nowrap">{r.project || c.title}</td>
                    <td className="px-2 font-bold text-slate-800 whitespace-nowrap">{r.host}
                      <span className="ml-1 font-normal text-slate-500">{r.vm ? `VM 호스트 · ${r.os}` : `B.M · ${r.os}`}{r.qty > 1 ? ` · ${r.qty}대` : ''}</span>
                      {r.existing && <span className="ml-1 rounded bg-slate-100 text-slate-600 px-1.5 py-0.5 text-[10px] font-bold" title="기존 VM 호스트: VM 이름·VM 외부 스토리지만 엑셀에 들어갑니다 (서버 리소스 표에는 신규 서버만). SW·HW 구성도와 LAN/IP 별첨에도 씁니다.">기존 · VM 이름용</span>}</td>
                    <Cell v={h.C} on={x => setVal(r.key, null, 'C', x)} w={110} text />
                    <Cell v={h.I} on={x => setVal(r.key, null, 'I', x)} w={120} text />
                    <Cell v={h.J} on={x => setVal(r.key, null, 'J', x)} />
                    <Cell v={h.K} on={x => setVal(r.key, null, 'K', x)} />
                    <Cell v={h.L} on={x => setVal(r.key, null, 'L', x)} />
                    <Cell v={h.M} on={x => setVal(r.key, null, 'M', x)} />
                    <Cell v={h.N} on={x => setVal(r.key, null, 'N', x)} />
                    <Auto>{r.auto.O || '-'}{r.auto.P ? ` · ${r.auto.P}/${r.auto.Q}` : ''}</Auto>
                    <Cell v={h.R} on={x => setVal(r.key, null, 'R', x)} placeholder={r.auto.R ?? ''}
                      title={r.auto.R_note || ''} warn={r.auto.R == null && n(h.R) == null && !!r.auto.R_note} />
                    {r.vm ? <Cell v={h.S} on={x => setVal(r.key, null, 'S', x)} title="하이퍼바이저 몫 vCore (예: 2)" /> : <Auto />}
                    <Auto />
                    <Use v={hostCpu} />
                    <Cell v={h.W} on={x => setVal(r.key, null, 'W', x)} />
                    <Cell v={h.X} on={x => setVal(r.key, null, 'X', x)} />
                    <Cell v={h.Y} on={x => setVal(r.key, null, 'Y', x)} />
                    <Auto>{r.auto.Z ?? '-'}{r.vm ? <> · <MiniCell v={h.AA} on={x => setVal(r.key, null, 'AA', x)} title="하이퍼바이저 몫 메모리 GB (예: 4)" /></> : ''}</Auto>
                    <UseOne v={hostMem[0]} /><UseOne v={hostMem[1]} />
                    <Auto /><Auto />
                    <td className="px-1">{r.vm && <button onClick={() => addGuest(r.key)} title="VM 줄 추가" className="p-1 rounded text-violet-600 hover:bg-violet-100"><Plus size={14} /></button>}</td>
                  </tr>,
                  ...v.guests.map((g, gi) => {
                    const T = n(R) && n(Q) && n(g.S) ? (n(R) / n(Q)) * n(g.S) : null;
                    return (
                      <tr key={`${r.key}-${gi}`} className="border-t border-slate-100 bg-white">
                        <td />
                        <td className="pl-6 pr-2 py-0.5"><input value={g.E || ''} onChange={e => setVal(r.key, gi, 'E', e.target.value)} placeholder={`VM ${gi + 1} 이름`}
                          className={`w-full border rounded px-1.5 py-1 ${g.E ? 'border-slate-200' : 'border-amber-300 bg-amber-50'}`} /></td>
                        <Cell v={g.C} on={x => setVal(r.key, gi, 'C', x)} w={110} text />
                        <Cell v={g.I} on={x => setVal(r.key, gi, 'I', x)} w={120} text />
                        <Cell v={g.J} on={x => setVal(r.key, gi, 'J', x)} />
                        <Cell v={g.K} on={x => setVal(r.key, gi, 'K', x)} />
                        <Cell v={g.L} on={x => setVal(r.key, gi, 'L', x)} />
                        <Cell v={g.M} on={x => setVal(r.key, gi, 'M', x)} />
                        <Cell v={g.N} on={x => setVal(r.key, gi, 'N', x)} />
                        <Auto>VM</Auto>
                        <Auto />
                        <Cell v={g.S} on={x => setVal(r.key, gi, 'S', x)} />
                        <Auto>{T != null ? T.toFixed(1) : '-'}</Auto>
                        <Use v={[pct(g.L, g.M, T), pct(g.L, g.N, T)]} />
                        <Cell v={g.W} on={x => setVal(r.key, gi, 'W', x)} />
                        <Cell v={g.X} on={x => setVal(r.key, gi, 'X', x)} />
                        <Cell v={g.Y} on={x => setVal(r.key, gi, 'Y', x)} />
                        <Cell v={g.AA} on={x => setVal(r.key, gi, 'AA', x)} />
                        <UseOne v={pct(g.W, g.X, g.AA)} /><UseOne v={pct(g.W, g.Y, g.AA)} />
                        <Cell v={g.OS} on={x => setVal(r.key, gi, 'OS', x)} placeholder="200" title="VM OS 용량 GB (비우면 200)" />
                        <Cell v={g.DATA} on={x => setVal(r.key, gi, 'DATA', x)} title="VM Data 용량 GB" />
                        <td className="px-1"><button onClick={() => delGuest(r.key, gi)} title="이 VM 줄 삭제" className="p-1 rounded text-slate-400 hover:text-red-600 hover:bg-red-50"><Trash2 size={13} /></button></td>
                      </tr>
                    );
                  }),
                ];
              })}
            </tbody>
          </table>
        </div>
        <p className="text-xs text-slate-500">신규 CPU Spec은 비워 두면 <b className="text-indigo-600">SPEC CPU2017 점수</b>(CPU 모델 × 칩 수, 4종 Base 평균의 평균)가 들어갑니다. 칸에 마우스를 올리면 계산 근거가 보이고, 직접 넣으면 그 값을 씁니다. 노란 칸은 SPEC 결과가 없는 CPU라 직접 입력이 필요합니다.</p>
        {rows.some(r => r.auto.AJ) && (   // GPU 서버 (2026-12-15)
          <div className="bg-white rounded-xl border border-slate-200 overflow-x-auto">
            <table className="text-xs border-collapse min-w-full">
              <thead>
                <tr className="bg-slate-700 text-white">
                  <th rowSpan={2} className="px-2 py-1.5 text-left">GPU 서버</th>
                  <th colSpan={6} className="px-2 border-l border-slate-500">기준서버 GPU</th>
                  <th colSpan={4} className="px-2 border-l border-slate-500">신규 GPU</th>
                </tr>
                <tr className="bg-slate-600 text-white">
                  {['모델', '수량', 'FP32', 'MEM GB', 'Peak %', 'AVG %'].map((h, i) => <th key={h} className={`px-2 py-1 font-medium ${i === 0 ? 'border-l border-slate-500' : ''}`}>{h}</th>)}
                  {['모델 × 수량', 'FP32', 'MEM GB', '예상 Peak/AVG'].map((h, i) => <th key={h} className={`px-2 font-medium ${i === 0 ? 'border-l border-slate-500' : ''}`}>{h}</th>)}
                </tr>
              </thead>
              <tbody>
                {rows.filter(r => r.auto.AJ && vals[r.key]).map(r => {
                  const h = vals[r.key].host;
                  // 비운 칸 = GPU 사양 × 장수 (보라 글자), 직접 넣으면 그 값 (2026-12-21)
                  const b = h.AD ? gpuTotal(gpuSpecs, h.AD, h.AE) : null;
                  const AG = n(h.AG) ?? b?.mem, AM = n(h.AM) ?? r.auto.AM;
                  const noNew = r.auto.AM == null && n(h.AM) == null;
                  return (
                    <tr key={r.key} className="border-t border-slate-100">
                      <td className="px-2 py-1 font-bold text-slate-800 whitespace-nowrap">{r.host}</td>
                      <Cell v={h.AD} on={x => setVal(r.key, null, 'AD', x)} w={110} text placeholder="예: L40S" />
                      <Cell v={h.AE} on={x => setVal(r.key, null, 'AE', x)} w={44} />
                      <Cell v={h.AF} on={x => setVal(r.key, null, 'AF', x)} placeholder={b?.fp32 ?? ''} title={b?.note || ''}
                        warn={!!h.AD && !b && n(h.AF) == null} />
                      <Cell v={h.AG} on={x => setVal(r.key, null, 'AG', x)} placeholder={b?.mem ?? ''} title={b?.note || (h.AD ? 'GPU 사양 표에 없는 모델이라 직접 입력이 필요합니다.' : '')}
                        warn={!!h.AD && !b && n(h.AG) == null} />
                      <Cell v={h.AH} on={x => setVal(r.key, null, 'AH', x)} />
                      <Cell v={h.AI} on={x => setVal(r.key, null, 'AI', x)} />
                      <Auto>{r.auto.AJ}{r.auto.AK ? ` × ${r.auto.AK}` : ''}</Auto>
                      <Cell v={h.AL} on={x => setVal(r.key, null, 'AL', x)} placeholder={r.auto.AL ?? ''} title={r.auto.G_note || ''}
                        warn={r.auto.AL == null && n(h.AL) == null} />
                      <Cell v={h.AM} on={x => setVal(r.key, null, 'AM', x)} placeholder={r.auto.AM ?? ''} title={r.auto.G_note || ''} warn={noNew} />
                      <Use v={[pct(AG, h.AH, AM), pct(AG, h.AI, AM)]} />
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="px-3 py-2 text-xs text-slate-500">GPU 예상 사용율 = 기준 GPU MEM × 사용율 ÷ 신규 GPU MEM (매크로 엑셀 V2.1-GPU 예시와 같은 식). 신규 GPU가 하나도 없으면 엑셀 GPU 칸은 숨깁니다.
              <span className="block mt-0.5">FP32·MEM은 비워 두면 <b className="text-indigo-600">GPU 사양 × 장수</b>(NVIDIA 공식 사양, 서버 전체 합계)가 들어갑니다. 기준서버는 모델·수량을 넣으면 채워집니다. 칸에 마우스를 올리면 근거가 보이고, 노란 칸은 사양 표에 없는 모델이라 직접 입력이 필요합니다.</span></p>
          </div>
        )}
        <p className="text-xs text-slate-500">예상 사용율 = 기준 CPU Spec × 사용율 ÷ 신규 CPU Spec (VM은 vCore Spec = 호스트 CPU Spec ÷ 호스트 Thread × vCore). 메모리도 같은 방식. 관리 기준 {LIMIT}%를 넘으면 빨간색.</p>
        <div className="max-w-[520px]"><Versions versions={versions} cur={JSON.stringify({ rows: vals, cells })} onPick={pickVersion} label="채운 칸" /></div>
      </div>
    </>
  );
}

function Cell({ v, on, w = 56, text = false, title, placeholder, warn = false }) {
  return (
    <td className="px-0.5 py-0.5">
      <input value={v ?? ''} onChange={e => on(e.target.value)} inputMode={text ? 'text' : 'decimal'} title={title} placeholder={placeholder}
        style={{ width: w }} className={`border rounded px-1.5 py-1 ${text ? '' : 'text-right'} placeholder:text-indigo-500 placeholder:font-semibold focus:border-violet-400 outline-none ${warn ? 'border-amber-300 bg-amber-50' : 'border-slate-200'}`} />
    </td>
  );
}
function MiniCell({ v, on, title }) {
  return <input value={v ?? ''} onChange={e => on(e.target.value)} inputMode="decimal" title={title} placeholder="HV"
    className="w-10 border border-slate-200 rounded px-1 py-0.5 text-right bg-white" />;
}
function Auto({ children }) {
  return <td className="px-2 py-1 text-slate-600 bg-slate-100/80 whitespace-nowrap text-right">{children}</td>;
}
function UseOne({ v }) {
  return <td className={`px-2 text-right whitespace-nowrap ${v != null && v > LIMIT ? 'text-red-600 font-bold' : 'text-slate-700'}`}>{v != null ? `${v.toFixed(1)}%` : '-'}</td>;
}
function Use({ v }) {
  const [a, b] = v;
  const s = (x) => (x != null ? `${x.toFixed(1)}%` : '-');
  // 1000%가 넘으면 거의 늘 기준·신규 CPU Spec 점수 종류가 다른 것 (예: 기준 PassMark 5563 ↔ 신규 SPEC 100.4, 2026-12-17)
  if ((a ?? 0) > 1000 || (b ?? 0) > 1000) {
    return <td className="px-2 text-right whitespace-nowrap text-amber-700 font-bold" title={`${s(a)} / ${s(b)} — 기준 CPU Spec과 신규 CPU Spec 점수 종류(PassMark·SPEC 등)가 다른 것 같습니다. 같은 기준 점수로 맞춰 주세요.`}>단위 확인</td>;
  }
  return <td className={`px-2 text-right whitespace-nowrap ${(a ?? 0) > LIMIT || (b ?? 0) > LIMIT ? 'text-red-600 font-bold' : 'text-slate-700'}`}>{s(a)} / {s(b)}</td>;
}

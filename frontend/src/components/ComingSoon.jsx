import { Hammer } from 'lucide-react';

// 아직 화면이 없는 메뉴 (navConfig.js COMING_SOON)
export default function ComingSoon({ title, desc }) {
  return (
    <div className="flex-1 flex items-center justify-center">
      <div className="max-w-md text-center bg-white border border-slate-200 rounded-xl px-8 py-10">
        <Hammer className="mx-auto text-slate-400" size={28} aria-hidden="true" />
        <h2 className="mt-3 text-lg font-bold text-slate-800">{title} · 준비 중</h2>
        <p className="mt-2 text-sm text-slate-500 leading-relaxed">{desc}</p>
        <p className="mt-1 text-sm text-slate-500">지금 개발하고 있습니다.</p>
      </div>
    </div>
  );
}

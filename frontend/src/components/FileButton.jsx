import { useRef } from 'react';

// 파일 고르기 버튼 (input을 숨기고 버튼 모양으로)
export default function FileButton({ accept, onPick, children, className, disabled }) {
  const ref = useRef(null);
  return (
    <>
      <input ref={ref} type="file" accept={accept} className="hidden"
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) onPick(f); }} />
      <button type="button" disabled={disabled} onClick={() => ref.current?.click()} className={className}>{children}</button>
    </>
  );
}

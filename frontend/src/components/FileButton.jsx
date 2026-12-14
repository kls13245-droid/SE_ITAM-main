import { useRef } from 'react';

// 파일 고르기 버튼 (input을 숨기고 버튼 모양으로). multiple이면 onPick에 파일 배열 (2026-12-11, 수정본 세트)
export default function FileButton({ accept, onPick, children, className, disabled, multiple = false }) {
  const ref = useRef(null);
  return (
    <>
      <input ref={ref} type="file" accept={accept} className="hidden" multiple={multiple}
        onChange={(e) => {
          const fs = Array.from(e.target.files || []); e.target.value = '';
          if (!fs.length) return;
          onPick(multiple ? fs : fs[0]);
        }} />
      <button type="button" disabled={disabled} onClick={() => ref.current?.click()} className={className}>{children}</button>
    </>
  );
}

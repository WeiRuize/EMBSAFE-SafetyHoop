import type { ReactNode } from "react";

const shapes: Record<string, ReactNode> = {
  sidebar: (
    <>
      <rect x="3" y="4" width="18" height="16" rx="3" />
      <path d="M9 4v16m7-11-3 3 3 3" />
    </>
  ),
  shield: (
    <>
      <path d="M12 22s7-3.5 7-9V5l-7-3-7 3v8c0 5.5 7 9 7 9Z" />
      <path d="m9 12 2 2 4-4" />
    </>
  ),
  network: (
    <>
      <rect x="9" y="2.5" width="6" height="5" rx="1" />
      <rect x="2.5" y="16.5" width="6" height="5" rx="1" />
      <rect x="15.5" y="16.5" width="6" height="5" rx="1" />
      <path d="M12 8v5m-6 3.5V13h12v3.5" />
    </>
  ),
  grid: (
    <>
      <rect x="3" y="3" width="7" height="7" rx="1" />
      <rect x="14" y="3" width="7" height="7" rx="1" />
      <rect x="3" y="14" width="7" height="7" rx="1" />
      <rect x="14" y="14" width="7" height="7" rx="1" />
    </>
  ),
  flash: (
    <>
      <path d="m13 2-8 12h6l-1 8 9-12h-7z" />
    </>
  ),
  stop: (
    <>
      <path d="M8 3h8l5 5v8l-5 5H8l-5-5V8z" />
      <rect x="9" y="9" width="6" height="6" rx=".5" />
    </>
  ),
  camera: (
    <>
      <path d="M3 7h4l2-3h6l2 3h4v12H3z" />
      <circle cx="12" cy="13" r="3.3" />
    </>
  ),
  pulse: (
    <>
      <path d="M2 12h4l3-6 4.5 12 3-6H22" />
    </>
  ),
  stack: (
    <>
      <path d="m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5" />
    </>
  ),
  list: (
    <>
      <rect x="4" y="3" width="16" height="18" rx="2" />
      <path d="M8 8h8m-8 4h8m-8 4h5" />
    </>
  ),
  go2: (
    <>
      <path d="M3 11h15l3-4h-3l-2 2H5l-2-2m3 4 1 4-3 5m12-9 1 4 3 5m-9-9-1 4 2 5" />
    </>
  ),
  g1d: (
    <>
      <circle cx="12" cy="5" r="3" />
      <rect x="9" y="9" width="6" height="8" rx="1" />
      <path d="m9 10-4 1-2 5m12-6 4 1 2 5m-10 1-2 4m4-4 2 4" />
    </>
  ),
  piper: (
    <>
      <path d="M4 21h14m-9 0v-3l4-5m-6 3 3-6L7 6m4-2 7 1m2 2 1 3" />
      <circle cx="9" cy="5" r="2" />
      <circle cx="11" cy="12" r="2" />
      <circle cx="19" cy="6" r="2" />
    </>
  ),
  "ranger-mini": (
    <>
      <rect x="6" y="5" width="12" height="14" rx="2" />
      <path d="M9 9h6M9 15h6M3 5v4m18-4v4M3 15v4m18-4v4" />
    </>
  ),
};

export function Icon({ name }: { name: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.65"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      {shapes[name]}
    </svg>
  );
}

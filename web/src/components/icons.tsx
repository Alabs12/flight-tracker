import type { ReactNode } from "react";

const icon = (path: ReactNode, size = 20) =>
  function Icon({ className }: { className?: string }) {
    return (
      <svg aria-hidden width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" className={className}>
        {path}
      </svg>
    );
  };

export const Refresh = icon(<><path d="M20 11a8 8 0 1 0-.7 4.5" /><path d="M20 4v7h-7" /></>, 16);
export const Gear = icon(<><path d="M4 8h9M17 8h3M4 16h3M11 16h9" /><circle cx="15" cy="8" r="2" /><circle cx="9" cy="16" r="2" /></>);
export const Leave = icon(<><path d="M10 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4" /><path d="M15 8l4 4-4 4M19 12H9" /></>);
export const Moon = icon(<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" />);
export const Sun = icon(<><circle cx="12" cy="12" r="4" /><path d="M12 3v1.5M12 19.5V21M3 12h1.5M19.5 12H21M5.6 5.6l1 1M17.4 17.4l1 1M5.6 18.4l1-1M17.4 6.6l1-1" /></>);
export const Chevron = icon(<path d="M6 9l6 6 6-6" />, 18);
export const Left = icon(<path d="M15 6l-6 6 6 6" />);
export const Right = icon(<path d="M9 6l6 6-6 6" />);
export const Plus = icon(<path d="M12 5v14M5 12h14" />);
export const House = icon(<path d="M4 11l8-7 8 7M6 9.5V20h12V9.5" />, 10);

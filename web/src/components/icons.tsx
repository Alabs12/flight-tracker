import type { ReactNode } from "react";

const icon = (path: ReactNode, size = 20) =>
  function Icon({ className }: { className?: string }) {
    return (
      <svg aria-hidden width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" className={className}>
        {path}
      </svg>
    );
  };

const PLANE = "M21 4.2c-.9-.9-2.4-.8-3.4.2l-3.3 3.3-8.2-2.2-1.6 1.6 6.6 3.7-3.4 3.4-2.7-.4-1.3 1.3 3.7 1.9 1.9 3.7 1.3-1.3-.4-2.7 3.4-3.4 3.7 6.6 1.6-1.6-2.2-8.2 3.3-3.3c1-1 1.9-1.8 1-2.6z";

export const Refresh = icon(<><path d="M20 11a8 8 0 1 0-.7 4.5" /><path d="M20 4v7h-7" /></>, 16);
export const Gear = icon(<><path d="M4 8h9M17 8h3M4 16h3M11 16h9" /><circle cx="15" cy="8" r="2" /><circle cx="9" cy="16" r="2" /></>);
export const Bell = icon(<><path d="M6 10a6 6 0 0 1 12 0c0 5 2 6 2 6H4s2-1 2-6z" /><path d="M10 20a2.2 2.2 0 0 0 4 0" /></>);
export const Pulse = icon(<path d="M3 12h4l2.5-7 5 14 2.5-7h4" />);
export const Leave = icon(<><path d="M10 4H6a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h4" /><path d="M15 8l4 4-4 4M19 12H9" /></>, 18);
export const Chevron = icon(<path d="M6 9l6 6 6-6" />, 18);
export const Left = icon(<path d="M15 6l-6 6 6 6" />);
export const Right = icon(<path d="M9 6l6 6-6 6" />);
export const Close = icon(<path d="M6 6l12 12M18 6L6 18" />);
export const CloseSmall = icon(<path d="M6 6l12 12M18 6L6 18" />, 14);
export const SearchIcon = icon(<><circle cx="11" cy="11" r="6.5" /><path d="M16 16l4.5 4.5" /></>, 18);
export const Calendar = icon(<><rect x="4" y="5" width="16" height="15" rx="2" /><path d="M4 10h16M9 3v4M15 3v4" /></>, 18);
export const MapIcon = icon(<><path d="M9 5L3.5 7v13L9 18l6 2 5.5-2V5L15 7 9 5zM9 5v13M15 7v13" /></>, 18);
export const Grid = icon(<><rect x="4" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5" /></>, 18);
export const ListIcon = icon(<path d="M4 6h16M4 12h16M4 18h16" />, 18);
export const FilterIcon = icon(<path d="M4 6h16M7 12h10M10 18h4" />, 18);
export const Warning = icon(<><path d="M12 4l9 16H3L12 4z" /><path d="M12 10v4M12 17v.01" /></>, 16);
export const External = icon(<><path d="M14 4h6v6M20 4l-9 9" /><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5" /></>, 16);
export const House = icon(<path d="M4 11l8-7 8 7M6 9.5V20h12V9.5" />, 10);
export const Globe = icon(<><circle cx="12" cy="12" r="8.5" /><path d="M3.5 12h17M12 3.5c2.5 2.6 3.5 5.4 3.5 8.5s-1 5.9-3.5 8.5c-2.5-2.6-3.5-5.4-3.5-8.5s1-5.9 3.5-8.5z" /></>, 18);

/** The app's own mark. */
export function Plane({ size = 20, className }: { size?: number; className?: string }) {
  return <svg aria-hidden width={size} height={size} viewBox="0 0 24 24" fill="currentColor" className={className}><path d={PLANE} /></svg>;
}

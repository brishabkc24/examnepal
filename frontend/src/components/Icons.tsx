/** The app's one icon set: square-cut line icons drawn for it, 20px, in the text's colour. */

import type { ReactNode } from "react";

function Icon({ children, filled = false }: { children: ReactNode; filled?: boolean }) {
  return (
    <svg
      className="icon"
      width="20"
      height="20"
      viewBox="0 0 20 20"
      fill={filled ? "currentColor" : "none"}
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="square"
      strokeLinejoin="miter"
      aria-hidden="true"
      focusable="false"
    >
      {children}
    </svg>
  );
}

export const HomeIcon = () => (
  <Icon>
    <path d="M3 9 10 3l7 6v8H3z" />
    <path d="M8 17v-5h4v5" />
  </Icon>
);
export const ChartIcon = () => (
  <Icon>
    <path d="M3 17h14M5.5 14V9M10 14V4M14.5 14v-7" />
  </Icon>
);
export const SaveIcon = ({ filled = false }: { filled?: boolean }) => (
  <Icon filled={filled}>
    <path d="M5 3h10v14l-5-3.5L5 17z" />
  </Icon>
);
export const PersonIcon = () => (
  <Icon>
    <path d="M7 4h6v5H7zM3.5 17v-4h13v4" />
  </Icon>
);
export const CheckIcon = () => (
  <Icon>
    <path d="m4 10.5 4 4 8-9" />
  </Icon>
);
export const CrossIcon = () => (
  <Icon>
    <path d="m5 5 10 10M15 5 5 15" />
  </Icon>
);
export const BackIcon = () => (
  <Icon>
    <path d="M12.5 4 6.5 10l6 6" />
  </Icon>
);
export const NextIcon = () => (
  <Icon>
    <path d="m7.5 4 6 6-6 6" />
  </Icon>
);
export const SheetIcon = () => (
  <Icon>
    <path d="M3 3h5v5H3zM12 3h5v5h-5zM3 12h5v5H3zM12 12h5v5h-5z" />
  </Icon>
);
export const FlagIcon = ({ filled = false }: { filled?: boolean }) => (
  <Icon>
    <path d="M5 17V3" />
    <path d="M5 4h10l-2.5 3.5L15 11H5z" fill={filled ? "currentColor" : "none"} />
  </Icon>
);
export const EyeIcon = () => (
  <Icon>
    <path d="M2 10 6 5.5h8L18 10l-4 4.5H6z" />
    <path d="M8.5 8.5h3v3h-3z" />
  </Icon>
);
export const EyeOffIcon = () => (
  <Icon>
    <path d="M2 10 6 5.5h8L18 10l-4 4.5H6z" />
    <path d="M8.5 8.5h3v3h-3z" />
    <path d="M4 3 16 17" />
  </Icon>
);
export const ClockIcon = () => (
  <Icon>
    <path d="M3 3h14v14H3z" />
    <path d="M10 6v4.5h3.5" />
  </Icon>
);
export const TrophyIcon = () => (
  <Icon>
    <path d="M6 3h8v5l-4 4-4-4z" />
    <path d="M6 5H3v2l3 2M14 5h3v2l-3 2M10 12v3M6.5 17h7" />
  </Icon>
);

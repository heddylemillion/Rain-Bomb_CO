/**
 * Small inline icons. They are decorative (aria-hidden): the text next to each one says what
 * it means, so nothing is conveyed by an icon or a colour alone.
 */

import type { SVGProps } from "react";

import type { TierOrNone } from "@/lib/tier";

type IconProps = { className?: string };

function Svg({ className, children, ...rest }: SVGProps<SVGSVGElement>) {
  return (
    <svg
      aria-hidden="true"
      focusable="false"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={2.25}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className ?? "size-[1.15em] shrink-0"}
      {...rest}
    >
      {children}
    </svg>
  );
}

/** A different shape per tier (circle, triangle, octagon, question mark). */
export function TierIcon({ tier, className }: IconProps & { tier: TierOrNone }) {
  switch (tier) {
    case "low":
      return (
        <Svg className={className} data-icon="tier-low">
          <circle cx="12" cy="12" r="9" />
          <path d="m8 12.5 2.6 2.6L16.2 9.5" />
        </Svg>
      );
    case "medium":
      return (
        <Svg className={className} data-icon="tier-medium">
          <path d="M12 3.2 2.6 19.8h18.8Z" />
          <path d="M12 9.8v4.6" />
          <path d="M12 17.3v.1" />
        </Svg>
      );
    case "high":
      return (
        <Svg className={className} data-icon="tier-high">
          <path d="M8.2 2.6h7.6l5.6 5.6v7.6l-5.6 5.6H8.2l-5.6-5.6V8.2Z" />
          <path d="M12 7.4v5.8" />
          <path d="M12 16.6v.1" />
        </Svg>
      );
    default:
      return (
        <Svg className={className} data-icon="tier-none">
          <circle cx="12" cy="12" r="9" />
          <path d="M9.4 9.4a2.6 2.6 0 1 1 3.7 2.4c-.7.3-1.1.9-1.1 1.6v.5" />
          <path d="M12 16.9v.1" />
        </Svg>
      );
  }
}

/** Simulated data: a lab flask. */
export function FlaskIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <path d="M9.5 3h5" />
      <path d="M10.2 3v6.2L4.6 18.4A1.8 1.8 0 0 0 6.1 21h11.8a1.8 1.8 0 0 0 1.5-2.6l-5.6-9.2V3" />
      <path d="M7.4 15h9.2" />
    </Svg>
  );
}

/** Stale data: a clock. */
export function ClockIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 7v5.2l3.4 2" />
    </Svg>
  );
}

/** Incomplete data: a circle with a gap. */
export function IncompleteIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <path d="M12 3a9 9 0 1 1-8.5 6" strokeDasharray="3 3" />
      <path d="M12 8v4.6" />
      <path d="M12 16v.1" />
    </Svg>
  );
}

export function ArrowLeftIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <path d="M19 12H5" />
      <path d="m11 6-6 6 6 6" />
    </Svg>
  );
}

export function ArrowRightIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <path d="M5 12h14" />
      <path d="m13 6 6 6-6 6" />
    </Svg>
  );
}

export function WarningIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <path d="M12 3.2 2.6 19.8h18.8Z" />
      <path d="M12 9.8v4.6" />
      <path d="M12 17.3v.1" />
    </Svg>
  );
}

/** A reason that pushes the score up. */
export function TrendUpIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <path d="m3 17 6-6 4 4 8-8" />
      <path d="M15 7h6v6" />
    </Svg>
  );
}

export function InfoIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v5.5" />
      <path d="M12 7.6v.1" />
    </Svg>
  );
}

export function CheckIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <circle cx="12" cy="12" r="9" />
      <path d="m8 12.5 2.6 2.6L16.2 9.5" />
    </Svg>
  );
}

/** Notifications on. */
export function BellIcon({ className }: IconProps) {
  return (
    <Svg className={className} data-icon="bell">
      <path d="M6 16V11a6 6 0 0 1 12 0v5l1.6 2H4.4Z" />
      <path d="M10 20.5a2.2 2.2 0 0 0 4 0" />
    </Svg>
  );
}

/** Notifications off, blocked or unavailable: a struck-through bell. */
export function BellOffIcon({ className }: IconProps) {
  return (
    <Svg className={className} data-icon="bell-off">
      <path d="M6 16V11a6 6 0 0 1 9.2-5.1M18 11v5l1.6 2H4.4L6 16" />
      <path d="M10 20.5a2.2 2.2 0 0 0 4 0" />
      <path d="M3.5 3.5l17 17" />
    </Svg>
  );
}

/** The iOS share button: a box with an arrow pointing up out of it. */
export function ShareIcon({ className }: IconProps) {
  return (
    <Svg className={className} data-icon="share">
      <path d="M12 3v11.5" />
      <path d="m8 7 4-4 4 4" />
      <path d="M8.5 10.5H6.5a1.5 1.5 0 0 0-1.5 1.5v7.5A1.5 1.5 0 0 0 6.5 21h11a1.5 1.5 0 0 0 1.5-1.5V12a1.5 1.5 0 0 0-1.5-1.5h-2" />
    </Svg>
  );
}

/** "Add to Home Screen": a rounded square with a plus. */
export function AddToHomeIcon({ className }: IconProps) {
  return (
    <Svg className={className} data-icon="add-to-home">
      <rect x="3.5" y="3.5" width="17" height="17" rx="4" />
      <path d="M12 8v8M8 12h8" />
    </Svg>
  );
}

/** Install the app: an arrow down into a tray. */
export function DownloadIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <path d="M12 3.5v11" />
      <path d="m7.5 10 4.5 4.5 4.5-4.5" />
      <path d="M4 16.5V19a1.5 1.5 0 0 0 1.5 1.5h13A1.5 1.5 0 0 0 20 19v-2.5" />
    </Svg>
  );
}

export function SpeakerIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4Z" />
      <path d="M15.5 9a4.2 4.2 0 0 1 0 6" />
      <path d="M18.2 6.5a7.8 7.8 0 0 1 0 11" />
    </Svg>
  );
}

export function SpeakerOffIcon({ className }: IconProps) {
  return (
    <Svg className={className}>
      <path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4Z" />
      <path d="m16 9.5 5 5M21 9.5l-5 5" />
    </Svg>
  );
}

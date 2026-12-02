import type { Verdict } from "./result";

/** Accessible names of the verdict icons. The verdict is also always shown as text. */
export const VERDICT_ICON_NAMES: Readonly<Record<Verdict, string>> = {
  PASS: "Pass (tick)",
  FAIL: "Fail (cross)",
  UNKNOWN: "Unknown (question mark)",
};

interface VerdictIconProps {
  readonly verdict: Verdict;
}

/**
 * A verdict icon whose **shape** differs per verdict (tick, cross, question mark), so colour is
 * never the only signal. It has an accessible name; the visible verdict text sits next to it.
 */
export function VerdictIcon({ verdict }: VerdictIconProps) {
  return (
    <svg
      className="verdict-icon"
      role="img"
      aria-label={VERDICT_ICON_NAMES[verdict]}
      viewBox="0 0 16 16"
      width="16"
      height="16"
      focusable="false"
    >
      <circle cx="8" cy="8" r="7.25" fill="none" stroke="currentColor" strokeWidth="1.5" />
      {verdict === "PASS" && (
        <path
          d="M4.5 8.5l2.25 2.25L11.5 5.75"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.75"
        />
      )}
      {verdict === "FAIL" && (
        <path d="M5.25 5.25l5.5 5.5M10.75 5.25l-5.5 5.5" stroke="currentColor" strokeWidth="1.75" />
      )}
      {verdict === "UNKNOWN" && (
        <>
          <path
            d="M6 6.25a2 2 0 1 1 2.75 1.85c-.5.2-.75.6-.75 1.15v.5"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.5"
          />
          <circle cx="8" cy="11.75" r="0.9" fill="currentColor" />
        </>
      )}
    </svg>
  );
}

// The Ashito logo: two running shoe prints with speed lines in a rounded
// square (ashiato, 足跡, means footprints), and the name in heavy italic
// capitals. The square takes the accent colour (currentColor), so it follows
// the Colour setting. The same drawing is in public/favicon.svg and icon.svg;
// the PNG app icons in public/ are renders of it (teal).
import { t } from "../i18n.js";

const SOLE =
  "M18 2C30 2 36 14 35 28C34 40 30 46 31 58C32 72 29 88 17 88C5 88 2 74 3 60C4 48 1 40 1 28C1 13 6 2 18 2Z" +
  "M10 12h16v6h-16ZM8 25h20v6h-20ZM8 38h19v6h-19ZM10 63h16v6h-16ZM10 75h15v6h-15Z";

export function LogoMark({ size = 32, className = "logo-mark" }) {
  return (
    <svg className={className} width={size} height={size} viewBox="0 0 128 128" aria-hidden="true" focusable="false">
      <rect width="128" height="128" rx="28" fill="currentColor" />
      <g fill="none" stroke="#fff" strokeLinecap="round" strokeWidth="7">
        <path d="M14 66H34" />
        <path d="M8 78H28" />
        <path d="M16 90H30" />
      </g>
      <path fill="#fff" fillRule="evenodd" d={SOLE} transform="translate(60 84) rotate(62) scale(0.6) translate(-18 -45)" />
      <path fill="#fff" fillRule="evenodd" d={SOLE} transform="translate(94 50) rotate(62) scale(-0.6 0.6) translate(-18 -45)" />
    </svg>
  );
}

// The name as it's drawn in the logo. Screen readers get "Ashito".
export function Wordmark({ className = "" }) {
  return (
    <span className={`wordmark ${className}`.trim()} aria-label={t("Ashito")} role="img">
      ASHITO
    </span>
  );
}

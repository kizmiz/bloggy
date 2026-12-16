export function ElevenLabsIcon({ size = 20 }: { size?: number }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      role="img"
      aria-label="ElevenLabs"
      className="shrink-0"
    >
      <rect x="1" y="1" width="22" height="22" rx="6" fill="#111111" />
      <rect x="6" y="8" width="2" height="8" fill="#fff" />
      <rect x="9.5" y="5.5" width="2" height="13" fill="#fff" />
      <rect x="13" y="8" width="2" height="8" fill="#fff" />
      <rect x="16.5" y="10" width="1.6" height="4" fill="#fff" opacity="0.85" />
    </svg>
  );
}

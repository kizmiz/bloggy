export function WordPressIcon({ size = 20 }: { size?: number }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      role="img"
      aria-label="WordPress"
      className="shrink-0"
    >
      <circle cx="12" cy="12" r="11" fill="#21759b" />
      <path
        d="M5.2 9.4h1.9l1.9 6.1 1.4-4.2-.9-2.9H8.7L9.4 6h3.4l1.5 4.9L15.7 6h1.9l-2.8 8.2-1.7 4.4h-1.6l1.1-3.6-2.4-5.6-2.1 7.1-.5 2.1H6.8L4.9 9.4Z"
        fill="#fff"
      />
      <path
        d="M17.6 6.7c.7 1.1 1.1 2.4 1.1 3.8 0 2.7-1.5 5.1-3.7 6.4l2.6-7.6c.2-.7.2-1.5 0-2.6Z"
        fill="#fff"
        opacity="0.9"
      />
    </svg>
  );
}

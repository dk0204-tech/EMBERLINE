export function BrandMark({
  size = 26,
  className = '',
  title,
}: {
  size?: number;
  className?: string;
  title?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 28 28"
      fill="none"
      className={`brand-mark-svg ${className}`.trim()}
      role={title ? 'img' : undefined}
      aria-label={title}
      aria-hidden={title ? undefined : true}
      focusable="false"
    >
      <circle cx="14" cy="14" r="12.3" stroke="currentColor" strokeOpacity="0.22" strokeWidth="1" />
      <path
        d="M9.4 8.3v11.4M9.4 14.1h6.9M9.4 8.3h8.6M9.4 19.7h8.6"
        stroke="var(--apricot)"
        strokeWidth="1.7"
        strokeLinecap="round"
      />
      <circle cx="19.7" cy="8.1" r="1.75" fill="currentColor" />
    </svg>
  );
}

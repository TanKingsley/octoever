/* 图标与共享小组件 */

const ICON_PATHS = {
  back: "M14.5 5.5 8 12l6.5 6.5",
  chat: "M4.5 6.5a2 2 0 0 1 2-2h11a2 2 0 0 1 2 2v7a2 2 0 0 1-2 2H9.5L5 19.2V6.5Z",
  todo: "M4.5 5.5h15v13h-15zM8 12l2.4 2.4L16 8.8",
  report: "M6 3.8h8l4.2 4.2v12.2H6zM13.8 3.8V8h4.4M9 12.5h6M9 16h4",
  file: "M3.8 7.2h5l1.6 2h9.8v9.6H3.8zM3.8 7.2V5.2h5l1.6 2",
  org: "M12 3.6a2.6 2.6 0 1 1 0 5.2 2.6 2.6 0 0 1 0-5.2ZM5 19.4v-2.2a3 3 0 0 1 3-3h8a3 3 0 0 1 3 3v2.2",
  gear: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Zm7.3-2.1a7.4 7.4 0 0 0 0-1.8l1.7-1.3-1.7-3-2 .8a7.5 7.5 0 0 0-1.6-.9l-.3-2.2h-3.4l-.3 2.2c-.6.2-1.1.5-1.6.9l-2-.8-1.7 3 1.7 1.3a7.4 7.4 0 0 0 0 1.8l-1.7 1.3 1.7 3 2-.8c.5.4 1 .7 1.6.9l.3 2.2h3.4l.3-2.2c.6-.2 1.1-.5 1.6-.9l2 .8 1.7-3-1.7-1.3Z",
  collapse: "M4.5 4.5h15v15h-15zM10 4.5v15",
  search: "M11 17.5a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13Zm4.8-.2 3.7 3.7",
  plus: "M12 5.5v13M5.5 12h13",
  sparkle: "M12 3.8l1.9 4.9 4.9 1.9-4.9 1.9L12 17.4l-1.9-4.9-4.9-1.9 4.9-1.9L12 3.8ZM18.4 16.2l.7 1.8 1.8.7-1.8.7-.7 1.8-.7-1.8-1.8-.7 1.8-.7.7-1.8Z",
  clock: "M12 20.2a8.2 8.2 0 1 0 0-16.4 8.2 8.2 0 0 0 0 16.4ZM12 7.6V12l3 1.8",
  close: "M6 6l12 12M18 6 6 18",
  check: "M5 12.5l4.5 4.5L19 7.5",
  warn: "M12 4.4 21 19.6H3L12 4.4ZM12 10v4.2M12 17.1v.1",
  refresh: "M19.5 12a7.5 7.5 0 1 1-2.6-5.7M19.5 4.5V9h-4.4",
  play: "M8 5.5l10 6.5-10 6.5z",
  mail: "M3.8 6.5h16.4v11H3.8zM3.8 7.2 12 13l8.2-5.8",
  chevron: "M9 6.5 15 12l-6 5.5",
  down: "M6.5 9.5 12 15l5.5-5.5",
  link: "M10.5 13.5 13.5 10.5M9 15l-1.4 1.4a3.2 3.2 0 0 1-4.5-4.5L4.9 10M15 9l1.4-1.4a3.2 3.2 0 0 1 4.5 4.5L19.1 14",
  dot: "M12 12h.01",
  calendar: "M4.5 6.8h15v12.7h-15zM4.5 10.5h15M8.4 4.4v3.6M15.6 4.4v3.6",
  target: "M12 20a8 8 0 1 0 0-16 8 8 0 0 0 0 16ZM12 15.6a3.6 3.6 0 1 0 0-7.2 3.6 3.6 0 0 0 0 7.2Z",
  layers: "M12 4.2 3.8 8.6 12 13l8.2-4.4L12 4.2ZM3.8 15.4 12 19.8l8.2-4.4",
  db: "M12 4.2c4 0 7 1 7 2.2S16 8.6 12 8.6 5 7.6 5 6.4s3-2.2 7-2.2ZM5 6.4v11c0 1.2 3 2.2 7 2.2s7-1 7-2.2v-11M5 12c0 1.2 3 2.2 7 2.2s7-1 7-2.2"
};

function Icon({ name, size = 18, stroke = 1.6, style }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={size}
      height={size}
      fill="none"
      stroke="currentColor"
      strokeWidth={stroke}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      style={style}
    >
      <path d={ICON_PATHS[name] || ICON_PATHS.dot} />
    </svg>
  );
}

function Tag({ children, tone, primary, solid, ok, warn }) {
  const resolved = tone || (primary ? "primary" : solid ? "solid" : ok ? "ok" : warn ? "warn" : "neutral");
  return <span className={`tag tag-${resolved}`}>{children}</span>;
}

const AVATAR_COLORS = [
  ["#DCE9F8", "#23528C"],
  ["#E4EFE7", "#2E6B4F"],
  ["#F6E7DA", "#8A5426"],
  ["#E9E3F5", "#4F3F80"],
  ["#F5E1E1", "#8A3A3A"]
];

function Avatar({ name, idx = 0, size = 28 }) {
  const [bg, fg] = AVATAR_COLORS[idx % AVATAR_COLORS.length];
  return (
    <span className="avatar" style={{ background: bg, color: fg, width: size, height: size, fontSize: size * 0.38 }}>
      {name.slice(-2)}
    </span>
  );
}

function Switch({ checked, onChange, label }) {
  return (
    <button
      type="button"
      className={`switch${checked ? " on" : ""}`}
      role="switch"
      aria-checked={checked}
      aria-label={label}
      onClick={() => onChange(!checked)}
    >
      <span className="knob"></span>
    </button>
  );
}

Object.assign(window, { Icon, Tag, Avatar, Switch });

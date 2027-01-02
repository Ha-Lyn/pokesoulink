"use client";

// The inline script in layout.js sets data-theme before first paint; CSS picks the icon.
function toggle() {
  const root = document.documentElement;
  const theme = root.dataset.theme === "dark" ? "light" : "dark";
  root.dataset.theme = theme;
  try {
    localStorage.setItem("theme", theme);
  } catch {
    // Storage can be blocked; the choice then lasts until the page reloads.
  }
}

export default function ThemeToggle() {
  return (
    <button className="theme" onClick={toggle} aria-label="Switch between light and dark theme">
      <svg className="moon" viewBox="0 0 24 24" aria-hidden="true">
        <path fill="currentColor" d="M20.5 14.5A9 9 0 0 1 9.5 3.5a9 9 0 1 0 11 11z" />
      </svg>
      <svg className="sun" viewBox="0 0 24 24" aria-hidden="true">
        <circle cx="12" cy="12" r="5" fill="currentColor" />
        <path stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" d="M12 1.5v2.5M12 20v2.5M1.5 12H4M20 12h2.5M4.6 4.6l1.7 1.7M17.7 17.7l1.7 1.7M4.6 19.4l1.7-1.7M17.7 6.3l1.7-1.7" />
      </svg>
    </button>
  );
}

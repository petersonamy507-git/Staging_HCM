import { useId } from 'react'

/** The InovioHCM logo: a navy tile with three people and a teal check mark, then "Inovio" in navy and "HCM" in teal. The mark is SVG and the name is real text, so the logo scales with its font size and is never cut off, whatever font or screen the browser has. */
export function Logo() {
  const id = useId().replace(/:/g, '')
  return (
    <span className="logo" role="img" aria-label="InovioHCM.ai">
      <svg className="logo-mark" viewBox="0 0 52 52" aria-hidden="true" xmlns="http://www.w3.org/2000/svg">
        <defs>
          <linearGradient id={`${id}tile`} x1="0.1" y1="0" x2="0.9" y2="1">
            <stop offset="0" stopColor="#1d56a8" />
            <stop offset="1" stopColor="#0c3170" />
          </linearGradient>
        </defs>
        <rect x="1" y="1" width="50" height="50" rx="13" fill={`url(#${id}tile)`} />
        <circle cx="13.5" cy="21" r="4.3" fill="#fff" />
        <path d="M7 36.5V32c0-3.6 2.6-6.2 6.5-6.2 1.6 0 2.9.4 3.9 1.1L19 36.5z" fill="#fff" />
        <circle cx="38.8" cy="19.8" r="4" fill="#fff" />
        <circle cx="26" cy="14.5" r="5.8" fill="#fff" />
        <path d="M18.6 37V28.6c0-4 3.2-6.4 7.4-6.4s7.4 2.4 7.4 6.4V32z" fill="#fff" />
        <path d="M16.5 34.5 25 43.5 45.5 25.5" fill="none" stroke="#1db5a3" strokeWidth="4.6" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
      <span className="logo-name" aria-hidden="true">Inov<span className="logo-i">ı</span>o<b>HCM</b><span className="logo-ai">.ai</span></span>
    </span>
  )
}

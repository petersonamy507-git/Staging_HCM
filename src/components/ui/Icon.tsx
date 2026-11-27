import { iconPaths } from './iconPaths'

type IconProps = {
  name: string
  className?: string
}

export function Icon({ name, className = '' }: IconProps) {
  const body = iconPaths[name] ?? iconPaths.list
  return (
    <svg
      className={`ico ${className}`.trim()}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: body }}
    />
  )
}

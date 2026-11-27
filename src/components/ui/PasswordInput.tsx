import { useState, type InputHTMLAttributes } from 'react'
import { Icon } from './Icon'

/** A password box with an eye button: press it to read what is typed, press it again to hide it. Takes every ordinary input attribute; `type` is decided here. */
export function PasswordInput({ className = 'input', ...rest }: Omit<InputHTMLAttributes<HTMLInputElement>, 'type'>) {
  const [seen, setSeen] = useState(false)
  return (
    <span className="pw-box">
      <input {...rest} className={className} type={seen ? 'text' : 'password'} />
      <button type="button" className="pw-eye" tabIndex={-1} aria-label={seen ? 'Hide password' : 'Show password'} aria-pressed={seen} title={seen ? 'Hide password' : 'Show password'} onClick={() => setSeen((now) => !now)}>
        <Icon name={seen ? 'eyeOff' : 'eye'} />
      </button>
    </span>
  )
}

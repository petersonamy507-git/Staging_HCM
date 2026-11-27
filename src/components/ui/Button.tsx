import type { ButtonHTMLAttributes, ReactNode } from 'react'
import { Link } from 'react-router-dom'

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'ghost'
  size?: 'md' | 'sm'
}

export function Button({ variant = 'primary', size = 'md', className = '', type = 'button', ...props }: ButtonProps) {
  const classes = ['btn', variant === 'ghost' ? 'ghost' : '', size === 'sm' ? 'sm' : '', className].filter(Boolean).join(' ')
  return <button type={type} className={classes} {...props} />
}

type ButtonLinkProps = {
  to: string
  variant?: 'primary' | 'ghost'
  size?: 'md' | 'sm'
  children: ReactNode
  className?: string
}

export function ButtonLink({ to, variant = 'primary', size = 'md', className = '', children }: ButtonLinkProps) {
  const classes = ['btn', variant === 'ghost' ? 'ghost' : '', size === 'sm' ? 'sm' : '', className].filter(Boolean).join(' ')
  return <Link to={to} className={classes}>{children}</Link>
}

import type { ButtonHTMLAttributes } from 'react';
import { buttonClasses, type ButtonVariant } from './button-styles';

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  /** 48 px tall, for the Console's main actions on tablets and phones. */
  touch?: boolean;
}

/** One primary per view; verbs for labels. Put a lucide icon before the label as a child. */
export function Button({ variant = 'primary', touch = false, type = 'button', className, ...props }: ButtonProps) {
  return <button type={type} className={buttonClasses({ variant, touch, className })} {...props} />;
}

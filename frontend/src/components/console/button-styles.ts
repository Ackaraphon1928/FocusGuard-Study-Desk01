import { cx } from './cx';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';

const variants: Record<ButtonVariant, string> = {
  primary: 'border-pine bg-pine text-on-pine hover:bg-pine-dark hover:border-pine-dark',
  secondary: 'border-line bg-surface text-ink hover:bg-sage-light',
  ghost: 'border-transparent bg-transparent text-pine hover:bg-sage-light',
  danger: 'border-danger-line bg-danger-bg text-danger-ink hover:bg-danger-bg-hover',
};

/** Class names of a Button, for links that must look like one: <Link className={buttonClasses({ variant: 'secondary' })}>. */
export function buttonClasses({ variant = 'primary', touch = false, className }: { variant?: ButtonVariant; touch?: boolean; className?: string } = {}): string {
  return cx(
    'inline-flex items-center justify-center gap-2 rounded-lg border font-semibold no-underline transition-colors active:translate-y-px disabled:cursor-not-allowed disabled:opacity-50 disabled:active:translate-y-0 [&_svg]:size-4 [&_svg]:shrink-0',
    touch ? 'min-h-12 px-5 py-2 text-sm' : 'min-h-10 px-3.5 py-2 text-xs',
    variants[variant],
    className,
  );
}

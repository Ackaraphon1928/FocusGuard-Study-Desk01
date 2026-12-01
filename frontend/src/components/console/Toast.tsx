import type { ReactNode } from 'react';
import { Toaster } from 'sonner';
import { useTheme } from '../../lib/theme';
import { Toast } from './ToastView';

export { Toast };

/** Renders active toasts bottom centre, above the mobile tab bar. Mount once, inside the router. */
export function ToastProvider({ children }: { children?: ReactNode }) {
  const { resolved } = useTheme();
  return <>
    {children}
    <Toaster
      theme={resolved}
      position="bottom-center"
      visibleToasts={3}
      toastOptions={{ unstyled: true, className: 'w-full max-w-110' }}
      offset={{ bottom: 'var(--toast-bottom)' }}
      mobileOffset={{ bottom: 'var(--toast-bottom)', left: '1rem', right: '1rem' }}
      className="z-60"
    />
  </>;
}

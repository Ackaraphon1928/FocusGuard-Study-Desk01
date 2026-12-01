import type { ReactNode } from 'react';
import { useInRouterContext, useLocation } from 'react-router-dom';
import { Toaster } from 'sonner';
import { useTheme } from '../../lib/theme';
import { Toast } from './ToastView';

export { Toast };

function ToastViewport({ bottom }: { bottom: string }) {
  const { resolved } = useTheme();
  return (
    <Toaster
      theme={resolved}
      position="bottom-center"
      visibleToasts={3}
      toastOptions={{ unstyled: true, className: 'w-full max-w-110' }}
      offset={{ bottom }}
      mobileOffset={{ bottom, left: '1rem', right: '1rem' }}
      className="z-60"
    />
  );
}

function RouterToastViewport() {
  const { pathname } = useLocation();
  const noTabBar = pathname === '/sign-in' || pathname === '/setup';
  const bottom = noTabBar ? 'calc(1.5rem + env(safe-area-inset-bottom, 0px))' : 'var(--toast-bottom)';
  return <ToastViewport bottom={bottom} />;
}

/** Renders active toasts bottom centre, above the mobile tab bar. Mount once, inside the router. */
export function ToastProvider({ children }: { children?: ReactNode }) {
  const inRouter = useInRouterContext();
  return <>
    {children}
    {inRouter ? <RouterToastViewport /> : <ToastViewport bottom="var(--toast-bottom)" />}
  </>;
}

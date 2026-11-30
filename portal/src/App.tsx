import { Route, Routes } from 'react-router-dom';
import { RequireAuth } from './components/RequireAuth';
import { SessionWatcher } from './components/SessionWatcher';
import { SignInPage } from './pages/SignInPage';

export function App() {
  return <>
    <SessionWatcher />
    <Routes>
      <Route path="/sign-in" element={<SignInPage />} />
      <Route path="*" element={<RequireAuth><main className="p-6"><h1 className="type-display-m">ParentSense</h1></main></RequireAuth>} />
    </Routes>
  </>;
}

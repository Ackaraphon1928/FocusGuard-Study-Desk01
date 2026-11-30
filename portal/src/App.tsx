import { Route, Routes } from 'react-router-dom';
import { AppShell } from './components/AppShell';
import { HouseholdGate } from './components/HouseholdGate';
import { RequireAuth } from './components/RequireAuth';
import { SessionWatcher } from './components/SessionWatcher';
import { PairDeskPage } from './pages/PairDeskPage';
import { RulesPage } from './pages/RulesPage';
import { SetupHouseholdPage } from './pages/SetupHouseholdPage';
import { SignInPage } from './pages/SignInPage';

export function App() {
  return <>
    <SessionWatcher />
    <Routes>
      <Route path="/sign-in" element={<SignInPage />} />
      <Route path="/setup" element={<RequireAuth><SetupHouseholdPage /></RequireAuth>} />
      <Route element={<RequireAuth><HouseholdGate /></RequireAuth>}>
        <Route element={<AppShell />}>
          <Route index element={<h1 className="type-display-m">Home</h1>} />
          <Route path="pair" element={<PairDeskPage />} />
          <Route path="rules" element={<RulesPage />} />
        </Route>
      </Route>
    </Routes>
  </>;
}

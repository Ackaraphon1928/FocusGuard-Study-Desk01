import { Route, Routes } from 'react-router-dom';
import { AppShell } from './components/AppShell';
import { HouseholdGate } from './components/HouseholdGate';
import { RequireAuth } from './components/RequireAuth';
import { SessionWatcher } from './components/SessionWatcher';
import { AssignmentsPage } from './pages/AssignmentsPage';
import { EditAssignmentPage, NewAssignmentPage } from './pages/AssignmentEditorPage';
import { HomePage } from './pages/HomePage';
import { LivePage } from './pages/LivePage';
import { NotFoundPage } from './pages/NotFoundPage';
import { PairDeskPage } from './pages/PairDeskPage';
import { ReportPage } from './pages/ReportPage';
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
          <Route index element={<HomePage />} />
          <Route path="pair" element={<PairDeskPage />} />
          <Route path="rules" element={<RulesPage />} />
          <Route path="assignments" element={<AssignmentsPage />} />
          <Route path="assignments/new" element={<NewAssignmentPage />} />
          <Route path="assignments/:assignmentId/edit" element={<EditAssignmentPage />} />
          <Route path="assignments/:assignmentId" element={<ReportPage />} />
          <Route path="assignments/:assignmentId/live" element={<LivePage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Route>
    </Routes>
  </>;
}

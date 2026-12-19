import { Route, Routes } from 'react-router-dom'
import { RequireAuth, RequireRole } from './auth/guards'
import AppShell from './components/AppShell'
import AssistantPage from './pages/AssistantPage'
import AutomationPage from './pages/AutomationPage'
import DashboardPage from './pages/DashboardPage'
import KnowledgeBasePage from './pages/KnowledgeBasePage'
import LoginPage from './pages/LoginPage'
import NewTicketPage from './pages/NewTicketPage'
import NotFoundPage from './pages/NotFoundPage'
import TicketDetailPage from './pages/TicketDetailPage'
import TicketsPage from './pages/TicketsPage'
import UsersPage from './pages/UsersPage'
import WorkflowPage from './pages/WorkflowPage'

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />

      {/* Everything below needs a signed-in user and gets the sidebar layout. */}
      <Route element={<RequireAuth><AppShell /></RequireAuth>}>
        <Route index element={<DashboardPage />} />
        <Route path="tickets" element={<TicketsPage />} />
        <Route path="tickets/new" element={<RequireRole roles={['employee']}><NewTicketPage /></RequireRole>} />
        <Route path="tickets/:id" element={<TicketDetailPage />} />
        <Route path="assistant" element={<AssistantPage />} />
        <Route path="knowledge-base" element={<RequireRole roles={['agent', 'admin']}><KnowledgeBasePage /></RequireRole>} />
        <Route path="workflow" element={<RequireRole roles={['agent', 'admin']}><WorkflowPage /></RequireRole>} />
        <Route path="automation" element={<RequireRole roles={['admin']}><AutomationPage /></RequireRole>} />
        <Route path="users" element={<RequireRole roles={['admin']}><UsersPage /></RequireRole>} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  )
}

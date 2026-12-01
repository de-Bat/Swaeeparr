import { useEffect } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { setUnauthorizedHandler } from "./api";
import Layout from "./layout/Layout";
import Dashboard from "./pages/Dashboard";
import Candidates from "./pages/Candidates";
import History from "./pages/History";
import Library from "./pages/Library";
import Login from "./pages/Login";
import Connect from "./pages/settings/Connect";
import General from "./pages/settings/General";
import Rules from "./pages/settings/Rules";
import Subscriptions from "./pages/settings/Subscriptions";
import CleanuparrSettings from "./pages/settings/tools/CleanuparrSettings";
import QbitManageSettings from "./pages/settings/tools/QbitManageSettings";
import { SystemStatus, SystemTasks } from "./pages/System";
import RequireAuth from "./RequireAuth";

function UnauthorizedRedirect() {
  const navigate = useNavigate();
  const location = useLocation();
  useEffect(() => {
    setUnauthorizedHandler(() => {
      if (location.pathname !== "/login") navigate("/login");
    });
  }, [navigate, location.pathname]);
  return null;
}

export default function App() {
  return (
    <>
      <UnauthorizedRedirect />
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route element={<RequireAuth />}>
          <Route element={<Layout />}>
            <Route path="/" element={<Navigate to="/dashboard" replace />} />
            <Route path="/dashboard" element={<Dashboard />} />
            <Route path="/candidates" element={<Candidates />} />
            <Route path="/library" element={<Library />} />
            <Route path="/history" element={<History />} />
            <Route path="/system/tasks" element={<SystemTasks />} />
            <Route path="/system/status" element={<SystemStatus />} />
            <Route path="/settings/connect" element={<Connect />} />
            <Route path="/settings/subscriptions" element={<Subscriptions />} />
            <Route path="/settings/rules" element={<Rules />} />
            <Route path="/settings/general" element={<General />} />
            <Route path="/settings/tools/cleanuparr" element={<CleanuparrSettings />} />
            <Route path="/settings/tools/qbit_manage" element={<QbitManageSettings />} />
            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Route>
        </Route>
      </Routes>
    </>
  );
}

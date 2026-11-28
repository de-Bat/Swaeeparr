import { useEffect } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { setUnauthorizedHandler } from "./api";
import Layout from "./layout/Layout";
import Candidates from "./pages/Candidates";
import History from "./pages/History";
import Library from "./pages/Library";
import Login from "./pages/Login";
import Placeholder from "./pages/Placeholder";
import { SystemStatus, SystemTasks } from "./pages/System";
import RequireAuth from "./RequireAuth";

const PAGES: [string, string][] = [
  ["/settings/connect", "Connect"],
  ["/settings/subscriptions", "Subscriptions"],
  ["/settings/rules", "Rules"],
  ["/settings/general", "General"],
];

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
            <Route path="/" element={<Navigate to="/candidates" replace />} />
            <Route path="/candidates" element={<Candidates />} />
            <Route path="/library" element={<Library />} />
            <Route path="/history" element={<History />} />
            <Route path="/system/tasks" element={<SystemTasks />} />
            <Route path="/system/status" element={<SystemStatus />} />
            {PAGES.map(([path, title]) => (
              <Route key={path} path={path} element={<Placeholder title={title} />} />
            ))}
            <Route path="*" element={<Navigate to="/candidates" replace />} />
          </Route>
        </Route>
      </Routes>
    </>
  );
}

import { useEffect } from "react";
import { Navigate, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { setUnauthorizedHandler } from "./api";
import Layout from "./layout/Layout";
import Candidates from "./pages/Candidates";
import Login from "./pages/Login";
import Placeholder from "./pages/Placeholder";
import RequireAuth from "./RequireAuth";

const PAGES: [string, string][] = [
  ["/library", "Library"],
  ["/history", "History"],
  ["/settings/connect", "Connect"],
  ["/settings/subscriptions", "Subscriptions"],
  ["/settings/rules", "Rules"],
  ["/settings/general", "General"],
  ["/system/tasks", "Tasks"],
  ["/system/status", "Status"],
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

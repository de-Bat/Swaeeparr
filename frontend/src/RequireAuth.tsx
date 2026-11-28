import { useQuery } from "@tanstack/react-query";
import { Navigate, Outlet } from "react-router-dom";
import { authStateQuery } from "./pages/Login";

/** Gate for app routes: unauthenticated users (or first-run setup) go to /login. */
export default function RequireAuth() {
  const { data, isLoading, isError } = useQuery(authStateQuery);
  if (isLoading) return null;
  if (isError || !data || data.needsSetup || !data.authenticated) {
    return <Navigate to="/login" replace />;
  }
  return <Outlet />;
}

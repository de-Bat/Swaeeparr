import { faBroom } from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";
import { apiGet, apiSend } from "../api";
import styles from "./Login.module.css";

export interface AuthState {
  needsSetup: boolean;
  authenticated: boolean;
  method: string;
}

export const authStateQuery = {
  queryKey: ["auth-state"],
  queryFn: () => apiGet<AuthState>("/auth/state"),
  retry: false,
} as const;

export default function Login() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { data, isLoading, isError } = useQuery(authStateQuery);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const setup = data?.needsSetup ?? false;

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (setup && password !== confirm) {
      setError("Passwords do not match");
      return;
    }
    setBusy(true);
    try {
      await apiSend("POST", setup ? "/auth/setup" : "/auth/login", { username, password });
      await queryClient.invalidateQueries({ queryKey: authStateQuery.queryKey });
      navigate("/candidates", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={styles.page}>
      <form className={styles.card} onSubmit={submit}>
        <div className={styles.logo}>
          <FontAwesomeIcon icon={faBroom} className={styles.logoIcon} />
          <span>Sweeparr</span>
        </div>
        {isLoading && <p className={styles.note}>Loading...</p>}
        {isError && <p className={styles.error}>Cannot reach the server</p>}
        {data && (
          <>
            <h1 className={styles.title}>{setup ? "Create account" : "Sign in"}</h1>
            <label className={styles.field}>
              Username
              <input
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                autoComplete="username"
                required
              />
            </label>
            <label className={styles.field}>
              Password
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                autoComplete={setup ? "new-password" : "current-password"}
                required
              />
            </label>
            {setup && (
              <label className={styles.field}>
                Confirm password
                <input
                  type="password"
                  value={confirm}
                  onChange={(e) => setConfirm(e.target.value)}
                  autoComplete="new-password"
                  required
                />
              </label>
            )}
            {error && (
              <p className={styles.error} role="alert">
                {error}
              </p>
            )}
            <button className={styles.submit} type="submit" disabled={busy}>
              {setup ? "Create account" : "Sign in"}
            </button>
          </>
        )}
      </form>
    </div>
  );
}

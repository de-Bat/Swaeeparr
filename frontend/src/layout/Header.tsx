import {
  faBars,
  faBroom,
  faMagnifyingGlass,
  faMoon,
  faRightFromBracket,
  faSun,
} from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { type FormEvent, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { apiSend } from "../api";
import { useTheme } from "../hooks/useTheme";
import styles from "./Header.module.css";

interface Props {
  showMenuButton: boolean;
  onMenu: () => void;
}

export default function Header({ showMenuButton, onMenu }: Props) {
  const navigate = useNavigate();
  const { theme, toggle } = useTheme();
  const [query, setQuery] = useState("");

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    navigate(q ? `/library?q=${encodeURIComponent(q)}` : "/library");
  };

  const logout = async () => {
    try {
      await apiSend("POST", "/auth/logout");
    } finally {
      navigate("/login");
    }
  };

  return (
    <header className={styles.header}>
      {showMenuButton && (
        <button type="button" className={styles.iconButton} aria-label="Open menu" onClick={onMenu}>
          <FontAwesomeIcon icon={faBars} />
        </button>
      )}
      <Link to="/candidates" className={styles.logo}>
        <FontAwesomeIcon icon={faBroom} className={styles.logoIcon} />
        <span>Sweeparr</span>
      </Link>
      <form className={styles.search} onSubmit={submit} role="search">
        <FontAwesomeIcon icon={faMagnifyingGlass} className={styles.searchIcon} />
        <input
          type="search"
          placeholder="Search library"
          aria-label="Search library"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
      </form>
      <div className={styles.actions}>
        <button
          type="button"
          className={styles.iconButton}
          aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
          onClick={toggle}
        >
          <FontAwesomeIcon icon={theme === "dark" ? faSun : faMoon} />
        </button>
        <button type="button" className={styles.iconButton} aria-label="Log out" onClick={logout}>
          <FontAwesomeIcon icon={faRightFromBracket} />
        </button>
      </div>
    </header>
  );
}

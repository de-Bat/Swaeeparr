import { faChevronDown, faChevronRight } from "@fortawesome/free-solid-svg-icons";
import { FontAwesomeIcon } from "@fortawesome/react-fontawesome";
import { useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import { NAV } from "./nav";
import styles from "./Sidebar.module.css";

export default function Sidebar() {
  const { pathname } = useLocation();
  const [toggled, setToggled] = useState<Record<string, boolean>>({});
  const isOpen = (label: string, prefix?: string) =>
    toggled[label] ?? Boolean(prefix && pathname.startsWith(prefix));

  return (
    <nav className={styles.sidebar} aria-label="Main">
      {NAV.map((item) => {
        if (item.to) {
          return (
            <NavLink
              key={item.label}
              to={item.to}
              className={({ isActive }) => `${styles.item} ${isActive ? styles.active : ""}`}
            >
              <FontAwesomeIcon icon={item.icon} className={styles.icon} fixedWidth />
              <span>{item.label}</span>
            </NavLink>
          );
        }
        const open = isOpen(item.label, item.prefix);
        const sectionActive = Boolean(item.prefix && pathname.startsWith(item.prefix));
        return (
          <div key={item.label}>
            <button
              type="button"
              aria-expanded={open}
              className={`${styles.item} ${styles.parent} ${sectionActive ? styles.active : ""}`}
              onClick={() => setToggled((t) => ({ ...t, [item.label]: !open }))}
            >
              <FontAwesomeIcon icon={item.icon} className={styles.icon} fixedWidth />
              <span>{item.label}</span>
              <FontAwesomeIcon
                icon={open ? faChevronDown : faChevronRight}
                className={styles.chevron}
              />
            </button>
            {open &&
              item.children?.map((child) => (
                <NavLink
                  key={child.to}
                  to={child.to}
                  className={({ isActive }) =>
                    `${styles.item} ${styles.child} ${isActive ? styles.activeChild : ""}`
                  }
                >
                  {child.label}
                </NavLink>
              ))}
          </div>
        );
      })}
    </nav>
  );
}

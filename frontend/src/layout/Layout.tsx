import { useEffect, useState } from "react";
import { Outlet, useLocation } from "react-router-dom";
import { useIsMobile } from "../hooks/useIsMobile";
import Header from "./Header";
import styles from "./Layout.module.css";
import Sidebar from "./Sidebar";

export default function Layout() {
  const mobile = useIsMobile();
  const [drawerOpen, setDrawerOpen] = useState(false);
  const location = useLocation();

  // Close the drawer on any navigation, including query-only changes.
  useEffect(() => {
    setDrawerOpen(false);
  }, [location.pathname, location.search]);

  return (
    <div className={styles.shell}>
      <Header showMenuButton={mobile} onMenu={() => setDrawerOpen(true)} />
      {!mobile && (
        <aside className={styles.sidebarSlot}>
          <Sidebar />
        </aside>
      )}
      {mobile && drawerOpen && (
        <>
          <div className={styles.backdrop} onClick={() => setDrawerOpen(false)} />
          <aside className={styles.drawer}>
            <Sidebar />
          </aside>
        </>
      )}
      <main className={mobile ? styles.contentMobile : styles.content}>
        <Outlet />
      </main>
    </div>
  );
}

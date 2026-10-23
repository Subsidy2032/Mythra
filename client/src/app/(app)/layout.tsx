import { AppBar } from "@/components/app-bar";

import styles from "./layout.module.css";

/** The logged-in pages (not login or change-password): the app bar over the page, lit from above. */
export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <div className={styles.shell}>
      <AppBar />
      {children}
    </div>
  );
}

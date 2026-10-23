import { AppBar } from "@/components/app-bar";
import { getChosenTheme } from "@/lib/chosen-theme";

import styles from "./layout.module.css";

/** The logged-in pages (not login or change-password): the app bar over the page, lit from above. */
export default async function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <div className={styles.shell}>
      <AppBar theme={await getChosenTheme()} />
      {children}
    </div>
  );
}

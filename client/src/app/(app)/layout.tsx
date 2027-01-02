import { AppBar } from "@/components/app-bar";
import { DemoProvider } from "@/components/demo";
import { LeaveProvider } from "@/components/leave-link";
import { getChosenTheme } from "@/lib/chosen-theme";
import { getCurrentUser, getDemo } from "@/lib/session";

import styles from "./layout.module.css";

/**
 * The logged-in pages (not login or change-password): the app bar over the page, lit from above, and the one dialog that
 * asks before a form with unsaved changes is left.
 */
export default async function AppLayout({ children }: LayoutProps<"/">) {
  const [theme, demo, user] = await Promise.all([getChosenTheme(), getDemo(), getCurrentUser()]);
  const expiresAt = user?.expires_at ?? null;
  return (
    <DemoProvider demo={demo} guest={expiresAt !== null}>
      <LeaveProvider>
        <div className={styles.shell}>
          <AppBar
            theme={theme}
            demo={demo && { note: demoNote(expiresAt), sourceUrl: demo.source_url }}
          />
          {children}
        </div>
      </LeaveProvider>
    </DemoProvider>
  );
}

/** What the app bar's "Demo" says of it: what runs, and for a guest, when what they made goes. */
function demoNote(expiresAt: string | null): string {
  const note = "This is a demo: only the mock models run, and they make placeholders.";
  if (expiresAt === null) return note;
  const hours = Math.max(1, Math.ceil((new Date(expiresAt).getTime() - Date.now()) / 3_600_000));
  return `${note} Your projects are deleted in about ${hours} ${hours === 1 ? "hour" : "hours"}.`;
}

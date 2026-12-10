"use client";

import type { ReactNode } from "react";

import { RailLayout, type RailItem } from "@/components/rail";

import styles from "./settings.module.css";

// The page's sections, in order, for the rail beside them.
const SECTIONS: RailItem[] = [
  { id: "api-keys", label: "API keys", icon: "key" },
  { id: "default-models", label: "Default models", icon: "models" },
  { id: "prices", label: "Prices", icon: "price" },
  { id: "plans", label: "Plans", icon: "calendar" },
  { id: "limits", label: "Limits", icon: "gauge" },
];

/** The settings page: its heading and sections, beside the rail that lists them. */
export function SettingsLayout({ children }: { children: ReactNode }) {
  return (
    <RailLayout title="Settings" items={SECTIONS}>
      <div className={styles.page}>
        <header>
          <p className={styles.eyebrow}>For every project</p>
          <h1>Settings</h1>
          <p className={styles.hint}>
            What every project starts with, and this deployment&apos;s accounts with the providers whose models it runs.
          </p>
        </header>
        {children}
      </div>
    </RailLayout>
  );
}

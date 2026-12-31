"use client";

import type { TrashedProject } from "@/lib/api";
import { describeSpent } from "@/lib/costs";

import { deleteProjectForGood, restoreProject } from "./actions";
import { Trash } from "./trash";

/** The projects in the trash, under those that are there: each with how much of it there is and what it cost. */
export function ProjectTrash({ projects }: { projects: TrashedProject[] }) {
  return (
    <Trash
      called={`deleted ${projects.length === 1 ? "project" : "projects"}`}
      heading="projects"
      items={projects.map(({ id, title, names, scenes, currency, spent, trashed_until }) => {
        const facts = [
          `${scenes} ${scenes === 1 ? names.scene : names.scenes}`,
          `${describeSpent(spent, currency)} spent`,
        ];
        return {
          ...{ id, what: title, name: title, facts, until: trashed_until, one: names.project },
          loses: (
            <p>
              <strong dir="auto">{title}</strong> is deleted with everything made for it: {facts.join(", ")}. This
              can&apos;t be taken back.
            </p>
          ),
          restore: () => restoreProject(id),
          deleteForGood: () => deleteProjectForGood(id),
        };
      })}
    />
  );
}

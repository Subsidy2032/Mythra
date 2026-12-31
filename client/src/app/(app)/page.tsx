import type { CSSProperties } from "react";
import Link from "next/link";

import { Icon } from "@/components/icon";
import { listProjects, listTrashedProjects, type ProjectSummary } from "@/lib/api";
import { hueOf } from "@/lib/hue";
import { getSessionToken, requireUser } from "@/lib/session";

import styles from "./home.module.css";
import { ProjectTrash } from "./projects/_trash/project-trash";

const DATE = new Intl.DateTimeFormat("en", { dateStyle: "medium" });

/**
 * Every project, newest first, as posters that open the project; a way to start a new one; and those in the trash, in the
 * same place on the page with projects and without, so that what it says of one stays as the first comes back.
 */
export default async function Home() {
  await requireUser();
  const token = (await getSessionToken())!;
  const [projects, trashed] = await Promise.all([listProjects(token), listTrashedProjects(token)]);
  return (
    <main className={styles.page}>
      <header className={styles.header}>
        <div>
          <p className={styles.eyebrow}>Your productions</p>
          <h1 id="projects" tabIndex={-1}>Projects</h1>
        </div>
        {projects.length > 0 && <NewProjectLink />}
      </header>
      {projects.length > 0 ? (
        <ul className={styles.grid} aria-label="Projects">
          {projects.map((project) => (
            <li key={project.id}>
              <Poster project={project} />
            </li>
          ))}
        </ul>
      ) : (
        <section className={styles.empty}>
          <span className={styles.emptyIcon}>
            <Icon name="story" size={28} />
          </span>
          <h2>No projects yet</h2>
          <p>Start with a title and a premise. The cast, places, music and the rest can come later.</p>
          <NewProjectLink />
        </section>
      )}
      <ProjectTrash projects={trashed} />
    </main>
  );
}

function NewProjectLink() {
  return (
    <Link href="/new-project" className={styles.newProject}>
      <Icon name="plus" size={16} />
      New project
    </Link>
  );
}

/** A project as a poster, which opens it: its title over its color, its premise, kind (workflow), ratio and date. */
function Poster({ project }: { project: ProjectSummary }) {
  return (
    <Link
      href={`/projects/${encodeURIComponent(project.id)}`}
      className={styles.poster}
      style={{ "--hue": hueOf(project.id) } as CSSProperties}
    >
      <div className={styles.art}>
        <h2 dir="auto">{project.title}</h2>
      </div>
      <div className={styles.details}>
        <p className={styles.premise} dir="auto">{project.premise}</p>
        <p className={styles.meta}>
          <span>{project.workflow_name}</span>
          <span>{project.aspect_ratio}</span>
          <span>{DATE.format(new Date(project.created_at))}</span>
        </p>
      </div>
    </Link>
  );
}

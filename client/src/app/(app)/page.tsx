import type { CSSProperties } from "react";
import Link from "next/link";

import { Icon } from "@/components/icon";
import { listProjects, type ProjectSummary } from "@/lib/api";
import { getSessionToken, requireUser } from "@/lib/session";

import styles from "./home.module.css";

const DATE = new Intl.DateTimeFormat("en", { dateStyle: "medium" });

/** A hue from the project's ID, so each poster keeps its own color. */
function hueOf(id: string): number {
  let hash = 0;
  for (const char of id) hash = (hash * 31 + char.charCodeAt(0)) % 360;
  return hash;
}

/** Every project, newest first, as posters that open the project; and a way to start a new one. */
export default async function Home() {
  await requireUser();
  const projects = await listProjects((await getSessionToken())!);
  return (
    <main className={styles.page}>
      <header className={styles.header}>
        <div>
          <p className={styles.eyebrow}>Your productions</p>
          <h1>Projects</h1>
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
    </main>
  );
}

function NewProjectLink() {
  return (
    <Link href="/projects/new" className={styles.newProject}>
      <Icon name="plus" size={16} />
      New project
    </Link>
  );
}

/** A project as a poster, which leads to editing it: its title over its color, its premise, ratio and date. */
function Poster({ project }: { project: ProjectSummary }) {
  const [width, height] = project.aspect_ratio.split(":").map(Number);
  return (
    <Link
      href={`/projects/${encodeURIComponent(project.id)}/edit`}
      className={styles.poster}
      style={{ "--hue": hueOf(project.id) } as CSSProperties}
    >
      <div className={styles.art}>
        <span className={styles.frame} style={{ aspectRatio: `${width} / ${height}` }} aria-hidden />
        <h2>{project.title}</h2>
      </div>
      <div className={styles.details}>
        <p className={styles.premise}>{project.premise}</p>
        <p className={styles.meta}>
          <span>{project.aspect_ratio}</span>
          <span>{DATE.format(new Date(project.created_at))}</span>
          <span className={styles.edit}>Edit</span>
        </p>
      </div>
    </Link>
  );
}

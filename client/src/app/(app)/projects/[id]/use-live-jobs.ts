"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

import type { Job } from "@/lib/api";
import {
  alsoFollowing,
  anyEnded,
  dismissed,
  heard,
  opened,
  refusalOf,
  reloaded,
  signature,
  toTell,
  turnedAway,
  type LiveJobs,
  type Refusal,
} from "@/lib/live-jobs";

// How often the jobs are checked while some haven't finished, in milliseconds.
const POLL_EVERY = 2000;

// What to tell of jobs an action queued: the page's useLiveJobs. The buttons that queue them are beside what follows
// them (the jobs bar), not inside it, so they reach it here.
const followers = new Set<(ids: number[]) => void>();

/**
 * Has the page follow the jobs an action queued, by ID (useRun does), so one that ends before the page is loaded with
 * it isn't missed.
 */
export function followJobs(ids: number[]) {
  for (const follow of followers) follow(ids);
}

/**
 * Follows the project's unfinished jobs (through /live/{project}), those an action on the page queued too, and
 * refreshes the page as each moves on, so what it shows updates. It asks about each until it knows how the job ended,
 * though the page may have been loaded again without it, and again with every check while the API can't say, and stops
 * when none is left. loaded: those that hadn't finished when the page was loaded. failed: those that failed since,
 * until dismissed. A session the API refuses ends the checks too (refusal: where the person has to go, null
 * otherwise), until the window gets the focus back. The hook doesn't leave the page, which may hold what isn't saved:
 * what uses it says so.
 */
export function useLiveJobs(
  projectId: string,
  loaded: Job[],
): { jobs: Job[]; failed: Job[]; dismiss: (id: number) => void; refusal: Refusal | null } {
  const router = useRouter();
  const [known, setKnown] = useState(() => opened(loaded));
  const { jobs, following, refusal } = known;
  // The page loaded again (refreshed, or after an action queued a job): it knows the jobs as they are now.
  const [lastLoaded, setLastLoaded] = useState(loaded);
  if (loaded !== lastLoaded) {
    setLastLoaded(loaded);
    setKnown((known) => reloaded(known, loaded));
  }

  useEffect(() => {
    const follow = (ids: number[]) => setKnown((known) => alsoFollowing(known, ids));
    followers.add(follow);
    return () => {
      followers.delete(follow);
    };
  }, []);

  useEffect(() => {
    if (!following.length) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function check() {
      try {
        const response = await fetch(`/live/${encodeURIComponent(projectId)}?seen=${following.join(",")}`, {
          cache: "no-store",
        });
        if (stopped) return;
        const refused = refusalOf(response.status);
        if (refused) {
          // Asking again on the clock would get the same answer: what's known now ends the checks.
          setKnown((known) => turnedAway(known, refused));
          return;
        }
        if (response.ok) {
          const live: LiveJobs = await response.json();
          if (stopped) return;
          // One the API couldn't tell of is nothing new: it stays followed, and is asked about again without a refresh.
          // After a refusal any answer is news: the session is taken again, and the page is as old as its end.
          if (refusal || anyEnded(following, live) || signature(live.active) !== signature(jobs)) {
            // What's known now starts the next check, or none.
            setKnown((known) => heard(known, following, live));
            router.refresh();
            return;
          }
        }
      } catch {
        // Offline for a moment, or the server restarting: try again next time.
      }
      if (!stopped && !refusal) timer = setTimeout(check, POLL_EVERY);
    }
    if (refusal) {
      // Nothing is asked on the clock while the session is refused: only as the person comes back to the window, who
      // may have logged in again in another tab.
      const again = () => void check();
      window.addEventListener("focus", again);
      return () => {
        stopped = true;
        window.removeEventListener("focus", again);
      };
    }
    timer = setTimeout(check, POLL_EVERY);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [jobs, following, refusal, projectId, router]);

  return { jobs, failed: toTell(known), dismiss: (id) => setKnown((known) => dismissed(known, id)), refusal };
}

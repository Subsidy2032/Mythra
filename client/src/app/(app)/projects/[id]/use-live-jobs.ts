"use client";

import { useRouter } from "next/navigation";
import { useEffect, useEffectEvent, useState } from "react";

import type { Job } from "@/lib/api";
import {
  alsoFollowing,
  anyEnded,
  asksAgain,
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

// How long the answer to whether the session is taken is waited for (sessionRefusal), in milliseconds.
const SAYS_WITHIN = 10_000;

// What to tell of jobs an action queued: the page's useLiveJobs. The buttons that queue them are beside what follows
// them (the jobs bar), not inside it, so they reach it here.
const followers = new Set<(ids: number[]) => void>();

/**
 * Has the page follow the jobs an action queued, by ID (useRun does), so one that ends before the page is loaded with
 * it isn't missed. For none, nothing is told: an update made as an action ends, even one that changes nothing, has React
 * lose the jobs the page is loaded again with (reloaded), such as one queued elsewhere that the action was refused for.
 */
export function followJobs(ids: number[]) {
  if (!ids.length) return;
  for (const follow of followers) follow(ids);
}

/**
 * Where the person has to go before the API takes their session again; null when it's taken, or nothing is heard of it.
 * For what an action that failed can't say: without the session's cookie, which goes when it has lasted its time, an
 * action gets the login page for an answer (src/proxy.ts), and fails.
 */
export async function sessionRefusal(projectId: string): Promise<Refusal | null> {
  return (await sessionHeard(projectId))?.refusal ?? null;
}

/** The same, telling a session that's taken (refusal: null) from one nothing is heard of (null). */
export async function sessionHeard(projectId: string): Promise<{ refusal: Refusal | null } | null> {
  const asked = { cache: "no-store", signal: AbortSignal.timeout(SAYS_WITHIN) } as const;
  const answer = await fetch(`/live/${encodeURIComponent(projectId)}?seen=`, asked).catch(() => null);
  return !answer || answer.status >= 500 ? null : { refusal: refusalOf(answer.status) };
}

/**
 * Follows the project's unfinished jobs (through /live/{project}), those an action on the page queued too, and
 * refreshes the page as each moves on, so what it shows updates. It asks about each until it knows how the job ended,
 * though the page may have been loaded again without it, and again with every check while the API can't say, and stops
 * when none is left. loaded: those that hadn't finished when the page was loaded. failed: those that failed since,
 * until dismissed. A session the API refuses ends the checks too (refusal: where the person has to go, null otherwise):
 * one is made as the person comes back to the page, and after one that got no answer they go on until there is one
 * (asksAgain in src/lib/live-jobs.ts). When the project isn't there any more, deleted elsewhere, the checks end and the
 * page is loaded again, which says so; but not one that may hold what isn't saved (inForm), which would lose it.
 * mayLoad: asked before the page is loaded again as a job moves on, and says whether it can be. turnAway: tells the
 * hook of a refusal that what uses it met itself, asking something of the jobs, as "Stop" does, or of something else,
 * as the cameras' page does; it's looked for until it's over then, though no job is followed. The hook doesn't leave
 * the page, which may hold what isn't saved: what uses it says so.
 */
export function useLiveJobs(
  projectId: string,
  loaded: Job[],
  inForm = false,
  mayLoad?: () => Promise<boolean>,
): {
  jobs: Job[];
  failed: Job[];
  dismiss: (id: number) => void;
  refusal: Refusal | null;
  turnAway: (refusal: Refusal) => void;
} {
  const router = useRouter();
  const loadAgain = useEffectEvent(async () => {
    if (!mayLoad || (await mayLoad())) router.refresh();
  });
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
    if (!following.length && !refusal) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    // One check at a time, whatever brings it. When the person comes back during one, another follows it: its answer
    // may be older than the session they've just taken again.
    let asking = false;
    let cameBack = false;
    async function check() {
      if (asking) return;
      asking = true;
      cameBack = false;
      clearTimeout(timer);
      // The answer's status; null while there's none, as when the request fails.
      let status: number | null = null;
      try {
        const response = await fetch(`/live/${encodeURIComponent(projectId)}?seen=${following.join(",")}`, {
          cache: "no-store",
        });
        if (stopped) return;
        status = response.status;
        const refused = refusalOf(status);
        if (refused) {
          // Asking again on the clock would get the same answer: what's known now ends the checks.
          setKnown((known) => turnedAway(known, refused));
        } else if (status === 404) {
          if (!inForm) void loadAgain();
        } else if (response.ok) {
          const live: LiveJobs = await response.json();
          if (stopped) return;
          // One the API couldn't tell of is nothing new: it stays followed, and is asked about again without a refresh.
          // After a refusal any answer is news: the session is taken again, and the page is as old as its end.
          if (refusal || anyEnded(following, live) || signature(live.active) !== signature(jobs)) {
            // What's known now starts the next check, or none.
            setKnown((known) => heard(known, following, live));
            void loadAgain();
            return;
          }
        }
      } catch {
        // Offline for a moment, or the server restarting: try again next time.
      } finally {
        asking = false;
      }
      if (stopped) return;
      if (cameBack) void check();
      else if (asksAgain(refusal, status)) timer = setTimeout(check, POLL_EVERY);
    }
    // While the session is refused, the person coming back to the page brings a check, who may have logged in again in
    // another tab: the window gets the focus, or the page is shown again, which is all that some browsers tell of it (a
    // phone's, or a tab chosen from the keyboard). The clock only brings one after a check that got no answer.
    const back = () => {
      cameBack = true;
      void check();
    };
    const shown = () => {
      if (document.visibilityState === "visible") back();
    };
    if (refusal) {
      window.addEventListener("focus", back);
      document.addEventListener("visibilitychange", shown);
    } else {
      timer = setTimeout(check, POLL_EVERY);
    }
    return () => {
      stopped = true;
      clearTimeout(timer);
      window.removeEventListener("focus", back);
      document.removeEventListener("visibilitychange", shown);
    };
  }, [jobs, following, refusal, projectId, inForm]);

  return {
    jobs,
    failed: toTell(known),
    dismiss: (id) => setKnown((known) => dismissed(known, id)),
    refusal,
    turnAway: (refusal) => setKnown((known) => turnedAway(known, refusal)),
  };
}

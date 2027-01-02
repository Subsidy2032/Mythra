import type { Job } from "@/lib/api";

// What a page knows of its project's jobs while it follows them (useLiveJobs, in the project's use-live-jobs.ts), and
// what each thing it hears makes of that.

/** What the browser hears of a project's jobs while they run, from /live/{project}. */
export type LiveJobs = {
  // The jobs that haven't finished, oldest first.
  active: Job[];
  // Those of the jobs it asked about (?seen=) that have finished since, so it can say how they ended.
  finished: Job[];
  // Those it asked about, by ID, that aren't unfinished any more but that the API couldn't tell of this time: how they
  // ended isn't known yet, so they're asked about again. An answer from a route older than the page, while the client is
  // being updated, names none: that's taken for none (anyEnded, heard).
  unanswered: number[];
};

/** What /live/{project}/stop answers: what "Stop" couldn't do, to tell the person, or null once every job was asked. */
export type Stopped = { error: string | null };

/** The jobs' IDs as the browser sends them in an address, comma-separated, without what can't be one. */
export const jobIds = (list: string | null): number[] =>
  (list ?? "")
    .split(",")
    .map(Number)
    .filter((id) => Number.isInteger(id) && id > 0);

/** What to say of the jobs that couldn't be asked to stop: how many, of how many asked. */
export function notAsked(unasked: number, asked: number): string {
  const which = unasked < asked ? `${unasked} of ${asked} jobs` : asked === 1 ? "The job" : "The jobs";
  return `${which} couldn't be asked to stop. Try again in a moment.`;
}

/**
 * Where the person has to go before the API takes their session again: to log in, or to choose their own password. It's
 * where a page sends them (requireUser in src/lib/session.ts), and an action (errorState in src/lib/action-errors.ts).
 */
export type Refusal = "/login" | "/change-password";

/**
 * What the status of an answer from /live/{project}, or from its /stop, says of the session: that it has ended (401),
 * or that its password has to be changed first (403). Null for any other status, which says nothing of it: an answer,
 * or a check that failed for another reason (asksAgain says whether it's made again).
 */
export const refusalOf = (status: number): Refusal | null =>
  status === 401 ? "/login" : status === 403 ? "/change-password" : null;

/**
 * Whether the page asks again by itself, in a moment, after a check that brought nothing to go on from. refusal: what
 * it knew of the session as it asked. status: the answer's; null when there was none, as when the request failed.
 * Never after a refusal (refusalOf) or for a project that isn't there (404), such as one deleted elsewhere: the same
 * would come again. With a session, after anything else, as it always has. While the session is refused, only after what says nothing of it and may pass: no answer, one that can't be
 * read, or the failure of a server on the way (5xx), since a person who has logged in again elsewhere would otherwise
 * wait for a check that never comes. Another answer (4xx) is about what was asked, and would come again too.
 */
export const asksAgain = (refusal: Refusal | null, status: number | null): boolean =>
  status === null ||
  (!refusalOf(status) && status !== 404 && (refusal === null || status < 400 || status >= 500));

/** What's known of the project's jobs. */
export type FollowedJobs = {
  // The unfinished ones, as the page was last loaded with or a check last found them.
  jobs: Job[];
  // Those to ask about until it's known how each ended, by ID: also ones the page was loaded again without.
  following: number[];
  // Those that failed, each once: the dismissed ones stay, so that none is told again.
  failed: Job[];
  dismissed: number[];
  // Where the person has to go, once a check or a "Stop" found the session refused; null until then, and again once a
  // check is answered or the page is loaded again. Meanwhile nothing is asked on the clock, but after a check that got
  // no answer (asksAgain).
  refusal: Refusal | null;
};

const idsOf = (jobs: Job[]) => jobs.map((job) => job.id);

/** What changes the page: which jobs there are, how far each is, what each is working on, and what it waits for. */
export const signature = (jobs: Job[]) =>
  JSON.stringify(
    jobs.map((job) => [job.id, job.status, job.cancel_requested, job.progress.length, job.current, job.waiting]),
  );

/**
 * Whether every unfinished job was asked to stop, so there's nothing left to stop: they finish what they're making.
 * While one wasn't, such as one queued after the others were stopped, it can still be.
 */
export const allStopping = (jobs: Job[]) => jobs.every((job) => job.cancel_requested);

/**
 * Whether "Stop" can still ask one of the jobs an earlier "Stop" was for (asked, by ID): one that's still unfinished
 * and wasn't asked to stop. What that "Stop" couldn't do is told only that long.
 */
export const canAskAgain = (jobs: Job[], asked: number[]) =>
  jobs.some((job) => asked.includes(job.id) && !job.cancel_requested);

/** What's known as the page opens. loaded: the jobs that hadn't finished when it was loaded. */
export const opened = (loaded: Job[]): FollowedJobs => ({
  jobs: loaded,
  following: idsOf(loaded),
  failed: [],
  dismissed: [],
  refusal: null,
});

/** The jobs with these IDs are followed too, such as those an action queued; the same object when they all were. */
export function alsoFollowing(known: FollowedJobs, ids: number[]): FollowedJobs {
  const added = ids.filter((id) => !known.following.includes(id));
  return added.length ? { ...known, following: [...known.following, ...added] } : known;
}

/**
 * The page was loaded again, with the unfinished jobs as they were then. One it no longer has is still followed: it
 * ended since the last check, and how isn't known yet. A page that loaded had a session the API took, so a refusal is
 * over.
 */
export const reloaded = (known: FollowedJobs, loaded: Job[]): FollowedJobs =>
  alsoFollowing({ ...known, jobs: loaded, refusal: null }, idsOf(loaded));

/**
 * Whether a check says that one of the jobs asked about, by ID, has ended or is gone: it isn't unfinished any more,
 * nor one the API couldn't tell of, which is nothing new until it can.
 */
export const anyEnded = (asked: number[], { active, unanswered = [] }: LiveJobs) =>
  asked.some((id) => !unanswered.includes(id) && !active.some((job) => job.id === id));

/**
 * A check answered about the jobs asked about, by ID: each is active, or finished, or gone with its scene, or one the
 * API couldn't tell of. The active ones are followed on, with any an action queued since it was asked, and so are those
 * it couldn't tell of: nothing is told of them until it's known how they ended. An answer also ends a refusal.
 */
export function heard(
  known: FollowedJobs,
  asked: number[],
  { active, finished, unanswered = [] }: LiveJobs,
): FollowedJobs {
  const told = idsOf(known.failed);
  const rest = known.following.filter((id) => !asked.includes(id) || unanswered.includes(id));
  return alsoFollowing(
    {
      ...known,
      jobs: active,
      following: rest,
      failed: [...known.failed, ...finished.filter((job) => job.status === "failed" && !told.includes(job.id))],
      refusal: null,
    },
    idsOf(active),
  );
}

/** A check or a "Stop" found the session refused; the same object when that's known, so nothing is drawn again. */
export const turnedAway = (known: FollowedJobs, refusal: Refusal): FollowedJobs =>
  known.refusal === refusal ? known : { ...known, refusal };

/** The person has read why the job failed. */
export const dismissed = (known: FollowedJobs, id: number): FollowedJobs => ({
  ...known,
  dismissed: [...known.dismissed, id],
});

/** The failed jobs to tell the person about: those not dismissed. */
export const toTell = (known: FollowedJobs): Job[] => known.failed.filter((job) => !known.dismissed.includes(job.id));

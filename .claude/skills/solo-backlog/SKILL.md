---
name: solo-backlog
description: An experiment in working alone. Pick an item from docs/backlog.md, plan it at an effort chosen for its difficulty (high, xhigh or max), implement and test it at high effort, and open a pull request from a new branch off the last item's (the first item's off the current one); then pick the next item, and keep going until none is left or the session runs out. Runs only when the user types /solo-backlog, or as a phase of /solo-loop.
argument-hint: "[a backlog item to do first instead of choosing one]"
disable-model-invocation: true
---

# Doing backlog items alone

This is an experiment in how well Claude works by itself: from choosing the work to opening the pull request, with no one to ask along the way. Make the decisions yourself and write each one down, so the person can judge them in the pull request. Stop only for the reasons under "When to stop".

Each item goes through steps 1 to 4 and ends in its own pull request. Then go back to step 1 for the next one (see "The next item"), until no item fits or the session runs out. Don't stop between items to ask whether to go on.

If the person named an item (`$ARGUMENTS`), do that one first and skip the choosing in step 1, but still check that it can be done (as below). After it, choose the next ones yourself.

## 0. Start from the current branch

The work happens in the main checkout, on new branches that stack on the branch checked out when the skill starts: the **starting branch**. It may be `main` or a feature branch. Take it as it is: don't pull or rebase it.

```sh
git status --porcelain                   # must print nothing
git branch --show-current                # the starting branch
git fetch origin
git ls-remote --heads origin <starting branch>   # whether it's on origin, for the pull request's base
```

- **The working tree has to be clean.** If it isn't, stop and say so. Don't stash, commit or discard the person's changes.
- **Each item's branch starts from the last item's**, and the first item's from the starting branch: `git switch -c auto/<item-slug> <previous branch>`, where the **previous branch** is the last item's branch, or the starting branch for the first. The items stack, so each one sees the code and the backlog as the items before it left them, and their edits to `docs/backlog.md` don't conflict when the pull requests are merged in order. The cost is that one turned down holds up those after it, which then have to be rebased without it.
- **A draft isn't built on.** An item whose checks still fail (see When to stop) is left out of the stack: the next item starts from the last branch whose checks passed, so the failure doesn't spread to it.
- **Keep a log of the run** in the scratchpad (`solo-backlog-log.md`): the starting branch, the head commit it was at, and for each item its branch, the branch it started from, its pull request's link, the effort chosen and the tests' result. Write it as you go. After a long run the conversation is summarized, and the log is what says which items are done.
- **Keep the running app in step with the branch**, as "The running app" below says: the person may be using it meanwhile. You can run `docker compose restart`, `build`, `up -d` and the migrations on it when an item needs them.

## The running app

In development the client runs the checked-out branch at once, while `api` and `worker` keep the server code they started with, and the database the migrations it had. So a branch whose client needs something new from the API breaks the person's pages until the server is brought up to date. The tests need none of this: they make their own database.

Do it when an item's checks have passed and it's committed, before starting the next one, and whenever a branch with other server code is checked out. Compare with what the app runs now, not only with the last item (`git diff --name-only <commit it was last brought up to date at>`):

- **Only the client's source, tests, docs or scripts changed**: nothing to do.
- **Server code changed**: `docker compose restart api worker`, or only the one that uses it, when that's certain.
- **A migration was added, or a client's models changed** (`MODELS`): `docker compose run --rm migrate && docker compose restart api worker`.
- **The image changed** (a Dockerfile, `server/pyproject.toml`, a client's `requirements.txt`, `client/package.json`): `docker compose up -d --build`, with `--renew-anon-volumes client` when the client's dependencies changed. It runs the migrations too, so what's said of them below holds. Don't pass `-f`: `.env`'s `COMPOSE_FILE` would be left out.
- **A compose file changed**: `docker compose up -d`, which recreates only the services it changes, and runs the migrations as well.

Never run `docker compose down`, or anything that removes a volume the person's data is in: none of this needs it.

Before any of them:

- **No job may be queued or running.** Restarting or recreating the worker waits up to 10 minutes for the worker's jobs and then cuts them off, and what they were making may be paid for. Look at the `jobs` table; if there are any, leave the app as it is, go on with the work, and look again later. Never cancel the person's jobs.
- **Before a migration, back up the database** (`pg_dump` in the `postgres` service) to `~/.local/state/mythra/`, outside the repository, and check that the file isn't empty. The migration is the person's own data changed by a branch they haven't reviewed. Read it first: one that drops or rewrites data isn't run. Leave the app as it is and say so in the pull request and to the person.

Afterwards, check that `api` is healthy and `worker` is up (`docker compose ps`). If they aren't, read their logs and fix the item, or go back to the last commit that worked and restart. Write in the run's log the commit the app now runs, and the migration it was at before and is at now, with the backup's path. Tell the person when a migration was run: checking out a branch without it leaves their database ahead of its code.

Only this session does this, never the planning or implementing agents.

## 1. Choose the item

Read all of `docs/backlog.md` as the previous branch has it (`git show <previous branch>:docs/backlog.md`), which has this run's earlier items taken out already, and `gh pr list --state open`, `git branch -a` and the run's log to see what's already under way. Don't take an item another pull request already does, this run's included. Choose one item, or one bullet of an item, that:

- **Fits one pull request**: a change a reviewer can read in one sitting. Take a part of a big item rather than all of it, and say which part.
- **Can be tested here without a provider**: the server's tests use the mock platform and fake clients, the client's a fake API. Don't make paid calls to a real provider, and don't pick work that can only be checked with one (such as "Models not yet tried in a real call", or tuning on real outputs).
- **Needs no new dependency and no account.** A new package is one more thing for everyone who runs Mythra to install, so it's the person's to decide. Some providers need a registered company, which there isn't.
- **Is decided enough to build.** Skip items that say they wait on something: a test, a check of terms, a partner's answer. The "For commercials" items are unvalidated with users, so prefer the others unless one is clearly worth it anyway.
- **Helps people who run Mythra themselves.** The project's goal is a successful open-source project, so prefer what makes it easier to run, more reliable or clearer to a stranger, over polish few would notice.

Write down the item, the two or three runners-up and why this one won. That goes in the pull request.

## 2. Plan it

Choose the planning effort from the item's difficulty. Choose the lowest that fits, because more thinking than the problem needs costs time and doesn't make a better plan:

- **high**: one layer (server or client), a clear spec, a few files, little to decide.
- **xhigh**: across the server, the client and the docs, or a few design choices to weigh (an API shape, a data model change with a migration, how a rule fits the editor's timeline).
- **max**: only when getting it wrong is costly and hard to see: concurrency between jobs and the worker, a migration of existing data, money (costs, limits), or many modules that must agree.

Plan with the Agent tool: `subagent_type: "Plan"`, with `effort` set to the level you chose. Give it the item's text from the backlog, the parts of `CLAUDE.md` and the docs that matter, and the files you already know it touches. Ask for:

- the files to change and what changes in each, server, client and docs;
- the API's change, if any, and how the client gets the new values from it (never copied constants);
- the tests: which test files, what each new test makes and asserts on, made deterministic;
- what is deliberately left out, to go back in `docs/backlog.md`;
- the risks, and the choices it made with the alternatives.

Read the plan against the code yourself and fix what's wrong in it before going on. Keep it in the scratchpad: the implementer and the pull request both need it.

## 3. Implement and test it

Implement with the Agent tool: `subagent_type: "general-purpose"`, `effort: "high"`. It starts cold, so give it the whole plan, the branch it's on, and these rules:

- Follow `CLAUDE.md`: its conventions, the docs kept up to date with the code, no formatter, comments in the domain's words in the style of the file around them.
- Update `docs/backlog.md`: take out what was done, keep what's left, add what was found and left out.
- The server's tests run as `.claude/skills/server-tests/SKILL.md` says: `scripts/server-tests.sh`, the full run in the background, never in the host's `.venv`. The client's from `client/`: `npm test`, `npm run lint`, `npm run typecheck`, and `npx playwright test` when the client changed. Run every check the change could affect, and the full server run at the end of any server change.
- Don't commit, push or touch the running stack.
- Report: what changed, file by file; each check's command and result, with the output of anything that failed; where it left the plan and why; anything it was unsure of.

When it's done, check its work yourself, and don't take the report's word for it:

- Read the whole diff (`git diff <previous branch>`), which is this item's change alone, against the plan and `CLAUDE.md`. Fix what's wrong, or send it back to the same agent with SendMessage.
- Run the checks again yourself if the report leaves any doubt, and always after your own fixes.
- A failure that looks unrelated to the change: compare with the starting branch's last CI run (`gh run list --branch <starting branch>`), or `main`'s if it has none. Don't call a failure pre-existing without that.

## 4. Open the pull request

Commit, push and open it. Opening it is what was asked: don't merge it, and don't ask first.

```sh
git add -A && git commit      # a message in the style of `git log`, ending with the attribution line
git push -u origin auto/<item-slug>
gh pr create --base <base> --title "..." --body-file <scratchpad file>
```

The base is the previous branch, so the pull request shows only this item's change: the last item's branch, which its own push put on origin, or for the first item the starting branch when it's on origin. When the starting branch isn't on origin (a local branch), the first item's base is `main`, and its pull request also carries the starting branch's own commits: say so at the top of its body, listing them (`git log --oneline origin/main..<starting branch>`). Don't push the starting branch itself. Once a pull request is merged and its branch deleted, GitHub moves the next one's base to the branch it was merged into.

The body, in plain prose like the docs:

- **Builds on**: for the second and later items, the pull request this one is stacked on, which is to be merged first.
- **The item**: which backlog item or part, quoted briefly.
- **Why this one**: the runners-up and why this won.
- **Planning effort**: the level chosen and why.
- **What changed**: by area (server, client, docs), and the API's change if any.
- **Tests**: each check's command and result. Say plainly what wasn't run and why.
- **After updating**: whether the running app needs a restart, the migrations or a rebuild, when it does.
- **Left out**: what went back in the backlog.
- **Notes on the experiment**: the decisions made without asking, where the plan was wrong, what you were unsure of, and anything you'd do differently. Be honest here: this section is what the experiment is for.

End it with the pull request attribution line. Add the item to the run's log, and tell the person in a few lines: the pull request's link, the item, the effort chosen and the tests' result. Stay on the new branch.

## The next item

Bring the running app up to date if the item needs it (see "The running app"). Then go straight back to step 1 for another item, on a new branch from the one just made (`git switch -c auto/<next-slug> auto/<item-slug>`), or from the last branch whose checks passed when this one is a draft. The working tree is clean after the commit; if it isn't, find out why before switching.

- Choose again from the new branch's backlog, which no longer has the items done; still leave out items other pull requests do.
- Keep going until no item fits or the session runs out of tokens. When the conversation is summarized, read the run's log before going on.
- When the run ends, stay on the last branch made, with the running app up to date with it, and end with a summary: each pull request's link, item, effort and tests' result, in the order they're to be merged, and the items considered and passed over, with why. Say that `/steward`, run on a pull request's branch, will watch its CI and reviews.

## When to stop

Stop the run and tell the person when:

- the working tree isn't clean at the start;
- no backlog item left fits the rules in step 1;
- the checks can't run (Docker or the stack's Postgres is down and `docker compose up -d postgres` doesn't bring it up).

When a check still fails after a real try at fixing it, don't stop the run: open that item's pull request as a draft (`gh pr create --draft`), with the failure in its body, rather than leaving the work unseen, and go on to the next item.

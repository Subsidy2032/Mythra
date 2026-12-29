---
name: solo-review-cloud
description: solo-review for a Claude Code cloud session, which goes on with the person's computer off. The same reviews, fixes and merges, with what's different on that machine (its setup, GitHub without gh pr, waiting for CI, and branches it can't delete). Runs only when the user types /solo-review-cloud, or as a phase of /solo-loop.
argument-hint: "[a pull request's number, to review only that one]"
disable-model-invocation: true
---

# Reviewing the solo backlog's pull requests, in the cloud

Read `../solo-review/SKILL.md` whole and do what it says, with the changes below and those of `../solo-backlog-cloud/SKILL.md`, which holds here too: read "The machine", "The checks", "GitHub" and "Not losing work" there. Where they disagree with solo-review, they hold. The pull request the person named, if any: `$ARGUMENTS`.

If `echo $CLAUDE_CODE_REMOTE` doesn't say `true`, this is the person's own machine: stop, and say to use `/solo-review`.

## What's different

- **Setting up**: `setup.sh`, then `$R/cloud-setup.sh`, which starts the copy too. There's no running app to bring in step, and no person's data on the machine. The copy is still the only place to try things, still without any provider's key.
- **The list** (step 1): `$R/github.sh list`, already oldest first and without forks. A title that starts with `[Checks fail]` is a draft.
- **Comments** (step 2): `$R/github.sh comments <n>`. Only those whose `association` is `OWNER` are the owner's.
- **The suites** (step 2 and 3): one after the other, not both at once. Reviewing agents may run beside one of them.
- **Waiting for CI** (step 4): `$R/wait-for-checks.sh <sha> 9`, in the foreground with a 10-minute timeout. It ends with 2 when they're still going: do something useful and run it again. If they've gone on for more than 40 minutes, look at the run.
- **A failed check's log**: `gh run view <run> --log-failed`, after `. $R/cloud-env.sh`. If that's refused, run the failed suite here instead.
- **A draft that now passes** (step 5): take `[Checks fail] ` off its title with `$R/github.sh edit <n> <title>`. One that's a real draft can't be marked ready from here: leave it open, and say so.
- **Merging** (step 5): only with `$R/merge-pr.sh`, never by hand. It checks the same conditions, merges with a merge commit, and moves the pull requests built on it. If GitHub refuses, leave it open and say what it answered: don't try another way.
- **Branches stay**: a cloud session may not delete them, so `merge-pr.sh` keeps them. Don't try to. At the end, list the merged ones for the person to delete.
- **Proposing changes to the skills** at the end: write them in the summary. Nobody may be there to say yes.

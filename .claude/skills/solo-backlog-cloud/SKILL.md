---
name: solo-backlog-cloud
description: solo-backlog for a Claude Code cloud session, which goes on with the person's computer off. The same work and rules, with what's different on that machine (its setup, GitHub without gh pr, and no running app to look after). Runs only when the user types /solo-backlog-cloud, or as a phase of /solo-loop.
argument-hint: "[a backlog item to do first instead of choosing one]"
disable-model-invocation: true
---

# Doing backlog items alone, in the cloud

Read `../solo-backlog/SKILL.md` whole and do what it says, with the changes below. Where they disagree, this file holds. The item the person named, if any: `$ARGUMENTS`.

If `echo $CLAUDE_CODE_REMOTE` doesn't say `true`, this is the person's own machine: stop, and say to use `/solo-backlog`. (`solo-loop/cloud.md` says how to start a cloud session.)

## The machine

It's a fresh one, with the repository and nothing else: no `.env`, no images, no database, none of the person's data. Get it ready before the first item, in the foreground with the longest timeout (10 minutes), again if it runs out:

```sh
.claude/skills/solo-review/scripts/setup.sh <scratchpad>/review      # this folder is $R
$R/cloud-setup.sh
```

It starts Docker, writes `.env` from the example, builds the server's image, starts the review's copy of Mythra and installs the client's packages. Run it again when a branch changes an image or the client's packages, and whenever containers or files are gone: a machine that stood idle can be replaced.

If it fails, read its log and try to put right what's wrong with the machine. A download refused by the network's rules is the person's to allow: name the domain. Never turn off a certificate check or look for a way around the network's rules. When containers can't download what the machine itself can, look at whether they're given the machine's proxy and certificates. If the checks can't run after a real try, stop and say what's missing.

**Never enter a provider's key**, in `.env` or in Mythra.

**There's no running app**, so skip "The running app" whole, and "Keep the running app in step". Pull requests still say what to do after updating.

## The checks

- **All the server's**: `$R/server-tests-split.sh`, in place of a full `scripts/server-tests.sh`. A few test files while working: `scripts/server-tests.sh --no-checks tests/<file>`.
- **All the client's**: `$R/client-checks.sh`, in place of the four commands. It uses the machine's Chrome, since Playwright's own can't be downloaded.
- Before `npm`, `npx` or `gh` by hand: `. $R/cloud-env.sh`, in the same command.

Tell the implementing agents all of this, with `$R`'s path. The machine has 4 cores, so run one of the two full runs at a time, and nothing heavy beside it.

## GitHub

`gh pr` is refused here, as is everything that uses GraphQL. In its place, `$R/github.sh`, which says what it can do when run without arguments:

| Instead of | Use |
|---|---|
| `gh pr list` | `$R/github.sh list` (only `auto/` branches; `gh api 'repos/{owner}/{repo}/pulls?state=open'` for all) |
| `gh pr create --base … --title … --body-file …` | `$R/github.sh create <base> <title> <body file>` |
| `gh pr create --draft` | the same, with a title that starts with `[Checks fail] `: a draft couldn't be marked ready from here |
| `gh pr view`, `gh pr edit` | `$R/github.sh view <n>`, `edit <n> <title> [body file]` |

A pull request whose title starts with `[Checks fail]` counts as a draft wherever the skill speaks of one: nothing is built on it. See what's under way by the open pull requests, not by branches: merged ones keep theirs here.

If GitHub refuses a push or a request, don't look for another way in: say what was refused.

## Not losing work

- **Push as soon as an item is committed.** What's only on this machine is lost if it's replaced.
- **Don't end your turn while there's work left.** With nobody writing, a session that looks idle is paused after a few minutes, and what ran in the background may be lost. While an agent or a check runs and there's nothing useful to do beside it, wait in the foreground, a few minutes at a time.
- **After an interruption**, look at `git status`, the log and GitHub's pull requests before going on. If the log is gone, GitHub has what matters.
- The person's saved memory isn't here. `CLAUDE.md` and the skills are all there is to go by.

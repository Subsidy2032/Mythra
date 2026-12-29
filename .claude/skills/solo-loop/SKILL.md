---
name: solo-loop
description: Run solo-backlog and solo-review in turns, unattended. Open pull requests from the backlog until a chosen number are open, review and merge them all, and start again, until nothing fits. The person chooses which one goes first and that number. Works on their machine, or in a Claude Code cloud session, which goes on with their computer off. Runs only when the user types /solo-loop.
argument-hint: "[backlog|review] [the most pull requests open before reviewing]"
disable-model-invocation: true
---

# Working through the backlog in a loop

Two phases take turns until there's nothing left to do:

- **backlog**: `/solo-backlog` opens pull requests, one per item, until as many are open as the person chose.
- **review**: `/solo-review` reviews, fixes and merges them, until none is left to take.

Typing `/solo-loop` is the go-ahead for all that both skills do, merging included, for the whole loop. Don't ask between items, pull requests or phases.

## 1. The two choices

What was typed: `$ARGUMENTS`. A word starting with `backlog` or `review` says which phase goes first, and a whole number of at least 1 is the **limit**: the most pull requests from `auto/` branches that may be open before a review. They can come in either order.

Ask for what's missing now, before anything else, in one AskUserQuestion, since nobody may be there later:

- **Start with**: the backlog, or the review of what's open already.
- **The limit**: 3, 5 (recommended) or 10; they can type another. A low one gets each change reviewed before much is built on it. A high one does more items first, but a fix to an early one then has to go through all those after it, each waiting for GitHub's checks again.

If the question can't be asked, start with the backlog, at 5, and say so. When what was typed is something else, ask rather than guess.

Then say in two or three lines what's going to happen: the phase that goes first, the limit, how many pull requests are open now, and the branch they're merged into. When that isn't `main`, say that nothing reaches `main` until the person merges that branch.

## 2. Which skills

`echo $CLAUDE_CODE_REMOTE` tells where this runs:

- **`true`, a cloud session**: `solo-backlog-cloud` and `solo-review-cloud`. If the machine isn't set up yet, their setup comes first.
- **Anything else, the person's machine**: `solo-backlog` and `solo-review`. Tell the person that the loop stops when the computer is off or asleep, and that `cloud.md`, beside this file, says how to run it in the cloud.

Those skills can't be called with the Skill tool, since only the person starts them. This loop is their start: read the `SKILL.md` of the one whose phase it is, whole, and do what it says, with what's changed below.

**Copy the skills out first**, since the checkout's branch changes during the loop, and a branch may have older ones or none: `cp -r .claude/skills <scratchpad>/skills`. Read them from there. After a summary of the conversation, read this file again from there, and the skill of the phase you're in.

## 3. The loop

**The log**, `solo-loop-log.md` in the scratchpad: the two choices, the starting branch, each phase with when it began and what it did, and the pull requests left open with why. The skills keep their own logs too. What GitHub says wins over any of them.

**Count the open pull requests** on GitHub before each item and at each change of phase: those from `auto/` branches of this repository, drafts too, without those a review in this loop left open.

1. **The phase chosen first** begins. If that's the backlog and the limit is already reached, say so and review first. If it's the review and none is open, start with the backlog.
2. **Backlog phase.** Do items until the count reaches the limit, then stop choosing. Finish the item that's under way, its pull request included. Don't plan an item that would go over the limit.
3. **Review phase.** Review until there's nothing left to take. Those left open stay as they are, for the person.
4. **Go back to 2.**

What's different from the skills' own rules:

- **Where a backlog phase starts.** With open pull requests that a review can still take, it goes on from the last of their stack: the branch no other pull request is based on. (Its checks have to have passed; otherwise from the last one whose have.) With none, it starts from the branch the last review merged into, brought up to date with `git merge --ff-only origin/<branch>`. Nothing is built on a pull request that was left open.
- **solo-backlog's clean start** and other setup is done once per phase, not per item.
- **A phase's end isn't the loop's**: where a skill says to stop or end with a summary, give a few lines on the phase and go on. Never leave a phase with uncommitted work.
- **solo-review's proposals for changing the skill** wait for the loop's end.

## 4. When it ends

- No item in the backlog fits any more, and nothing is left to review.
- A review phase merged none of the pull requests it had: something is in the way that another round won't solve, such as GitHub refusing the merges or a check that fails on everything.
- What's left open has reached the limit. Those are the person's to look at before more is added.
- The checks can't run at all, or the working tree isn't clean at a phase's start.
- The person says to stop. Finish the item or pull request under way first, unless they say at once.

When the session runs into a usage limit it stops by itself. Once the person writes again, read the log, look at GitHub and `git status`, and go on where it was.

End with one summary of the whole loop: what was merged and into which branch, in order, each with its link, its item and what the review fixed; what's still open and why; the items passed over; what couldn't be tested; the branches left on GitHub; and what you'd change in the skills.

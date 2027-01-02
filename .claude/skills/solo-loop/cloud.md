# Running the loop in the cloud

A Claude Code cloud session goes on with your computer off. You follow it, and can write to it, at claude.ai/code or in the Claude app. It uses the same plan limits as your other sessions.

## Once

1. **Connect GitHub**, so the session can push and merge: `/web-setup` in the terminal, or the Claude GitHub App on the repository.
2. **Make an environment** for it at claude.ai/code. Under Network access keep **Limited** with **Allow package managers** checked, and add `deb.debian.org` to the allowed domains: the server's tests install one Debian package. Don't put any provider's key in it: nothing here makes a paid call.

## Each time

1. Push the branch that has these skills. The session gets what's on GitHub, not what's only on your machine.
2. From that branch, run one of these, or pick the repository, the branch and the environment at claude.ai/code and type the command there:

   ```sh
   claude --cloud "/solo-loop backlog 5"      # open pull requests until 5 are open, then review them, and so on
   claude --cloud "/solo-loop review 5"       # review what's open first
   ```

   Without the two choices it asks for them, and waits for your answer.
3. Look at claude.ai/code that it started on the right branch, in a permission mode that doesn't stop to ask, such as auto mode.

## What to expect

- **It merges by itself**, once its review and GitHub's checks have passed.
- **Merged `auto/` branches stay on GitHub**: a cloud session can't delete branches. "Automatically delete head branches" in the repository's settings does that.
- **It's slower** than your machine: 4 cores and 16 GB of memory.
- **If it stops** at a usage limit, it goes on by itself within the hour after the limit resets: it sets up an hourly scheduled task for that at its start, and deletes it when the loop ends. If it doesn't, or its machine was replaced, write "go on" in the session. Everything pushed is safe; work that wasn't is done again.

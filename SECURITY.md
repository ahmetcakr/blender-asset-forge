# Security

## Reporting a problem

Please do not report security problems in public issues. Use GitHub's private reporting instead:
the **Security** tab of the repository, then **Report a vulnerability**. Say what the problem is,
how to reproduce it, and what an attacker could do with it.

You will get an answer as soon as possible. Once a fix is out, the report can be made public, with
credit to you if you want it.

## What blender-asset-forge protects

These are the promises a report can be about:

- **The web app is local only.** `forge ui` listens on `127.0.0.1`, refuses requests whose `Host`
  header is not localhost (DNS rebinding), and needs the `X-Forge: 1` header on every request that
  changes something, so other web pages cannot drive it.
- **Keys stay on your computer.** API keys are stored in `~/.config/blender-asset-forge/accounts.json`
  (`%APPDATA%\blender-asset-forge\accounts.json` on Windows), readable only by you, and are never sent back to the page or written to logs.
- **Sign-ins stay with the provider.** Signing in runs the provider's own command-line agent;
  blender-asset-forge never sees a password or token.
- **Agents change only the model's folder.** Command-line agents may write files only in the
  model's folder, and `./forge` is the only command they may run.
- **Served files are limited.** The app serves only its own static files and the known files of a
  model; paths that leave those folders are refused.

## What it does not protect

- **Recipes are Python code.** `forge build` runs the recipe inside Blender with your user's
  rights. Only build recipes you trust, as you would only run scripts you trust.
- **Reading.** Command-line agents can read files outside the model's folder (Claude Code's file
  reader, Codex's sandbox), as they can anywhere you run them.
- **The agents themselves.** What an agent sends to its provider (your picture, your messages,
  the files in the model's folder) is governed by that provider's terms.

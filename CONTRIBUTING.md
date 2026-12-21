# Contributing to blender-asset-forge

Thanks for wanting to help. Bug reports, tests on a setup we have not tried (see
[What has been tried](README.md#what-has-been-tried)), new examples and pull requests are all
welcome. This page says how to work on the code and what a change needs before it is merged.

By taking part you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Before you start

- **Small fixes** (a bug, a typo, a missing check): open a pull request directly.
- **Anything bigger** (a new command, a new recipe API, a new agent provider, a change to how the
  web app works): open an issue first and describe what you want to do. That saves you from
  writing something that cannot be merged.
- **Security problems:** do not open a public issue; see [SECURITY.md](SECURITY.md).

## Setting up

You need Blender (5.3 is what we test on) and Python 3.10 or newer.

```bash
git clone https://github.com/<you>/blender-asset-forge && cd blender-asset-forge
pip install -e '.[api]'
forge doctor                    # finds Blender; set BLENDER=/path/to/blender if it doesn't
python -m unittest discover -s tests -v
```

The whole test suite runs real Blender builds and the real web server, and takes a few minutes. While
you work, run only the module you are changing, for example
`python -m unittest tests.test_agents -v`.

## Rules for code

**No new dependencies.** blender-asset-forge runs on the Python standard library alone, and that is a
promise to its users. The only exception is the optional `anthropic` package (`[api]`). If you
think something truly needs a library, ask in an issue first.

**Same input, same model.** A recipe with the same seed and parameters must give the same `.glb`,
byte for byte. All randomness goes through `ctx.rng` or `ctx.random('salt')`; never call `random`
or use the time, the clock or dictionary order of something unordered.

**Keep the conventions.** Meters, Z up, the front faces -Y, the origin at the bottom center,
colors as sRGB hex in recipes. See [Conventions](README.md#conventions).

**Agents learn from the skill files.** [blender_asset_forge/skill/](blender_asset_forge/skill/) is what coding
agents read to write recipes. If you add or change anything in the recipe API, update
`skill/API.md` (and `SKILL.md` if the workflow changes) in the same pull request, with a short
example.

**The web app has no build step.** Plain HTML, CSS and JavaScript in `blender_asset_forge/ui/static/`,
with three.js vendored. No npm, no bundler, no framework.

**Keep the web app safe.** It listens on `127.0.0.1` only, refuses other `Host` headers, and needs
the `X-Forge: 1` header on every request that changes something. API keys are stored only in
`accounts.json` (readable by the owner only) and are never sent to the page. Command-line agents
may write only inside the model's folder and run no command but `./forge`. Do not loosen any of this.

**Style.** Follow the code around you: short functions, clear names, comments that say *why*.
Keep lines under about 120 characters. Everything (code, comments, docs, messages in the app) is
in English.

## Tests

- Every change needs a test that fails without it, unless it is only docs.
- Use real Blender builds where the result matters (geometry, sizes, checks); they are what make
  the tests trustworthy.
- Never call a paid API or a real account in the tests. Command-line agents are tested with small
  fake CLIs that print the same events (see `tests/test_agents.py`), and the API loops with a
  scripted endpoint.
- All tests must pass before a pull request is merged. GitHub Actions runs them for every pull
  request on Linux, macOS and Windows, so you will see if your change breaks another system.

## Adding an agent provider

1. Add it to `PROVIDERS` in `blender_asset_forge/ui/accounts.py` (and an install hint to `INSTALL` if it
   is a command-line agent, plus its sign-in and status commands).
2. For a command-line agent, add a runner in `blender_asset_forge/ui/engines.py` that reads its JSON
   events, and add it to `run()`. Let it write only in the model's folder and run only `./forge`.
3. For an API, prefer the existing OpenAI-compatible loop (`run_openai`) to new code.
4. Add a fake-CLI or scripted-endpoint test, and a row to the provider table in the README.
5. Say in the pull request what you tried for real, and add it to
   [What has been tried](README.md#what-has-been-tried).

## Examples and pictures

New examples go in `examples/` (one `.py` file, or a folder with the recipe and its reference
picture). Only add pictures, models and textures you made yourself or whose license allows
sharing them here, and say where they come from in the pull request.

## Commits and pull requests

- One topic per pull request; keep it as small as it can be.
- Commit messages: a short first line in the imperative ("Add a lathe cap option", "Fix the hull
  warning on flat parts"), then, if needed, a blank line and why.
- Update the README when behavior that users see changes.
- Fill in the pull request template: what changed, why, and how you tested it.

## License

By contributing, you agree that your work is released under the project's [MIT License](LICENSE).

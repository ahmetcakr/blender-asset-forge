# blender-asset-forge

**Build 3D game assets from Python recipes, with headless Blender, and check them before they ship.**

![Eight game models built with blender-asset-forge: a carved standing stone, a horned serpent, a steel cuirass, a masked helmet, a wrecked taxi, a bronze bull, scale armor and a giant wasp](https://raw.githubusercontent.com/ahmetcakr/blender-asset-forge/main/docs/hero_models.jpg)

*Made for a browser game: each model started as one picture in the web app, where an agent wrote the
recipe. 1,790 to 5,544 triangles each, rendered with `forge render`.*

Coding agents can write the geometry, but they can't see it. blender-asset-forge closes that loop
without opening Blender:

- **build**: a recipe (a plain Python file) becomes a `.glb`.
- **preview**: six views in one PNG (with a 1.8 m figure for scale, a game-camera view from
  above and close-ups of the details you name) that an agent can read.
- **inspect**: real size in meters, triangles, materials, bones, weights, animations, textures.
- **check**: budgets with an exit code, so CI fails when a model is too big or the wrong size.
- **human base**: `f.human(...)` gives a rigged person (21 bones, five-finger hands, face, hair,
  clothes) in an A-pose; a recipe changes the proportions and clothes and adds gear.
- **metal, gloss and glow**: `part.material('metal' | 'polished' | 'shiny' | 'glow')` exports
  standard glTF PBR and emissive materials; `blade()` makes honed edges. The preview renders such
  models lit, with reflections, so the shine can be judged.
- **inflate**: `m.inflate(outline, depth)` swells a traced outline into a smooth solid (heads,
  skulls, cushions) instead of a cut-out plate, and can press the picture's relief into it as real
  geometry, or sink its dark hollows (eye sockets, mouths) without raising anything. `over=`
  lays one inflated part on another (a gem on a guard). Builds flag inflated parts that are still
  too flat from the side.
- **glass**: `part.material('glass')` exports see-through panes (glTF transmission).
- **wear**: `part.wear(scratches=, brushed=, rust=, dirt=, edges=, grain=)` bakes scratches, brushed
  metal, rust, grime, worn corners and wood grain into textures inside the .glb (Cycles, about 10–40 s per build;
  `--draft` for quick tries).
- **pictures**: `part.project(px=, to=)` lays the reference picture onto the model's front and bakes
  it into the texture, with optional depth that turns carving and embossing into relief lit from
  every side: emblems, runes, filigree and symbols that geometry cannot hold. `forge analyze`
  finds which parts of a picture are carved, and which are drawn turned.
- **picture analysis**: `forge analyze` measures a reference before modeling: the object cut into
  bands along its axis (where its width or color changes), sizes in pixels, colors, symmetry, lines
  of studs or rivets, and which dark halves are light and shade. The web app runs it on every new
  image and the agent writes a part-by-part analysis (Analysis tab) before the recipe.
- **tracing and matching**: `f.trace()` cuts outlines from the reference picture in model
  coordinates, so raised details sit exactly on the drawing; with `META['reference']` each build
  scores how well the front view covers the picture and the preview shows the overlay. The
  backdrop is read from the picture's border, so dark steel on a near-black backdrop and
  checkerboard "transparent" exports are cut cleanly; `close=` shuts the dark holes of a face or
  skull so it traces as one solid outline, and a build warns when a traced outline is a ragged
  sliver.
- **build notes**: anything a recipe prints is kept and shown with the checks, in the CLI and the
  web app, so an agent reads its own warnings.
- **render and turntable**: `forge render` makes a studio shot (several models in a row), and
  `forge turntable` a spinning GIF, WebP or MP4 that plays the model's animation.

The same recipe and seed always give the same bytes. Assets live in git as source, not as
`.blend` files someone clicked together.

```
$ forge build examples/winged_sword/recipe.py -o winged_sword.glb --preview
built winged_sword.glb (1179.5 KB, seed 0, 18.89 s)
  winged_amethyst_greatsword 0.54 x 0.08 x 1.50 m          3276 tris
  materials: forge_metal.winged_amethyst_greatsword, forge_shiny.winged_amethyst_greatsword, forge_vertex_color.winged_amethyst_greatsword
  images: reference.png 588x1568, reference.png.cut 588x1568, winged_amethyst_greatsword_color 1024x1024, winged_amethyst_greatsword_metallic 1024x1024, winged_amethyst_greatsword_roughness 1024x1024
checks:
  ok   tris       3276 (<= 5000)
  ok   weights    0 (<= 4)
  ok   size.z     1.499 (1.45..1.55 m)
  ok   size.x     0.535 (0.5..0.56 m)
  ok   floating   0 (<= 0 pieces in the air; every part must cut into another or rest on the ground)
  ok   dark_metal 0.0 (<= 0.05 of the metal surface painted darker than #6c6c6c)
  ok   ragged     0.059 (<= 0.1 of an outline's edge zig-zagging)
  ok   overlap    0.0 (<= 0.05 of a part crossed by another traced part's straight region cut)
  ok   open_cut   0 (<= 0.2 of a part's straight cut with nothing past it)
  ok   origin     0.0 (bottom center within 0.01 m of 0)
  ok   match      0.945 (>= 0.6 overlap of the front view with the reference picture)
preview: winged_sword.png
```

The preview sheet is what the agent reads after every build: front and side next to a 1.8 m
figure, a view from above, two 3/4 views, close-ups of the details the recipe names and, for a
model made from a picture, the model's outline over the reference and where the two differ.

![Preview sheet: front and side with a 1.8 m figure, a view from above, two 3/4 views, close-ups, and the model's outline over the reference picture](https://raw.githubusercontent.com/ahmetcakr/blender-asset-forge/main/docs/preview_sheet.png)

## Showcase

Each model shows one thing the engine does. The recipes are in [examples/](https://github.com/ahmetcakr/blender-asset-forge/tree/main/examples/); every frame
below is rendered from the built `.glb` with `forge turntable --engine cycles`.

| | |
|:-:|:-:|
| ![Iron lantern](https://raw.githubusercontent.com/ahmetcakr/blender-asset-forge/main/docs/showcase/iron_lantern.gif) | ![Bearded axe](https://raw.githubusercontent.com/ahmetcakr/blender-asset-forge/main/docs/showcase/bearded_axe.gif) |
| **[Iron lantern](https://github.com/ahmetcakr/blender-asset-forge/blob/main/examples/iron_lantern.py)**<br>glass panes, a glowing flame, rust | **[Bearded axe](https://github.com/ahmetcakr/blender-asset-forge/blob/main/examples/bearded_axe.py)**<br>`blade()` edge, brushed steel, glowing runes, wood grain |
| ![Heraldic shield](https://raw.githubusercontent.com/ahmetcakr/blender-asset-forge/main/docs/showcase/heraldic_shield.gif) | ![Treasure chest](https://raw.githubusercontent.com/ahmetcakr/blender-asset-forge/main/docs/showcase/treasure_chest.gif) |
| **[Heraldic shield](https://github.com/ahmetcakr/blender-asset-forge/blob/main/examples/heraldic_shield/recipe.py)**<br>traced from a [reference picture](https://github.com/ahmetcakr/blender-asset-forge/blob/main/examples/heraldic_shield/reference.png), match 0.995 | **[Treasure chest](https://github.com/ahmetcakr/blender-asset-forge/blob/main/examples/treasure_chest.py)**<br>planks with grain, iron bands, 520 coins |

### From a picture

One picture in, a game-ready model out. These three come from the game:

![A standing stone, scale armor and a wrecked taxi: each reference picture next to the built model](https://raw.githubusercontent.com/ahmetcakr/blender-asset-forge/main/docs/picture_to_model.jpg)

- **Standing stone** (2,997 tris, match 0.956): the snake is raised geometry that winds around the sides.
- **Scale armor** (5,544 tris, match 0.964): a hollow shell a character can wear.
- **Wrecked taxi** (1,790 tris): the picture shows only its left side.

The two swords below are in the examples, with their recipes. Each was built from the generated
picture on its left, then rendered from the front and at 3/4.

![A skull sword and a winged sword: each reference picture next to the built model, from the front and at 3/4](https://raw.githubusercontent.com/ahmetcakr/blender-asset-forge/main/docs/from_picture.png)

- **[Skull sword](https://github.com/ahmetcakr/blender-asset-forge/blob/main/examples/skull_sword/recipe.py)** (11,360 tris, match 0.821): the claw guard and
  blade are traced from the picture, the skull is inflated from a drawn outline (its sockets and
  mouth sink in with `carve=`), and the picture is baked onto both faces.
- **[Winged sword](https://github.com/ahmetcakr/blender-asset-forge/blob/main/examples/winged_sword/recipe.py)** (3,276 tris, match 0.945): blade, wings
  and pommel star are traced from the picture, one wing is mirrored for the other, the
  medallion is a ring with amethyst gems, and a gold spiral wraps the purple grip.

## The web app: from an image to a model

```bash
forge ui            # opens http://127.0.0.1:5190
```

Drop a picture of an object. An agent measures the picture, writes a part-by-part analysis and a
recipe, builds it, compares the preview with your picture, and fixes it until the checks pass. The
model then appears in a 3D viewer; the **Figure** button stands a 1.8 m figure next to it for
scale.

![The web app: the skull sword in the 3D viewer, with its recipe open](https://raw.githubusercontent.com/ahmetcakr/blender-asset-forge/main/docs/ui.png)

After that:

- **Chat** to change it ("make it rustier", "1 m tall", "add a handle").
- **Look** at it in 3D, on the six-view **Sheet**, or next to the **Reference** picture; the
  **Analysis** tab has the agent's reading of the picture and **Info** the checks.
- **Edit the recipe** by hand and rebuild.
- **Open** any `.glb`, `.fbx`, `.obj` or recipe to view and measure it.
- **Browse** every model you made, and download the `.glb`.

The agent comes from an account you add under **Accounts**: sign in with an account you already
have, or use an API key. Each new model picks its agent; the default is preselected. You can switch
a model to another agent at any time (**Agent**, under the chat box): the new one is given the
conversation so far and the current files, and goes on from there.

| Provider | Sign in with your account | API key (billed per use) |
|---|---|---|
| Claude | [Claude Code](https://claude.com/claude-code) | Claude API: `pipx install 'blender-asset-forge[api]'`, a key or `ant auth login` |
| Gemini | [Antigravity CLI](https://antigravity.google/docs/cli/) (`agy`), Google sign-in | Gemini API key ([AI Studio](https://aistudio.google.com/apikey)) |
| OpenAI | [Codex CLI](https://github.com/openai/codex) (`npm install -g @openai/codex`), ChatGPT sign-in | OpenAI API key |
| DeepSeek | | DeepSeek API key |
| Any OpenAI-compatible endpoint | | address and key (OpenRouter, a local Ollama with no key, ...) |

Signing in runs the provider's own command-line agent, which keeps its own sign-in: blender-asset-forge
never sees a password or token. **Test** on an API account lists its models to pick from. A model
that cannot read pictures (some DeepSeek models) is noticed on the first request and works from the
picture's measurements and the build reports instead; expect weaker results from it.

The app listens on `127.0.0.1` only. The command-line agents may write files only in the model's
folder, and `./forge` is the only command they may run (Codex runs in its `workspace-write`
sandbox). Accounts, including
API keys, stay on your computer in `~/.config/blender-asset-forge/accounts.json` (on Windows
`%APPDATA%\blender-asset-forge\accounts.json`), readable only by you,
and keys are never sent back to the page. Everything you make is kept in `./forge-workspace/`.

## Why not drive Blender live?

Live control (an MCP server talking to an open Blender) is great for exploring. For a game's asset
pipeline it has gaps:

| | Live Blender over MCP | blender-asset-forge |
|---|---|---|
| Blender window | must be open and connected | none; runs in the background, CI and servers too |
| Result | a scene shaped by many edits | a recipe file: diff it, review it, rebuild it |
| Same input → same model | no | yes, byte for byte |
| Size and budget checks | by eye | built in, with exit codes |
| Agent sees the result | screenshots of the viewport | a fixed six-view sheet with a scale figure and close-ups |

## Install

You need **Blender** 4.2 LTS or newer (developed with 5.3; the tests also pass on 4.2 LTS) and
**Python 3.10+**. blender-asset-forge has no Python dependencies.

```bash
pipx install blender-asset-forge
# with the Claude API engine for the web app:
pipx install 'blender-asset-forge[api]'
# the latest from main, or from a clone:
pipx install git+https://github.com/ahmetcakr/blender-asset-forge
pip install -e '.[api]'
forge doctor        # finds Blender; set BLENDER=/path/to/blender if it doesn't
```

The command is `forge`. (`blenderforge` on PyPI is an unrelated project.)

## A recipe

```python
import forge as f

META = {
    'name': 'traffic_cone',
    'budget': {'tris': 400, 'size': {'x': [0.36, 0.4], 'z': [0.68, 0.72]}},
    'params': {'body': '#e8601c', 'band': '#e9e6dc'},
}

def build(ctx):
    body, band = ctx.params.body, ctx.params.band
    m = f.Mesh(ctx.name)
    m.box((0.38, 0.38, 0.035), color='#262626', bevel=0.012, anchor='base')
    profile = [(0.15, 0.035), (0.135, 0.15), (0.115, 0.27), (0.104, 0.33), (0.09, 0.40),
               (0.08, 0.45), (0.068, 0.51), (0.035, 0.68), (0.03, 0.70), (0.0, 0.70)]
    m.lathe(profile, segments=14, colors=[body, body, band, body, band, body, body, body, body])
    m.blotches('#5b5146', coverage=0.25, size=0.12, strength=0.6, seed=ctx.seed)
    m.weather(ctx.rng, edge_wear=0.1, ground_ao=0.5, ao_height=0.25)
    return m.done(smooth_angle=40)
```

The modeling API is small:
- **Primitives:** `box`, `cylinder`, `cone`, `sphere`, `torus`, `lathe`, `extrude`, `sweep`.
- **Part edits:** `move`, `rotate`, `scale`, `deform`, `jitter`, `displace`, `bevel`, `copy`, `mirror`, `paint`, `gradient`.
- **Finishing:** `blotches` (rust, moss, soot) and `weather` (worn edges, dirty cavities, ground shadow), baked into vertex colors.

Plain `bpy` works too: return any objects, and their modifiers are applied at export. Full
reference: [blender_asset_forge/skill/API.md](https://github.com/ahmetcakr/blender-asset-forge/blob/main/blender_asset_forge/skill/API.md).

## Commands

```
forge build RECIPE [-o OUT.glb] [--preview [PNG]] [--seed N] [--param key=value]...
forge preview RECIPE|MODEL [-o PNG] [--size PX] [--no-human] [--look auto|pbr|flat]
forge inspect RECIPE|MODEL
forge analyze PICTURE [-o JSON] [--image PNG]
forge check MODEL [--tris N] [--x|--y|--z MIN:MAX] [--bones N] [--materials N] [--origin base]
forge convert RECIPE|MODEL [-o OUT.glb]
forge ui [--dir WORKSPACE] [--port 5190]
forge skill [DEST]
forge new NAME [--dir DIR]
forge render INPUT... [-o PNG] [--size PX] [--width PX] [--azimuth DEG] [--elevation DEG]
             [--engine eevee|cycles] [--backdrop dark|light|warm]
forge turntable INPUT -o OUT.gif|.webp|.mp4|DIR [--frames 72] [--fps 24] [--size PX]
forge doctor
```

`preview`, `inspect` and `check` also take `.glb`, `.gltf`, `.fbx` and `.obj` files, so you can
audit assets from any source. Put `--json` before the command for machine-readable output.

## Use it with a coding agent

The skill in [blender_asset_forge/skill/](https://github.com/ahmetcakr/blender-asset-forge/tree/main/blender_asset_forge/skill/) teaches the loop: write a recipe, build
it, look at the preview, fix it, and repeat.

- **Claude Code:** `forge skill` copies it to `.claude/skills/blender-asset-forge/` in your project;
  `forge skill ~/.claude/skills` installs it for every project.
- **Other agents** (Codex, Cursor, ...): `forge skill <folder>`, then point your `AGENTS.md` or
  rules file at the copied `SKILL.md`.

## Conventions

- Units are meters, Z is up, and the front faces -Y. The origin is at the bottom center by default.
- Colors are sRGB hex in recipes. They are stored linear as glTF `COLOR_0`. Every material uses
  them as base color: one shared matte material by default, plus one per surface kind used.
- Randomness comes only from `ctx.rng` / `ctx.random('salt')`.

## Tests

```bash
python -m unittest discover -s tests -v    # runs the real CLI, Blender and the web server; ~4 min
```

The command-line agents are tested with small fake CLIs that print the same events, so the tests
need no account and spend nothing. GitHub Actions runs the whole suite on every pull request: on
Linux, macOS and Windows with Blender 5.3, and on Linux with Blender 4.2 LTS and Python 3.10.
Pull requests that only change the docs (`.md` files at the top, `docs/`) skip them.

## What has been tried

blender-asset-forge is young, and a person has used it on one setup so far: **Linux** (Arch based),
Blender 5.3, Python 3.14, in Chrome and Firefox. The test suite passes on the other systems below,
but nobody has used the app on them by hand yet.

| | Status |
|---|---|
| Claude Code (sign-in), Claude API | used for real |
| Antigravity CLI (Google sign-in) | used for real; note that the free plan's weekly quota runs out fast |
| Gemini, OpenAI and DeepSeek APIs | used for real |
| Switching a model to another agent | used for real |
| Codex CLI (ChatGPT sign-in) | **not tried yet**; only the fake-CLI tests |
| OpenRouter, Ollama and other OpenAI-compatible servers | **not tried yet**; same code as the APIs above |
| macOS (Apple silicon) | the test suite passes; **not used by hand yet** |
| Windows | the test suite passes; **not used by hand yet**. There is no pseudo-terminal, so sign-in runs over plain pipes, and the sign-in test is skipped |
| Blender 4.2 LTS | the test suite passes (4.2.23, on Linux) |

If you try one of the untried ones, please open an issue and say what happened, even when it just
worked.

## Roadmap

- UV unwrap and baking vertex colors to a texture atlas
- LOD chains and collision proxies
- Packs: many models in one `.glb`, with a contact-sheet preview
- Rigging onto a template skeleton, and simple procedural animation
- Using it by hand on macOS and Windows, and with Codex CLI

## Contributing

Bug reports, ideas and pull requests are welcome. Please read [CONTRIBUTING.md](https://github.com/ahmetcakr/blender-asset-forge/blob/main/CONTRIBUTING.md)
first, and report security problems privately as [SECURITY.md](https://github.com/ahmetcakr/blender-asset-forge/blob/main/SECURITY.md) describes.

## License

MIT, see [LICENSE](https://github.com/ahmetcakr/blender-asset-forge/blob/main/LICENSE). Assets you build with it are yours.

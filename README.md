# blender-forge

**Build 3D game assets from Python recipes, with headless Blender, and check them before they ship.**

![Four models built from Python recipes: iron lantern, bearded axe, heraldic shield, treasure chest](docs/hero.png)

Coding agents can write the geometry, but they can't see it. blender-forge closes that loop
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
  geometry. `over=` lays one inflated part on another (a gem on a guard). Builds flag inflated
  parts that are still too flat from the side.
- **glass**: `part.material('glass')` exports see-through panes (glTF transmission).
- **wear**: `part.wear(scratches=, brushed=, rust=, dirt=, edges=, grain=)` bakes scratches, brushed
  metal, rust, grime, worn corners and wood grain into textures inside the .glb (Cycles, about 10–40 s per build;
  `--draft` for quick tries).
- **pictures**: `part.project(px=, to=)` lays the reference picture onto the model's front and bakes
  it into the texture, with an optional engraved relief: emblems, filigree and symbols that
  geometry cannot hold.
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
$ forge build examples/skull_dagger/recipe.py -o skull_dagger.glb --preview
built skull_dagger.glb (1857.3 KB, seed 0, 26.06 s)
  skull_helm_dagger        0.14 x 0.09 x 0.60 m          6340 tris
  materials: forge_metal.skull_helm_dagger, forge_polished.skull_helm_dagger, forge_vertex_color.skull_helm_dagger
  images: reference.png 496x1568, reference.png.cut 496x1568, skull_helm_dagger_color 1024x1024, skull_helm_dagger_metallic 1024x1024, skull_helm_dagger_normal 1024x1024, skull_helm_dagger_roughness 1024x1024
checks:
  ok   tris       6340 (<= 7000)
  ok   weights    0 (<= 4)
  ok   size.z     0.602 (0.57..0.63 m)
  ok   floating   0 (<= 0 pieces in the air; every part must cut into another or rest on the ground)
  ok   dark_metal 0.0 (<= 0.05 of the metal surface painted darker than #6c6c6c)
  ok   flat       0.92 (>= 0.3 thickness : width of inflated parts)
  ok   origin     0.0 (bottom center within 0.01 m of 0)
  ok   match      0.926 (>= 0.6 overlap of the front view with the reference picture)
preview: skull_dagger.png
```

The preview sheet is what the agent reads after every build: front and side next to a 1.8 m
figure, a view from above, two 3/4 views, close-ups of the details the recipe names and, for a
model made from a picture, the model's outline over the reference and where the two differ.

![Preview sheet: front and side with a 1.8 m figure, a view from above, two 3/4 views, close-ups, and the model's outline over the reference picture](docs/preview_sheet.png)

## Showcase

Each model shows one thing the engine does. The recipes are in [examples/](examples/); every frame
below is rendered from the built `.glb` with `forge turntable --engine cycles`.

| | |
|:-:|:-:|
| ![Iron lantern](docs/showcase/iron_lantern.gif) | ![Bearded axe](docs/showcase/bearded_axe.gif) |
| **[Iron lantern](examples/iron_lantern.py)**<br>glass panes, a glowing flame, rust | **[Bearded axe](examples/bearded_axe.py)**<br>`blade()` edge, brushed steel, glowing runes, wood grain |
| ![Heraldic shield](docs/showcase/heraldic_shield.gif) | ![Treasure chest](docs/showcase/treasure_chest.gif) |
| **[Heraldic shield](examples/heraldic_shield/recipe.py)**<br>traced from a [reference picture](examples/heraldic_shield/reference.png), match 0.995 | **[Treasure chest](examples/treasure_chest.py)**<br>planks with grain, iron bands, 520 coins |

### From a picture

One picture in, a game-ready model out: each model below was built from the generated picture on
its left, then rendered from the front and at 3/4.

![A skull sword and a winged sword: each reference picture next to the built model, from the front and at 3/4](docs/from_picture.png)

- **[Skull sword](examples/skull_sword/recipe.py)** (9,694 tris, match 0.819): the claw guard and
  blade are traced from the picture, the skull is inflated from a drawn outline (its sockets and
  teeth come from the picture's relief), and the picture is baked onto both faces.
- **[Winged sword](examples/winged_sword/recipe.py)** (3,252 tris, match 0.945): blade, wings,
  langet and pommel star are traced from the picture, one wing is mirrored for the other, the
  medallion is a ring with amethyst gems, and a gold spiral wraps the purple grip.

## The web app: from an image to a model

```bash
forge ui            # opens http://127.0.0.1:5190
```

Drop a picture of an object. An agent measures the picture, writes a part-by-part analysis and a
recipe, builds it, compares the preview with your picture, and fixes it until the checks pass. The
model then appears in a 3D viewer; the **Figure** button stands a 1.8 m figure next to it for
scale.

![The web app: the skull sword in the 3D viewer, with its recipe open](docs/ui.png)

After that:

- **Chat** to change it ("make it rustier", "1 m tall", "add a handle").
- **Look** at it in 3D, on the six-view **Sheet**, or next to the **Reference** picture; the
  **Analysis** tab has the agent's reading of the picture and **Info** the checks.
- **Edit the recipe** by hand and rebuild.
- **Open** any `.glb`, `.fbx`, `.obj` or recipe to view and measure it.
- **Browse** every model you made, and download the `.glb`.

Two engines, chosen in Settings:

| Engine | Needs | Cost |
|---|---|---|
| Claude Code CLI (default) | [Claude Code](https://claude.com/claude-code) installed and signed in | your Claude Code plan |
| Claude API | `pip install 'blender-forge[api]'` and an API key (or `ant auth login`) | billed per use |

The app listens on `127.0.0.1` only. The Claude Code engine may only read and write files in the
model's folder and run `./forge`. Settings, including an API key, stay on your computer in
`~/.config/blender-forge/settings.json`. Everything you make is kept in `./forge-workspace/`.

## Why not drive Blender live?

Live control (an MCP server talking to an open Blender) is great for exploring. For a game's asset
pipeline it has gaps:

| | Live Blender over MCP | blender-forge |
|---|---|---|
| Blender window | must be open and connected | none; runs in the background, CI and servers too |
| Result | a scene shaped by many edits | a recipe file: diff it, review it, rebuild it |
| Same input → same model | no | yes, byte for byte |
| Size and budget checks | by eye | built in, with exit codes |
| Agent sees the result | screenshots of the viewport | a fixed six-view sheet with a scale figure and close-ups |

## Install

You need **Blender** (developed and tested with 5.3; 4.2 LTS or newer should work, but has not been
tested yet) and **Python 3.10+**. blender-forge has no Python dependencies.

```bash
pipx install git+https://github.com/ahmetcakr/blender-forge
# with the Claude API engine for the web app:
pipx install 'blender-forge[api] @ git+https://github.com/ahmetcakr/blender-forge'
# or, from a clone:
pip install -e '.[api]'
forge doctor        # finds Blender; set BLENDER=/path/to/blender if it doesn't
```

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
reference: [blender_forge/skill/API.md](blender_forge/skill/API.md).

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

The skill in [blender_forge/skill/](blender_forge/skill/) teaches the loop: write a recipe, build
it, look at the preview, fix it, and repeat.

- **Claude Code:** `forge skill` copies it to `.claude/skills/blender-forge/` in your project;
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
python -m unittest discover -s tests -v    # runs the real CLI, Blender and the web server; ~8 min
```

## Roadmap

- UV unwrap and baking vertex colors to a texture atlas
- LOD chains and collision proxies
- Packs: many models in one `.glb`, with a contact-sheet preview
- Rigging onto a template skeleton, and simple procedural animation
- Testing on Blender 4.2 LTS, macOS and Windows

## License

MIT, see [LICENSE](LICENSE). Assets you build with it are yours.

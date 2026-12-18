---
name: blender-forge
description: Make or change 3D game assets (props, weapons, rocks, furniture, vehicles, low-poly models) as Python recipes built by headless Blender with the `forge` CLI. Also use it to measure, preview or budget-check an existing .glb/.gltf/.fbx/.obj. Use whenever the user asks for a 3D model, a game asset, or "is this model the right size".
---

# blender-forge

You make 3D assets by writing a **recipe** (a Python file) and building it with headless Blender.
You never click in Blender, and nothing depends on an open Blender window. The recipe is the
source of truth: commit it next to the `.glb` it builds.

## The loop

1. **Pin down the asset**: what it is, its real size in meters, its style, and its triangle budget.
   Look up real dimensions if unsure (a door is 2.0 m, a chair seat 0.45 m, a car 4.5 m).
2. **Write the recipe**: `forge new <name> --dir <assets/recipes>` gives a template. Put the size
   and budget in `META['budget']`, so every build checks them. API: [API.md](API.md).
3. **Build with a preview**:
   `forge build <recipe>.py -o <out>.glb --preview`
4. **Look at the preview PNG** with your image-reading tool. Every time: a passing build only means
   the numbers are right, not that the model looks right.
5. **Fix and rebuild** until it is right. Then report the size, the triangles, and what you
   checked by eye.

## Reading the preview sheet

| Tile | View |
|---|---|
| top-left | front (orthographic), with a 1.8 m figure |
| top-right | right side (orthographic), with the figure |
| bottom-left | front-left 3/4 close-up |
| bottom-right | back-right 3/4 close-up |

The ground is a 1 m checkerboard. Check:

- **Scale** against the figure. Is it the size it is in real life?
- **Silhouette** first, details second. Read it at the size the player sees it.
- **Floating or sunken parts**: gaps between pieces, parts poking through each other.
- **Front**: does it face -Y (toward the front view)?
- **Color**: readable from a distance. Weathering should be subtle; patches must not look like
  camouflage blocks.

## Rules

- Meters, Z up, front -Y, origin at the bottom center (unless META says otherwise).
- Use `ctx.rng` / `ctx.random('salt')` for all randomness. Never `random`, `time` or the file
  system: the same seed must give the same bytes.
- Spend triangles on the silhouette. Flat faces and vertex colors carry the rest. Typical
  budgets: small prop 100–600, large prop 500–2000, weapon 200–800, character 1500–4000,
  hero piece up to 5000.
- People, animals and creatures are one `skin()` body plus a sphere head, never stacked boxes
  and cylinders (see "People, animals and creatures" in API.md).
- Build from overlapping closed parts. Weld (`merge`) only when parts must share a surface.
- Make variants with `params` (color, size, damage) instead of copying recipes.
- Paint first, then `blotches`, then `weather` once, then `done()`.
- Round things (barrels, cones, bottles) look better with `done(smooth_angle=35)`. Boxy things
  stay flat.

## Commands

```
forge build RECIPE [-o OUT.glb] [--preview [PNG]] [--seed N] [--param k=v]... [--size PX] [--no-human]
forge preview RECIPE|MODEL [-o PNG]       # also works on .glb .gltf .fbx .obj from anywhere
forge inspect RECIPE|MODEL                # size, tris, materials, bones, weights, animations, images
forge check MODEL [--tris N] [--x|--y|--z MIN:MAX] [--bones N] [--materials N] [--origin base]
forge new NAME [--dir DIR]
forge doctor                              # which Blender is used
```

`--json` (before the command) prints machine-readable results. `build` and `check` exit with code 1
when a budget check fails.

## When something goes wrong

- *Blender not found*: set `BLENDER=/path/to/blender` or pass `--blender`.
- *A recipe error*: the traceback points at the line in the recipe.
- *`floating` fails*: a group of parts hangs in the air at the place it names (a head above
  its neck, a strap beside a wrist). Push the part into what holds it; it must cut in, not just
  touch. Things that really are apart and off the ground can set `'floating': None` in the budget.
- *Imported models look huge*: many packs are not in meters, and some games scale models at load.
  `inspect` reports what is in the file. Say so instead of guessing.

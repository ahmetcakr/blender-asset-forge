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
| top-middle | right side (orthographic), with the figure |
| top-right | from above, the way a game camera sees it |
| bottom-left | front-left 3/4 |
| bottom-middle | back-right 3/4 |
| bottom-right | close-up of `META['focus']` (two side by side, three or four in a 2 x 2 grid); by default the top quarter |

The ground is a 1 m checkerboard. Models with metal, gloss or glow render lit with reflections;
the rest render flat with outlines. Check:

- **Scale** against the figure. Is it the size it is in real life?
- **Silhouette** first, details second. Read it at the size the player sees it.
- **Floating or sunken parts**: gaps between pieces, parts poking through each other. Look at
  the view from above and the close-ups: a gap under a chin only shows there.
- **Close-ups**: faces, hands, joints and small parts must hold up there too, not only from afar.
- **Front**: does it face -Y (toward the front view)?
- **Shine**: steel and gold must look like metal, not grey or brown paint; glow must keep its
  hue. If they look dull, the part lacks `material(...)`.
- **Color**: readable from a distance. Weathering should be subtle; patches must not look like
  camouflage blocks.

## Rules

- Meters, Z up, front -Y, origin at the bottom center (unless META says otherwise).
- Use `ctx.rng` / `ctx.random('salt')` for all randomness. Never `random`, `time` or the file
  system: the same seed must give the same bytes.
- Spend triangles on the silhouette. Flat faces and vertex colors carry the rest. Typical
  budgets: small prop 100–600, large prop 500–2000, weapon 200–800, character 1500–4000,
  hero piece up to 5000.
- People start from `f.human` (rigged, five fingers, face, clothes). Animals and creatures are
  one `skin()` body plus a sphere head. Never stacked boxes and cylinders (see API.md).
- **Working from a reference image**: measure proportions in its pixels before writing any
  number (blade width : length, guard span : blade width, head : body). Write the ratios in a
  comment and keep them; then compare the preview with the image side by side. Do not trim a
  stylized item to real-world size: a fantasy greatsword whose blade is as wide as a hand stays
  that wide. A tiny reference (an inventory icon) shows only the silhouette and colors; say so,
  and ask for a larger one if details matter.
- Weapons and tools: blades come from `blade()` (sharp edge, thick middle), never from a flat
  box. Metal parts get `material('metal')` or `'polished'`, gems `'shiny'`, magic `'glow'`.
- Scratches, brushed steel, rust, grime and worn corners come from `part.wear(...)` (baked
  textures), when the reference shows them or the user asks; keep them subtle unless it is a wreck.
- Emblems, engravings, filigree and symbols come from `part.project(...)` with the reference, not
  from boxes. A front-view picture shows reliefs: keep decorations shallow so the picture fits.
- Before modeling from a picture, run `forge analyze` on it and write down every part, top to
  bottom: form, material, ornament with counts, connections, size. Count repeated things.
- Set the picture-to-model mapping once in `META['reference']`. A detail is either projected, or
  traced with `f.trace(...)` and extruded (then projected on top); never model it by guessing,
  or the picture shows it twice. Read the preview's last column and `stats.match`.
- Iterate with `--draft` (small quick bakes) once a recipe has wear or projections.
- Build from overlapping closed parts. Weld (`merge`) only when parts must share a surface.
- Make variants with `params` (color, size, damage) instead of copying recipes.
- Paint first, then `blotches`, then `weather` once, then `done()`.
- Round things (barrels, cones, bottles) look better with `done(smooth_angle=35)`. Boxy things
  stay flat.

## Commands

```
forge build RECIPE [-o OUT.glb] [--preview [PNG]] [--seed N] [--param k=v]... [--size PX] [--no-human] [--look auto|pbr|flat]
forge preview RECIPE|MODEL [-o PNG]       # also works on .glb .gltf .fbx .obj from anywhere
forge inspect RECIPE|MODEL                # size, tris, materials, bones, weights, animations, images
forge analyze PICTURE [--image PNG]       # a reference measured: bands, px sizes, colors, studs, light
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
- *`dark_metal` fails*, or metal looks black in the preview: the metal is painted dark. Paint it
  light (`#8a8f96` or more) and keep `'metal'`, or make the part `'matte'`.
- *Imported models look huge*: many packs are not in meters, and some games scale models at load.
  `inspect` reports what is in the file. Say so instead of guessing.

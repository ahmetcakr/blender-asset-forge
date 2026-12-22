---
name: blender-asset-forge
description: Make or change 3D game assets (props, weapons, rocks, furniture, vehicles, low-poly models) as Python recipes built by headless Blender with the `forge` CLI. Also use it to measure, preview or budget-check an existing .glb/.gltf/.fbx/.obj. Use whenever the user asks for a 3D model, a game asset, or "is this model the right size".
---

# blender-asset-forge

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
- A traced blade outline keeps the picture's pixel steps as a jagged edge: trace it with
  `blur=2, simplify=3`, and look at the edge and the tip in the 3/4 close-up.
- A symmetric object (most swords, axes seen edge-on, shields, helmets from the front): trace
  each part on its axis (blade, grip, pommel, skull, collar) with `mirror=<axis px>`. Light falls
  from one side, so a shadow or a dark gap under the part above eats one shoulder of the blade or
  one side of a jaw; mirrored, the lit side fills it. Start a region where its part starts in
  the picture, not inside the part above it.
- Weapons and tools: blades come from `blade()` (sharp edge, thick middle), never from a flat
  box. Metal parts get `material('metal')` or `'polished'`, gems `'shiny'`, magic `'glow'`,
  panes `'glass'`.
- Scratches, brushed steel, rust, grime, worn corners and wood grain come from `part.wear(...)` (baked
  textures), when the reference shows them or the user asks; keep them subtle unless it is a wreck.
- Things round when seen from above (helmets, pots, domes, bottles) are spun:
  `m.lathe(f.lathe_profile(f.trace(...)[0], ends='top'), segments=32)`, not inflated, which leaves
  them flattened from the side. Visors, crests and ornaments go on top as their own parts.
- Rounded forms seen from the front (skulls, faces, shells, cushions, bellies) come from
  `inflate(f.trace(...)[0], depth, back=...)`, never from an extruded plate with a sphere on its back:
  check the side view. Give the picture's relief to it with `detail=`, then project.
  - One inflate per part, as the analysis lists them: a guard bar and a helmet are two calls with
    their own outline, color and material. One inflate over both melts the bar into the head.
  - A face or skull is mostly dark holes (eye sockets, nose, open mouth): a `'light'` or
    `'color'` trace keeps only the bone between them, a sliver that inflates into ridges between
    the eyes, nose and teeth. Draw its silhouette in picture px (cranium, cheekbones, jaw) or
    trace with `close=`. The sockets, nose and mouth sink in with `carve=` (about a third of
    the depth, `carve_size` the width of the mouth) and get their look from the projected
    picture. Not `detail=` on a face: it raises the bright bone between the holes into ridges.
    The build notes warn when an outline fills under half its convex hull: look at it.
  - What shows through an opening (a skull's face inside a helmet's face guards, a face in a hood)
    sits BEHIND the outer part: it is no part of its own. It comes from the outer part's
    `detail=` (about 0.0015: more pushes the bright teeth and nose out past the guards) and its
    projected picture. A color-traced inner layer on top catches only ragged slivers of the
    color, which stand out from the side as white shards, and it puts the face in front of the
    guards that should frame it.
  - A separate inner part that lies ON the outer one (a boss on a shield, a gem on a crown) goes on
    with `over=`: `m.inflate(gem, 0.006, back=0, over=crown)`. Trace its mask by color inside the
    outer part: `f.trace('color', color=<its color>, tolerance=0.2, region=..., within=outer_outline,
    inset=0.004)`, and look at the outline drawn on the picture before building on it.
  - A bar or plate the trace frays (dark engraving on a dark backdrop, spike tips running into it,
    a background as light as its polished edge) is drawn: a symmetric outline in picture px about
    the object's axis, or a mask picture of your own traced with `trace('alpha', image=...)`.
  - Trace an object's silhouette with `'shape'`, not `'dark'`/`'light'`: lighting makes one metal
    part both light and dark (an axe's lit neck), and a threshold cuts the lit side off, leaving the
    blade a loose plate beside the eye.
  - Where the outline is narrower than two `edge` bands (barbs, notches, a hook's point), the band
    gathers at that spot's base and the spot is all bevel: small barbs on an edge are fine. A
    long thin hook that should keep a flat middle gets a smaller `edge` or its own part.
  - Parts that touch (a guard bar on top of a helmet, a guard over a blade) are traced from
    regions that meet but do not overlap, or the overlap shows as a ledge (the `overlap` check).
  - A part that runs on behind another (a blade whose shoulders rise behind a guard skull, a tang
    into a grip) is one piece: its region reaches well up into the part in front, so its flat
    cut hides there; a blade stopped under the skull's jaw looks glued on (the `open_cut` check).
    The part in front covers all of its own picture: a skull drawn short of its jaw leaves the
    jaw's picture painted on the blade behind it. Check the drawn outline's lowest point on the
    picture.
  - A guard or wing with arms, claws or feathers is not one plate: trace or draw each arm on its
    own. A single trace of it fills the dark backdrop and haze between the arms with a flat slab,
    and where the arms are as dark as the backdrop it breaks into shards (the `ragged` check).
  - Something as deep as it is wide (a skull, a head) needs depth + back near its width, not a few cm.
  - Relief costs triangles: budget about 4000 for a hand-sized head with detail or carve. Raise
    `budget['tris']` rather than dropping `detail`/`carve` or coarsening `step`.
  - A picture shows the front only: decide what the back looks like, and say what you
    decided. Without a note from the user, decoration on round, worked objects (helmets, armor,
    vases, columns, barrels, carved boxes) goes all the way round: `project(sides='wrap')`, with
    front-only features (eye slits, faces, locks, labels) kept off the back by giving those
    parts their own picture region. Flat things that are the same both ways (coins, pommel
    discs, flat shields' rims) use `sides='both'`. Things whose back is construction (a shield's
    straps, a sign's frame, a portrait) keep a painted back.
  - Do not project onto plain round parts (a wrapped grip, a haft, a bottle): the picture's
    highlights turn their paint grey. Paint them and give them ridges or wear instead.
- Never lower `META['texture']` below the default (1024 with a projection) on a model whose
  projected detail matters: engravings, teeth and emblems blur into mud at 512.
- Emblems, engravings, filigree and symbols come from `part.project(...)` with the reference, not
  from boxes. A front-view picture shows reliefs: keep decorations shallow so the picture fits.
  Carved or embossed ones get `depth=` (m) so they are lit as relief, not paint. Build parts
  square; a flat-faced part drawn turned or in perspective gets `fit=True`, which presses its own
  face in the picture square onto it (`forge analyze` notes relief and turned bands).
- A reference with a watermark (text or a logo across it, a checkerboard painted in as fake
  transparency): say so in one line and go on as usual; the marks will show where it is projected.
- Never lower a check's limit (`budget['match']`, `budget['flat']`) to pass it: a failing check
  means the model or the picture reading is wrong. Lower `flat` only for a real plaque or relief,
  and say why in the recipe.
- Read the build's notes (what build() printed, the engine's warnings) as part of the report.
- Before modeling from a picture, run `forge analyze` on it and write down every part, top to
  bottom: form, material, ornament with counts, connections, size. Count repeated things.
  When the object leans, analyze turns it upright into `<picture>_upright.png` and measures that:
  model from that copy and set it as `META['reference']['image']`, so engravings can be projected.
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
forge analyze PICTURE [--image PNG] [--upright PNG | --no-upright]   # a reference measured: bands, px sizes, colors, studs, light; a leaning object turned upright
forge check MODEL [--tris N] [--x|--y|--z MIN:MAX] [--bones N] [--materials N] [--origin base]
forge new NAME [--dir DIR]
forge render INPUT... -o PNG [--size PX] [--width PX] [--engine eevee|cycles] [--backdrop dark|light|warm]
forge turntable INPUT -o OUT.gif|.webp|.mp4|DIR [--frames 72] [--fps 24]
forge doctor                              # which Blender is used
```

`render` and `turntable` are beauty shots for people (studio backdrop, three lights, bloom on
glow), not for checking: use `preview` while working. Several inputs to `render` stand in a row.

`--json` (before the command) prints machine-readable results. `build` and `check` exit with code 1
when a budget check fails.

## When something goes wrong

- *Blender not found*: set `BLENDER=/path/to/blender` or pass `--blender`.
- *A recipe error*: the traceback points at the line in the recipe.
- *`floating` fails*: a group of parts hangs in the air at the place it names (a head above
  its neck, a strap beside a wrist). Push the part into what holds it; it must cut in, not just
  touch. Things that really are apart and off the ground can set `'floating': None` in the budget.
- *`flat` fails*: an inflated part is a plate from the side. Give it more `depth` and `back`
  (a skull is about as deep as it is wide); only a plaque or a relief sets `'flat'` lower.
- *`ragged` fails*: an outline zig-zags at the picture px it names: its trace caught the
  backdrop's noise, or the gaps between claws, bones or feathers, and it builds as shards. Trace
  that stretch on its own region with `blur=` or `close=`, give each arm its own trace, or draw
  it in picture px. Do not raise the limit.
- *`overlap` fails*: a trace region ran into a neighbouring part, so its straight cut stands
  across that part (a guard traced down into the blade). Make the regions meet where the parts
  meet in the picture; when two parts flow into each other, bound one with `within=` drawn along
  its own edge.
- *`open_cut` fails*: a part ends in a straight cut where the picture goes on and the model
  shows nothing: its trace region stops short. If it runs on behind a part in front (a blade
  behind a skull), let its region reach well into that part; otherwise move the region's edge
  to where the part ends, or make the neighbour cover the gap.
- *`dark_metal` fails*, or metal looks black in the preview: the metal is painted dark. Paint it
  light (`#8a8f96` or more) and keep `'metal'`, or make the part `'matte'`.
- *Imported models look huge*: many packs are not in meters, and some games scale models at load.
  `inspect` reports what is in the file. Say so instead of guessing.

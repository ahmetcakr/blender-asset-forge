# blender-asset-forge recipe API

A recipe is a Python file that runs inside Blender. It imports `forge`, may define `META`, and
defines `build(ctx)`, which returns a Blender object or a list of them.

```python
import forge as f

META = {
    'name': 'oil_barrel',               # object and file name (default: the recipe's file name)
    'origin': 'base',                   # 'base' (bottom center, default), 'center' or 'keep'
    'seed': 0,                          # default seed; --seed overrides it
    'params': {'paint': '#2f4f74'},     # tweakable with --param paint=#7a2a1a (type of the default)
    'budget': {'tris': 900, 'size': {'z': [0.85, 0.92]}},   # checked on every build
    'focus': [(0, 0, 0.88, 0.2)],      # close-ups in the preview: (x, y, z, radius), up to 4
    # 'reference': {'px': ((0, 0), (900, 1200)), 'to': ((-0.3, 0.8), (0.3, 0.0))},  # see Pictures
}

def build(ctx):
    m = f.Mesh(ctx.name)
    ...
    return m.done()
```

`budget` may also be a function of the params: `'budget': lambda p: {'size': {'z': [p.h - .02, p.h + .02]}}`.

`focus` picks what the preview's close-up tile shows, in the recipe's coordinates (the same ones
you build in). Without it the close-up shows the top quarter of the model. Point it at the
details that matter: a character's head, a hand and a foot; a weapon's grip; a door's handle.
It may be a function of the params too.

Budget keys: `tris`, `verts`, `bones`, `materials` (maxima), `size` (`{axis: [min, max]}`),
`weights` (bone weights per vertex, default 4), `floating` (groups of parts hanging in the air,
default 0; `None` turns the check off for models whose parts really are apart), `flat` (min
thickness : narrow side of each `inflate()` part, default 0.3; lower it for plaques and reliefs),
`ragged` (max share of an `extrude`/`blade`/`inflate` outline's edge that zig-zags, default 0.1),
`overlap` (max length of a traced part's straight trace-region cut standing in front of another
part, as a share of that part's narrow side, default 0.05; a cut hidden inside a thicker part is fine),
`open_cut` (with a reference: max share of a traced part's straight region cut where the picture
goes on past it and the model shows nothing there, default 0.2; stretches under 12 px do not count).

## Conventions

- **Meters, Z up, front faces -Y.** Build at real-world size; the preview puts a 1.8 m figure next to it.
- **Colors** are sRGB: `'#rrggbb'`, `'#rgb'` or `(r, g, b)` in 0..1. They are stored linear in the
  `Col` corner attribute and exported as glTF `COLOR_0`.
- **One material** (`forge_vertex_color`) for everything: color lives in the vertices. Low-poly,
  hand-painted look; no UVs or textures in v0.1.
- **Angles are degrees.** `rot=(x, y, z)` is an XYZ Euler rotation.
- **Determinism:** use `ctx.rng` or `ctx.random('salt')`, never `random` or `time`. Same recipe
  plus same seed gives the same bytes.

## ctx

| Name | What |
|---|---|
| `ctx.name` | `META['name']` or the file name |
| `ctx.seed` | the seed in use |
| `ctx.rng` | `random.Random(seed)` |
| `ctx.random('salt')` | a separate stream, so adding parts does not reshuffle others |
| `ctx.params.x` | a parameter (declared in `META['params']`) |

## Mesh: primitives

Every primitive returns a **Part**. `at` is a position; `anchor='base'` puts `at` at the bottom
center instead of the middle.

| Call | Makes |
|---|---|
| `box(size, at, rot, color, bevel=0, segments=1, anchor='center')` | box `(x, y, z)`; `bevel` chamfers every edge (m) |
| `cylinder(radius, height, at, axis='Z', rot, segments=12, radius_top=None, caps=True, color, anchor='center')` | cylinder, or a frustum with `radius_top` |
| `cone(radius, height, at, axis='Z', rot, segments=12, color, anchor='base')` | pointed cone |
| `sphere(radius, at, rot, scale=None, subdiv=2, segments=None, rings=None, color)` | ico sphere (subdiv 1 = 20 faces, 2 = 80, 3 = 320) or UV sphere with `segments`/`rings` |
| `torus(radius, thickness, at, axis='Z', rot, segments=12, sides=6, color)` | ring |
| `lathe(profile, segments=12, at, axis='Z', rot, color, colors=None, caps=True, angle=360)` | spin `[(radius, height), ...]` bottom to top; radius 0 makes a pole; `colors` = one per band |
| `f.lathe_profile(outline, steps=24, ends='closed')` | a front outline (a trace) as a lathe profile: at each height the radius is half the outline's width. `ends` `'closed'` (poles at both ends), `'top'` (open rim at the bottom: helmets, bells), `'open'`. For things round when seen from above: helmets, pots, vases, domes, bottles, columns |
| `extrude(shape, depth, at, plane='XY', rot, color, anchor='center', top_scale=1)` | prism from a 2D polygon (concave ok). `plane='XZ'`: drawn as seen from the front, thickness along Y. `'YZ'`: seen from the side |
| `sweep(path, profile, color, scales=None, closed=False, caps=True)` | closed 2D profile swept along a 3D path; `scales` tapers per point |
| `inflate(outline, depth, back=None, at, plane='XZ', rot, color, profile='round', step=None, rim=0, detail=0, detail_size=0.01, band=None, over=None, carve=0, carve_size=None)` | **a solid swollen from a 2D outline**, thickest far from the edge and closing smoothly at it (a membrane under pressure): heads, skulls, helmets, shells, cushions, leaves, sculpted ornaments, anything an `extrude` would leave a cookie-cut plate. On `'XZ'` the front swells `depth` toward -Y and the back `back` (default depth) toward +Y. `profile` `'round'` (quarter circle), `'dome'` (gentle), `'flat'` (plateau, rounded edge); `rim` keeps a straight wall at the edge. `step` is the mesh spacing (default: longer side / 24, `detail_size / 2.5` with detail, `carve_size / 10` with carve; tris ≈ 4.6 × area / step²: a 0.11 × 0.17 m head with detail is about 4000). `detail` (m) presses the reference picture's fine relief into the front as real geometry: lighter rises, darker sinks; only features smaller than `detail_size` m count, and it fades out within `band` m of the edge, so the outline stays put. `carve` (m) sinks the picture's dark hollows (eye sockets, nose and mouth of a skull or face, visor slots) up to that deep and raises nothing, so the bone between them stays on the surface; `carve_size` is about the widest hollow (default: longer side / 4) and without a `step` it meshes at `carve_size / 10` (budget the triangles). `over=part` (another inflate part, same plane) layers it on that part: it swells from that part's front and back surfaces, `depth`/`back` being how far it stands out (`back=0`: front only), so an inner part (a skull face in a helmet, a gem on a boss) does not cross the outer one; outside that part's outline it is only `depth` thick. Builds fail the `flat` check when an inflated part is thinner than 0.3 × its narrow side |
| `blade(outline, thickness=0.012, edge=0.012, spine=None, spine_thickness=None, at, rot, color, edge_color=None)` | **sharpened plate** from a 2D outline drawn as seen from the front (u = X, v = Z): sword, axe and knife blades, spearheads, sickles, crescents. The outline is a sharp edge; `edge` m inside, the plate reaches `thickness` (a number or `fn(u, v)` to thin the tip); barbs and notches narrower than two bands come out all bevel, never folded. `spine` (outline indices or `fn(u, v) -> bool`) keeps a blunt back. The honed band is painted `edge_color` (default: lighter). Give it `.material('polished')` |
| `skin(nodes, links, color, subdiv=1, smooth=0)` | **one seamless organic surface** around a stick figure: people, animals, monsters, trees, roots. `nodes = {name: ((x, y, z), radius)}` (radius or `(rx, ry)`), `links = [(a, b, color), ...]`. Each face takes the color of the link it wraps. `subdiv` 0 boxy, 1 low-poly round, 2 smooth (4× tris); `smooth` 0..1 rounds branch joints |

`axis` is `'X'`, `'Y'`, `'Z'`, `'-Z'`, ... or a vector.

## Part: edit what you made

All return the part, so calls chain: `m.box(...).rotate((0, 0, 15)).jitter(0.005, ctx.rng)`.

| Call | Does |
|---|---|
| `move(x, y, z)` | translate |
| `rotate((x, y, z), pivot=None)` | rotate in degrees around `pivot` (default: the part's center) |
| `scale(s, pivot=None)` | scale by a number or `(x, y, z)` |
| `deform(fn)` | `fn(Vector) -> (x, y, z)` per vertex: tapers, bends, dents, twists |
| `jitter(amount, rng)` | random offset per vertex, up to `amount` m: the hand-made look |
| `displace(amount, size=0.5, seed=0)` | push along normals by smooth noise; rocks, lumps |
| `bevel(width, segments=1, angle=30)` | chamfer edges sharper than `angle` degrees |
| `copy()` | duplicate (geometry and colors) as a new Part |
| `mirror(axis='X', about=0)` | mirrored copy across the plane `axis = about` |
| `paint(color)` | flat color |
| `material(kind, glow=None, strength=3.0)` | surface kind of the part's faces; see Surfaces below |
| `wear(scratches=0, brushed=0, rust=0, dirt=0, edges=0, grain=0)` | wear baked into textures (each 0..1); see Wear below |
| `project(px=None, to=None, image=None, sides='front', facing=0.3, depth=0, angle=0, fit=False)` | lay a picture (default: the reference next to the recipe) onto the faces looking to the front; `depth` (m) makes its carving and embossing real relief in the normal map, `fit=True` presses the part's own face in the picture square onto it, `angle` turns a part drawn turned; see Pictures below |
| `gradient(start, end, axis='Z')` | color ramp along an axis |
| `cut(at, normal=(0, 0, 1))` | slice with a plane, adding an edge loop: then `paint_where(..., per='face')` paints a straight border (hems, cuffs, stripes, waterlines) |
| `paint_where(color, test, per='corner')` | paint where `test(Vector) -> bool`: collars, cuffs, belts, soles, hairlines. `per='face'` for crisp blocky borders |
| `bounds()`, `center` | `(min, max)` Vectors, center Vector |

`m.all` is the whole mesh as one Part.

## People: the human base

For a person, start from `f.human`: a seamless body with five-finger hands, a face, hair and
clothes, in an A-pose, with a 21-bone rig and weights. Change its parameters, add gear, rig it.

```python
h = f.human(m, height=1.75, body='male', build=1.0, skin='#d9a27c', top='#4f7a32',
            sleeves='short', bottom='#3d5878', legs='long', shoes='#5a4636', hair='#5a3a22',
            hair_style='short', eyes='#3b4a58', fingers=True)
m.box((0.04, 0.6, 0.04), at=h.joints['hand_end.R'], color='#888888')   # gear goes on joints
m.weather(ctx.rng, edge_wear=0.04, cavity=0.25, ground_ao=0.2, face_jitter=0.02)
return h.rig(m.done(smooth_angle=55))      # return the rig: the mesh comes with it
```

| Parameter | Values |
|---|---|
| `height` | the exact top of the head, hair included (m) |
| `body` | `'male'`, `'female'` (shoulders, waist, hips) |
| `build` | girth: 0.85 slim .. 1.25 heavy |
| `sleeves` | `'short'`, `'long'`, `'none'` |
| `legs` | `'long'`, `'shorts'` |
| `hair_style` | `'short'`, `'long'`, `'bald'` |
| `fingers` | `False` gives mitten hands (fewer triangles) |

- `h.joints[name]` is a Vector: `pelvis`, `belly`, `chest`, `collar`, `neck`, `head_core`,
  `head_top`, and per side (`.L` is +X, the character's left; `.R` is -X) `shoulder`, `elbow`,
  `wrist`, `palm` (with fingers), `hand_end`, `hip`, `knee`, `ankle`, `ball`, `toe`.
- `h.body` (the skin) and `h.head` are Parts: `paint_where` on them for patterns, belts,
  stripes, beards.
- Gear must cut into the body (the `floating` check), and `h.rig()` weights it to the nearest
  bones, so a sword at the hand follows the hand. Rig last, after all geometry.
- Bones: `hips`, `spine`, `chest`, `neck`, `head`, and per side `shoulder`, `upper_arm`,
  `forearm`, `hand`, `thigh`, `shin`, `foot`, `toe` (`.L` / `.R`).
- Clothes beyond the base (coats, skirts, armor, hats) are your own parts on top: `lathe` for
  skirts and hats, `skin` for coats and sleeves, `extrude` for plates.

## Animals, creatures and custom bodies

For people, use the human base above. For everything else that lives (animals, monsters, odd
silhouettes): never build a body from separate boxes and cylinders, it reads as a mannequin of
tubes. Use one `skin()` for the whole body (torso, neck, arms, hands, legs, feet, tail), so limbs flow into the
torso. Garment colors go on the links; `paint_where` adds hems and cuffs. The head is a scaled
`sphere` (it holds a face better), with small boxes or spheres for eyes, brows, nose, ears and
hair.

Every separate part must cut into the part that holds it. Skin ends are cut flat at the end
node, so a sphere set on top of one touches it in a single point and floats. Run the neck link
on to a node at the head's center (`head_core` below); do the same for anything stuck onto a
skin body (bracelets, belts, horns, tails). The build's `floating` check fails and names the
spot when a group of parts has no contact chain down to the ground.

- **Pose:** game characters stand in an A-pose (arms about 45° down, legs straight, hands open
  at the thighs) so they can be rigged, unless the user asks for a pose. Say so in the summary
  when the reference shows another pose.
- **Proportions (adult, 1.8 m):** head about 1/7.5 of the height (0.23 m), shoulders about 0.40 m
  wide, crotch at about 0.88 m, knees at 0.50 m, hands reach mid thigh. Stylized (chibi, heroic)
  only when asked.
- Put a node at every place the outline changes: sleeve ends, wrist, knee, cuff, ankle, toe.
- Mirror by building both sides in a loop over `s in (1, -1)`.
- Set `META['focus']` on the head, a hand and a foot, and check those close-ups every build.

```python
nodes = {'pelvis': ((0, 0, 0.97), 0.13), 'belly': ((0, 0, 1.13), 0.135),
         'chest': ((0, 0.005, 1.31), 0.155), 'collar': ((0, 0.01, 1.45), 0.07),
         'neck': ((0, 0.01, 1.56), 0.055),
         'head_core': ((0, -0.005, 1.63), 0.06)}
links = [('pelvis', 'belly', shirt), ('belly', 'chest', shirt), ('chest', 'collar', shirt),
         ('collar', 'neck', skin), ('neck', 'head_core', skin)]
for s, side in ((1, 'l'), (-1, 'r')):
    n = lambda name: f'{name}_{side}'
    nodes.update({
        n('shoulder'): ((0.19 * s, 0.01, 1.41), 0.075), n('sleeve'): ((0.27 * s, 0.01, 1.31), 0.068),
        n('elbow'): ((0.36 * s, 0.02, 1.18), 0.05), n('wrist'): ((0.50 * s, 0, 1.00), 0.04),
        n('hand'): ((0.55 * s, -0.01, 0.92), 0.05), n('fingers'): ((0.58 * s, -0.015, 0.85), 0.036),
        n('hip'): ((0.095 * s, 0, 0.90), 0.105), n('thigh'): ((0.10 * s, -0.005, 0.72), 0.085),
        n('knee'): ((0.10 * s, -0.01, 0.50), 0.066), n('cuff'): ((0.10 * s, 0, 0.15), 0.064),
        n('ankle'): ((0.10 * s, 0.01, 0.08), 0.058), n('toe'): ((0.10 * s, -0.15, 0.05), 0.05)})
    links += [('chest', n('shoulder'), shirt), (n('shoulder'), n('sleeve'), shirt),
              (n('sleeve'), n('elbow'), skin), (n('elbow'), n('wrist'), skin),
              (n('wrist'), n('hand'), skin), (n('hand'), n('fingers'), skin),
              ('pelvis', n('hip'), jeans), (n('hip'), n('thigh'), jeans),
              (n('thigh'), n('knee'), jeans), (n('knee'), n('cuff'), jeans),
              (n('cuff'), n('ankle'), boots), (n('ankle'), n('toe'), boots)]
body = m.skin(nodes, links, subdiv=1, smooth=0.6)
body.paint_where(shirt, lambda c: 0.93 < c.z < 1.2 and abs(c.x) < 0.2)   # hem over the hips
head = m.sphere(0.1, at=(0, -0.005, 1.63), scale=(0.88, 1.0, 1.12), subdiv=2, color=skin)
head.paint_where(hair, lambda c: c.z > 1.68 or (c.y > 0.03 and c.z > 1.56))
# + ears, eyes, brows, nose, mouth as small boxes/spheres on the front (-Y) of the head
m.weather(ctx.rng, edge_wear=0.04, cavity=0.25, ground_ao=0.2, face_jitter=0.02)
return m.done(smooth_angle=55)
```

Animals: the same idea, with a horizontal spine (`hips` → `chest` → `neck` → `head` → `snout`),
four legs hanging from it and a `tail` chain.

## Surfaces: metal, gloss and glow

Color is always the painted vertex color. `part.material(kind)` sets how the surface reacts to
light, and it exports as a standard glTF PBR material that game engines read:

| Kind | Use for | metallic / roughness |
|---|---|---|
| `'matte'` (default) | stone, wood, cloth, skin, paint | 0 / 0.9 |
| `'shiny'` | lacquer, gems, glass-like, wet, enamel | 0 / 0.3 |
| `'metal'` | steel, iron, bronze, worn gold | 1 / 0.42 |
| `'polished'` | blade steel, bright gold, chrome, mirrors | 1 / 0.18 |
| `'glow'` | runes, lamps, crystals, magic, screens: also `glow='#hex'`, `strength` (1.5–3) | 0 / 0.6 + emissive |
| `'glass'` | window panes, lantern glass, bottles, lenses: see-through (glTF transmission, IOR 1.45) | 0 / 0.04 |

- Paint metal parts in their own color: steel `#c9cfd6`, iron `#8a8f96`, gold `#d8a93e`, bronze
  `#b07a45`, copper `#c47a52`. The kind adds the shine, the color stays.
- **Never paint metal dark.** A metal's color is how much light it reflects: `#4a4f57` reflects
  7 % and renders black in every light. Dark steel, gunmetal and blackened iron are `#8a8f96`
  or lighter with `'metal'` (rougher reads darker); a truly dull dark part is `'matte'`. Builds
  fail the `dark_metal` check when more than 5 % of the metal surface is darker than `#6c6c6c`.
- Paint a glowing part in a darker version of its glow color, not white, or it reads as a white
  lamp. Each glow color is its own material, so keep to a few.
- Glass is a thin pane (2–4 mm), painted near white (`#e8f0f0`) or lightly tinted. Paint it after
  `weather`, or the baked shading darkens the pane. `forge render --engine cycles` shows what is
  behind it; the preview and EEVEE renders show it see-through but simpler.
- Every kind adds a material: a weapon may have 3–5, a prop 1–3.
- The preview switches to a lit, reflective render by itself as soon as the model has metal,
  gloss or glow, so you can judge the shine (`--look flat` to compare with the plain look).

```python
blade = m.blade(outline, thickness=0.008, edge=0.009, spine=back_indices, color='#c9cfd6')
blade.material('polished')
m.box((0.006, 0.0016, 0.016), at=(x, -0.0036, z), color='#2fb6ff').material('glow', glow='#2fb6ff', strength=1.6)
guard.material('metal')
```

## Wear: scratches, brushed metal, rust, dirt, worn edges, wood grain

`part.wear(...)` adds surface detail that vertex colors cannot hold. When the model is built, every
mesh with any wear is UV unwrapped and Cycles bakes three images (color, roughness, metallic) from
the painted colors plus procedural patterns; the images go inside the .glb and replace the vertex
colors. Meshes without wear stay vertex colored and cost nothing.

| Amount (0..1) | What it does | Use on |
|---|---|---|
| `scratches` | thin light strokes in a few directions, slightly rougher | blades, armor, tools, old paint |
| `brushed` | fine streaks along the model's longest side | steel blades, machined metal |
| `rust` | dark orange-brown patches that stop being metal, rough; about the share covered (0.4 ≈ 15 %, 1.0 ≈ most of it) | iron, old cars, barrels, chains |
| `dirt` | dark grime in cavities and in patches, rough | everything outdoors, crates, boots |
| `edges` | corners rubbed lighter and smoother | painted metal, wood, stone, armor |
| `grain` | wood grain streaks along this part's own longest side, so each plank runs its own way | planks, hafts, handles, furniture |

- Keep it subtle on hero props (0.2–0.5); 1.0 is for wrecks and ruins.
- `META['texture']` sets the image size (default 512; 256 for small props, 1024 for big ones).
- Baking adds about 10–20 s to a build. The same recipe and seed still give the same bytes.
- Vertex colors still decide the base: paint first, then `wear`. `blotches`/`weather` stay cheap
  vertex-color variation; `wear` is for detail finer than the mesh.

```python
blade.material('polished').wear(scratches=0.4, brushed=0.6)
m.box((0.7, 0.02, 0.09), at=(0, -0.22, z), color='#6a3d22').wear(grain=0.85, dirt=0.3)            # one plank
m.cylinder(0.3, 0.9, color='#3d6b8c').material('shiny').wear(rust=0.5, dirt=0.4, edges=0.6)   # old barrel
```

## Pictures: emblems, engravings, filigree from the reference

Geometry cannot hold an engraved emblem 5 cm wide; the reference picture can. `part.project(...)`
works like a slide projector pointed at the model's front (-Y): the picture is baked into the color
texture of the part's faces that look to the front, and fades to the painted color on faces turned
away. Pair two pixels of the picture with the two model points (X, Z) they land on, once, in
`META['reference']`; `project()`, `f.trace()` and the match check all use it:

```python
S = 0.80 / 1115                          # m per px, measured from the reference
def P(x, y):                             # picture pixel -> model (X, Z), tip of the blade at z = 0
    return ((x - 465) * S, (1150 - y) * S)

META = {..., 'reference': {'px': ((0, 0), (900, 1200)), 'to': (P(0, 0), P(900, 1200))}}

m.all.project(depth=0.002)                                                         # whole picture, whole model
skull.project(px=((360, 300), (560, 600)), to=(P(360, 300), P(560, 600)))         # or its own mapping
```

`META['reference']` takes `px`, `to` and an optional `image` (default: the reference.* next to
the recipe).

A projection maps the picture's upright rectangle onto the model, so the object must stand
straight in the picture. When it leans (a spear drawn diagonally), `forge analyze` writes a
straightened copy, `<picture>_upright.png` (`reference_upright.png` in the web app), and measures
that instead: its pixels are the ones to use. Build the object as it stands there and name the copy
in `META['reference']`:

```python
META = {..., 'reference': {'image': 'reference_upright.png', 'px': ..., 'to': ...}}
```

### Shapes cut from the picture: `f.trace()`

A raised emblem, a cut-out guard, a blade's outline: do not guess its points, trace them. `f.trace`
returns outlines in model (X, Z), in the same mapping, ready for `extrude(..., plane='XZ')` or
`blade()`. The part then lies exactly on the projected drawing: one emblem, never two.

```python
cross = f.trace('light', threshold=0.3, pick=(455, 384), region=((415, 340), (495, 425)))[0]
m.extrude(cross, 0.004, at=(0, -0.066, 0), plane='XZ', color='#e0e4ea').material('polished')
blade = m.blade(f.trace('shape', region=((420, 560), (520, 1160)))[0], thickness=0.009)
```

| Argument | Meaning |
|---|---|
| `mode` | `'shape'` the object against its background (transparent, a flat border color or a painted-in checkerboard; the margin is read off the background's own noise, so a dark blade on a near-black backdrop still counts, default); `'alpha'`; `'dark'` darker than `threshold` (0.35); `'light'` lighter than `threshold` (0.65); `'color'` within `tolerance` (0.15) of `color='#rrggbb'` |
| `region=((x0, y0), (x1, y1))` | only look inside this pixel box |
| `pick=(x, y)` | keep only the outline around this pixel: the emblem you point at |
| `blur`, `simplify`, `min_area` | px: merge speckles first; drop points closer than this to the line (1); drop outlines smaller than this px² (30) |
| `holes=True` | return `(outline, [hole, ...])` pairs |
| `within=outline`, `inset=0` | keep only what lies inside another outline (model coordinates, e.g. an earlier trace), `inset` m in from its edge: the mask of a layer that must stay on its part (`trace('color', ..., within=helm_outline, inset=0.004)`) |
| `close=0` | px: shut gaps and notches narrower than about twice this before outlining (a bone-colored skull minus its dark sockets and mouth); about a third of an eye's width |
| `mirror=None` | `True` (the region's middle) or the axis as a pixel column: a pixel counts when it or its mirror image does, so a part on a symmetric object's axis comes out symmetric and a shadow that eats one side leaves no notch |
| `px`, `to`, `image` | another mapping than META's |

An emblem framed by a dark line: trace `'light'` with a low threshold (0.25–0.35) and `pick` inside
it. If it leaks into its surroundings, tighten `region` or the threshold.

### The match check

With `META['reference']`, every build lays an orthographic front render over the picture:
`stats.match` = `iou` (overlap of the two silhouettes), `model_in_ref`, `ref_in_model` and
`offset_px` (model center minus picture center, in picture pixels, y down); the `match` check
wants `iou >= 0.6` (set `budget['match']` to change). The preview gets a fourth column: the model's
outline in orange on the picture, and below it the difference (red: model only, blue: picture
only). Move or reshape what is red or blue.

- The picture's background never lands on the model: a transparent one masks itself, and a flat
  color or a checkerboard painted in as fake transparency is cut away from the border in.
- `depth` (m) turns the picture's carving and embossing into relief: its fine light-dark detail
  becomes height (lighter rises, darker sinks; the photo's broad shading is left out), baked into
  a normal map, so runes, filigree and engraved frames catch the light from every side instead of
  looking painted. About 0.001–0.004 on a part 10 cm across; scale it with the part. `forge analyze`
  notes which bands show such detail. (`relief=1` from older recipes is `depth=0.0015`.)
- `fit=True` presses a flat-faced part's own face in the picture square onto the part, however
  the picture draws it: turned, skewed by perspective, or a little off the mapping. Around where
  the part lies in the picture, the picture's outline gives its four sides (a side where a
  neighbor joins keeps the mapping's edge), and that piece of picture is stretched onto the part's
  front, so its frame and pattern run along the part's edges. Use it for blocks, plaques, shields,
  books; not for round parts or parts whose outline is hidden all round. Build the part square.
- `angle` (degrees, counterclockwise on screen) is for a part drawn turned whose outline is hidden:
  the picture is turned back by it around the part's middle. `forge analyze` notes turned bands.
- Model a front-view object so the projection fits: the parts sit where the picture shows them, and
  reliefs stay shallow (about a third as deep as wide) with a broad front. Deep sides get stretched
  picture; paint them and let `facing` (0..1, default 0.3) fade the projection there.
- `sides='both'` also projects onto the back, mirrored (a flat shield or coin). Otherwise paint the
  back as the object's back.
- `sides='wrap'` wraps the picture all the way round the model's vertical axis (through the middle
  of the model built so far: project last): the front stays close to the picture, the sides keep
  readable pattern instead of a smear, and the back continues it mirrored. For decoration that goes
  round: helmets, vases, armor, columns, barrels. Give a part that shows something only the front
  has (an eye slit, a face, a lock) its own region of the picture with `px`/`to`, or the back gets
  a copy of it: `back.project(px=((0, 400), (713, 600)), to=((x0, 0.236), (x1, 0.07)), sides='wrap')`
  lays the face plate's ornament on the back of the head. The last projection on a face wins.
- Photos bring their own light and shadow; clipart and flat-lit pictures work best.
- A projection makes 1024 px textures (META['texture'] to change). Use `--draft` while iterating.

## Mesh: finishing

| Call | Does |
|---|---|
| `blotches(color, coverage=0.3, size=0.4, strength=0.85, softness=0.12, seed=0, part=None, up=False)` | noise patches: rust, moss, soot. `coverage` is the real share covered. `up=True` only on upward faces |
| `weather(rng, edge_wear=0.12, cavity=0.3, ground_ao=0.35, ao_height=None, face_jitter=0.04, part=None)` | bake hand-painted shading: light convex corners, dark concave ones, darker near the ground, slight per-face variation. Call once, last |
| `merge(distance=0.0005)` | weld touching vertices |
| `done(smooth_angle=None)` | returns the Blender object. Flat shaded unless `smooth_angle` (degrees) is given |

Order: build shapes → paint → `blotches` → `weather` → `done`.

## Also available

- `f.mix(a, b, t)` mixes two colors and `f.shade(c, k)` makes one brighter (k > 1) or darker
  (k < 1). Both take any color form and return `'#rrggbb'`, ready for `color=` or `paint`.
- `f.linear('#hex')`, `f.srgb(...)`, `f.to_hex(linear)`: conversions, rarely needed
- `f.noise.value(x, y, z, seed)`, `f.noise.fbm(x, y, z, seed, octaves=3)`: deterministic, 0..1
- Plain `bpy` works too: create objects any way you like (modifiers, geometry nodes) and return
  them; modifiers are applied at export.

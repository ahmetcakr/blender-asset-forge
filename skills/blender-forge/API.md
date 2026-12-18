# blender-forge recipe API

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
}

def build(ctx):
    m = f.Mesh(ctx.name)
    ...
    return m.done()
```

`budget` may also be a function of the params: `'budget': lambda p: {'size': {'z': [p.h - .02, p.h + .02]}}`.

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
| `extrude(shape, depth, at, plane='XY', rot, color, anchor='center', top_scale=1)` | prism from a 2D polygon (concave ok). `plane='XZ'`: drawn as seen from the front, thickness along Y. `'YZ'`: seen from the side |
| `sweep(path, profile, color, scales=None, closed=False, caps=True)` | closed 2D profile swept along a 3D path; `scales` tapers per point |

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
| `gradient(start, end, axis='Z')` | color ramp along an axis |
| `bounds()`, `center` | `(min, max)` Vectors, center Vector |

`m.all` is the whole mesh as one Part.

## Mesh: finishing

| Call | Does |
|---|---|
| `blotches(color, coverage=0.3, size=0.4, strength=0.85, softness=0.12, seed=0, part=None, up=False)` | noise patches: rust, moss, soot. `coverage` is the real share covered. `up=True` only on upward faces |
| `weather(rng, edge_wear=0.12, cavity=0.3, ground_ao=0.35, ao_height=None, face_jitter=0.04, part=None)` | bake hand-painted shading: light convex corners, dark concave ones, darker near the ground, slight per-face variation. Call once, last |
| `merge(distance=0.0005)` | weld touching vertices |
| `done(smooth_angle=None)` | returns the Blender object. Flat shaded unless `smooth_angle` (degrees) is given |

Order: build shapes → paint → `blotches` → `weather` → `done`.

## Also available

- `f.color.mix(a, b, t)`, `f.linear('#hex')`, `f.srgb(...)`, `f.to_hex(linear)`
- `f.noise.value(x, y, z, seed)`, `f.noise.fbm(x, y, z, seed, octaves=3)`: deterministic, 0..1
- Plain `bpy` works too: create objects any way you like (modifiers, geometry nodes) and return
  them; modifiers are applied at export.

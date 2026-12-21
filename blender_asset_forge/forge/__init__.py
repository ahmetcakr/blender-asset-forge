"""blender-asset-forge modeling API, imported by recipes inside Blender: `import forge as f`.

A recipe is a Python file with an optional META dict and a build(ctx) function that returns a
Blender object (or a list of them). See blender_asset_forge/skill/API.md for the full reference.
"""

from . import color, noise
from .color import linear, mix, shade, srgb, to_hex
from .human import Human, human
from .mesh import Mesh, Part, lathe_profile, material
from .reference import trace

__all__ = ['Mesh', 'Part', 'material', 'human', 'Human', 'color', 'noise', 'linear', 'mix', 'shade',
           'srgb', 'to_hex', 'trace', 'lathe_profile']

"""blender-forge modeling API, imported by recipes inside Blender: `import forge as f`.

A recipe is a Python file with an optional META dict and a build(ctx) function that returns a
Blender object (or a list of them). See skills/blender-forge/API.md for the full reference.
"""

from . import color, noise
from .color import linear, srgb, to_hex
from .mesh import Mesh, Part, material

__all__ = ['Mesh', 'Part', 'material', 'color', 'noise', 'linear', 'srgb', 'to_hex']

"""Deterministic 3D value noise (pure Python, integer hashing).

Not mathutils.noise: its output may change between Blender versions, and a recipe with a
seed must give the same model everywhere.
"""

import math

_M = 0xFFFFFFFF


def _hash(ix, iy, iz, seed):
    h = (ix * 374761393 + iy * 668265263 + iz * 2147483647 + seed * 144665) & _M
    h = ((h ^ (h >> 13)) * 1274126177) & _M
    h ^= h >> 16
    return h / _M


def _smooth(t):
    return t * t * (3 - 2 * t)


def value(x, y, z, seed=0):
    """Smooth value noise in 0..1, period 1 unit per cell."""
    ix, iy, iz = math.floor(x), math.floor(y), math.floor(z)
    fx, fy, fz = _smooth(x - ix), _smooth(y - iy), _smooth(z - iz)
    out = 0.0
    for dz in (0, 1):
        wz = fz if dz else 1 - fz
        for dy in (0, 1):
            wy = fy if dy else 1 - fy
            for dx in (0, 1):
                wx = fx if dx else 1 - fx
                out += wx * wy * wz * _hash(ix + dx, iy + dy, iz + dz, seed)
    return out


def fbm(x, y, z, seed=0, octaves=3, lacunarity=2.0, gain=0.5):
    """Fractal sum of value noise, normalized to 0..1."""
    amp, freq, total, norm = 1.0, 1.0, 0.0, 0.0
    for o in range(octaves):
        total += amp * value(x * freq, y * freq, z * freq, seed + o * 1013)
        norm += amp
        amp *= gain
        freq *= lacunarity
    return total / norm

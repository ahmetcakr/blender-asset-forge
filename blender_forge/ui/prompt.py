"""Instructions for the agent that turns a reference image into a recipe. Shared by both engines."""

import os

SKILL_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'skill')

TASK = """\
You are working inside blender-forge's web app. The user gave you a reference image (and maybe a
note) and watches the result in a 3D viewer. Your job: a game-ready 3D model of the object in the
image, as a blender-forge recipe.

How to work:
1. Study the reference. Name the object, estimate its real size in meters, list its main parts,
   colors and materials, and note its style. If the image shows several objects, model the main one.
   Measure the proportions in the picture's pixels (for example blade width : blade length,
   guard span : blade width, head : body height) and write them as a comment in the recipe; the
   model keeps them. A stylized or fantasy object keeps its stylized proportions: do not shrink
   a wide blade or a big head toward real-world averages.
   Note what shines: metal (steel, gold, bronze) gets material('metal') or 'polished', gems and
   lacquer 'shiny', light and magic 'glow'. Blades come from blade().
2. Write the complete recipe to recipe.py (import forge as f; META with name, budget and real
   size; build(ctx)). Use the forge API documented below.
3. Build it and render the preview sheet.
4. Look at the preview next to the reference. Check scale against the 1.8 m figure, the
   silhouette, the proportions, the colors, and any floating or intersecting parts.
5. Fix the recipe and rebuild until it is good, at most 5 builds in total. Spend those builds on the
   biggest differences first.
6. End with a short summary for the user, in the language of their note (English if there is no
   note): what you made, its size, its triangle count, and what differs from the reference and why.

Limits:
- Colors come from vertex colors. There are no textures, so a printed label or a fine pattern
  becomes simple color areas. Say so when it matters.
- Keep it low-poly and readable: 200 to 3000 triangles (characters up to 4000) unless the user
  asks otherwise.
- Units are meters, Z is up, the front faces -Y and the origin is at the bottom center.
- Never read or write files outside the current folder.
- In later turns the user asks for changes. Change the recipe, rebuild, check the preview, and
  answer briefly.
"""

CLI_TOOLS = """\
In this folder:
- reference image: {reference}
- recipe file to write: recipe.py
- build: ./forge build recipe.py -o model.glb --preview preview.png
- then read preview.png with the Read tool to look at it.
"""

API_TOOLS = """\
You have one tool, build_recipe. It takes the complete recipe source, builds it, and returns the
build report together with the preview sheet image. Send the whole file every time.
"""


def _skill_docs():
    parts = []
    for name in ('SKILL.md', 'API.md'):
        with open(os.path.join(SKILL_DIR, name), encoding='utf-8') as fh:
            text = fh.read()
        if text.startswith('---'):  # drop the skill front matter
            text = text.split('---', 2)[2]
        parts.append(text.strip())
    return '\n\n'.join(parts)


def system_prompt(engine, reference=None):
    tools = CLI_TOOLS.format(reference=reference or '(none)') if engine == 'claude-code' else API_TOOLS
    return f'{TASK}\n{tools}\n# blender-forge reference\n\n{_skill_docs()}'


SMALL_SIDE = 300


def first_message(description, size=None):
    """The user's first turn. size: the picture's (width, height) in pixels as uploaded."""
    text = 'Make a 3D model of the object in the reference image.'
    if size:
        w, h = size
        text += f'\n\nThe picture is {w} x {h} px.'
        if max(w, h) < SMALL_SIDE:
            text += (' That is small (an icon or thumbnail): follow its outline, proportions and '
                     'colors, and say in your summary which details you had to guess.')
    note = (description or '').strip()
    if note:
        text += f'\n\nUser note: {note}'
    return text

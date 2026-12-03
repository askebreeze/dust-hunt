"""Builds the Dust Hunt figures in Blender and renders them to sprites for the game.

Run (without opening the Blender window), from the repository root:
  blender -b -P tools/build_models.py

Output:
  src/dusthunt/assets/sprites/*.png   images the game uses (commit these)
  tools/dusthunt_models.blend         the models, to open and tweak in Blender (not committed)

All figures are built with radius 1 and rendered with the same camera crop (CANVAS units wide),
so the game can compute the scale: image width = CANVAS * figure radius in metres.
"""

import math
import os
from pathlib import Path

import bpy

TOOLS = Path(__file__).resolve().parent
SPRITES = TOOLS.parent / "src" / "dusthunt" / "assets" / "sprites"
SPRITES.mkdir(parents=True, exist_ok=True)
SIZE = 160          # image size in pixels
CANVAS = 2.8        # camera crop width in model units (radius 1 => the figure fills ~70 %)
ANGLES = 16         # number of directions for the dust bunny
ELEVATION = 18      # camera angle above the horizon (degrees) – roughly the robot's view

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
engines = {e.identifier for e in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items}
scene.render.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in engines else "BLENDER_EEVEE_NEXT"
scene.render.film_transparent = True
scene.render.resolution_x = scene.render.resolution_y = SIZE
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.view_settings.view_transform = "Standard"
scene.eevee.taa_render_samples = 32
scene.world = bpy.data.worlds.new("World")
scene.world.use_nodes = True
scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.05, 0.06, 0.09, 1)
scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.6


def material(name, color, rough=0.5, metal=0.0, emission=None, strength=0.0, sheen=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    if emission:
        b.inputs["Emission Color"].default_value = (*emission, 1)
        b.inputs["Emission Strength"].default_value = strength
    if sheen:
        b.inputs["Sheen Weight"].default_value = sheen
    return m


def smooth(obj):
    for p in obj.data.polygons:
        p.use_smooth = True


def sphere(name, radius, loc, mat, subdiv=4, parent=None, scale=(1, 1, 1)):
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=subdiv, radius=radius, location=loc)
    o = bpy.context.object
    o.name = name
    o.scale = scale
    o.data.materials.append(mat)
    smooth(o)
    if parent:
        o.parent = parent
    return o


def empty(name):
    bpy.ops.object.empty_add(location=(0, 0, 0))
    e = bpy.context.object
    e.name = name
    return e


def fluff(obj, strength, scale, seed_offset=0.0):
    tex = bpy.data.textures.new(obj.name + "_fluff", "CLOUDS")
    tex.noise_scale = scale
    tex.noise_depth = 2
    mod = obj.modifiers.new("Fluff", "DISPLACE")
    mod.texture = tex
    mod.strength = strength
    mod.mid_level = 0.5
    obj.location.x += seed_offset * 0  # placeholder for variation


# --- Lights and camera ----------------------------------------------------------
bpy.ops.object.light_add(type="SUN", location=(3, -4, 6))
sun = bpy.context.object
sun.data.energy = 2.0
sun.rotation_euler = (math.radians(50), 0, math.radians(35))
bpy.ops.object.light_add(type="AREA", location=(-3, -2, 2))
fill = bpy.context.object
fill.data.energy = 50
fill.data.size = 3
fill.rotation_euler = (math.radians(70), 0, math.radians(-60))
bpy.ops.object.light_add(type="AREA", location=(0, 4, 3))
rim = bpy.context.object
rim.data.energy = 110
rim.data.size = 2
rim.rotation_euler = (math.radians(-55), 0, 0)

bpy.ops.object.camera_add()
cam = bpy.context.object
cam.data.type = "ORTHO"
cam.data.ortho_scale = CANVAS
scene.camera = cam


def aim_camera(elevation_deg):
    e = math.radians(elevation_deg)
    d = 10
    cam.location = (0, -d * math.cos(e), d * math.sin(e))
    cam.rotation_euler = (math.radians(90) - e, 0, 0)


# --- Figures -------------------------------------------------------------------
figures = {}

# Dust: golden, shiny, slightly lumpy ball
dot = empty("Dust")
gold = material("Gold", (1.0, 0.72, 0.22), rough=0.25, metal=0.9, emission=(1.0, 0.6, 0.1), strength=0.15)
core = sphere("Dust_kropp", 1.0, (0, 0, 0), gold, subdiv=5, parent=dot)
fluff(core, 0.18, 0.35)
sparkle = material("Sparkle", (1, 1, 0.9), emission=(1, 0.95, 0.7), strength=6)
for i, (x, z) in enumerate(((0.55, 0.65), (-0.6, 0.4), (0.2, -0.75))):
    sphere(f"Sparkle{i}", 0.1, (x, -0.85, z), sparkle, subdiv=2, parent=dot)
figures["dot"] = dot

# Super Suction: glowing pink orb with a tilted ring
sup = empty("SuperSuction")
pink = material("PinkGlow", (1.0, 0.35, 0.75), rough=0.15, emission=(1.0, 0.3, 0.7), strength=0.8)
sphere("SuperSuction_klot", 0.8, (0, 0, 0), pink, subdiv=5, parent=sup)
bpy.ops.mesh.primitive_torus_add(major_radius=1.15, minor_radius=0.08, location=(0, 0, 0))
ring = bpy.context.object
ring.name = "SuperSuction_ring"
ring.rotation_euler = (math.radians(65), math.radians(20), 0)
ring.data.materials.append(material("Ring", (1, 0.85, 0.95), rough=0.1, emission=(1, 0.5, 0.85), strength=1.2))
smooth(ring)
ring.parent = sup
figures["super"] = sup

# Dust bunny: fluffy dust-ball monster – big eyes, open mouth with
# buck teeth, waving arms, big feet, striped sock, paper clip, crumbs and stray hairs.
import random
random.seed(7)
bunny = empty("DustBunny")


def fur_material():
    m = material("Fluff", (0.4, 0.4, 0.42), rough=0.95, sheen=1.0)
    nt = m.node_tree
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 28
    noise.inputs["Detail"].default_value = 8
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.6
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], nt.nodes["Principled BSDF"].inputs["Normal"])
    return m


fur = fur_material()
body = sphere("DustBunny_kropp", 0.9, (0, 0, 0.05), fur, subdiv=6, parent=bunny, scale=(1.05, 0.95, 0.95))
fluff(body, 0.32, 0.16)
for i in range(7):  # curly tufts around the edge
    a = i / 7 * math.tau
    t = sphere("Tuft", 0.28, (0.85 * math.cos(a), 0.1, 0.8 * math.sin(a) + 0.05), fur, subdiv=4, parent=bunny)
    fluff(t, 0.2, 0.1)

# eyes, iris, pupil, highlight and eyebrows
white = material("EyeWhite", (1, 1, 1), rough=0.12)
iris = material("Iris", (0.42, 0.22, 0.08), rough=0.2)
black = material("Pupil", (0.02, 0.02, 0.03), rough=0.1)
shine = material("Highlight", (1, 1, 1), emission=(1, 1, 1), strength=4)
for sx in (-1, 1):
    sphere("Eye", 0.27, (sx * 0.27, -0.72, 0.32), white, subdiv=4, parent=bunny, scale=(1, 0.7, 1.15))
    sphere("Iris", 0.12, (sx * 0.22, -0.9, 0.27), iris, subdiv=3, parent=bunny, scale=(1, 0.35, 1))
    sphere("Pupil", 0.065, (sx * 0.22, -0.94, 0.27), black, subdiv=3, parent=bunny, scale=(1, 0.4, 1))
    sphere("Highlight", 0.022, (sx * 0.19 + 0.0, -0.965, 0.31), shine, subdiv=2, parent=bunny)
    brow = sphere("Eyebrow", 0.2, (sx * 0.3, -0.78, 0.68), fur, subdiv=3, parent=bunny, scale=(1.1, 0.35, 0.3))
    brow.rotation_euler = (0, sx * math.radians(-12), 0)

# mouth with buck teeth and tongue
mouth = material("Mouth", (0.25, 0.04, 0.05), rough=0.6)
sphere("Mouth", 0.4, (0, -0.74, -0.2), mouth, subdiv=4, parent=bunny, scale=(1.05, 0.45, 0.7))
sphere("Tongue", 0.22, (0, -0.88, -0.36), material("Tongue", (0.9, 0.42, 0.45), rough=0.45), subdiv=4,
       parent=bunny, scale=(1.1, 0.5, 0.6))
teeth = material("Teeth", (0.98, 0.96, 0.9), rough=0.25)
for sx in (-1, 1):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(sx * 0.065, -0.92, -0.04))
    t = bpy.context.object
    t.scale = (0.11, 0.04, 0.13)
    t.data.materials.append(teeth)
    t.parent = bunny

# arms with hands and fingers (waving)
for sx in (-1, 1):
    arm = sphere("Arm", 0.14, (sx * 1.1, -0.15, 0.05), fur, subdiv=3, parent=bunny, scale=(2.6, 1, 1))
    arm.rotation_euler = (0, sx * math.radians(-30), 0)
    fluff(arm, 0.08, 0.08)
    hx, hz = sx * 1.42, 0.3
    sphere("Hand", 0.16, (hx, -0.18, hz), fur, subdiv=3, parent=bunny)
    for k, ang in enumerate((-40, 0, 40, 80)):
        a = math.radians(90 + sx * ang)
        sphere("Finger", 0.075, (hx + math.cos(a) * 0.17 * sx, -0.18, hz + math.sin(a) * 0.17), fur, subdiv=2,
               parent=bunny)

# legs and big feet
feet = []
for sx in (-1, 1):
    sphere("Leg", 0.15, (sx * 0.33, -0.05, -0.9), fur, subdiv=3, parent=bunny, scale=(1, 1, 1.6))
    feet.append(sphere("Foot", 0.24, (sx * 0.38, -0.22, -1.12), fur, subdiv=4, parent=bunny, scale=(1.25, 1.5, 0.6)))

# striped sock on the head
sock = material("Sock", (0.92, 0.9, 0.86), rough=0.9, sheen=0.6)
nt = sock.node_tree
wave = nt.nodes.new("ShaderNodeTexWave")
wave.wave_type = "BANDS"
wave.bands_direction = "X"
wave.inputs["Scale"].default_value = 2.2
ramp = nt.nodes.new("ShaderNodeValToRGB")
ramp.color_ramp.interpolation = "CONSTANT"
ramp.color_ramp.elements[0].color = (0.92, 0.9, 0.86, 1)
ramp.color_ramp.elements[1].position = 0.75
ramp.color_ramp.elements[1].color = (0.75, 0.05, 0.08, 1)
coord = nt.nodes.new("ShaderNodeTexCoord")
nt.links.new(coord.outputs["Object"], wave.inputs["Vector"])
nt.links.new(wave.outputs["Fac"], ramp.inputs["Fac"])
nt.links.new(ramp.outputs["Color"], nt.nodes["Principled BSDF"].inputs["Base Color"])
bpy.ops.mesh.primitive_cylinder_add(radius=0.3, depth=0.9, vertices=48, location=(-0.62, -0.05, 0.7))
leg = bpy.context.object
leg.rotation_euler = (0, math.radians(62), 0)
leg.scale = (1, 0.8, 1)
leg.data.materials.append(sock)
smooth(leg)
leg.parent = bunny
sphere("SockToe", 0.3, (-1.05, -0.05, 0.47), sock, subdiv=4, parent=bunny, scale=(1.1, 0.8, 0.9))

# paper clip, crumbs and stray hairs
metal = material("PaperClip", (0.8, 0.82, 0.85), rough=0.15, metal=1.0)
for r, z in ((0.13, 0.0), (0.085, 0.03)):
    bpy.ops.mesh.primitive_torus_add(major_radius=r, minor_radius=0.014, location=(-0.55, -0.86, -0.02 + z))
    clip = bpy.context.object
    clip.rotation_euler = (math.radians(90), math.radians(-20), 0)
    clip.scale = (0.55, 1.9, 1)
    clip.data.materials.append(metal)
    clip.parent = bunny
crumb = material("Crumb", (0.78, 0.55, 0.22), rough=0.8)
for x, y, z in ((-0.35, -0.9, -0.25), (0.75, -0.55, 0.25), (-0.7, -0.6, -0.55), (0.4, -0.2, 0.95)):
    c = sphere("Crumb", 0.07, (x, y, z), crumb, subdiv=1, parent=bunny,
               scale=(random.uniform(0.8, 1.4), random.uniform(0.6, 1.0), random.uniform(0.7, 1.2)))
hairmat = material("Hair", (0.72, 0.62, 0.48), rough=0.5)
for i in range(10):
    cu = bpy.data.curves.new(f"Hair{i}", "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = 0.008
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(2)
    a0 = random.uniform(0, math.tau)
    for k, bp in enumerate(sp.bezier_points):
        r = 0.85 + k * 0.28
        a = a0 + k * random.uniform(0.3, 0.6)
        bp.co = (r * math.cos(a), random.uniform(-0.5, 0.2), r * math.sin(a))
        bp.handle_left_type = bp.handle_right_type = "AUTO"
    ob = bpy.data.objects.new(f"Hair{i}", cu)
    bpy.context.collection.objects.link(ob)
    ob.data.materials.append(hairmat)
    ob.parent = bunny
bunny.scale = (0.78, 0.78, 0.78)  # the arms must fit in the image
figures["bunny"] = bunny


# The robot seen from above (for the map)
robot = empty("Robot")
white_plastic = material("WhitePlastic", (0.92, 0.92, 0.94), rough=0.35)
bpy.ops.mesh.primitive_cylinder_add(radius=1.0, depth=0.5, vertices=96, location=(0, 0, 0))
shell = bpy.context.object
shell.data.materials.append(white_plastic)
smooth(shell)
shell.parent = robot
bpy.ops.mesh.primitive_cylinder_add(radius=0.28, depth=0.2, vertices=64, location=(0, 0.15, 0.32))
lidar = bpy.context.object
lidar.data.materials.append(material("Lidar", (0.45, 0.47, 0.52), rough=0.4))
lidar.parent = robot
bpy.ops.mesh.primitive_cube_add(size=1, location=(0, -0.95, 0.05))
bumper = bpy.context.object
bumper.scale = (1.2, 0.16, 0.42)
bumper.data.materials.append(material("Bumper", (0.12, 0.13, 0.16), rough=0.6))
bumper.parent = robot
bpy.ops.mesh.primitive_cylinder_add(radius=0.07, depth=0.05, location=(0.45, -0.45, 0.27))
led = bpy.context.object
led.data.materials.append(material("Led", (0.2, 1, 0.5), emission=(0.2, 1, 0.5), strength=8))
led.parent = robot
figures["robot"] = robot


def only(name):
    for k, f in figures.items():
        hide = k != name
        for o in [f] + list(f.children_recursive):
            o.hide_render = hide


def render(path):
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


# --- Rendering -----------------------------------------------------------------
aim_camera(ELEVATION)

only("dot")
for i in range(8):
    dot.rotation_euler = (0, 0, i / 8 * math.tau)
    render(SPRITES / f"dot_{i}.png")

only("super")
for i in range(8):
    sup.rotation_euler = (0, 0, i / 8 * math.tau)
    render(SPRITES / f"super_{i}.png")

only("bunny")
variants = {
    "normal": (0.4, 0.4, 0.42),
    "scared": (0.2, 0.38, 0.85),
    "flash": (0.97, 0.97, 1.0),
}
pupil_normal = black.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value[:]
for variant, color in variants.items():
    fur.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*color, 1)
    for a in range(ANGLES):
        # angle 0 = the dust bunny looks straight at the camera
        bunny.rotation_euler = (0, 0, a / ANGLES * math.tau)
        for frame in range(2):
            for k, f in enumerate(feet):
                f.location.z = -0.85 + (0.12 if (k + frame) % 2 else 0.0)
            bunny.location.z = 0.05 * frame
            render(SPRITES / f"bunny_{variant}_{a:02d}_{frame}.png")
fur.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*variants["normal"], 1)

only("robot")
aim_camera(89.9)          # straight from above; the front points down in the image (-y)
robot.rotation_euler = (0, 0, 0)
render(SPRITES / "robot_top.png")

only("bunny")
render(SPRITES / "bunny_top.png")
only("dot")
render(SPRITES / "dot_top.png")
only("super")
render(SPRITES / "super_top.png")

bpy.ops.wm.save_as_mainfile(filepath=str(TOOLS / "dusthunt_models.blend"))
print("DONE:", len(os.listdir(SPRITES)), "images in", SPRITES)

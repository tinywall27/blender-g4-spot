import math

import bpy as b

b.ops.wm.read_factory_settings(use_empty=True)
s = b.context.scene
s.world = b.data.worlds.new("Midnight")
s.world.color = (0.009, 0.018, 0.045)


def paint(rgb, metal=0.35):
    obj = b.context.object
    mat = b.data.materials.new("Enamel")
    mat.use_nodes = True
    p = mat.node_tree.nodes.get("Principled BSDF").inputs
    p["Base Color"].default_value = (*rgb, 1)
    p["Metallic"].default_value = metal
    p["Roughness"].default_value = 0.26
    obj.data.materials.append(mat)
    b.ops.object.shade_smooth()
    return obj


b.ops.object.empty_add()
root = b.context.object
for i, c in enumerate([(0.03, 0.64, 0.77), (1, 0.34, 0.07), (0.1, 0.32, 0.95)]):
    b.ops.mesh.primitive_torus_add(
        major_radius=1.25 + i * 0.38,
        minor_radius=0.07,
        major_segments=128,
        minor_segments=24,
    )
    ring = paint(c)
    ring.parent = root
    ring.rotation_euler = (0.45 + i * 0.64, 0.25, i * 0.84)
    b.ops.mesh.primitive_uv_sphere_add(radius=0.16, location=(1.25 + i * 0.38, 0, 0))
    paint(c).parent = ring
b.ops.mesh.primitive_uv_sphere_add(radius=0.68, segments=64, ring_count=32)
paint((1, 0.5, 0.12), 0.65)
for f in range(1, 302):
    a = (f - 1) * math.tau / 300
    root.rotation_euler = (0.4 * math.sin(2 * a), a, 2 * a)
    root.keyframe_insert(data_path="rotation_euler", frame=f)


def aim(o):
    o.rotation_euler = (-o.location).to_track_quat("-Z", "Y").to_euler()


for xyz, color in [
    ((-4, -4, 5), (1, 0.85, 0.68)),
    ((3, 2, 2), (0.3, 0.7, 1)),
    ((2, -4, -3), (0.6, 0.74, 1)),
]:
    b.ops.object.light_add(type="AREA", location=xyz)
    o = b.context.object
    o.data.energy = 650
    o.data.color = color
    o.data.size = 4
    aim(o)
b.ops.object.camera_add(location=(0, -12, 3))
s.camera = b.context.object
aim(s.camera)
s.render.engine = "CYCLES"
s.cycles.samples = 4
s.cycles.max_bounces = 2
s.cycles.use_denoising = True
s.frame_end = 300
s.render.resolution_x = 1920
s.render.resolution_y = 1080
s.render.resolution_percentage = 100
s.render.fps = 30

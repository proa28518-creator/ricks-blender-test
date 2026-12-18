# -*- coding: utf-8 -*-
"""Rick's Clips performance template for Blender 4.x (headless or GUI).

Builds: 1080x1920 / 30fps scene, ink-outlined stick characters with SNAP-SWAP
faces, five reusable set kits, an 8-move camera library, and render settings
matching the measured source (EEVEE, motion blur, DOF rack-focus).

Run:
  blender -b --python blender_template.py -- --name my_short \
      --characters kid,brainiac,alarm

Then open out/<name>.blend, tweak CHARACTERS colours/outfits, pose the
limb empties, and render. Face pages are switched with stepped visibility
keyframes (no interpolation = the snap look). Characters face +Y.
"""
import bpy, math, sys, os
from mathutils import Vector, Matrix

# ---------------------------------------------------------------- config
CHARACTERS = {  # <-- edit these to become YOUR characters
    "kid":      {"skin": "#FFF6EA", "hair": "#2E2226", "torso": "#E8B33C", "hat": "cap",   "hat_color": "#C0392B"},
    "scientist":{"skin": "#FFF2DF", "hair": "#1E222B", "torso": "#F2F2F0", "hat": "none",  "glasses": True},
    "brainiac": {"kind": "object", "object_color": "#F2A7C3", "torso": None},   # brain character
    "alarm":    {"kind": "object", "object_color": "#E04A33", "torso": None},   # panic alarm character
}
FACE_POSES = ["normal", "shocked", "scared", "grin", "think", "angry"]
FPS, W, H = 30, 1080, 1920


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i+2], 16) / 255.0 for i in (0, 2, 4)) + (1.0,)


# ---------------------------------------------------------------- scene
def clear_scene():
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for block in (bpy.data.meshes, bpy.data.cameras, bpy.data.lights, bpy.data.materials):
        for item in list(block):
            if item.users == 0:
                block.remove(item)


def setup_scene():
    sc = bpy.context.scene
    try:
        sc.render.engine = "BLENDER_EEVEE_NEXT"
    except Exception:
        sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x, sc.render.resolution_y = W, H
    sc.render.resolution_percentage = 100
    sc.render.fps = FPS
    sc.render.use_motion_blur = True
    # MotionBlurSettings location differs across versions (scene.motion_blur on 3.x,
    # render/eevee props on 4.x) — set whichever exists, never crash the build.
    for mb_owner in (getattr(sc, "motion_blur", None), getattr(sc.render, "motion_blur", None),
                     getattr(sc, "eevee", None)):
        if mb_owner is None:
            continue
        for prop, val in (("shutter", 0.5), ("steps", 2), ("motion_blur_steps", 2)):
            if hasattr(mb_owner, prop):
                try: setattr(mb_owner, prop, val)
                except Exception: pass
    sc.render.film_transparent = False
    try:
        sc.eevee.use_soft_shadows = True
    except Exception:
        pass
    try:
        sc.eevee.taa_render_samples = 64
    except Exception:
        pass
    world = bpy.data.worlds.new("World") if not bpy.data.worlds else bpy.data.worlds[0]
    sc.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs[0].default_value = hex_rgb("#7EC8F7")   # bright sky blue like the source
    bg.inputs[1].default_value = 0.7
    sc.frame_start, sc.frame_end = 1, 40 * FPS
    return sc


def collection(name):
    c = bpy.data.collections.new(name)
    bpy.context.scene.collection.children.link(c)
    return c


# ---------------------------------------------------------------- materials & outline
def make_mat(name, hex_color, rough=0.9):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Base Color"].default_value = hex_rgb(hex_color)
    bsdf.inputs["Roughness"].default_value = rough
    return m


INK = None
def ink_mat():
    global INK
    if INK is None:
        INK = bpy.data.materials.new("InkOutline")
        INK.use_nodes = True
        INK.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.02, 0.02, 0.02, 1)
        INK.use_backface_culling = True
    return INK


def add_outline(obj, thickness=0.018):
    """Inverted-hull ink outline: solidify outward with flipped normals, ink material slot."""
    if obj.type != "MESH":
        return
    obj.data.materials.append(ink_mat())
    mod = obj.modifiers.new("InkOutline", "SOLIDIFY")
    mod.thickness = thickness
    mod.offset = 1.0
    mod.use_flip_normals = True
    mod.material_offset = len(obj.data.materials) - 1
    mod.use_rim = False


# ---------------------------------------------------------------- faces (pixel-drawn pages)
def _set_px(px, w, h, x, y, col):
    x, y = int(x), int(y)
    if 0 <= x < w and 0 <= y < h:
        i = (y * w + x) * 4
        px[i:i+4] = col


def _ellipse(px, w, h, cx, cy, rx, ry, col):
    for y in range(int(cy - ry), int(cy + ry) + 1):
        for x in range(int(cx - rx), int(cx + rx) + 1):
            if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0:
                _set_px(px, w, h, x, y, col)


def _thick_line(px, w, h, p1, p2, width, col):
    steps = int(max(abs(p2[0] - p1[0]), abs(p2[1] - p1[1]))) + 1
    for i in range(steps + 1):
        t = i / max(steps, 1)
        _ellipse(px, w, h, p1[0] + (p2[0] - p1[0]) * t, p1[1] + (p2[1] - p1[1]) * t, width, width, col)


WHITE, BLACK = (1, 1, 1, 1), (0.05, 0.05, 0.05, 1)


def make_face_image(pose, size=256):
    img = bpy.data.images.new(f"Face_{pose}", size, size, alpha=True)
    px = [0.0] * (size * size * 4)
    # eyes: (cx, cy, rx, ry, pupil_r)
    eyes = {
        "normal":  [(82, 148, 20, 24, 8), (174, 148, 20, 24, 8)],
        "shocked": [(80, 150, 26, 30, 9), (176, 150, 26, 30, 9)],
        "scared":  [(80, 150, 24, 30, 7), (176, 150, 24, 30, 7)],
        "grin":    [(82, 150, 18, 10, 0), (174, 150, 18, 10, 0)],      # happy closed arcs -> dots omitted
        "think":   [(84, 146, 20, 24, 8), (172, 150, 20, 10, 0)],
        "angry":   [(82, 144, 20, 24, 8), (174, 144, 20, 24, 8)],
    }[pose]
    for cx, cy, rx, ry, pr in eyes:
        _ellipse(px, size, size, cx, cy, rx + 5, ry + 5, BLACK)
        _ellipse(px, size, size, cx, cy, rx, ry, WHITE)
        if pr:
            _ellipse(px, size, size, cx, cy, pr, pr, BLACK)
    if pose == "grin":  # closed happy eyes = thick downward arcs
        for cx in (82, 174):
            for a in range(0, 19):
                t = a / 18.0
                _ellipse(px, size, size, cx - 18 + 36 * t, 158 - 10 * math.sin(t * math.pi), 3.5, 3.5, BLACK)
    # brows
    if pose in ("scared", "shocked"):
        _thick_line(px, size, size, (60, 196), (104, 206), 4, BLACK)
        _thick_line(px, size, size, (152, 206), (196, 196), 4, BLACK)
    elif pose == "angry":
        _thick_line(px, size, size, (58, 202), (106, 188), 5, BLACK)
        _thick_line(px, size, size, (198, 202), (150, 188), 5, BLACK)
    elif pose == "think":
        _thick_line(px, size, size, (60, 192), (104, 196), 4, BLACK)
    # mouths
    if pose == "normal":
        _thick_line(px, size, size, (112, 78), (144, 78), 5, BLACK)
    elif pose in ("shocked", "scared"):
        _ellipse(px, size, size, 128, 70, 17, 12, BLACK)
        _ellipse(px, size, size, 128, 66, 12, 7, WHITE)
        for dx in (-6, 0, 6):
            _thick_line(px, size, size, (128 + dx, 60), (128 + dx, 74), 2, BLACK)
    elif pose == "grin":
        _ellipse(px, size, size, 128, 66, 34, 20, BLACK)
        _ellipse(px, size, size, 128, 70, 29, 15, WHITE)
        for dx in (-18, -6, 6, 18):
            _thick_line(px, size, size, (128 + dx, 56), (128 + dx, 84), 2.5, BLACK)
    elif pose == "think":
        _thick_line(px, size, size, (118, 74), (140, 78), 5, BLACK)
    elif pose == "angry":
        _thick_line(px, size, size, (108, 72), (148, 72), 5, BLACK)
    img.pixels = px
    img.pack()
    return img


def face_material(img):
    m = bpy.data.materials.new(f"FaceMat_{img.name}")
    m.use_nodes = True
    tex = m.node_tree.nodes.new("ShaderNodeTexImage")
    tex.image = img
    m.node_tree.links.new(tex.outputs["Color"], m.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    m.node_tree.links.new(tex.outputs["Alpha"], m.node_tree.nodes["Principled BSDF"].inputs["Alpha"])
    m.blend_method = "CLIP"
    m.use_backface_culling = False
    return m


def face_plane(name, size, pose, col):
    w = h = size / 2.0
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata([(-w, 0, -h), (w, 0, -h), (w, 0, h), (-w, 0, h)], [], [(0, 1, 2, 3)])
    uv = mesh.uv_layers.new(name="UVMap")
    for loop, co in zip(uv.data, [(0, 0), (1, 0), (1, 1), (0, 1)]):
        loop.uv = co
    obj = bpy.data.objects.new(name, mesh)
    col.objects.link(obj)
    obj.data.materials.append(face_material(make_face_image(pose)))
    return obj


# ---------------------------------------------------------------- parenting helpers
def set_parent(child, parent):
    # Plain parenting: child.location/rotation are LOCAL offsets from now on.
    # All builder coordinates below are written as local-to-parent values.
    child.parent = parent
    child.matrix_parent_inverse = Matrix.Identity(4)


def empty(name, loc, col, parent=None):
    o = bpy.data.objects.new(name, None)
    o.empty_display_size = 0.08
    o.location = loc
    col.objects.link(o)
    if parent:
        set_parent(o, parent)
    return o


def sphere(name, radius, loc, mat_, col, scale=(1, 1, 1), parent=None, outline=True):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=radius, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.scale = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if mat_: o.data.materials.append(mat_)
    if outline: add_outline(o)
    for c in list(o.users_collection): c.objects.unlink(o)
    col.objects.link(o)
    if parent: set_parent(o, parent)
    return o


def limb_segment(name, length, radius, col, parent_joint):
    """Cylinder hanging DOWN from its joint (geometry offset -Z), parented to joint empty.
    Object origin sits AT the joint; geometry extends -Z by `length`."""
    bpy.ops.mesh.primitive_cylinder_add(radius=radius, depth=length, location=(0, 0, 0))
    o = bpy.context.active_object
    o.name = name
    o.data.transform(Matrix.Translation((0, 0, -length / 2)))
    o.data.materials.append(make_mat(name + "Mat", "#1A1512"))
    for c in list(o.users_collection): c.objects.unlink(o)
    col.objects.link(o)
    set_parent(o, parent_joint)
    return o


# ---------------------------------------------------------------- character builder
def build_character(name, spec, loc=(0, 0, 0)):
    col = collection(f"CHAR_{name}")
    root = empty(name, loc, col)
    skin = make_mat(f"{name}_skin", spec.get("skin", "#FFF6EA"))
    is_object = spec.get("kind") == "object"

    if is_object:
        obj_mat = make_mat(f"{name}_obj", spec.get("object_color", "#F2A7C3"))
        head = sphere(f"{name}_head", 0.42, (0, 0, 1.5), obj_mat, col, scale=(1.05, 0.8, 0.85), parent=root)
        head_z, head_r = 1.5, 0.42
    else:
        head = sphere(f"{name}_head", 0.40, (0, 0, 1.52), skin, col, scale=(1.0, 0.78, 1.05), parent=root)
        head_z, head_r = 1.52, 0.40
        hat = spec.get("hat", "none")
        if hat != "none":
            sphere(f"{name}_hair", head_r * 1.04, (0, -0.02, head_z + 0.17),
                   make_mat(f"{name}_hat", spec.get("hat_color", spec.get("hair", "#222"))),
                   col, scale=(1.02, 0.82, 0.48), parent=root, outline=False)
        elif spec.get("hair"):
            sphere(f"{name}_hair", head_r * 1.03, (0, -0.035, head_z + 0.16),
                   make_mat(f"{name}_hair", spec["hair"]), col, scale=(1.02, 0.82, 0.46), parent=root, outline=False)

    # face pages (only first pose visible; switch with stepped keyframes)
    faces = {}
    for pose in FACE_POSES:
        if is_object and pose not in ("normal", "shocked", "grin"):
            faces[pose] = None
            continue
        fp = face_plane(f"{name}_face_{pose}", 0.50, pose, col)
        fp.location = (0, head_r * 0.90, head_z - 0.02)
        set_parent(fp, root)
        faces[pose] = fp

    # torso capsule
    if spec.get("torso"):
        sphere(f"{name}_torso", 0.34, (0, 0, 0.92), make_mat(f"{name}_torso", spec["torso"]),
               col, scale=(0.95, 0.68, 1.35), parent=root)

    # stick limbs on joint empties (pose by rotating these)
    joints = {}
    for side, sx in (("L", -1), ("R", 1)):
        sh = empty(f"{name}_Shoulder{side}", (sx * 0.30, 0, 1.12), col, parent=root)
        limb_segment(f"{name}_UpperArm{side}", 0.34, 0.028, col, sh)
        el = empty(f"{name}_Elbow{side}", (0, 0, -0.34), col, parent=sh)
        limb_segment(f"{name}_ForeArm{side}", 0.32, 0.024, col, el)
        sphere(f"{name}_Hand{side}", 0.045, (0, 0, -0.32), skin, col, parent=el, outline=True)

        hip = empty(f"{name}_Hip{side}", (sx * 0.16, 0, 0.62), col, parent=root)
        limb_segment(f"{name}_Thigh{side}", 0.30, 0.030, col, hip)
        kn = empty(f"{name}_Knee{side}", (0, 0, -0.30), col, parent=hip)
        limb_segment(f"{name}_Shin{side}", 0.30, 0.026, col, kn)
        joints[f"Shoulder{side}"] = sh; joints[f"Elbow{side}"] = el
        joints[f"Hip{side}"] = hip; joints[f"Knee{side}"] = kn

    # ground contact shadow blob (cheap, always under character)
    bpy.ops.mesh.primitive_circle_add(radius=0.34, location=(0, 0, 0.015))
    sh_obj = bpy.context.active_object
    sh_obj.name = f"{name}_contact_shadow"
    m = bpy.data.materials.new(f"{name}_shadow")
    m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0, 0, 0, 1)
    m.node_tree.nodes["Principled BSDF"].inputs["Alpha"].default_value = 0.25
    m.blend_method = "BLEND"
    sh_obj.data.materials.append(m)
    for c in list(sh_obj.users_collection): c.objects.unlink(sh_obj)
    col.objects.link(sh_obj)
    set_parent(sh_obj, root)
    return {"root": root, "faces": faces, "joints": joints, "head": head}


def set_face(char, pose, frame):
    """SNAP face swap: stepped visibility keyframes on every face page."""
    for p, obj in char["faces"].items():
        if obj is None: continue
        visible = (p == pose)
        obj.hide_render = not visible
        obj.keyframe_insert("hide_render", frame=frame)
        obj.hide_viewport = not visible
    for obj in char["faces"].values():
        if obj and obj.animation_data and obj.animation_data.action:
            try:
                for fc in obj.animation_data.action.fcurves:
                    for kp in fc.keyframe_points:
                        kp.interpolation = "CONSTANT"
            except Exception:
                pass


# ---------------------------------------------------------------- set kits (simple, reusable)
def box(name, loc, scale, hex_color, col, outline_thin=True):
    bpy.ops.mesh.primitive_cube_add(location=loc)
    o = bpy.context.active_object
    o.name = name
    o.scale = scale
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    o.data.materials.append(make_mat(name + "Mat", hex_color))
    if outline_thin: add_outline(o, 0.01)
    for c in list(o.users_collection): c.objects.unlink(o)
    col.objects.link(o)
    return o


def make_tower(col, height=9.0):
    mat_ = make_mat("TowerOrange", "#F08A1D")
    for i, (x, y) in enumerate([(0, 0), (1.4, 0), (0, 1.4), (1.4, 1.4)]):
        bpy.ops.mesh.primitive_cylinder_add(radius=0.09, depth=height, location=(x - 0.7, y - 0.7, height / 2))
        o = bpy.context.active_object; o.name = f"TowerLeg{i}"; o.data.materials.append(mat_)
        for c in list(o.users_collection): c.objects.unlink(o)
        col.objects.link(o)
    box("TowerSign", (0, -0.85, height * 0.72), (0.55, 0.06, 2.2), "#1D3A8A", col)
    box("TowerNet", (0, 0, 0.14), (1.25, 1.25, 0.035), "#8A4A2B", col)


def make_desk_set(col):
    box("DeskTop", (0, 0, 0.78), (1.6, 0.9, 0.06), "#C98A4B", col)
    box("DeskPaper", (-0.5, 0.1, 0.86), (0.55, 0.4, 0.015), "#FFFFFF", col, outline_thin=False)
    box("DeskBody", (0, 0, 0.85), (0.5, 0.38, 0.28), "#F2A7C3", col)  # brain prop placeholder
    bpy.ops.mesh.primitive_cone_add(radius1=0.22, radius2=0.05, depth=0.3, location=(0.9, -0.3, 1.3))
    lamp = bpy.context.active_object; lamp.name = "DeskLamp"
    lamp.data.materials.append(make_mat("LampGreen", "#7ED3A7"))
    for c in list(lamp.users_collection): c.objects.unlink(lamp)
    col.objects.link(lamp)


def make_blueprint_board(col):
    box("Blueprint", (0, 0, 2.0), (2.4, 0.06, 1.5), "#21549E", col)
    bpy.ops.object.text_add(location=(0, -0.12, 2.9))
    t = bpy.context.active_object; t.name = "BlueprintTitle"; t.data.body = "HYPOTHESIS"
    t.data.size = 0.35; t.rotation_euler = (math.radians(90), 0, 0)
    t.data.materials.append(make_mat("ChalkWhite", "#FFFFFF"))
    for c in list(t.users_collection): c.objects.unlink(t)
    col.objects.link(t)


def make_dark_room(col):
    box("DarkWall", (0, 1.2, 2.2), (4.0, 0.1, 2.6), "#3B2F45", col, outline_thin=False)
    box("NumberWall", (0, 1.05, 2.4), (2.0, 0.08, 0.55), "#7A1F1F", col)


def make_tabletop_set(col):
    box("TableTop", (0, 0, 0.8), (2.6, 1.6, 0.07), "#D9A45B", col)
    box("ToyCarRed", (-0.6, 0, 0.95), (0.45, 0.22, 0.14), "#D93A2B", col)
    box("ToyCarBlue", (0.6, 0.1, 0.95), (0.45, 0.22, 0.14), "#2B6CD9", col)


# ---------------------------------------------------------------- lights & camera
def add_lights():
    bpy.ops.object.light_add(type="SUN", location=(4, -3, 8))
    sun = bpy.context.active_object; sun.name = "Sun"; sun.data.energy = 4.0
    sun.rotation_euler = (math.radians(55), 0, math.radians(35))
    bpy.ops.object.light_add(type="AREA", location=(0, -4, 3.5))
    fill = bpy.context.active_object; fill.name = "Fill"; fill.data.energy = 350
    fill.rotation_euler = (math.radians(70), 0, 0)


def make_camera():
    cam_data = bpy.data.cameras.new("Camera")
    cam = bpy.data.objects.new("Camera", cam_data)
    collection("CAMERA").objects.link(cam)
    bpy.context.scene.camera = cam
    cam_data.lens = 28
    cam_data.clip_end = 100
    cam.location = (0, -4.2, 1.6)
    cam.rotation_euler = (math.radians(88), 0, 0)
    return cam


_LAST_EULER = {}


def _look_euler(obj_name, loc, target, roll_deg=0):
    from mathutils import Quaternion
    direction = Vector(target) - Vector(loc)
    quat = direction.to_track_quat("-Z", "Y")
    if roll_deg:
        quat = quat @ Quaternion(Vector((0, 0, -1)), math.radians(roll_deg))
    e = quat.to_euler()
    prev = _LAST_EULER.get(obj_name)
    out = []
    for i in range(3):
        v = e[i]
        if prev is not None:
            while v - prev[i] > math.pi: v -= 2 * math.pi
            while v - prev[i] < -math.pi: v += 2 * math.pi
        out.append(v)
    _LAST_EULER[obj_name] = tuple(out)
    return tuple(out)


def key_look(cam, frame, loc, target, roll_deg=0):
    cam.location = loc
    cam.rotation_euler = _look_euler(cam.name, loc, target, roll_deg)
    cam.keyframe_insert("location", frame=frame)
    cam.keyframe_insert("rotation_euler", frame=frame)


def move_orbit_fall(cam, center, f0, f1, radius=2.8, z_top=4.6, z_bot=1.7, roll_deg=55):
    """Move 1: orbit + Dutch roll while the character falls (0-7.4s in source).
    Characters face +Y, so the camera starts on the +Y side. Keys every 0.5s."""
    steps = max(2, (f1 - f0) // (FPS // 2))
    for i in range(steps + 1):
        t = i / steps
        f = int(f0 + t * (f1 - f0))
        a = math.radians(-50 + 120 * t)
        loc = (center.x + radius * math.sin(a), center.y + radius * math.cos(a),
               z_top + (z_bot - z_top) * t)
        tgt = (center.x, center.y, 2.1 - 0.9 * t)
        key_look(cam, f, loc, tgt, roll_deg=roll_deg * t)


def move_whip_zoom_eye(cam, eye_world, f0, f1):
    """Move 2: insane push into the eye at the transition (MAD spike target)."""
    eye = Vector(eye_world)
    key_look(cam, f0, (eye.x - 1.2, eye.y + 2.4, eye.z + 0.5), eye)
    cam.data.lens = 28; cam.data.keyframe_insert("lens", frame=f0)
    key_look(cam, f1, (eye.x, eye.y + 0.85, eye.z), eye)
    cam.data.lens = 60; cam.data.keyframe_insert("lens", frame=f1)


def move_push_portal(cam, f0, f1, start, mid, end, target):
    """Move 3/4: push toward a goal (window/device), ready to pass through it."""
    key_look(cam, f0, start, target)
    key_look(cam, (f0 + f1) // 2, mid, target, roll_deg=4)
    key_look(cam, f1, end, target)


def move_dolly_rack_focus(cam, f0, f1, cam_end_loc, target, focus_far, focus_near, fstop_open=2.8):
    """Move 6: dolly-in with rack focus on the prop (device close-up)."""
    cam.data.dof.use_dof = True
    cam.data.dof.focus_distance = focus_far
    cam.data.dof.keyframe_insert("focus_distance", frame=f0)
    cam.data.dof.aperture_fstop = 5.6
    cam.data.dof.keyframe_insert("aperture_fstop", frame=f0)
    key_look(cam, f1, cam_end_loc, target)
    cam.data.dof.focus_distance = focus_near
    cam.data.dof.keyframe_insert("focus_distance", frame=f1)
    cam.data.dof.aperture_fstop = fstop_open
    cam.data.dof.keyframe_insert("aperture_fstop", frame=f1)


def move_lockoff_drift(cam, f0, f1, loc, target, drift=(0.35, -0.15, 0.05), lens=28):
    """Move 8: near-lockoff that NEVER fully stops (visible slow drift)."""
    cam.data.lens = lens; cam.data.keyframe_insert("lens", frame=f0)
    key_look(cam, f0, loc, target)
    key_look(cam, f1, (loc[0] + drift[0], loc[1] + drift[1], loc[2] + drift[2]), target, roll_deg=2)


def move_loop_pullback(cam, f0, f1, end_loc, target, end_lens=24):
    """Closing move: pull back to the opening angle for a loop ending."""
    key_look(cam, f1, end_loc, target)
    cam.data.lens = end_lens; cam.data.keyframe_insert("lens", frame=f1)


# ---------------------------------------------------------------- main
def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="my_short")
    ap.add_argument("--characters", default="kid,scientist,brainiac,alarm")
    ap.add_argument("--outdir", default="out")
    ap.add_argument("--render-frame", type=int, default=0, help="if >0, render this single frame to PNG")
    ap.add_argument("--end-frame", type=int, default=0, help="if >0, set timeline end (e.g. 300 = 10s test)")
    ap.add_argument("--percent", type=int, default=100, help="render resolution percentage")
    ap.add_argument("--render-anim", action="store_true", help="render the whole timeline to PNG sequence in outdir/frames")
    ap.add_argument("--samples", type=int, default=64, help="EEVEE TAA render samples (16 = fast CI test)")
    ap.add_argument("--no-motion-blur", action="store_true", help="disable motion blur (fast CI test)")
    ap.add_argument("--fast-ci", action="store_true", help="turn off soft shadows/AO/raytracing for software-render CI")
    args, _ = ap.parse_known_args(argv)

    clear_scene()
    setup_scene()
    if args.end_frame > 0:
        bpy.context.scene.frame_end = args.end_frame
    bpy.context.scene.render.resolution_percentage = args.percent
    try:
        bpy.context.scene.eevee.taa_render_samples = args.samples
    except Exception:
        pass
    if args.no_motion_blur:
        bpy.context.scene.render.use_motion_blur = False
    if args.fast_ci:
        ee = bpy.context.scene.eevee
        for prop in ("use_soft_shadows", "use_gtao", "use_bloom", "use_raytracing"):
            if hasattr(ee, prop):
                try: setattr(ee, prop, False)
                except Exception: pass
    add_lights()

    sets = collection("SETS")
    box("Ground", (0, 1.0, -0.06), (7.0, 7.0, 0.05), "#79B473", sets, outline_thin=False)
    make_tower(sets)
    chars = {}
    wanted = [c.strip() for c in args.characters.split(",") if c.strip()]
    for i, cname in enumerate(wanted):
        spec = CHARACTERS.get(cname, {"skin": "#FFF6EA", "hair": "#222", "torso": "#88AA88", "hat": "none"})
        chars[cname] = build_character(cname, spec, loc=(i * 1.1 - (len(wanted) - 1) * 0.55, 1.9, 0.0))
        set_face(chars[cname], "normal", 1)

    cam = make_camera()
    center = Vector((0, 1.9, 1.35))
    move_orbit_fall(cam, center, 1, 7 * FPS, radius=3.4, z_top=3.4, z_bot=1.6, roll_deg=35)
    move_whip_zoom_eye(cam, Vector((0, 2.25, 1.55)), 7 * FPS, 7 * FPS + 18)
    move_lockoff_drift(cam, 8 * FPS, 20 * FPS, (0, 5.6, 1.7), center)
    move_loop_pullback(cam, 38 * FPS, 40 * FPS, (0, 6.4, 3.0), Vector((0, 0.4, 2.6)))

    os.makedirs(args.outdir, exist_ok=True)
    blend_path = os.path.join(args.outdir, f"{args.name}.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    print(f"SAVED {blend_path}  characters={wanted}")
    if args.render_frame > 0:
        bpy.context.scene.frame_set(args.render_frame)
        bpy.context.scene.render.filepath = os.path.join(args.outdir, f"{args.name}_f{args.render_frame}.png")
        bpy.ops.render.render(write_still=True)
        print("RENDERED", bpy.context.scene.render.filepath)
    if args.render_anim:
        frames_dir = os.path.join(args.outdir, "frames")
        os.makedirs(frames_dir, exist_ok=True)
        bpy.context.scene.render.filepath = os.path.join(frames_dir, "frame_")
        bpy.context.scene.render.image_settings.file_format = "PNG"
        bpy.ops.render.render(animation=True)
        made = [f for f in os.listdir(frames_dir) if f.endswith(".png")]
        print(f"RENDERED ANIMATION frames 1-{bpy.context.scene.frame_end} -> {frames_dir} ({len(made)} pngs)")
        if not made:
            raise RuntimeError("Animation render produced 0 frames (check EGL/Vulkan on this machine)")


if __name__ == "__main__":
    main()

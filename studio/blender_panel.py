"""Diablo III Asset Studio: a narrow local actor pipeline, inside Blender."""
bl_info = {
    "name": "Diablo III Asset Studio",
    "author": "D3 Asset Studio contributors",
    "version": (0, 1, 0),
    "blender": (4, 4, 0),
    "location": "3D View > Sidebar > D3 Assets",
    "description": "Validate and stage an authored actor for a local PS4-data preview",
    "category": "Import-Export",
}

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy
from bpy.props import (FloatProperty, IntProperty, PointerProperty,
                       StringProperty)


def setting(settings, field):
    addon=bpy.context.preferences.addons.get(__name__)
    stored=getattr(addon.preferences,field,"") if addon else ""
    return getattr(settings,field) or stored


def engine(settings):
    path=Path(bpy.path.abspath(setting(settings,"checkout"))).resolve()
    tools=path/"studio"
    if not (tools/"actor_project.py").is_file():
        raise ValueError("Choose the D3 Asset Studio checkout first")
    sys.path.insert(0,str(tools))
    try:
        from actor_project import ActorProject
        from blender_export_mesh import write_mesh
        from native_warden import Rig, build
    finally:
        sys.path.remove(str(tools))
    return ActorProject,write_mesh,Rig,build


def prs(matrix):
    t,q,s=matrix.decompose()
    if max(s)-min(s)>.0001 or min(s)<=0:
        raise ValueError("Only positive uniform bone scale is supported")
    return [q.x,q.y,q.z,q.w,*t,sum(s)/3]


def local(pose, name):
    m=getattr(pose,name)
    return getattr(pose.parent,name).inverted() @ m if pose.parent else m


def sample(scene, rig, action, last, fps, contact=None):
    if last<2 or last>=256:
        raise ValueError("Clips must contain 2–255 frames starting at Blender frame 1")
    if not action or len(action.slots)!=1 or action.slots[0].target_id_type!="OBJECT":
        raise ValueError("Pick a saved Action with one armature slot for each clip")
    if contact is not None and not 1<contact<last:
        raise ValueError("Contact frame must be between the first and last attack frames")
    data=rig.animation_data_create()
    old,slot,frame,blend=data.action,data.action_slot,scene.frame_current,data.use_nla
    old_subframe=scene.frame_subframe
    basis=[b.matrix_basis.copy() for b in rig.pose.bones]
    result=[]
    try:
        data.use_nla=False
        data.action=None
        from mathutils import Matrix
        for b in rig.pose.bones:
            b.matrix_basis=Matrix.Identity(4)
        data.action=action
        data.action_slot=action.slots[0]
        for f in range(1,last+1):
            scene.frame_set(f)
            result.append([prs(local(b,"matrix")) for b in rig.pose.bones])
    finally:
        data.action=old
        if slot and old:
            data.action_slot=slot
        data.use_nla=blend
        for b,m in zip(rig.pose.bones,basis):
            b.matrix_basis=m
        scene.frame_set(frame,subframe=old_subframe)
    doc=dict(name="Attack" if contact is not None else "Idle",fps=fps,poses=result)
    if contact is not None:
        doc["contact"]=contact-1
    return doc


def prepare(context, settings, work):
    ActorProject,write_mesh,Rig,build=engine(settings)
    project=ActorProject(settings.actor_name,settings.asset_id,settings.damage/100,
                         settings.radius,settings.reach,settings.cooldown)
    rig=settings.rig
    if not rig or rig.type!="ARMATURE":
        raise ValueError("Pick the armature that skins this actor")
    from mathutils import Matrix
    if any(abs(a-b)>.0001 for r,q in zip(rig.matrix_world,Matrix.Identity(4)) for a,b in zip(r,q)):
        raise ValueError("Apply the armature object transforms before exporting")
    parts=sorted((o for o in context.scene.objects if o.type=="MESH" and
                  o.find_armature()==rig),key=lambda o:o.name)
    if not parts:
        raise ValueError("No skinned mesh uses the selected armature")
    for o in parts:
        if not o.data.uv_layers:
            raise ValueError(f"{o.name}: add a UV map for the color atlas")
        groups={g.name for g in o.vertex_groups}
        if groups-set(rig.data.bones.keys()):
            raise ValueError(f"{o.name}: remove vertex groups that do not name rig bones")
    scene=context.scene
    if scene.render.fps_base!=1 or not 1<=scene.render.fps<=60:
        raise ValueError("Use an integer scene frame rate from 1 to 60 FPS")
    declared=dict(joints=[dict(name=b.name,parent=b.parent.name if b.parent else None,
                               rest=prs(local(b,"matrix_local"))) for b in rig.data.bones],
        idle=sample(scene,rig,settings.idle,settings.idle_end,scene.render.fps),
        slam=sample(scene,rig,settings.attack,settings.attack_end,scene.render.fps,settings.contact))
    mesh_file=work/"mesh.json"
    counts=write_mesh(rig,parts,mesh_file)
    atlas=settings.atlas
    texture=None
    if atlas:
        w,h=atlas.size
        if w!=h or w not in (32,64,128,256,512) or atlas.channels!=4:
            raise ValueError("Choose a square RGBA atlas: 32, 64, 128, 256 or 512 pixels")
        from array import array
        pixels=array("f",[0.0])*(w*h*4)
        atlas.pixels.foreach_get(pixels)
        # Blender's byte image pixels use their input color space; float
        # buffers are scene-linear. Quantize RGB to sRGB, and alpha directly.
        def encode(value,i):
            v=max(0.,min(1.,value))
            if atlas.is_float and atlas.colorspace_settings.name!="Non-Color" and i%4!=3:
                v=12.92*v if v<=.0031308 else 1.055*pow(v,1/2.4)-.055
            return round(255*v)
        texture=(w,bytes(encode(v,i) for i,v in enumerate(pixels)))
    return project, mesh_file, counts, declared, Rig(declared,project), build, texture


class D3AssetPreferences(bpy.types.AddonPreferences):
    bl_idname=__name__
    checkout: StringProperty(name="Studio checkout",subtype="DIR_PATH")
    pack: StringProperty(name="PS4 staged pack",subtype="DIR_PATH")
    archive: StringProperty(name="PS4 CoreCommon.cpk",subtype="FILE_PATH")

    def draw(self, context):
        self.layout.label(text="Set these once for all projects:")
        for field in ("checkout","pack","archive"):
            self.layout.prop(self,field)


class D3ActorSettings(bpy.types.PropertyGroup):
    rig: PointerProperty(name="Armature",type=bpy.types.Object,poll=lambda self,o:o.type=="ARMATURE")
    idle: PointerProperty(name="Idle action",type=bpy.types.Action)
    attack: PointerProperty(name="Attack action",type=bpy.types.Action)
    atlas: PointerProperty(name="Color atlas",type=bpy.types.Image)
    actor_name: StringProperty(name="Asset name",default="NewActor")
    asset_id: IntProperty(name="First asset ID",default=910400,min=900000,max=999994)
    idle_end: IntProperty(name="Idle end",default=61,min=2,max=255)
    attack_end: IntProperty(name="Attack end",default=56,min=2,max=255)
    contact: IntProperty(name="Contact frame",default=29,min=2,max=254)
    damage: FloatProperty(name="Damage (% max HP)",default=12,min=1,max=40)
    radius: FloatProperty(name="Impact radius",default=2.6,min=.25,max=15)
    reach: FloatProperty(name="Start range",default=9.,min=1,max=30)
    cooldown: FloatProperty(name="Recovery delay (s)",default=2.,min=.25,max=20)
    checkout: StringProperty(name="Studio checkout",subtype="DIR_PATH")
    pack: StringProperty(name="PS4 staged pack",subtype="DIR_PATH")
    archive: StringProperty(name="PS4 CoreCommon.cpk",subtype="FILE_PATH")
    output: StringProperty(name="New overlay folder",subtype="DIR_PATH")
    status: StringProperty(name="Last result",default="Choose an armature and two actions.")


class D3_OT_use_selection(bpy.types.Operator):
    bl_idname="d3_assets.use_selection"
    bl_label="Use Selected Rig"
    bl_description="Set the selected armature and pick up Warden sample actions if present"

    def execute(self, context):
        ob=context.object
        rig=ob if ob and ob.type=="ARMATURE" else ob.find_armature() if ob and ob.type=="MESH" else None
        if not rig:
            self.report({"ERROR"},"Select an armature or one of its meshes")
            return {"CANCELLED"}
        s=context.scene.d3_assets
        s.rig=rig
        if getattr(rig,"animation_data",None):
            s.idle=rig.animation_data.action
        if rig.name=="Bell Warden rig":
            s.actor_name,s.asset_id="BellWarden",910307
            s.idle=bpy.data.actions.get("Warden Vigil")
            s.attack=bpy.data.actions.get("Carillon Slam")
        for key,prop in (("Slam Contact","contact"),("Slam End","attack_end")):
            marker=context.scene.timeline_markers.get(key)
            if marker:
                setattr(s,prop,marker.frame)
        return {"FINISHED"}


class D3_OT_preview(bpy.types.Operator):
    bl_idname="d3_assets.preview"
    bl_label="Preview Pose"
    attack: bpy.props.BoolProperty(default=False)
    impact: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        s=context.scene.d3_assets
        action=s.attack if self.attack else s.idle
        if not s.rig or not action or len(action.slots)!=1:
            self.report({"ERROR"},"Pick an armature and an action with one slot")
            return {"CANCELLED"}
        d=s.rig.animation_data_create()
        d.use_nla=False
        d.action=action
        d.action_slot=action.slots[0]
        context.scene.frame_set(s.contact if self.impact else 1)
        return {"FINISHED"}


class D3_OT_stage(bpy.types.Operator):
    bl_idname="d3_assets.stage"
    bl_label="Validate or stage actor"
    validate_only: bpy.props.BoolProperty(default=False)

    def execute(self, context):
        s=context.scene.d3_assets
        try:
            if not all(setting(s,k) for k in ("checkout","pack","archive")) or not(self.validate_only or s.output):
                raise ValueError("Choose the checkout, PS4 inputs, and a new overlay folder")
            path=lambda name:Path(bpy.path.abspath(setting(s,name))).resolve()
            pack,archive=path("pack"),path("archive")
            if not (pack/"index.txt").is_file() or archive.suffix.lower()!=".cpk" or not archive.is_file():
                raise ValueError("Choose a staged pack with index.txt and the local CoreCommon.cpk")
            out=path("output") if not self.validate_only else None
            if out and (out.exists() or pack in out.parents):
                raise ValueError("Choose a new output folder outside the PS4 pack")
            if out and any((p/".git").exists() for p in out.parents):
                raise ValueError("Put the generated overlay outside all Git checkouts")
            with TemporaryDirectory(prefix="d3-asset-author-") as tmp:
                project,mesh,counts,doc,rig,build,texture=prepare(context,s,Path(tmp))
                build(json.loads(mesh.read_text()),pack,archive,out,rig,texture=texture,
                      validate_only=self.validate_only)
            s.status=(f"Validated {len(rig.names)} bones and {counts[1]:,} triangles. No files written."
                      if self.validate_only else f"Staged {project.stem}. Use this overlay as D3_SNO_DIR.")
            self.report({"INFO"},s.status)
            return {"FINISHED"}
        except (ValueError,OSError,TypeError,KeyError,ImportError,AssertionError) as e:
            s.status=str(e)
            self.report({"ERROR"},s.status)
            return {"CANCELLED"}


class D3_PT_actor(bpy.types.Panel):
    bl_label="Diablo III Asset Studio"
    bl_idname="D3_PT_asset_actor"
    bl_space_type="VIEW_3D"
    bl_region_type="UI"
    bl_category="D3 Assets"

    def draw(self, context):
        s=context.scene.d3_assets
        box=self.layout.box()
        box.label(text="1  Actor",icon="ARMATURE_DATA")
        box.operator("d3_assets.use_selection")
        for prop in ("rig","actor_name","asset_id","atlas"):
            box.prop(s,prop)
        box.label(text=f"IDs {s.asset_id}–{s.asset_id+5} · PS4 2.7.7")
        if not s.atlas:
            box.label(text="No atlas: uses the sample palette.",icon="INFO")
        box=self.layout.box()
        box.label(text="2  Animation and attack",icon="ACTION")
        for prop in ("idle","idle_end","attack","attack_end","contact"):
            box.prop(s,prop)
        row=box.row(align=True)
        row.operator("d3_assets.preview",text="Idle")
        row.operator("d3_assets.preview",text="Windup").attack=True
        op=row.operator("d3_assets.preview",text="Impact")
        op.attack=op.impact=True
        if context.scene.render.fps:
            box.label(text=f"Hit at {(s.contact-1)/context.scene.render.fps:.2f}s")
        for prop in ("radius","reach","damage","cooldown"):
            box.prop(s,prop)
        box=self.layout.box()
        box.label(text="3  Local preview overlay",icon="PACKAGE")
        if not all(setting(s,k) for k in ("checkout","pack","archive")):
            box.label(text="Use Add-on Preferences for shared setup.",icon="PREFERENCES")
        for prop in ("checkout","pack","archive"):
            if getattr(s,prop) or not setting(s,prop):
                box.prop(s,prop)
        box.prop(s,"output")
        row=box.row(align=True)
        row.operator("d3_assets.stage",text="Validate",icon="CHECKMARK").validate_only=True
        row.operator("d3_assets.stage",text="Stage Actor",icon="EXPORT")
        for chunk in wrap_status(s.status):
            box.label(text=chunk)


def wrap_status(message):
    from textwrap import wrap
    return wrap(message,37)[:6]


CLASSES=(D3AssetPreferences,D3ActorSettings,D3_OT_use_selection,D3_OT_preview,D3_OT_stage,D3_PT_actor)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.d3_assets=PointerProperty(type=D3ActorSettings)


def unregister():
    del bpy.types.Scene.d3_assets
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)


if __name__=="__main__":
    register()

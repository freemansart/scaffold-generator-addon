bl_info = {
    "name": "Scaffold Generator",
    "author": "Dmitrii Lokhmanov",
    "version": (1, 1, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > Scaffold",
    "description": "Generate scaffold towers with decks, ladders, roof and OBJ export",
    "category": "Object",
}

import bpy
import math
import os


# ========= LIBRARY =========
def resolve_library_path():
    addon_dir = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        "/Users/dmitriilokhmanov/Documents/scaffold_library.blend",
        "/Users/dmitriilokhmanov/Desktop/scaffold_library.blend",
        os.path.join(addon_dir, "assets", "scaffold_library.blend"),
        os.path.join(addon_dir, "scaffold_library.blend"),
    ]
    for path in candidates:
        if os.path.exists(path):
            return path
    return candidates[0]


LIB_PATH = resolve_library_path()

VERTICAL_NAME = "LAYHER_VERTICAL_2_0M"
LEDGER_NAME = "LAYHER_LEDGER_2_07M"
JACK_NAME = "LAYHER_JACK_BASE"
GRENADE_NAME = "LAYHER_GRENADE"
DIAGONAL_NAME = "LAYHER_DIAGONAL"
DECK_NAME = "LAYHER_DECK"
DECK_LADDER_NAME = "LAYHER_DECK_WITH_LADDER"

NAME_ALIASES = {
    JACK_NAME: ["LAYHER_JACKBASE", "LAYHER_JACK", "JACK_BASE"],
    GRENADE_NAME: ["LAYHER_GRANADE", "LAYHER_ROSETTE_BASE", "GRENADE"],
    DECK_LADDER_NAME: ["LAYHER_DECK_LADDER", "LAYHER_DECK_WITH_HATCH", "LAYHER_DECK_WITH_STAIRS"],
}


# ========= FIXED SYSTEM CONSTANTS =========
ROOT_COLLECTION_NAME = "SCAFFOLD_GENERATED"

BAY_X = 2.07
BAY_Y = 2.07
VERTICAL_HEIGHT = 2.0
JACK_HEIGHT = 0.12
BASE_LOW = 0.40
BASE_TOP = 1.90
VERTICAL_Z_OFFSET = 0.225
FIRST_LEDGER_Z_OFFSET = -0.28
OTHER_LEDGERS_Z_OFFSET = 0.25
DIAGONAL_Z_OFFSET = -0.50


# ========= LIBRARY HELPERS =========
def normalize_name(value):
    return "".join(ch for ch in value.upper() if ch.isalnum())


def resolve_object_name(available_names, requested_name):
    if requested_name in available_names:
        return requested_name

    for alias in NAME_ALIASES.get(requested_name, []):
        if alias in available_names:
            return alias

    normalized_map = {normalize_name(name): name for name in available_names}
    wanted = normalize_name(requested_name)
    if wanted in normalized_map:
        return normalized_map[wanted]

    for alias in NAME_ALIASES.get(requested_name, []):
        alias_key = normalize_name(alias)
        if alias_key in normalized_map:
            return normalized_map[alias_key]

    return None


def load_object(name):
    if name in bpy.data.objects:
        return bpy.data.objects[name]

    if not os.path.exists(LIB_PATH):
        return None

    try:
        with bpy.data.libraries.load(LIB_PATH, link=False) as (data_from, data_to):
            resolved_name = resolve_object_name(data_from.objects, name)
            if resolved_name:
                data_to.objects = [resolved_name]
            else:
                return None
    except Exception:
        return None

    return bpy.data.objects.get(name) or bpy.data.objects.get(resolved_name)


# ========= COLLECTION HELPERS =========
def ensure_root_collection():
    coll = bpy.data.collections.get(ROOT_COLLECTION_NAME)
    if coll is None:
        coll = bpy.data.collections.new(ROOT_COLLECTION_NAME)
        bpy.context.scene.collection.children.link(coll)
    return coll


def get_generation_collections():
    root = bpy.data.collections.get(ROOT_COLLECTION_NAME)
    if root is None:
        return []

    gens = []
    for child in root.children:
        if child.name.startswith("GEN_"):
            gens.append(child)

    gens.sort(key=lambda c: c.name)
    return gens


def create_generation_collection():
    root = ensure_root_collection()
    existing = get_generation_collections()
    next_index = len(existing) + 1
    name = f"GEN_{next_index:03d}"

    coll = bpy.data.collections.new(name)
    root.children.link(coll)
    return coll


def remove_collection_hierarchy(coll):
    for child in list(coll.children):
        remove_collection_hierarchy(child)

    for obj in list(coll.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    for parent in bpy.data.collections:
        if coll.name in parent.children:
            parent.children.unlink(coll)

    if coll.name in bpy.data.collections:
        bpy.data.collections.remove(coll)


def get_collection_objects_recursive(coll):
    objects = list(coll.objects)
    for child in coll.children:
        objects.extend(get_collection_objects_recursive(child))
    return objects


def get_quality_asset_name(base_name, asset_quality):
    if asset_quality == 'LOW':
        return f"{base_name}_LOW"
    return base_name


def load_quality_object(base_name, asset_quality):
    requested_name = get_quality_asset_name(base_name, asset_quality)
    obj = load_object(requested_name)
    if obj:
        return obj, requested_name

    if asset_quality == 'LOW':
        fallback = load_object(base_name)
        if fallback:
            return fallback, base_name

    return None, requested_name


# ========= OBJECT HELPERS =========
def create_instance(source_obj, collection, location=(0, 0, 0), rotation=(0, 0, 0), name_suffix="_inst"):
    obj = bpy.data.objects.new(source_obj.name + name_suffix, source_obj.data)
    obj.location = location
    obj.rotation_euler = rotation
    collection.objects.link(obj)
    return obj


def create_planar_instance(source_obj, collection, location, rotation_z=0.0, name_suffix="_inst"):
    """
    Для prefab-объектов, у которых нужный наклон уже зашит в самой модели.
    Используем только:
    - location
    - поворот вокруг Z
    """
    obj = bpy.data.objects.new(source_obj.name + name_suffix, source_obj.data)
    collection.objects.link(obj)
    obj.location = location
    obj.rotation_euler = (0.0, 0.0, rotation_z)
    return obj


# ========= GEOMETRY HELPERS =========
def build_bracing_levels(height_sections):
    """
    Реальные уровни обвязки в мировой системе координат.
    Логика:
    - первый этаж: нижний + верхний
    - дальше: только верхний
    """
    levels = [
        JACK_HEIGHT + BASE_LOW,
        JACK_HEIGHT + BASE_TOP,
    ]

    for i in range(1, height_sections):
        levels.append(JACK_HEIGHT + BASE_TOP + i * VERTICAL_HEIGHT)

    if levels:
        levels[0] += FIRST_LEDGER_Z_OFFSET
        for i in range(1, len(levels)):
            levels[i] += OTHER_LEDGERS_Z_OFFSET

    return levels


def create_jacks(jack_obj, collection, width_sections, depth_sections):
    for ix in range(width_sections + 1):
        x = ix * BAY_X
        for iy in range(depth_sections + 1):
            y = iy * BAY_Y
            create_instance(jack_obj, collection, location=(x, y, 0.0), rotation=(0, 0, 0))


def create_grenades(grenade_obj, collection, width_sections, depth_sections):
    for ix in range(width_sections + 1):
        x = ix * BAY_X
        for iy in range(depth_sections + 1):
            y = iy * BAY_Y
            create_instance(grenade_obj, collection, location=(x, y, 0.0), rotation=(0, 0, 0))


def create_verticals(vert_obj, collection, width_sections, depth_sections, height_sections):
    for ix in range(width_sections + 1):
        x = ix * BAY_X
        for iy in range(depth_sections + 1):
            y = iy * BAY_Y
            for iz in range(height_sections):
                z = JACK_HEIGHT + VERTICAL_Z_OFFSET + iz * VERTICAL_HEIGHT
                create_instance(vert_obj, collection, location=(x, y, z), rotation=(0, 0, 0))


def create_x_ledgers(ledg_obj, collection, width_sections, depth_sections, z):
    for iy in range(depth_sections + 1):
        y = iy * BAY_Y
        for ix in range(width_sections):
            x = ix * BAY_X
            create_instance(
                ledg_obj,
                collection,
                location=(x, y, z),
                rotation=(0, 0, 0),
            )


def create_y_ledgers(ledg_obj, collection, width_sections, depth_sections, z):
    for ix in range(width_sections + 1):
        x = ix * BAY_X
        for iy in range(depth_sections):
            y = iy * BAY_Y
            create_instance(
                ledg_obj,
                collection,
                location=(x, y, z),
                rotation=(0, 0, math.radians(90)),
            )


def create_all_ledgers(ledg_obj, collection, width_sections, depth_sections, height_sections):
    levels = build_bracing_levels(height_sections)
    for z in levels:
        create_x_ledgers(ledg_obj, collection, width_sections, depth_sections, z)
        create_y_ledgers(ledg_obj, collection, width_sections, depth_sections, z)
    return levels


def create_x_diagonals(diag_obj, collection, width_sections, depth_sections, height_sections, levels_with_floor):
    """
    Диагонали в XZ плоскостях.
    Ставятся для каждой секции по X, на каждой линии Y, на каждом этаже.
    Это покрывает и наружные, и внутренние линии.
    """
    for iy in range(depth_sections + 1):
        y = iy * BAY_Y
        for ix in range(width_sections):
            x0 = ix * BAY_X

            for iz in range(height_sections):
                if iy == 0 and iz in levels_with_floor:
                    continue

                z0 = JACK_HEIGHT + BASE_LOW + iz * VERTICAL_HEIGHT

                start = (x0, y, z0 + DIAGONAL_Z_OFFSET)

                create_planar_instance(
                    diag_obj,
                    collection,
                    location=start,
                    rotation_z=0.0,
                    name_suffix="_diagx",
                )


def create_y_diagonals(diag_obj, collection, width_sections, depth_sections, height_sections):
    """
    Диагонали в YZ плоскостях.
    Ставятся для каждой секции по Y, на каждой линии X, на каждом этаже.
    Это покрывает и наружные, и внутренние линии.
    """
    for ix in range(width_sections + 1):
        x = ix * BAY_X
        for iy in range(depth_sections):
            y0 = iy * BAY_Y

            for iz in range(height_sections):
                z0 = JACK_HEIGHT + BASE_LOW + iz * VERTICAL_HEIGHT

                start = (x, y0, z0 + DIAGONAL_Z_OFFSET)

                create_planar_instance(
                    diag_obj,
                    collection,
                    location=start,
                    rotation_z=math.radians(90),
                    name_suffix="_diagy",
                )


def create_all_diagonals(diag_obj, collection, width_sections, depth_sections, height_sections, levels_with_floor):
    create_x_diagonals(
        diag_obj=diag_obj,
        collection=collection,
        width_sections=width_sections,
        depth_sections=depth_sections,
        height_sections=height_sections,
        levels_with_floor=levels_with_floor,
    )

    create_y_diagonals(
        diag_obj=diag_obj,
        collection=collection,
        width_sections=width_sections,
        depth_sections=depth_sections,
        height_sections=height_sections,
    )


def parse_floor_levels(levels_text, max_level, ground_floor_start):
    levels = set()
    text = (levels_text or "").strip()
    if not text:
        return levels

    for token in text.split(","):
        token = token.strip()
        if not token:
            continue

        if "-" in token:
            bounds = token.split("-", 1)
            if len(bounds) != 2:
                continue
            try:
                start = int(bounds[0].strip())
                end = int(bounds[1].strip())
            except ValueError:
                continue
            lo = min(start, end)
            hi = max(start, end)
            for lvl in range(lo, hi + 1):
                internal_lvl = lvl - ground_floor_start
                if 0 <= internal_lvl <= max_level:
                    levels.add(internal_lvl)
            continue

        try:
            lvl = int(token)
        except ValueError:
            continue

        internal_lvl = lvl - ground_floor_start
        if 0 <= internal_lvl <= max_level:
            levels.add(internal_lvl)

    return levels


def get_ladder_cells(width_sections, depth_sections, ladder_side):
    if width_sections < 1 or depth_sections < 1:
        return set()

    ladder_y = depth_sections - 1 if depth_sections > 1 else 0
    cells = set()

    if ladder_side in {'LEFT', 'BOTH'}:
        cells.add((0, ladder_y))
    if ladder_side in {'RIGHT', 'BOTH'}:
        cells.add((width_sections - 1, ladder_y))

    return cells


def create_decks(
    deck_obj,
    deck_ladder_obj,
    collection,
    width_sections,
    depth_sections,
    height_sections,
    floor_levels,
    use_ladder,
    ladder_side,
    add_roof,
):
    top_work_level = max(0, height_sections - 1)
    max_level = height_sections if add_roof else top_work_level
    normal_floor_levels = set(floor_levels)
    if add_roof:
        normal_floor_levels.add(height_sections)

    ladder_levels = set(range(0, top_work_level + 1)) if use_ladder else set()
    ladder_cells = get_ladder_cells(width_sections, depth_sections, ladder_side) if use_ladder else set()

    for level in range(0, max_level + 1):
        needs_normal = level in normal_floor_levels
        needs_ladder = level in ladder_levels
        if not needs_normal and not needs_ladder:
            continue

        z = level * VERTICAL_HEIGHT

        for ix in range(width_sections):
            x = ix * BAY_X
            for iy in range(depth_sections):
                y = iy * BAY_Y
                is_ladder_cell = (ix, iy) in ladder_cells

                if is_ladder_cell:
                    if needs_ladder:
                        if level == 0:
                            create_instance(deck_obj, collection, location=(x, y, z), rotation=(0, 0, 0))
                        else:
                            create_instance(deck_ladder_obj, collection, location=(x, y, z), rotation=(0, 0, 0))
                        continue

                    if needs_normal:
                        create_instance(deck_obj, collection, location=(x, y, z), rotation=(0, 0, 0))
                        continue

                if needs_normal and not is_ladder_cell:
                    create_instance(deck_obj, collection, location=(x, y, z), rotation=(0, 0, 0))


# ========= PROPERTIES =========
class ScaffoldProperties(bpy.types.PropertyGroup):
    width_sections: bpy.props.IntProperty(
        name="Width Sections",
        default=1,
        min=1,
        max=100,
    )

    depth_sections: bpy.props.IntProperty(
        name="Depth Sections",
        default=1,
        min=1,
        max=100,
    )

    height_sections: bpy.props.IntProperty(
        name="Height Sections",
        default=2,
        min=1,
        max=100,
    )

    floor_levels: bpy.props.StringProperty(
        name="Floor Levels",
        description="Examples: 0,1,3 or 0-3 (or 1-based if Ground floor=1)",
        default="0",
    )

    ground_floor_start: bpy.props.EnumProperty(
        name="Ground Floor",
        items=(
            ('0', "0", "Ground floor is level 0"),
            ('1', "1", "Ground floor is level 1"),
        ),
        default='0',
    )

    use_ladder: bpy.props.BoolProperty(
        name="Build Ladder",
        default=False,
    )

    ladder_side: bpy.props.EnumProperty(
        name="Ladder Side",
        items=(
            ('LEFT', "Left", "Ladder on the left side"),
            ('RIGHT', "Right", "Ladder on the right side"),
            ('BOTH', "Both", "Ladders on both sides"),
        ),
        default='RIGHT',
    )

    add_roof: bpy.props.BoolProperty(
        name="Build Roof",
        default=False,
    )

    asset_quality: bpy.props.EnumProperty(
        name="Asset Quality",
        items=(
            ('HIGH', "HIGH", "Use original high-poly assets"),
            ('LOW', "LOW", "Use low-poly assets with _LOW suffix"),
        ),
        default='HIGH',
    )


# ========= OPERATORS =========
class SCAFFOLD_OT_generate(bpy.types.Operator):
    bl_idname = "scaffold.generate"
    bl_label = "Generate"
    bl_description = "Generate scaffold grid"

    def execute(self, context):
        props = context.scene.scaffold_props

        if not os.path.exists(LIB_PATH):
            self.report({'ERROR'}, f"Library file not found: {LIB_PATH}")
            return {'CANCELLED'}

        asset_quality = props.asset_quality
        vert, vert_name = load_quality_object(VERTICAL_NAME, asset_quality)
        ledg, ledg_name = load_quality_object(LEDGER_NAME, asset_quality)
        jack, jack_name = load_quality_object(JACK_NAME, asset_quality)
        grenade, grenade_name = load_quality_object(GRENADE_NAME, asset_quality)
        diag, diag_name = load_quality_object(DIAGONAL_NAME, asset_quality)
        deck, deck_name = load_quality_object(DECK_NAME, asset_quality)
        deck_ladder, deck_ladder_name = load_quality_object(DECK_LADDER_NAME, asset_quality)

        if not vert:
            self.report({'ERROR'}, f"Vertical not found: {vert_name} | lib: {LIB_PATH}")
            return {'CANCELLED'}

        if not ledg:
            self.report({'ERROR'}, f"Ledger not found: {ledg_name} | lib: {LIB_PATH}")
            return {'CANCELLED'}

        if not jack:
            self.report({'ERROR'}, f"Jack not found: {jack_name} | lib: {LIB_PATH}")
            return {'CANCELLED'}

        if not grenade:
            self.report({'ERROR'}, f"Grenade not found: {grenade_name} | lib: {LIB_PATH}")
            return {'CANCELLED'}

        if not diag:
            self.report({'ERROR'}, f"Diagonal not found: {diag_name} | lib: {LIB_PATH}")
            return {'CANCELLED'}

        if not deck:
            self.report({'ERROR'}, f"Deck not found: {deck_name} | lib: {LIB_PATH}")
            return {'CANCELLED'}

        if not deck_ladder:
            self.report({'ERROR'}, f"Deck with ladder not found: {deck_ladder_name} | lib: {LIB_PATH}")
            return {'CANCELLED'}

        width_sections = props.width_sections
        depth_sections = props.depth_sections
        height_sections = props.height_sections
        ground_floor_start = int(props.ground_floor_start)
        top_work_level = max(0, height_sections - 1)
        selected_floor_levels = parse_floor_levels(props.floor_levels, top_work_level, ground_floor_start)
        roof_level = height_sections if props.add_roof else None

        gen_coll = create_generation_collection()

        create_jacks(
            jack_obj=jack,
            collection=gen_coll,
            width_sections=width_sections,
            depth_sections=depth_sections,
        )

        create_grenades(
            grenade_obj=grenade,
            collection=gen_coll,
            width_sections=width_sections,
            depth_sections=depth_sections,
        )

        create_verticals(
            vert_obj=vert,
            collection=gen_coll,
            width_sections=width_sections,
            depth_sections=depth_sections,
            height_sections=height_sections,
        )

        levels = create_all_ledgers(
            ledg_obj=ledg,
            collection=gen_coll,
            width_sections=width_sections,
            depth_sections=depth_sections,
            height_sections=height_sections,
        )

        create_decks(
            deck_obj=deck,
            deck_ladder_obj=deck_ladder,
            collection=gen_coll,
            width_sections=width_sections,
            depth_sections=depth_sections,
            height_sections=height_sections,
            floor_levels=selected_floor_levels,
            use_ladder=props.use_ladder,
            ladder_side=props.ladder_side,
            add_roof=props.add_roof,
        )

        levels_with_floor = set(selected_floor_levels)
        if props.use_ladder:
            levels_with_floor.update(range(0, top_work_level + 1))
        if roof_level is not None:
            levels_with_floor.add(roof_level)

        create_all_diagonals(
            diag_obj=diag,
            collection=gen_coll,
            width_sections=width_sections,
            depth_sections=depth_sections,
            height_sections=height_sections,
            levels_with_floor=levels_with_floor,
        )

        total_width_m = width_sections * BAY_X
        total_depth_m = depth_sections * BAY_Y
        total_height_m = height_sections * VERTICAL_HEIGHT

        self.report(
            {'INFO'},
            f"{gen_coll.name} generated | "
            f"{width_sections}x{depth_sections}x{height_sections} sections | "
            f"{total_width_m:.2f} x {total_depth_m:.2f} x {total_height_m:.2f} m | "
            f"levels={[round(v, 3) for v in levels]}"
        )
        return {'FINISHED'}


class SCAFFOLD_OT_delete_last(bpy.types.Operator):
    bl_idname = "scaffold.delete_last"
    bl_label = "Delete Last"
    bl_description = "Delete last generated scaffold collection"

    def execute(self, context):
        gens = get_generation_collections()
        if not gens:
            self.report({'WARNING'}, "No generated collections found")
            return {'CANCELLED'}

        last = gens[-1]
        name = last.name
        remove_collection_hierarchy(last)
        self.report({'INFO'}, f"Deleted {name}")
        return {'FINISHED'}


class SCAFFOLD_OT_delete_all(bpy.types.Operator):
    bl_idname = "scaffold.delete_all"
    bl_label = "Delete All"
    bl_description = "Delete all generated scaffold collections"

    def execute(self, context):
        gens = get_generation_collections()
        if not gens:
            self.report({'WARNING'}, "No generated collections found")
            return {'CANCELLED'}

        for coll in reversed(gens):
            remove_collection_hierarchy(coll)

        root = bpy.data.collections.get(ROOT_COLLECTION_NAME)
        if root and not root.children and not root.objects:
            remove_collection_hierarchy(root)

        self.report({'INFO'}, "Deleted all generated scaffold collections")
        return {'FINISHED'}


class SCAFFOLD_OT_export_last_obj(bpy.types.Operator):
    bl_idname = "scaffold.export_last_obj"
    bl_label = "Export Last OBJ"
    bl_description = "Export last generated scaffold collection to OBJ"

    filename_ext = ".obj"
    filter_glob: bpy.props.StringProperty(default="*.obj", options={'HIDDEN'})
    filepath: bpy.props.StringProperty(subtype='FILE_PATH')

    def export_selected_obj(self, export_path):
        try:
            bpy.ops.wm.obj_export(
                filepath=export_path,
                export_selected_objects=True,
            )
            return True
        except Exception:
            try:
                bpy.ops.export_scene.obj(
                    filepath=export_path,
                    use_selection=True,
                )
                return True
            except Exception:
                return False

    def duplicate_for_export(self, collection, source_objs):
        duplicates = []
        for src in source_objs:
            dup = src.copy()
            if src.data:
                dup.data = src.data.copy()
            dup.matrix_world = src.matrix_world.copy()
            collection.objects.link(dup)
            duplicates.append(dup)
        return duplicates

    def build_joined_export_object(self, context, source_objs):
        temp_coll = bpy.data.collections.new("_SCAFFOLD_TEMP_EXPORT")
        context.scene.collection.children.link(temp_coll)

        duplicates = self.duplicate_for_export(temp_coll, source_objs)
        if not duplicates:
            return temp_coll, None

        view_layer = context.view_layer

        bpy.ops.object.select_all(action='DESELECT')
        for obj in duplicates:
            obj.select_set(True)
        view_layer.objects.active = duplicates[0]

        # Convert all supported object types to mesh before join.
        bpy.ops.object.convert(target='MESH')

        converted = [obj for obj in duplicates if obj.name in bpy.data.objects and obj.type == 'MESH']
        if not converted:
            return temp_coll, None

        bpy.ops.object.select_all(action='DESELECT')
        for obj in converted:
            obj.select_set(True)
        view_layer.objects.active = converted[0]

        if len(converted) > 1:
            bpy.ops.object.join()

        joined_obj = view_layer.objects.active
        return temp_coll, joined_obj

    def invoke(self, context, event):
        gens = get_generation_collections()
        default_name = gens[-1].name if gens else "scaffold_tower"
        self.filepath = bpy.path.abspath(f"//{default_name}.obj")
        context.window_manager.fileselect_add(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        gens = get_generation_collections()
        if not gens:
            self.report({'WARNING'}, "No generated collections found")
            return {'CANCELLED'}

        last = gens[-1]
        export_path = bpy.path.ensure_ext(self.filepath, ".obj")
        export_dir = os.path.dirname(export_path)
        if export_dir:
            os.makedirs(export_dir, exist_ok=True)

        source_objs = [obj for obj in get_collection_objects_recursive(last) if obj.type in {'MESH', 'CURVE', 'SURFACE', 'META', 'FONT'}]
        if not source_objs:
            self.report({'WARNING'}, f"No exportable objects in {last.name}")
            return {'CANCELLED'}

        view_layer = context.view_layer
        prev_selected = list(context.selected_objects)
        prev_active = view_layer.objects.active
        temp_coll = None

        try:
            if context.mode != 'OBJECT':
                try:
                    bpy.ops.object.mode_set(mode='OBJECT')
                except Exception:
                    pass

            temp_coll, joined_obj = self.build_joined_export_object(context, source_objs)
            if not joined_obj:
                self.report({'ERROR'}, f"Could not build joined mesh for export: {last.name}")
                return {'CANCELLED'}

            bpy.ops.object.select_all(action='DESELECT')
            joined_obj.select_set(True)
            view_layer.objects.active = joined_obj

            exported = self.export_selected_obj(export_path)
            if not exported:
                self.report({'ERROR'}, "OBJ exporter is not available in this Blender build")
                return {'CANCELLED'}
        finally:
            if temp_coll and temp_coll.name in bpy.data.collections:
                remove_collection_hierarchy(temp_coll)

            bpy.ops.object.select_all(action='DESELECT')
            for obj in prev_selected:
                if obj and obj.name in bpy.data.objects:
                    obj.select_set(True)
            if prev_active and prev_active.name in bpy.data.objects:
                view_layer.objects.active = prev_active

        self.report({'INFO'}, f"Exported {last.name} to {export_path}")
        return {'FINISHED'}


# ========= PANEL =========
class SCAFFOLD_PT_panel(bpy.types.Panel):
    bl_label = "Scaffold"
    bl_idname = "SCAFFOLD_PT_panel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Scaffold'

    def draw(self, context):
        layout = self.layout
        props = context.scene.scaffold_props

        box = layout.box()
        box.label(text="Size in Sections")
        box.prop(props, "width_sections")
        box.prop(props, "depth_sections")
        box.prop(props, "height_sections")
        box.prop(props, "asset_quality")
        box.prop(props, "ground_floor_start")
        box.prop(props, "floor_levels")
        box.prop(props, "use_ladder")
        if props.use_ladder:
            box.prop(props, "ladder_side")
        box.prop(props, "add_roof")

        box = layout.box()
        box.label(text="Actions")
        box.operator("scaffold.generate", icon='ADD')

        row = box.row(align=True)
        row.operator("scaffold.delete_last", icon='TRASH')
        row.operator("scaffold.delete_all", icon='X')
        box.operator("scaffold.export_last_obj", icon='EXPORT')

        gens = get_generation_collections()
        info = layout.box()
        info.label(text=f"Generated sets: {len(gens)}")
        if gens:
            info.label(text=f"Last: {gens[-1].name}")


# ========= REGISTER =========
classes = (
    ScaffoldProperties,
    SCAFFOLD_OT_generate,
    SCAFFOLD_OT_delete_last,
    SCAFFOLD_OT_delete_all,
    SCAFFOLD_OT_export_last_obj,
    SCAFFOLD_PT_panel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.scaffold_props = bpy.props.PointerProperty(type=ScaffoldProperties)


def unregister():
    del bpy.types.Scene.scaffold_props
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)


if __name__ == "__main__":
    register()

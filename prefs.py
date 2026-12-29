"""别馆偏好与原侧栏快捷键。沿用包标识和用户已有字段。"""
import bpy
from bpy.types import AddonPreferences, PropertyGroup
from bpy.props import BoolProperty, StringProperty, CollectionProperty, IntProperty

from .ui.bekkan.prefs import MODULES


def _switch_sidebar_category():
    """打开当前屏幕所有 3D 视图的别馆页签。"""
    from .core.addonmanager.common import TOOLS_CATEGORY

    screen = bpy.context.screen
    if not screen:
        return
    for area in screen.areas:
        if area.type != 'VIEW_3D':
            continue
        space = area.spaces.active
        if not space or space.type != 'VIEW_3D':
            continue
        # 确保 N 面板打开
        space.show_region_ui = True
        for region in area.regions:
            if region.type == 'UI':
                try:
                    region.active_panel_category = TOOLS_CATEGORY
                    region.tag_redraw()
                except Exception:
                    pass
                break


class WM_OT_toggle_pond_bekkan_sidebar(bpy.types.Operator):
    """打开别馆，已在该页时保持显示。"""
    bl_idname = "wm.toggle_pond_bekkan_sidebar_visn"
    bl_label = "呼出别馆面板"
    bl_options = {'REGISTER'}

    def execute(self, context):
        _switch_sidebar_category()
        return {'FINISHED'}


class ADDONMANAGER_CategoryExcludeItem(PropertyGroup):
    name: StringProperty(name="Category Name")
    exclude: BoolProperty(
        name="Exclude",
        description="Exclude this category from the addon manager",
        default=False
    )


class PondBekkanPreferences(AddonPreferences):
    bl_idname = __package__

    fotosketcher_folder: StringProperty(
        name='FotoSketcher 文件夹',
        description='包含 FotoSketcher.exe 的文件夹；留空或路径失效时下次运行会重新选择',
        subtype='DIR_PATH', default=''
    )

    # ── 颈椎拯救者设置（原 AddonManager/preferences.py 字段） ──
    # 这些字段不再显示在偏好面板中，默认值即写死配置。
    favorite_categories: StringProperty(
        name="收藏的类别",
        description="收藏的类别列表，用逗号分隔",
        default=""
    )
    auto_restore_on_exit: BoolProperty(
        name="退出时自动恢复面板",
        description="关闭Blender或打开新文件时自动将面板恢复到原始类别",
        default=True
    )
    auto_restore_on_new_file: BoolProperty(
        name="打开新文件时自动恢复面板",
        description="打开新文件时自动将面板恢复到原始类别",
        default=True
    )
    excluded_categories: StringProperty(
        name="默认排除的类别",
        description="始终排除的基础类别，用逗号分隔",
        default="Item,Tool,View,Create,Relations,Edit,Physics,Grease Pencil"
    )
    additional_excluded_categories: StringProperty(
        name="额外排除的类别",
        description="通过UI选择排除的额外类别",
        default=""
    )
    show_category_list: BoolProperty(
        name="显示类别列表",
        description="展开/折叠类别列表",
        default=False
    )
    columns_count: IntProperty(
        name="列数",
        description="类别列表显示的列数",
        default=3,
        min=1,
        max=5
    )
    available_categories: CollectionProperty(type=ADDONMANAGER_CategoryExcludeItem)

    # ── draw ──

    def draw(self, context):
        box = self.layout.box()
        box.label(text="别馆模块开关（关掉的模块不在「别馆」页显示）", icon='PREFERENCES')
        grid = box.grid_flow(row_major=True, columns=4, even_columns=True,
                             even_rows=True, align=True)
        for key, label in MODULES:
            grid.prop(self, key, text=label, toggle=True)


for _key, _label in MODULES:
    PondBekkanPreferences.__annotations__[_key] = BoolProperty(
        name=_label, default=True)


_classes = (
    ADDONMANAGER_CategoryExcludeItem,
    PondBekkanPreferences,
    WM_OT_toggle_pond_bekkan_sidebar,
)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_classes):
        if cls.is_registered:
            bpy.utils.unregister_class(cls)

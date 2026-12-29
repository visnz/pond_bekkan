"""工程检查父面板优先，管理器最后接入、最先恢复第三方面板。"""
from ...lifecycle import Registry
from . import (snapshot_panel, analyzer_panel, light_compose_panel,
               lightdesk_panel, unselectable_panel, decals_panel, panels, outline_panel, addonmanager_panel,
               shader_panel, geometry_panel, print_panel, motionstyle_panel)
from ...core import addonmanager as _am_core

_panels = Registry((
    snapshot_panel, analyzer_panel, light_compose_panel, lightdesk_panel,
    unselectable_panel, decals_panel, panels, outline_panel, shader_panel,
    geometry_panel, print_panel, motionstyle_panel,
    _am_core, addonmanager_panel,
), isolate=True)

register = _panels.register
unregister = _panels.unregister

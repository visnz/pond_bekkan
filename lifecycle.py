"""插件、功能和面板共用的有序注册。仅释放本轮参与注册的模块。"""
import traceback


class Registry:
    """核心失败时回退，面板可以选择逐项隔离失败。"""

    def __init__(self, modules, *, isolate=False):
        self.modules = tuple(modules)
        self.isolate = isolate
        self._active = []

    def register(self):
        if self._active:
            return
        for module in self.modules:
            try:
                module.register()
            except Exception:
                # 部分模块可能已经挂接了属性、菜单或回调。
                try:
                    module.unregister()
                except Exception:
                    traceback.print_exc()
                if self.isolate:
                    print(f"[PondBekkan] 面板注册失败 {module.__name__}")
                    traceback.print_exc()
                    continue
                try:
                    self.unregister()
                except Exception:
                    traceback.print_exc()
                raise
            self._active.append(module)

    def unregister(self):
        # 单个模块出错时仍需完成其余模块的恢复和释放。
        failure = None
        while self._active:
            module = self._active.pop()
            try:
                module.unregister()
            except Exception as exc:
                if failure is None:
                    failure = exc
                print(f"[PondBekkan] 注销失败 {module.__name__}")
                traceback.print_exc()
        if failure is not None and not self.isolate:
            raise failure

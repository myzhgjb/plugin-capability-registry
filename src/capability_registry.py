"""插件能力注册表 (Plugin Capability Registry).

参考 deepseek-harness ("Everything is a Plugin") 与 HarnessRouter 的统一接口思想，
用纯标准库实现功能聚焦版本：插件可以声明自己提供的能力 (capability) 与依赖，
注册表负责发现、校验、依赖拓扑排序、按能力路由选择，以及执行前的契约门禁。

设计目标：
- 每个插件声明 provides / requires / version / 输入契约。
- 注册表检测能力冲突、循环依赖、缺失依赖。
- resolve(capability) 按优先级 + 版本选出可用插件。
- 纯标准库，Windows + Python 3.13 直接运行。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set


class RegistryError(Exception):
    """注册表校验失败。"""


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------

@dataclass
class Capability:
    """一项能力的声明：名称 + 输入字段契约 + 风险等级。"""

    name: str
    inputs: List[str] = field(default_factory=list)
    risk: str = "low"  # low / medium / high

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("capability name 不能为空")
        if self.risk not in ("low", "medium", "high"):
            raise ValueError(f"未知风险等级: {self.risk}")

    def matches(self, provided: Dict[str, object]) -> List[str]:
        """检查提供的数据是否满足输入契约，返回缺失字段列表。"""
        return [k for k in self.inputs if k not in provided]


@dataclass
class Plugin:
    """一个插件的清单。"""

    name: str
    version: str
    provides: List[Capability]
    requires: List[str] = field(default_factory=list)
    priority: int = 0
    enabled: bool = True
    handler: Optional[Callable] = None
    registered_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("plugin name 不能为空")
        if not self.version.strip():
            raise ValueError("plugin version 不能为空")

    def capability_names(self) -> List[str]:
        return [c.name for c in self.provides]

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("handler", None)
        return d


def parse_version(v: str) -> tuple:
    """把 '1.2.3' 解析成可比较的元组；非数字段按 0 处理。"""
    parts = []
    for seg in v.strip().lstrip("v").split("."):
        digits = "".join(ch for ch in seg if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


# ---------------------------------------------------------------------------
# 核心：注册表
# ---------------------------------------------------------------------------

class CapabilityRegistry:
    """插件能力注册表。"""

    def __init__(self) -> None:
        self._plugins: Dict[str, Plugin] = {}
        self._cap_index: Dict[str, List[str]] = {}

    # ---- 注册与索引 -------------------------------------------------------

    def register(self, plugin: Plugin) -> None:
        """注册插件并重建能力索引。同名插件保留版本较高者。"""
        existing = self._plugins.get(plugin.name)
        if existing and parse_version(existing.version) >= parse_version(plugin.version):
            raise RegistryError(f"插件 {plugin.name} 已存在且版本不低于 {plugin.version}")
        self._plugins[plugin.name] = plugin
        self._rebuild_index()

    def unregister(self, name: str) -> bool:
        """注销插件，返回是否成功。"""
        if name not in self._plugins:
            return False
        del self._plugins[name]
        self._rebuild_index()
        return True

    def _rebuild_index(self) -> None:
        self._cap_index = {}
        for name, plugin in self._plugins.items():
            for cap in plugin.provides:
                self._cap_index.setdefault(cap.name, []).append(name)

    # ---- 查询 -------------------------------------------------------------

    def get(self, name: str) -> Optional[Plugin]:
        return self._plugins.get(name)

    def plugins(self) -> List[Plugin]:
        return list(self._plugins.values())

    def providers(self, capability: str) -> List[Plugin]:
        """列出提供某能力的所有插件，按优先级降序。"""
        names = self._cap_index.get(capability, [])
        found = [self._plugins[n] for n in names if n in self._plugins]
        return sorted(found, key=lambda p: (-p.priority, parse_version(p.version)), reverse=False)

    def has_capability(self, capability: str) -> bool:
        return capability in self._cap_index

    def resolve(self, capability: str, enabled_only: bool = True) -> Optional[Plugin]:
        """按能力路由选出一个插件：仅启用、优先级高、版本新者胜出。"""
        candidates = self.providers(capability)
        if enabled_only:
            candidates = [p for p in candidates if p.enabled]
        if not candidates:
            return None
        return max(
            candidates,
            key=lambda p: (p.priority, parse_version(p.version), -p.registered_at),
        )

    # ---- 校验 -------------------------------------------------------------

    def detect_conflicts(self) -> List[str]:
        """检测高优先级能力被多个插件提供的情况（返回冲突能力名）。"""
        conflicts = []
        for cap, names in self._cap_index.items():
            active = [n for n in names if self._plugins[n].enabled]
            if len(active) > 1:
                prios = {self._plugins[n].priority for n in active}
                # 只有优先级相同的才视为真冲突，否则 resolve 能裁决
                if len(prios) < len(active):
                    conflicts.append(cap)
        return sorted(conflicts)

    def missing_dependencies(self) -> Dict[str, List[str]]:
        """返回每个插件缺失的依赖能力映射。"""
        result: Dict[str, List[str]] = {}
        for name, plugin in self._plugins.items():
            if not plugin.enabled:
                continue
            missing = [dep for dep in plugin.requires if not self.has_capability(dep)]
            if missing:
                result[name] = missing
        return result

    def topological_order(self) -> List[str]:
        """依赖拓扑排序（依赖的能力必须由其他插件提供）。无环则返回可加载顺序。"""
        # 构建 插件 -> 它依赖的插件 的边
        dep_edges: Dict[str, Set[str]] = {name: set() for name in self._plugins}
        for name, plugin in self._plugins.items():
            for dep_cap in plugin.requires:
                for provider in self._cap_index.get(dep_cap, []):
                    if provider != name:
                        dep_edges[name].add(provider)

        visited: Dict[str, int] = {}
        order: List[str] = []

        def visit(node: str) -> None:
            state = visited.get(node, 0)
            if state == 1:
                raise RegistryError(f"检测到循环依赖，涉及插件 {node}")
            if state == 2:
                return
            visited[node] = 1
            for dep in sorted(dep_edges[node]):
                visit(dep)
            visited[node] = 2
            order.append(node)

        for name in sorted(self._plugins):
            visit(name)
        return order

    def validate(self) -> None:
        """完整校验：缺失依赖、循环依赖、能力冲突。任一失败抛异常。"""
        missing = self.missing_dependencies()
        if missing:
            raise RegistryError(f"缺失依赖: {missing}")
        self.topological_order()  # 循环依赖会抛错
        conflicts = self.detect_conflicts()
        if conflicts:
            raise RegistryError(f"能力冲突: {conflicts}")

    # ---- 执行门禁 ---------------------------------------------------------

    def invoke(self, capability: str, payload: Dict[str, object]) -> dict:
        """按能力路由并调用插件 handler，执行前做输入契约校验。"""
        plugin = self.resolve(capability)
        if plugin is None:
            raise RegistryError(f"没有可用插件提供能力: {capability}")
        cap = next((c for c in plugin.provides if c.name == capability), None)
        if cap is None:
            raise RegistryError("内部错误：解析出的插件未提供该能力")
        missing = cap.matches(payload)
        if missing:
            raise RegistryError(f"输入契约不满足，缺少字段: {missing}")
        if plugin.handler is None:
            return {"plugin": plugin.name, "capability": capability, "status": "no-handler"}
        result = plugin.handler(payload)
        return {
            "plugin": plugin.name,
            "version": plugin.version,
            "capability": capability,
            "result": result,
        }

    def enable(self, name: str, enabled: bool = True) -> None:
        p = self.get(name)
        if p is None:
            raise RegistryError(f"插件不存在: {name}")
        p.enabled = enabled

    def export_manifest(self) -> dict:
        """导出注册表清单（序列化，不含 handler）。"""
        return {
            "count": len(self._plugins),
            "capabilities": sorted(self._cap_index.keys()),
            "plugins": [p.to_dict() for p in self._plugins.values()],
        }

    def save(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(
            json.dumps(self.export_manifest(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------

def build_demo_registry() -> CapabilityRegistry:
    reg = CapabilityRegistry()
    reg.register(Plugin(
        name="search-http", version="1.2.0",
        provides=[Capability("web.search", ["query"], "low")],
        priority=5,
        handler=lambda p: {"hits": len(p["query"])},
    ))
    reg.register(Plugin(
        name="search-cache", version="1.0.0",
        provides=[Capability("web.search", ["query"], "low")],
        priority=2,
        handler=lambda p: {"cached": True},
    ))
    reg.register(Plugin(
        name="summarizer", version="2.1.0",
        provides=[Capability("text.summarize", ["text"], "medium")],
        requires=["web.search"], priority=3,
        handler=lambda p: {"summary": p["text"][:20] + "..."},
    ))
    reg.register(Plugin(
        name="shell-exec", version="0.9.0",
        provides=[Capability("shell.exec", ["command"], "high")],
        priority=1, enabled=False,
        handler=lambda p: {"executed": p["command"]},
    ))
    return reg


def demo() -> None:
    print("=== 插件能力注册表 · 真实运行 ===")
    reg = build_demo_registry()
    print(f"[1] 已注册插件数: {len(reg.plugins())}")
    print(f"[2] 能力索引: {sorted(reg._cap_index.keys())}")

    print("\n[3] 能力路由:")
    for cap in ["web.search", "text.summarize", "shell.exec"]:
        chosen = reg.resolve(cap)
        print(f"    {cap} -> {chosen.name if chosen else 'None'}")

    print("\n[4] 插件调用 (含输入契约校验):")
    print("   ", reg.invoke("web.search", {"query": "agent framework"}))
    print("   ", reg.invoke("text.summarize", {"text": "这是一段很长的文本用于演示摘要功能"}))
    try:
        reg.invoke("web.search", {"wrong_key": 1})
    except RegistryError as e:
        print(f"    契约门禁拦截: {e}")

    print("\n[5] 校验:")
    print(f"    缺失依赖: {reg.missing_dependencies()}")
    print(f"    能力冲突: {reg.detect_conflicts()}")
    print(f"    拓扑加载顺序: {reg.topological_order()}")

    print("\n[6] 循环依赖检测:")
    cyc = CapabilityRegistry()
    cyc.register(Plugin("a", "1.0", [Capability("cap.a", [], "low")], requires=["cap.b"]))
    cyc.register(Plugin("b", "1.0", [Capability("cap.b", [], "low")], requires=["cap.a"]))
    try:
        cyc.topological_order()
    except RegistryError as e:
        print(f"    已拦截: {e}")

    print("\n[7] 版本比较:")
    print(f"    1.10.0 > 1.2.0 : {parse_version('1.10.0') > parse_version('1.2.0')}")


if __name__ == "__main__":
    demo()

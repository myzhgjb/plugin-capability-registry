import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from capability_registry import (
    Capability, Plugin, CapabilityRegistry, RegistryError,
    parse_version, build_demo_registry,
)


class TestCapability(unittest.TestCase):
    def test_empty_name_rejected(self):
        with self.assertRaises(ValueError):
            Capability("")

    def test_bad_risk_rejected(self):
        with self.assertRaises(ValueError):
            Capability("x", risk="critical")

    def test_matches_missing_fields(self):
        cap = Capability("x", ["query", "limit"])
        self.assertEqual(cap.matches({"query": "a"}), ["limit"])

    def test_matches_all_present(self):
        cap = Capability("x", ["query"])
        self.assertEqual(cap.matches({"query": "a"}), [])


class TestVersion(unittest.TestCase):
    def test_numeric_compare(self):
        self.assertTrue(parse_version("1.10.0") > parse_version("1.2.0"))

    def test_v_prefix(self):
        self.assertEqual(parse_version("v2.0.1"), (2, 0, 1))


class TestRegistry(unittest.TestCase):
    def setUp(self):
        self.reg = build_demo_registry()

    def test_registered_count(self):
        self.assertEqual(len(self.reg.plugins()), 4)

    def test_capability_index(self):
        self.assertTrue(self.reg.has_capability("web.search"))
        self.assertFalse(self.reg.has_capability("nope"))

    def test_resolve_by_priority(self):
        self.assertEqual(self.reg.resolve("web.search").name, "search-http")

    def test_resolve_disabled(self):
        self.assertIsNone(self.reg.resolve("shell.exec"))

    def test_providers_sorted(self):
        names = [p.name for p in self.reg.providers("web.search")]
        self.assertEqual(names[0], "search-http")

    def test_invoke_success(self):
        out = self.reg.invoke("web.search", {"query": "abc"})
        self.assertEqual(out["plugin"], "search-http")

    def test_invoke_contract_gate(self):
        with self.assertRaises(RegistryError):
            self.reg.invoke("web.search", {"wrong": 1})

    def test_invoke_unknown_capability(self):
        with self.assertRaises(RegistryError):
            self.reg.invoke("nope", {})

    def test_missing_deps_empty(self):
        self.assertEqual(self.reg.missing_dependencies(), {})

    def test_topo_order(self):
        order = self.reg.topological_order()
        self.assertLess(order.index("search-http"), order.index("summarizer"))

    def test_cycle_detected(self):
        r = CapabilityRegistry()
        r.register(Plugin("a", "1.0", [Capability("a", [], "low")], requires=["b"]))
        r.register(Plugin("b", "1.0", [Capability("b", [], "low")], requires=["a"]))
        with self.assertRaises(RegistryError):
            r.topological_order()

    def test_missing_dep_detected(self):
        r = CapabilityRegistry()
        r.register(Plugin("x", "1.0", [Capability("x", [], "low")], requires=["ghost"]))
        self.assertIn("x", r.missing_dependencies())

    def test_duplicate_higher_version_wins(self):
        r = CapabilityRegistry()
        r.register(Plugin("p", "1.0", [Capability("c", [], "low")]))
        r.register(Plugin("p", "2.0", [Capability("c", [], "low")]))
        self.assertEqual(r.get("p").version, "2.0")

    def test_unregister(self):
        reg = build_demo_registry()
        self.assertTrue(reg.unregister("search-http"))
        self.assertFalse(reg.unregister("search-http"))

    def test_enable_toggle(self):
        self.reg.enable("shell-exec", True)
        self.assertIsNotNone(self.reg.resolve("shell.exec"))


if __name__ == "__main__":
    unittest.main()

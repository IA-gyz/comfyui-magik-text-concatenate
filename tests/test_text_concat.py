"""Unit tests for comfyui-magik-text-concatenate (backend).

Run from the pack directory with either:
    python -m unittest discover tests
    python -m pytest tests

The pack has no ComfyUI-core or third-party dependencies, so these tests run
with any Python >= 3.10 (verified against the dev-venv 3.14 interpreter).
"""
import importlib.util
import re
import sys
import unittest
from pathlib import Path

PACK_ROOT = Path(__file__).resolve().parent.parent
if str(PACK_ROOT) not in sys.path:
    sys.path.insert(0, str(PACK_ROOT))

from magik_text_concatenate import (  # noqa: E402
    NODE_CLASS_MAPPINGS,
    NODE_DISPLAY_NAME_MAPPINGS,
    MagikTextConcat,
    MagikText3xConcat,
    MagikText9xConcat,
    _join_texts,
)

ALL_CLASSES = {
    "Magik_Text_Concat": MagikTextConcat,
    "Magik_Text_3x_Concat": MagikText3xConcat,
    "Magik_Text_9x_Concat": MagikText9xConcat,
}


def _required_defaults(cls):
    """Map of required-input name -> default value from INPUT_TYPES()."""
    return {
        name: spec[1].get("default")
        for name, spec in cls.INPUT_TYPES()["required"].items()
    }


class TestJoinTexts(unittest.TestCase):
    def test_joins_with_delimiter(self):
        self.assertEqual(_join_texts(["foo", "bar"], ", "), "foo, bar")

    def test_empty_delimiter_concatenates(self):
        self.assertEqual(_join_texts(["foo", "bar"], ""), "foobar")

    def test_none_becomes_empty_string(self):
        self.assertEqual(_join_texts(["a", None, "b"], ","), "a,,b")

    def test_literal_undefined_becomes_empty_string(self):
        self.assertEqual(_join_texts(["a", "undefined", "b"], ","), "a,,b")

    def test_empty_inputs_keep_position_and_delimiters(self):
        self.assertEqual(_join_texts(["", "", ""], ","), ",,")
        self.assertEqual(_join_texts(["a", "", "b"], ","), "a,,b")

    def test_backslash_n_delimiter_becomes_newline(self):
        self.assertEqual(_join_texts(["a", "b"], "\\n"), "a\nb")

    def test_real_newline_delimiter_untouched(self):
        self.assertEqual(_join_texts(["a", "b"], "\n"), "a\nb")

    def test_single_element(self):
        self.assertEqual(_join_texts(["solo"], ","), "solo")

    def test_multiline_text_preserved(self):
        self.assertEqual(_join_texts(["line1\nline2", "x"], "|"), "line1\nline2|x")


class TestNodeContracts(unittest.TestCase):
    def test_registered_classes_match_mappings(self):
        self.assertEqual(NODE_CLASS_MAPPINGS, ALL_CLASSES)
        self.assertEqual(set(NODE_DISPLAY_NAME_MAPPINGS), set(NODE_CLASS_MAPPINGS))

    def test_shared_contract(self):
        for name, cls in ALL_CLASSES.items():
            with self.subTest(node=name):
                self.assertEqual(cls.RETURN_TYPES, ("STRING",))
                self.assertEqual(cls.RETURN_NAMES, ("concat",))
                self.assertEqual(cls.FUNCTION, "concat_text")
                self.assertEqual(cls.CATEGORY, "Magik/text")
                required = cls.INPUT_TYPES()["required"]
                # only "required" inputs may exist; this pack declares none optional
                self.assertNotIn("optional", cls.INPUT_TYPES())

    def test_text_inputs_are_multiline_with_dynamic_prompts_off(self):
        for name, cls in ALL_CLASSES.items():
            with self.subTest(node=name):
                required = cls.INPUT_TYPES()["required"]
                for key, spec in required.items():
                    if re.fullmatch(r"text\d+", key):
                        self.assertEqual(spec[0], "STRING", key)
                        self.assertTrue(spec[1].get("multiline"), key)
                        self.assertFalse(spec[1].get("dynamicPrompts"), key)

    def test_execution_returns_single_tuple(self):
        out = MagikTextConcat().concat_text(text1="a", text2="b", delimiter="-")
        self.assertIsInstance(out, tuple)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0], "a-b")

    def test_backend_ignores_dynamic_prompts_toggle(self):
        # The toggle is a required input but must not change backend output:
        # resolution happens in the frontend serializer (js/dynamic_prompts.js).
        out = MagikTextConcat().concat_text(
            text1="{a|b}", text2="x", delimiter="|", **{"Enable Dynamic Prompts": True}
        )
        self.assertEqual(out, ("{a|b}|x",))

    def test_missing_kwargs_fall_back_to_defaults(self):
        out = MagikText9xConcat().concat_text(text1="only")
        self.assertEqual(out, ("only" + "," * 8,))  # 9 inputs -> 8 commas

    def test_defaults_match_documented_values(self):
        self.assertEqual(
            {k: _required_defaults(MagikTextConcat)[k]
             for k in ("Enable Dynamic Prompts", "delimiter")},
            {"Enable Dynamic Prompts": False, "delimiter": ""},
        )
        self.assertEqual(
            {k: _required_defaults(MagikText3xConcat)[k]
             for k in ("Enable Dynamic Prompts", "delimiter")},
            {"Enable Dynamic Prompts": False, "delimiter": ""},
        )
        self.assertEqual(
            {k: _required_defaults(MagikText9xConcat)[k]
             for k in ("Enable Dynamic Prompts", "delimiter")},
            {"Enable Dynamic Prompts": True, "delimiter": ","},
        )

    def test_js_default_map_matches_backend_defaults(self):
        # Guard against the frontend NODES map drifting from INPUT_TYPES.
        js = (PACK_ROOT / "js" / "dynamic_prompts.js").read_text(encoding="utf-8")
        block = re.search(r"const NODES = \{(.*?)\};", js, re.S)
        self.assertIsNotNone(block, "NODES map not found in js/dynamic_prompts.js")
        js_defaults = dict(
            re.findall(r'"(\w+)":\s*(true|false)', block.group(1))
        )
        js_defaults = {k: v == "true" for k, v in js_defaults.items()}
        self.assertEqual(set(js_defaults), set(ALL_CLASSES))
        for name, cls in ALL_CLASSES.items():
            with self.subTest(node=name):
                backend = _required_defaults(cls)
                self.assertEqual(
                    js_defaults[name], backend["Enable Dynamic Prompts"],
                    f"{name}: toggle default drift between JS and backend",
                )


class TestPackageInit(unittest.TestCase):
    def test_init_reexports_and_web_directory(self):
        # Load __init__.py as a package so its relative import resolves.
        spec = importlib.util.spec_from_file_location(
            "magik_text_concatenate_pkg",
            PACK_ROOT / "__init__.py",
            submodule_search_locations=[str(PACK_ROOT)],
        )
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module  # relative import needs the parent registered
        spec.loader.exec_module(module)
        self.assertEqual(module.WEB_DIRECTORY, "./js")
        # the package re-imports magik_text_concatenate under a second module
        # name, so compare by node IDs rather than class object identity
        self.assertEqual(set(module.NODE_CLASS_MAPPINGS), set(NODE_CLASS_MAPPINGS))
        self.assertEqual(
            module.NODE_DISPLAY_NAME_MAPPINGS, NODE_DISPLAY_NAME_MAPPINGS
        )
        self.assertIn("NODE_CLASS_MAPPINGS", module.__all__)
        self.assertIn("WEB_DIRECTORY", module.__all__)


if __name__ == "__main__":
    unittest.main()
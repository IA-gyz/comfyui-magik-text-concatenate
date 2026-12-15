// Frontend tests for js/dynamic_prompts.js.
//
// The real extension module is copied into a temp tree with a mock
// scripts/app.js (matching the "../../scripts/app.js" import), imported as
// ESM, and driven through nodeCreated()/serializeValue() exactly like the
// ComfyUI frontend would at queue time.
//   node tests/test_dynamic_prompts.mjs
import assert from "node:assert/strict";
import { cpSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const PACK_ROOT = fileURLToPath(new URL("..", import.meta.url));

// --- temp tree: <tmp>/scripts/app.js (mock) + <tmp>/web/js/<ext copy> ---
const tmp = mkdtempSync(join(tmpdir(), "magik-textconcat-"));
try {
    mkdirSync(join(tmp, "scripts"), { recursive: true });
mkdirSync(join(tmp, "web", "js"), { recursive: true });
writeFileSync(join(tmp, "scripts", "app.js"),
    "export const app = { registerExtension(ext) { globalThis.__magikExt = ext; } };\n");
cpSync(join(PACK_ROOT, "js", "dynamic_prompts.js"), join(tmp, "web", "js", "dynamic_prompts.js"));

await import(pathToFileURL(join(tmp, "web", "js", "dynamic_prompts.js")).href);
const ext = globalThis.__magikExt;
assert.ok(ext, "extension was not registered via app.registerExtension");
assert.equal(ext.name, "Magik.TextConcat.DynamicPrompts");

// --- helpers ---------------------------------------------------------------

function makeNode(comfyClass, toggleValue, textValue) {
    const widgets = [
        { name: "text1", value: textValue, dynamicPrompts: true },
        { name: "text2", value: "keep", dynamicPrompts: true },
        { name: "Enable Dynamic Prompts", value: toggleValue },
        { name: "delimiter", value: ", " },
    ];
    if (toggleValue === undefined) widgets.splice(2, 1); // simulate missing toggle
    return { comfyClass, widgets };
}

// Runs nodeCreated + serializeValue(text1) and returns {out, apiValues}.
function serializeText1(node, apiValues) {
    ext.nodeCreated(node);
    const w = node.widgets.find((x) => x.name === "text1");
    const out = w.serializeValue({ widgets_values: apiValues }, 0);
    return { out, apiValues, widget: w };
}

// --- tests -----------------------------------------------------------------

// 1. foreign nodes are untouched
{
    const node = { comfyClass: "SomeOtherNode", widgets: [{ name: "text1", value: "{a|b}", dynamicPrompts: true }] };
    ext.nodeCreated(node);
    assert.equal(node.widgets[0].dynamicPrompts, true);
    assert.equal(node.widgets[0].serializeValue, undefined);
}

// 2. non-text widgets are untouched
{
    const node = makeNode("Magik_Text_Concat", true, "{a|b}");
    ext.nodeCreated(node);
    const delim = node.widgets.find((w) => w.name === "delimiter");
    assert.equal(delim.serializeValue, undefined);
    const toggle = node.widgets.find((w) => w.name === "Enable Dynamic Prompts");
    assert.equal(toggle.serializeValue, undefined);
}

// 3. toggle OFF -> raw passthrough, value not rewritten in the API prompt
{
    const node = makeNode("Magik_Text_Concat", false, "{a|b}");
    const api = ["{a|b}", "keep", false, ", "];
    const { out, apiValues } = serializeText1(node, api.slice());
    assert.equal(out, "{a|b}");
    assert.equal(apiValues[0], "{a|b}");
}

// 4. toggle ON -> resolved to one of the choices, written into API values
{
    const node = makeNode("Magik_Text_Concat", true, "{red|blue|green}");
    const choices = new Set(["red", "blue", "green"]);
    const api = ["", "keep", true, ", "];
    for (let i = 0; i < 100; i += 1) {
        const { out, apiValues } = serializeText1(node, api.slice());
        assert.ok(choices.has(out), `unexpected resolution: ${out}`);
        assert.equal(apiValues[0], out); // API prompt carries the resolved text
    }
}

// 5. single-choice group resolves deterministically
{
    const node = makeNode("Magik_Text_3x_Concat", true, "x{only}y");
    const { out } = serializeText1(node, ["", "", "", true, ""]);
    assert.equal(out, "xonlyy");
}

// 6. nested groups
{
    const node = makeNode("Magik_Text_9x_Concat", true, "a{b|{c|d}}e");
    for (let i = 0; i < 50; i += 1) {
        const { out } = serializeText1(node, new Array(11).fill(""));
        assert.match(out, /^a(b|[cd])e$/, `unexpected nested resolution: ${out}`);
    }
}

// 7. escapes: backslash removed, escaped char kept literal
{
    const node = makeNode("Magik_Text_Concat", true, "\\{a|b\\} and a\\\\b");
    const { out } = serializeText1(node, ["", "", true, ""]);
    assert.equal(out, "{a|b} and a\\b");
}

// 8. unclosed group stays literal
{
    const node = makeNode("Magik_Text_Concat", true, "pre {a|b post");
    const { out } = serializeText1(node, ["", "", true, ""]);
    assert.equal(out, "pre {a|b post");
}

// 9. non-string widget values pass through (connected-string conversion)
{
    const node = makeNode("Magik_Text_Concat", true, 42);
    const { out } = serializeText1(node, ["", "", true, ""]);
    assert.equal(out, 42);
}

// 10. missing toggle widget -> per-class default from the NODES map
//     (2x default off: raw; 9x default on: resolved)
{
    const node2 = makeNode("Magik_Text_Concat", undefined, "{a|b}");
    const { out: out2 } = serializeText1(node2, ["", "", "", ""]);
    assert.equal(out2, "{a|b}");

    const node9 = makeNode("Magik_Text_9x_Concat", undefined, "{a|b}");
    const { out: out9 } = serializeText1(node9, new Array(11).fill(""));
    assert.ok(out9 === "a" || out9 === "b", `unexpected: ${out9}`);
}

// 11. text widgets get dynamicPrompts=false set on creation
{
    const node = makeNode("Magik_Text_3x_Concat", false, "t");
    ext.nodeCreated(node);
    for (const w of node.widgets) {
        if (/^text\d+$/.test(w.name)) assert.equal(w.dynamicPrompts, false);
    }
}

console.log("test_dynamic_prompts.mjs: all 11 scenarios passed");
} finally {
    rmSync(tmp, { recursive: true, force: true });
}
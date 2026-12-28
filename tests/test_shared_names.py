"""The window is put together from several classes, which must not reuse a name."""

import ast
from collections import defaultdict
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / "src"
PARTS = {
    "PDFEditorApp", "WorkspaceUI", "EditToolbar", "PageThumbnails", "TextSearch",
    "SignatureTool", "FormFilling", "PrintTool", "SearchableTool",
}


def test_parts_of_the_window_do_not_share_names():
    methods, values = defaultdict(list), set()
    found = set()
    for path in SOURCE.glob("*.py"):
        for part in ast.parse(path.read_text(encoding="utf-8")).body:
            if not isinstance(part, ast.ClassDef) or part.name not in PARTS:
                continue
            found.add(part.name)
            for node in part.body:
                if isinstance(node, ast.FunctionDef):
                    methods[node.name].append(part.name)
            values |= {
                node.attr for node in ast.walk(part)
                if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store)
                and isinstance(node.value, ast.Name) and node.value.id == "self"
            }
    assert found == PARTS
    assert {name: parts for name, parts in methods.items() if len(parts) > 1} == {}
    assert values & set(methods) == set()

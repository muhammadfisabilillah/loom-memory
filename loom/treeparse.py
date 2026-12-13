"""Optional tree-sitter parsing for Go, Rust, Java, and JS/TS.

If the `tree-sitter` grammars are not installed (extra: `loom-context-graph[treesitter]`),
`parse_tree` returns None and ingestion falls back to the regex parsers.
The walker is hand-rolled per language (node types probed against the real
grammars): it collects symbols, raw imports, calls attributed to the
enclosing function, and inheritance pairs.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ParsedFile:
    symbols: list[tuple[str, str, int]] = field(default_factory=list)  # (name, kind, line)
    imports: list[str] = field(default_factory=list)  # raw, unresolved specs
    calls: list[tuple[str, str]] = field(default_factory=list)  # (caller, callee)
    inherits: list[tuple[str, str]] = field(default_factory=list)  # (child, parent)


_GRAMMAR_MODULES = {
    "go": ("tree_sitter_go", "language"),
    "rust": ("tree_sitter_rust", "language"),
    "java": ("tree_sitter_java", "language"),
    "javascript": ("tree_sitter_javascript", "language"),
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "tsx": ("tree_sitter_typescript", "language_tsx"),
}

_parsers: dict[str, object] = {}
_unavailable: set[str] = set()


def _parser(lang_key: str):
    if lang_key in _parsers:
        return _parsers[lang_key]
    if lang_key in _unavailable:
        return None
    try:
        import tree_sitter
        import importlib

        module_name, factory = _GRAMMAR_MODULES[lang_key]
        module = importlib.import_module(module_name)
        language = tree_sitter.Language(getattr(module, factory)())
        parser = tree_sitter.Parser(language)
    except Exception:
        _unavailable.add(lang_key)
        return None
    _parsers[lang_key] = parser
    return parser


def available() -> bool:
    return _parser("go") is not None


def _text(node, src: bytes) -> str:
    return src[node.start_byte:node.end_byte].decode("utf-8", "replace")


def _field(node, name: str):
    return node.child_by_field_name(name)


def _strip_quotes(text: str) -> str:
    return text.strip().strip('"').strip("'")


class _Walker:
    def __init__(self, src: bytes, lang: str):
        self.src = src
        self.lang = lang
        self.out = ParsedFile()

    def text(self, node) -> str:
        return _text(node, self.src) if node is not None else ""

    def symbol(self, name: str, kind: str, node) -> None:
        if name:
            self.out.symbols.append((name, kind, node.start_point[0] + 1))

    def call_name(self, fn_node) -> str:
        """Callee name from a call's function-field node."""
        if fn_node is None:
            return ""
        if fn_node.type in ("identifier", "type_identifier"):
            return self.text(fn_node)
        if fn_node.type == "selector_expression":  # Go: pkg.Func / recv.Method
            fld = _field(fn_node, "field")
            return self.text(fld) if fld is not None else ""
        if fn_node.type == "member_expression":  # JS: obj.method
            fld = _field(fn_node, "property")
            return self.text(fld) if fld is not None else ""
        if fn_node.type == "field_expression":  # Rust: self.method()
            fld = _field(fn_node, "field")
            return self.text(fld) if fld is not None else ""
        if fn_node.type == "scoped_identifier":  # Rust crate::mod::func()
            fld = _field(fn_node, "name")
            return self.text(fld) if fld is not None else ""
        return ""

    def visit(self, node, fn_ctx: str | None = None, cls_ctx: str | None = None,
              impl_ctx: str | None = None):
        t = node.type
        lang = self.lang

        # --- calls (recorded against the enclosing function) ---
        if fn_ctx:
            callee = ""
            if lang in ("go", "rust", "javascript", "typescript", "tsx") and t == "call_expression":
                callee = self.call_name(_field(node, "function"))
            elif lang == "java" and t == "method_invocation":
                callee = self.text(_field(node, "name"))
            if callee:
                self.out.calls.append((fn_ctx, callee))

        # --- imports ---
        if lang == "go" and t == "import_spec":
            self.out.imports.append(_strip_quotes(self.text(_field(node, "path"))))
        elif lang == "rust" and t == "use_declaration":
            arg = _field(node, "argument")
            if arg is not None:
                self.out.imports.append(self.text(arg))
        elif lang == "java" and t == "import_declaration":
            self.out.imports.append(self.text(node).removeprefix("import").strip().removesuffix(";").strip())
        elif lang in ("javascript", "typescript", "tsx") and t == "import_statement":
            self.out.imports.append(_strip_quotes(self.text(_field(node, "source"))))
        elif lang in ("javascript", "typescript", "tsx") and t == "export_statement":
            src_node = _field(node, "source")
            if src_node is not None:
                self.out.imports.append(_strip_quotes(self.text(src_node)))

        # --- symbols / inheritance, and context for children ---
        child_fn, child_cls, child_impl = fn_ctx, cls_ctx, impl_ctx

        if lang == "go" and t == "function_declaration":
            name = self.text(_field(node, "name"))
            self.symbol(name, "function", node)
            child_fn = name or fn_ctx
        elif lang == "go" and t == "method_declaration":
            name = self.text(_field(node, "name"))
            recv = _field(node, "receiver")
            qualified = name
            if recv is not None:
                recv_name = self.text(recv).strip("()").replace("*", "").split()[-1:] or [""]
                qualified = f"{recv_name[0]}.{name}" if recv_name[0] else name
            self.symbol(qualified, "function", node)
            child_fn = qualified
        elif lang == "rust" and t == "function_item":
            name = self.text(_field(node, "name"))
            qualified = f"{impl_ctx}.{name}" if impl_ctx and fn_ctx is None else name
            self.symbol(qualified, "function", node)
            child_fn = qualified or fn_ctx
        elif lang == "rust" and t in ("struct_item", "enum_item", "trait_item", "union_item"):
            self.symbol(self.text(_field(node, "name")), "class", node)
        elif lang == "rust" and t == "impl_item":
            type_node = _field(node, "type")
            trait_node = _field(node, "trait")
            type_name = self.text(type_node) if type_node is not None else ""
            child_impl = type_name or impl_ctx
            if trait_node is not None and type_name:
                trait_text = self.text(trait_node).split("::")[-1].strip()
                self.out.inherits.append((type_name, trait_text))
        elif lang == "java" and t in ("class_declaration", "interface_declaration", "enum_declaration"):
            name = self.text(_field(node, "name"))
            self.symbol(name, "class", node)
            child_cls = name or cls_ctx
            if t == "class_declaration":
                sup = _field(node, "superclass")
                if sup is not None:
                    for child in sup.children:
                        if child.type == "type_identifier":
                            self.out.inherits.append((name, self.text(child)))
                ifaces = _field(node, "interfaces") or _field(node, "super_interfaces")
                if ifaces is not None:
                    for child in ifaces.children:
                        if child.type == "type_identifier":
                            self.out.inherits.append((name, self.text(child)))
        elif lang == "java" and t == "method_declaration":
            name = self.text(_field(node, "name"))
            qualified = f"{cls_ctx}.{name}" if cls_ctx else name
            self.symbol(qualified, "function", node)
            child_fn = qualified
        elif lang in ("javascript", "typescript", "tsx") and t == "function_declaration":
            name = self.text(_field(node, "name"))
            self.symbol(name, "function", node)
            child_fn = name or fn_ctx
        elif lang in ("javascript", "typescript", "tsx") and t == "class_declaration":
            name = self.text(_field(node, "name")) or self.text(_field(node, "name"))  # type_identifier in TS
            if not name:
                name_node = _field(node, "name")
                name = self.text(name_node)
            self.symbol(name, "class", node)
            child_cls = name or cls_ctx
            # JS/TS grammars expose class_heritage without a field name.
            heritage = _field(node, "class_heritage") or next(
                (c for c in node.children if c.type == "class_heritage"), None)
            if heritage is not None and name:
                for child in heritage.children:
                    if child.type in ("identifier", "type_identifier"):
                        self.out.inherits.append((name, self.text(child)))
                    elif child.type in ("implements_clause", "extends_clause"):
                        for sub in child.children:
                            if sub.type in ("identifier", "type_identifier"):
                                self.out.inherits.append((name, self.text(sub)))
        elif lang in ("javascript", "typescript", "tsx") and t == "method_definition":
            name = self.text(_field(node, "name"))
            qualified = f"{cls_ctx}.{name}" if cls_ctx else name
            self.symbol(qualified, "function", node)
            child_fn = qualified
        elif lang in ("javascript", "typescript", "tsx") and t == "variable_declarator":
            value = _field(node, "value")
            if value is not None and value.type in ("arrow_function", "function_expression", "function"):
                name = self.text(_field(node, "name"))
                self.symbol(name, "function", node)
                child_fn = name or fn_ctx
        elif lang in ("typescript", "tsx") and t == "interface_declaration":
            self.symbol(self.text(_field(node, "name")), "class", node)

        for child in node.children:
            self.visit(child, child_fn, child_cls, child_impl if t == "impl_item" else impl_ctx)


def parse_tree(lang_key: str, data: bytes) -> ParsedFile | None:
    """Parse with tree-sitter; None when grammars are unavailable."""
    parser = _parser(lang_key)
    if parser is None:
        return None
    try:
        tree = parser.parse(data)
    except Exception:
        return None
    walker = _Walker(data, lang_key)
    walker.visit(tree.root_node)
    return walker.out

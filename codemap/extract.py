"""Extract symbols and unresolved references from tree-sitter syntax trees."""

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from tree_sitter import Language, Node, Parser
import tree_sitter_c
import tree_sitter_cpp
import tree_sitter_python


GRAMMARS = {"c": tree_sitter_c, "cpp": tree_sitter_cpp, "python": tree_sitter_python}
LANGUAGES = {
    ".py": "python", ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp",
    ".cxx": "cpp", ".hpp": "cpp", ".hh": "cpp", ".hxx": "cpp",
}
CPP_SYNTAX = {
    "class_specifier", "namespace_definition", "namespace_alias_definition",
    "template_declaration", "template_instantiation", "template_type", "template_function",
    "base_class_clause", "qualified_identifier", "reference_declarator",
    "using_declaration", "alias_declaration", "lambda_expression", "operator_cast", "operator_name",
    "linkage_specification", "concept_definition", "for_range_loop", "new_expression", "delete_expression",
}
TYPE_KINDS = {"class_specifier": "class", "struct_specifier": "struct", "enum_specifier": "enum"}
CALLABLE_KINDS = {"function", "method"}
PYTHON_IMPORT_KINDS = {"import_statement", "import_from_statement"}


@dataclass(frozen=True)
class Import:
    module: str
    name: str | None = None
    alias: str | None = None


@dataclass(frozen=True)
class Call:
    name: str
    receiver: tuple[str, ...] = ()


@dataclass(eq=False)
class Symbol:
    kind: str
    qualified: tuple[str, ...]
    span: tuple[int, int]
    signature: str
    parent: "Symbol | None"
    bases: list[str] = field(default_factory=list)
    calls: set[Call] = field(default_factory=set)

    @property
    def name(self) -> str:
        return self.qualified[-1]


@dataclass
class Extraction:
    language: str | None
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[Import] = field(default_factory=list)


@lru_cache
def _language(name: str) -> Language:
    return Language(GRAMMARS[name].language())


def _descendants(node: Node):
    pending = [node]
    while pending:
        current = pending.pop()
        yield current
        pending.extend(reversed(current.named_children))


def _text(node: Node) -> str:
    return node.text.decode("utf-8", errors="replace")


def _simple_name(node: Node | None) -> str:
    """Take the last identifier of a qualified, generic or member name."""
    if node is None:
        return ""
    if node.type in {"identifier", "field_identifier", "type_identifier", "namespace_identifier",
                     "operator_name", "destructor_name", "dotted_name"}:
        return _text(node).rsplit(".", 1)[-1]
    field_name = {
        "attribute": "attribute", "field_expression": "field", "subscript": "value",
        "template_type": "name", "template_function": "name", "template_method": "name",
        "qualified_identifier": "name", "generic_type": "name",
    }.get(node.type)
    if field_name:
        return _simple_name(node.child_by_field_name(field_name))
    if node.type in {"parenthesized_expression", "parenthesized_declarator"}:
        return _simple_name(next(iter(node.named_children), None))
    return ""


def _import_name(node: Node) -> str:
    if node.type == "aliased_import":
        name = node.child_by_field_name("name")
        return _import_name(name) if name else ""
    if node.type == "dotted_name":
        return ".".join(_text(child) for child in node.named_children if child.type == "identifier")
    if node.type == "relative_import":
        return "".join(_import_name(child) for child in node.named_children if not child.is_extra)
    if node.type == "import_prefix":
        return "." * _text(node).count(".")
    return _text(node)


def _python_receiver(node: Node | None) -> tuple[str, ...]:
    if node is not None:
        if node.type == "identifier":
            return (_text(node),)
        if node.type == "attribute":
            prefix = _python_receiver(node.child_by_field_name("object"))
            attribute = node.child_by_field_name("attribute")
            if prefix and attribute:
                return (*prefix, _text(attribute))
    return ()


def _cpp_parts(node: Node) -> tuple[str, ...]:
    if node.type == "qualified_identifier":
        scope = node.child_by_field_name("scope")
        name = node.child_by_field_name("name")
        return (*(_cpp_parts(scope) if scope else ()), *(_cpp_parts(name) if name else ()))
    if node.type == "nested_namespace_specifier":
        return tuple(_text(child) for child in node.named_children if child.type == "namespace_identifier")
    if node.type == "operator_cast":
        target = node.child_by_field_name("type")
        return (f"operator {_text(target)}",) if target else ()
    name = _simple_name(node)
    return (name,) if name else ()


def _cpp_callable(declarator: Node) -> tuple[str, ...]:
    """Find the declared name, distinguishing functions from function-pointer variables."""
    is_callable = False
    node = declarator
    while node is not None:
        parts = _cpp_parts(node)
        if parts:
            if is_callable or node.type == "operator_cast":
                return parts
            if node.type == "qualified_identifier" and parts[-1].startswith("operator "):
                return parts
            return ()
        if node.type == "parenthesized_declarator":
            node = next((child for child in node.named_children if not child.is_extra), None)
            continue
        if node.type != "init_declarator":
            is_callable = node.type == "function_declarator"
        child = node.child_by_field_name("declarator")
        if child is None and node.type in {"reference_declarator", "attributed_declarator"}:
            child = next((child for child in node.named_children if not child.is_extra), None)
        node = child
    return ()


def extract(path: Path, source: bytes, *, shallow: bool = False) -> Extraction:
    """Parse a supported file, collecting only imports in shallow mode."""
    suffix = path.suffix.lower()
    language = LANGUAGES.get(suffix)
    if language is None:
        return Extraction(None)
    if suffix == ".h":
        cpp_root = Parser(_language("cpp")).parse(source).root_node
        if any(_is_cpp_syntax(node) for node in _descendants(cpp_root)):
            return _Extractor("cpp", source).run(cpp_root, shallow=shallow)
    tree = Parser(_language(language)).parse(source)
    return _Extractor(language, source).run(tree.root_node, shallow=shallow)


def _is_cpp_syntax(node: Node) -> bool:
    return node.type in CPP_SYNTAX or (
        node.type == "enum_specifier" and any(child.type in {"class", "struct"} for child in node.children)
    )


class _Extractor:
    def __init__(self, language: str, source: bytes):
        self.result = Extraction(language)
        self.source = source

    def run(self, root: Node, *, shallow: bool) -> Extraction:
        if shallow:
            kinds = PYTHON_IMPORT_KINDS if self.result.language == "python" else {"preproc_include"}
            for node in _descendants(root):
                if node.type in kinds:
                    self.record_import(node)
        else:
            self.visit(root, None)
        return self.result

    def record_import(self, node: Node):
        if node.type == "preproc_include":
            path = node.child_by_field_name("path")
            if path and path.type == "string_literal":
                self.result.imports.append(Import(_text(path)[1:-1]))
            return

        module = node.child_by_field_name("module_name")
        names = node.children_by_field_name("name")
        for name in names:
            alias = name.child_by_field_name("alias")
            alias_name = _text(alias) if alias else None
            imported = _import_name(name)
            ref = Import(_import_name(module), imported, alias_name) if module else Import(imported, alias=alias_name)
            self.result.imports.append(ref)
        if module and not names:
            self.result.imports.append(Import(_import_name(module), "*"))

    def add(self, node: Node, kind: str, parts: tuple[str, ...], parent: Symbol | None,
            wrapper: Node | None = None, signature_end: int | None = None) -> Symbol:
        scope = parent.qualified if parent else ()
        # An out-of-line member may repeat the enclosing namespace in its qualifier.
        if scope and len(parts) > len(scope) and parts[:len(scope)] == scope:
            scope = ()
        span_node = wrapper or node
        signature_start = node.start_byte if self.result.language == "python" else span_node.start_byte
        body = node.child_by_field_name("body")
        if signature_end is None:
            signature_end = body.start_byte if body else node.end_byte
        declaration = self.source[signature_start:signature_end].decode("utf-8", errors="replace")
        signature = " ".join(line.strip() for line in declaration.strip().splitlines()).rstrip(";")
        end_line = span_node.end_point.row + (1 if span_node.end_point.column else 0)
        first_line = span_node.start_point.row + 1
        symbol = Symbol(kind, (*scope, *parts), (first_line, max(first_line, end_line)), signature, parent)
        self.result.symbols.append(symbol)
        return symbol

    def visit(self, node: Node, parent: Symbol | None, wrapper: Node | None = None):
        if self.result.language == "python":
            self.python(node, parent, wrapper)
        else:
            self.c_family(node, parent, wrapper)

    def children(self, node: Node, parent: Symbol | None):
        for child in node.named_children:
            self.visit(child, parent)

    def record_call(self, node: Node, parent: Symbol | None):
        if parent is None or parent.kind not in CALLABLE_KINDS:
            return
        callee = node.child_by_field_name("function")
        while callee is not None and callee.type == "parenthesized_expression":
            callee = next((child for child in callee.named_children if not child.is_extra), None)
        if callee is None or not (name := _simple_name(callee)):
            return
        if callee.type in {"identifier", "template_function"}:
            parent.calls.add(Call(name))
        elif callee.type == "attribute":
            receiver = _python_receiver(callee.child_by_field_name("object"))
            if receiver:
                parent.calls.add(Call(name, receiver))
        elif callee.type == "field_expression":
            receiver = callee.child_by_field_name("argument")
            operator = callee.child_by_field_name("operator")
            if receiver and receiver.type == "this" and operator and operator.type == "->":
                parent.calls.add(Call(name, ("this",)))

    def python(self, node: Node, parent: Symbol | None, wrapper: Node | None):
        if node.type == "decorated_definition":
            definition = node.child_by_field_name("definition")
            if definition:
                self.visit(definition, parent, node)
            return
        if node.type in {"class_definition", "function_definition"}:
            name = node.child_by_field_name("name")
            if name:
                kind = "class" if node.type == "class_definition" else "function"
                if kind == "function" and parent and parent.kind == "class":
                    kind = "method"
                colon = next((child for child in reversed(node.children) if child.type == ":"), None)
                enclosing = self.add(node, kind, (_text(name),), parent, wrapper,
                                     signature_end=colon.start_byte if colon else None)
                bases = node.child_by_field_name("superclasses")
                if bases:
                    enclosing.bases = [name for base in bases.named_children if (name := _simple_name(base))]
                parent = enclosing
        elif node.type in PYTHON_IMPORT_KINDS:
            self.record_import(node)
        elif node.type == "call":
            self.record_call(node, parent)
        self.children(node, parent)

    def c_family(self, node: Node, parent: Symbol | None, wrapper: Node | None):
        if node.type == "template_declaration":
            for child in node.named_children:
                if child.type != "template_parameter_list":
                    self.visit(child, parent, wrapper or node)
            return
        if node.type == "namespace_definition":
            name_node = node.child_by_field_name("name")
            for name in _cpp_parts(name_node) if name_node else ("(anonymous)",):
                parent = self.add(node, "namespace", (name,), parent, wrapper)
        elif node.type in TYPE_KINDS and node.child_by_field_name("body"):
            name_node = node.child_by_field_name("name")
            if name_node is None and node.parent and node.parent.type == "type_definition":
                wrapper = wrapper or node.parent
                name_node = node.parent.child_by_field_name("declarator")
            parts = _cpp_parts(name_node) if name_node else ()
            if parts:
                parent = self.add(node, TYPE_KINDS[node.type], parts, parent, wrapper)
                bases = next((child for child in node.named_children if child.type == "base_class_clause"), None)
                if bases:
                    parent.bases = [name for base in bases.named_children if (name := _simple_name(base))]
        elif node.type in {"function_definition", "declaration", "field_declaration"}:
            declarators = node.children_by_field_name("declarator")
            for declarator in declarators:
                parts = _cpp_callable(declarator)
                if parts:
                    kind = "method" if parent and parent.kind in {"class", "struct"} else "function"
                    # A declaration can declare several functions with a shared return type.
                    symbol = self.add(node, kind, parts, parent, wrapper)
                    if len(declarators) > 1:
                        prefix = self.source[(wrapper or node).start_byte:declarators[0].start_byte]
                        declaration = (prefix + declarator.text).decode("utf-8", errors="replace")
                        symbol.signature = " ".join(line.strip() for line in declaration.strip().splitlines())
                    if node.type == "function_definition":
                        parent = symbol
        elif node.type == "preproc_include":
            self.record_import(node)
        elif node.type == "call_expression":
            self.record_call(node, parent)
        self.children(node, parent)

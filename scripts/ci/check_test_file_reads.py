#!/usr/bin/env python3
"""追加・変更したテストが、リポのファイルの中身を読んで照合していないかを AST で確かめる（判断 0007）。

このリポ自身の CI 用（利用側リポへは配らない）。
--base との差分で、追加行を含む関数（テスト関数・ヘルパー）か最上位の文の中にある次の形だけを止める。既存のテストは見ない。
  - リポのファイル（path が `__file__` から組まれている）を読んだ文字列への `re`・部分文字列（`in`・`find`・`count`）の照合
  - リポのファイルに grep・awk・sed・rg を実行する形
path と読んだ文字列の出どころは、同じファイルの全体と import 先の `tests/` 配下のモジュールまでたどる。
テストが用意した場所（`tmp_path` など）の読み書き、パーサに渡した値、パイプの後ろの grep は止めない。

終了コード: 0 = 該当なし / 1 = 該当あり / 3 = 入力が読めない（--root が無い・--base が引けない・構文エラー）。
"""

from __future__ import annotations

import argparse
import ast
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))?")
HINT = "対象を実行した出力か、パーサ・ツールに評価させた値を見る（判断 0007）"

PATH, CONTENT, HANDLE, PATTERN = "path", "content", "handle", "pattern"
Kinds = frozenset[str]
NONE: Kinds = frozenset()

READERS = {"read_text", "read", "readlines", "readline", "read_bytes"}
RE_FUNCS = {"match", "search", "fullmatch", "findall", "finditer", "sub", "subn", "split"}
STR_METHODS = {
    "splitlines", "split", "rsplit", "strip", "lstrip", "rstrip", "lower", "upper", "replace", "partition",
    "rpartition", "format", "encode", "decode", "removeprefix", "removesuffix", "expandtabs", "casefold",
    "title", "swapcase", "join", "copy",
}
PATH_METHODS = {
    "resolve", "joinpath", "with_suffix", "with_name", "with_stem", "relative_to", "absolute", "expanduser",
    "glob", "rglob", "iterdir", "walk", "as_posix",
}
CARRY_FUNCS = {
    "Path", "PurePath", "PurePosixPath", "str", "fspath", "join", "abspath", "realpath", "dirname", "normpath",
    "sorted", "list", "tuple", "set", "reversed", "iter", "next", "glob", "iglob",
}
PARSERS = {"loads", "load", "safe_load", "safe_load_all", "full_load"}
SEARCH_METHODS = {"find", "count"}
GREP_WORDS = {"grep", "egrep", "fgrep", "awk", "gawk", "sed", "rg"}
EXEC_FUNCS = {"run", "call", "check_call", "check_output", "Popen", "system", "popen", "getoutput", "getstatusoutput"}
SHELL_BREAKS = re.compile(r"&&|\|\||;|\n|\(|\)")
PATH_MARK = "\ue000"  # シェル文字列に埋め込まれたリポの path の位置


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    what: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.what}。{HINT}"


def is_test_file(path: str) -> bool:
    parts = PurePosixPath(path).parts
    name = parts[-1] if parts else ""
    return len(parts) >= 2 and parts[0] == "tests" and name.endswith(".py") and (name.startswith("test_") or name == "conftest.py")


def added_lines(diff: str) -> dict[str, set[int]]:
    """差分の追加行を、テストファイルごとの行番号の集合にする。"""
    result: dict[str, set[int]] = {}
    path = ""
    number = 0
    in_hunk = False
    for raw in diff.splitlines():
        if raw.startswith("diff --git "):
            in_hunk = False
            path = ""
        elif not in_hunk and raw.startswith("+++ "):
            path = raw[6:] if raw.startswith("+++ b/") else ""
        elif (hunk := HUNK.match(raw)):
            in_hunk = True
            number = int(hunk.group(1))
        elif in_hunk and raw.startswith("+"):
            if path and is_test_file(path):
                result.setdefault(path, set()).add(number)
            number += 1
    return result


@dataclass
class Module:
    path: Path
    tree: ast.Module
    imports: dict[str, tuple[str, str]] = field(default_factory=dict)  # from X import Y [as Z]: Z -> (X, Y)
    aliases: dict[str, str] = field(default_factory=dict)  # import X [as Z]: Z -> X
    functions: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = field(default_factory=dict)
    scope: dict[str, Kinds] = field(default_factory=dict)


class Analyzer:
    """モジュール（`tests/` 配下）を読み、式が「リポのファイルの path / 読んだ文字列」かを判定する。"""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.modules: dict[Path, Module | None] = {}
        self.busy: set[tuple[Path, str]] = set()

    # --- モジュールの読み込み ---

    def load(self, path: Path) -> Module | None:
        path = path.resolve()
        if path in self.modules:
            return self.modules[path]
        self.modules[path] = None
        if not path.is_file():
            return None
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        module = Module(path=path, tree=tree)
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                for alias in node.names:
                    module.imports[alias.asname or alias.name] = (node.module, alias.name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    module.aliases[alias.asname or alias.name] = alias.name
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                module.functions[node.name] = node
        self.modules[path] = module
        module.scope = self.solve(module, tree.body, {}, descend=False)
        return module

    def resolve_module(self, origin: Module, name: str) -> Module | None:
        relative = Path(*name.split("."))
        for base in (origin.path.parent, self.root / "tests", self.root):
            candidate = base / relative.with_suffix(".py")
            if candidate.is_file() and candidate.resolve().is_relative_to(self.root.resolve()):
                return self.load(candidate)
        return None

    # --- 代入の解決（流れは見ず、固定点まで回す） ---

    def solve(self, module: Module, body: list[ast.stmt], seed: dict[str, Kinds], *, descend: bool) -> dict[str, Kinds]:
        scope = dict(seed)
        assigns = list(assignments(body, descend=descend))
        for _ in range(6):
            changed = False
            for target, value, mode in assigns:
                kinds = self.kinds(module, scope, value)
                if mode == "iter":
                    kinds = frozenset({CONTENT} if kinds & {CONTENT, HANDLE} else NONE) | (kinds & {PATH})
                for name in target_names(target):
                    merged = scope.get(name, NONE) | kinds
                    if name not in scope or merged != scope[name]:
                        scope[name] = merged
                        changed = True
            if not changed:
                break
        return scope

    # --- 式の種類 ---

    def lookup(self, module: Module, scope: dict[str, Kinds], name: str) -> Kinds:
        if name in scope:
            return scope[name]
        if name in module.scope:
            return module.scope[name]
        imported = self.imported(module, name)
        if imported is not None and imported[1] in imported[0].scope:
            return imported[0].scope[imported[1]]
        return NONE

    def imported(self, module: Module, name: str) -> tuple[Module, str] | None:
        """`from X import Y` で入った名前の、import 先のモジュールと元の名前。"""
        if name not in module.imports:
            return None
        source, original = module.imports[name]
        other = self.resolve_module(module, source)
        return (other, original) if other is not None else None

    def imported_module(self, module: Module, name: str) -> Module | None:
        """`import X [as Y]` で入った名前の、import 先のモジュール。"""
        return self.resolve_module(module, module.aliases[name]) if name in module.aliases else None

    def union_kinds(self, module: Module, scope: dict[str, Kinds], nodes: list[ast.expr]) -> Kinds:
        union: Kinds = NONE
        for node in nodes:
            union |= self.kinds(module, scope, node)
        return union

    def kinds(self, module: Module, scope: dict[str, Kinds], node: ast.AST | None) -> Kinds:
        if node is None:
            return NONE
        if isinstance(node, ast.Name):
            if node.id == "__file__":
                return frozenset({PATH})
            return self.lookup(module, scope, node.id)
        if isinstance(node, ast.Attribute):
            if isinstance(node.value, ast.Name):
                other = self.imported_module(module, node.value.id)
                if other is not None:
                    return other.scope.get(node.attr, NONE)
            return self.kinds(module, scope, node.value) & {PATH}
        if isinstance(node, (ast.Subscript, ast.Starred)):
            return self.kinds(module, scope, node.value) - {PATTERN, HANDLE}
        if isinstance(node, ast.BinOp):
            return (self.kinds(module, scope, node.left) | self.kinds(module, scope, node.right)) - {PATTERN, HANDLE}
        if isinstance(node, ast.JoinedStr):
            parts = [v.value for v in node.values if isinstance(v, ast.FormattedValue)]
            return self.union_kinds(module, scope, parts) - {PATTERN, HANDLE}
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return self.union_kinds(module, scope, node.elts) - {PATTERN, HANDLE}
        if isinstance(node, ast.IfExp):
            return self.kinds(module, scope, node.body) | self.kinds(module, scope, node.orelse)
        if isinstance(node, ast.BoolOp):
            return self.union_kinds(module, scope, node.values)
        if isinstance(node, ast.NamedExpr):
            return self.kinds(module, scope, node.value)
        if isinstance(node, ast.Call):
            return self.call_kinds(module, scope, node)
        return NONE

    def call_kinds(self, module: Module, scope: dict[str, Kinds], node: ast.Call) -> Kinds:
        func = node.func
        arg_kinds = self.union_kinds(module, scope, [*node.args, *(kw.value for kw in node.keywords)])
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        receiver = self.kinds(module, scope, func.value) if isinstance(func, ast.Attribute) else NONE
        if isinstance(func, ast.Attribute):
            if name in READERS and receiver & {PATH, HANDLE}:
                return frozenset({CONTENT})
            if name in PARSERS:
                return NONE
            if name in STR_METHODS and (receiver & {CONTENT} or arg_kinds & {CONTENT}):
                return frozenset({CONTENT})
            if name in PATH_METHODS and receiver & {PATH}:
                return frozenset({PATH})
        if name == "open" and (receiver | arg_kinds) & {PATH}:
            return frozenset({HANDLE})
        if re_function(module, func) == "compile":
            return frozenset({PATTERN})
        if name in CARRY_FUNCS:
            return arg_kinds & {PATH, CONTENT}
        target = self.function_of(module, func)
        if target is not None:
            return self.call_function(target[0], target[1], node, module, scope)
        return NONE

    def function_of(
        self, module: Module, func: ast.expr
    ) -> tuple[Module, ast.FunctionDef | ast.AsyncFunctionDef] | None:
        """呼ばれる関数の定義。同じファイルの関数と、import 先（`from X import f` / `X.f`）の関数。"""
        if isinstance(func, ast.Name):
            if func.id in module.functions:
                return module, module.functions[func.id]
            imported = self.imported(module, func.id)
            if imported is not None and imported[1] in imported[0].functions:
                return imported[0], imported[0].functions[imported[1]]
        elif isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            other = self.imported_module(module, func.value.id)
            if other is not None and func.attr in other.functions:
                return other, other.functions[func.attr]
        return None

    def call_function(
        self,
        owner: Module,
        function: ast.FunctionDef | ast.AsyncFunctionDef,
        call: ast.Call,
        caller: Module,
        caller_scope: dict[str, Kinds],
    ) -> Kinds:
        """関数の戻り値の種類。引数の種類を仮引数に結びつけて、return の式を評価する。"""
        key = (owner.path, function.name)
        if key in self.busy:
            return NONE
        self.busy.add(key)
        try:
            seed: dict[str, Kinds] = {}
            names = [a.arg for a in [*function.args.posonlyargs, *function.args.args]]
            for name, arg in zip(names, call.args, strict=False):
                seed[name] = self.kinds(caller, caller_scope, arg)
            for kw in call.keywords:
                if kw.arg:
                    seed[kw.arg] = self.kinds(caller, caller_scope, kw.value)
            for name in names:
                seed.setdefault(name, NONE)
            scope = self.solve(owner, function.body, seed, descend=True)
            result: Kinds = NONE
            for node in walk_function(function):
                if isinstance(node, ast.Return) and node.value is not None:
                    result |= self.kinds(owner, scope, node.value)
            return result
        finally:
            self.busy.discard(key)


def re_function(module: Module, func: ast.expr) -> str | None:
    """`re` の関数（`re.search`・`import re as rx` の `rx.search`・`from re import search`）なら、その関数名。"""
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) and module.aliases.get(func.value.id) == "re":
        return func.attr
    if isinstance(func, ast.Name) and module.imports.get(func.id, ("", ""))[0] == "re":
        return module.imports[func.id][1]
    return None


def target_names(target: ast.AST) -> list[str]:
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, (ast.Tuple, ast.List)):
        return [name for element in target.elts for name in target_names(element)]
    if isinstance(target, ast.Starred):
        return target_names(target.value)
    return []


def walk_function(function: ast.AST):
    """関数の本体を、入れ子の関数・クラスの中まで含めずに歩く。"""
    stack = list(ast.iter_child_nodes(function))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(node))


def assignments(body: list[ast.stmt], *, descend: bool):
    """(代入先, 値, モード) を歩く。モード "iter" は値の各要素が代入先に入る。"""
    stack: list[ast.AST] = list(body)
    while stack:
        node = stack.pop(0)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Assign):
            for target in node.targets:
                yield target, node.value, "value"
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            yield node.target, node.value, "value"
        elif isinstance(node, ast.AugAssign):
            yield node.target, node.value, "value"
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            yield node.target, node.iter, "iter"
        elif isinstance(node, ast.comprehension):
            yield node.target, node.iter, "iter"
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    yield item.optional_vars, item.context_expr, "value"
        elif isinstance(node, ast.NamedExpr):
            yield node.target, node.value, "value"
        stack.extend(ast.iter_child_nodes(node))


def span(node: ast.AST) -> tuple[int, int]:
    start = node.lineno  # type: ignore[attr-defined]
    for decorator in getattr(node, "decorator_list", []):
        start = min(start, decorator.lineno)
    return start, node.end_lineno or start  # type: ignore[attr-defined]


def units(tree: ast.Module):
    """検査の単位: 最上位の関数（クラスの中のメソッドを含む）と、それ以外の最上位の文。"""
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for member in node.body:
                yield member
        else:
            yield node


def check_file(analyzer: Analyzer, relative: str, lines: set[int]) -> list[Finding]:
    module = analyzer.load(analyzer.root / relative)
    if module is None:
        return []
    findings: list[Finding] = []
    for unit in units(module.tree):
        start, end = span(unit)
        if not any(start <= number <= end for number in lines):
            continue
        scope: dict[str, Kinds] = {}
        if isinstance(unit, (ast.FunctionDef, ast.AsyncFunctionDef)):
            params = [a.arg for a in [*unit.args.posonlyargs, *unit.args.args, *unit.args.kwonlyargs]]
            scope = analyzer.solve(module, unit.body, {name: NONE for name in params}, descend=True)
            scope = nested_scope(analyzer, module, unit, scope)
        else:
            scope = analyzer.solve(module, [unit], {}, descend=False)
        findings.extend(Finding(relative, line, what) for line, what in sites(analyzer, module, scope, unit))
    return sorted(set(findings), key=lambda f: (f.line, f.what))


def nested_scope(analyzer: Analyzer, module: Module, unit: ast.AST, scope: dict[str, Kinds]) -> dict[str, Kinds]:
    """入れ子の関数・ラムダの中の代入も、同じ範囲に足す（近似）。"""
    for node in ast.walk(unit):
        if node is unit:
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            inner = analyzer.solve(module, node.body, dict(scope), descend=True)
            for name, kinds in inner.items():
                scope[name] = scope.get(name, NONE) | kinds
    return scope


def sites(analyzer: Analyzer, module: Module, scope: dict[str, Kinds], unit: ast.AST):
    """単位の中の「読んだ文字列への照合」と「リポのファイルへの grep 相当」を (行, 何か) で返す。"""

    def is_path(node: ast.expr) -> bool:
        return bool(analyzer.kinds(module, scope, node) & {PATH})

    texts = string_constants(module.tree, unit, is_path)
    for node in ast.walk(unit):
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            for operator, left, right in zip(node.ops, operands, operands[1:], strict=False):
                if isinstance(operator, (ast.In, ast.NotIn)):
                    if (analyzer.kinds(module, scope, left) | analyzer.kinds(module, scope, right)) & {CONTENT}:
                        yield node.lineno, "リポのファイルを読んだ文字列に部分文字列の照合（in / not in）を当てている"
        elif isinstance(node, ast.Call):
            yield from call_sites(analyzer, module, scope, node, texts, is_path)


def call_sites(
    analyzer: Analyzer,
    module: Module,
    scope: dict[str, Kinds],
    node: ast.Call,
    texts: dict[str, str],
    is_path: Callable[[ast.expr], bool],
):
    func = node.func
    args = [*node.args, *(kw.value for kw in node.keywords)]
    if isinstance(func, ast.Attribute) and func.attr in SEARCH_METHODS and analyzer.kinds(module, scope, func.value) & {CONTENT}:
        yield node.lineno, f"リポのファイルを読んだ文字列に {func.attr}() を当てている"
    has_content = any(analyzer.kinds(module, scope, arg) & {CONTENT} for arg in args)
    if has_content and (re_function(module, func) in RE_FUNCS or is_pattern_method(analyzer, module, scope, func)):
        yield node.lineno, "リポのファイルを読んだ文字列に正規表現（re）を当てている"
    if is_exec(func):
        word = grep_word(node, texts, is_path)
        if word:
            yield node.lineno, f"リポのファイルに {word} を実行している"


def is_pattern_method(analyzer: Analyzer, module: Module, scope: dict[str, Kinds], func: ast.expr) -> bool:
    return isinstance(func, ast.Attribute) and func.attr in RE_FUNCS and bool(analyzer.kinds(module, scope, func.value) & {PATTERN})


def is_exec(func: ast.expr) -> bool:
    name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
    return name in EXEC_FUNCS


def string_constants(tree: ast.Module, unit: ast.AST, is_path: Callable[[ast.expr], bool]) -> dict[str, str]:
    """名前に代入された文字列（f-string の埋め込みは、リポの path なら印、それ以外は `{}`）。シェル文字列を変数で渡す形を読むため。"""
    found: dict[str, str] = {}
    for scope_node in (tree, unit):
        for node in ast.walk(scope_node):
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                text = literal_text(node.value, {}, is_path)
                if text is not None:
                    found[node.targets[0].id] = text
    return found


def literal_text(node: ast.AST, texts: dict[str, str], is_path: Callable[[ast.expr], bool]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts = [v.value if isinstance(v, ast.Constant) else PATH_MARK if is_path(v.value) else "{}" for v in node.values]  # type: ignore[union-attr]
        return "".join(parts)
    if isinstance(node, ast.Name):
        return texts.get(node.id)
    return None


def grep_word(call: ast.Call, texts: dict[str, str], is_path: Callable[[ast.expr], bool]) -> str | None:
    """コマンドとして渡した引数（位置引数の先頭か `args=`）が走らせる grep 相当の語。

    リポの path がコマンドの引数に入っていなければ None（`cwd=`・`input=` などは見ない）。
    パイプの後ろのコマンドは、その引数に path が埋め込まれているときだけ数える（無ければ標準入力を読む形）。
    """
    first = call.args[0] if call.args else next((kw.value for kw in call.keywords if kw.arg == "args"), None)
    if first is None:
        return None
    path_in_command = any(is_path(part) for part in ast.walk(first) if isinstance(part, ast.expr))
    if isinstance(first, (ast.List, ast.Tuple)):
        words = [literal_text(element, texts, is_path) for element in first.elts]
        if words and words[0] is not None:
            head = Path(words[0]).name
            if head in GREP_WORDS:
                return head if path_in_command else None
            if head in {"bash", "sh", "zsh", "dash"} and "-c" in words:
                index = words.index("-c") + 1
                if index < len(words) and words[index] is not None:
                    return shell_grep_word(words[index] or "", path_in_command)
        return None
    text = literal_text(first, texts, is_path)
    return shell_grep_word(text, path_in_command) if text is not None else None


def shell_grep_word(script: str, path_in_command: bool) -> str | None:
    for command_list in SHELL_BREAKS.split(script):
        for position, command in enumerate(command_list.split("|")):
            try:
                words = shlex.split(command)
            except ValueError:
                words = command.split()
            if not words or Path(words[0]).name not in GREP_WORDS:
                continue
            if PATH_MARK in command or (position == 0 and path_in_command):
                return Path(words[0]).name
    return None


def diff_against(root: Path, base: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), "diff", "--unified=0", "--no-renames", "--no-color", "--no-ext-diff", f"{base}...HEAD", "--", "tests"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or f"git diff が失敗しました（{base}）")
    return result.stdout


def findings_for(root: Path, diff: str) -> list[str]:
    analyzer = Analyzer(root)
    problems: list[str] = []
    for relative, lines in sorted(added_lines(diff).items()):
        problems.extend(finding.render() for finding in check_file(analyzer, relative, lines))
    return problems


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--base", required=True, help="比べる元（ブランチ・コミット）。base...HEAD の差分を見る")
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        print(f"読めません: {args.root} はディレクトリではありません", file=sys.stderr)
        return 3
    try:
        problems = findings_for(args.root, diff_against(args.root, args.base))
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        print(f"読めません: {exc}", file=sys.stderr)
        return 3
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

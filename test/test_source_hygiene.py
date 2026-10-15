"""Guards that protect the suite itself and the sources it reads.

Two things go wrong quietly in a repository like this one:

  * a module-level statement ends up indented inside a function, where Python
    happily absorbs it and never runs it. That is how a dead line referencing
    names that do not exist can sit in main() forever - every test passes, and
    the line is still wrong.
  * a test file lands in test/ but is never picked up, so its assertions never
    run at all.

The checks here exist to make both of those loud.
"""
import ast
import builtins
import os
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

# names a module always has, so they never count as undefined
MODULE_ATTRS = {"__name__", "__file__", "__doc__", "__package__", "__spec__",
                "__loader__", "__builtins__", "__debug__", "__path__",
                "__dict__", "__cached__", "__all__", "__version__"}
SCOPE_FIELDS = ("body", "orelse", "finalbody")


def is_builtin(name):
    return hasattr(builtins, name)


def target_names(node, out):
    """Every plain name an assignment or for/with target binds."""
    if isinstance(node, ast.Name):
        out.add(node.id)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for element in node.elts:
            target_names(element, out)
    elif isinstance(node, ast.Starred):
        target_names(node.value, out)


def argument_names(args):
    """The names a function's or lambda's parameter list binds."""
    out = set()
    for group in (args.posonlyargs, args.args, args.kwonlyargs):
        for argument in group:
            out.add(argument.arg)
    for argument in (args.vararg, args.kwarg):
        if argument is not None:
            out.add(argument.arg)
    return out


def scope_locals(body):
    """(names bound anywhere in this scope, whether a star import hides the rest)."""
    local, star = set(), False
    stack = list(body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)):
            local.add(node.name)
            continue                       # the body is a scope of its own
        if isinstance(node, ast.Lambda):
            continue
        if isinstance(node, ast.Assign):
            for target in node.targets:
                target_names(target, local)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            target_names(node.target, local)
        elif isinstance(node, (ast.For, ast.AsyncFor)):
            target_names(node.target, local)
        elif isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                if item.optional_vars is not None:
                    target_names(item.optional_vars, local)
        elif isinstance(node, ast.ExceptHandler):
            if node.name:
                local.add(node.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                local.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    star = True
                else:
                    local.add(alias.asname or alias.name)
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            local -= set(node.names)       # these live in an enclosing scope
        elif isinstance(node, ast.MatchAs) or node.__class__.__name__ == "MatchAs":
            if getattr(node, "name", None):
                local.add(node.name)
            for capture in getattr(node, "patterns", []) or []:
                stack.append(capture)
        # statements that hold more of the same scope: body, orelse, finalbody
        for field in SCOPE_FIELDS:
            held = getattr(node, field, None)
            if isinstance(held, list):
                stack.extend(held)
            elif held is not None:
                # a nested lambda's body is an expression, not a statement list
                stack.append(held)
        for handler in getattr(node, "handlers", None) or []:
            stack.append(handler)
    return local, star


def defaults_of(args):
    """The default expressions a parameter list evaluates in its own scope."""
    out = list(args.defaults)
    out.extend(default for default in args.kw_defaults if default is not None)
    return out


def annotations_of(args):
    """Annotations a nested scope's parameters still evaluate out here."""
    out = []
    for group in (args.posonlyargs, args.args, args.kwonlyargs):
        for argument in group:
            if argument.annotation is not None:
                out.append(argument.annotation)
    for argument in (args.vararg, args.kwarg):
        if argument is not None and argument.annotation is not None:
            out.append(argument.annotation)
    return out


def nested(node):
    """(names this statement reads here, the scopes it defines).

    A scope of its own - a def, a class or a lambda - is never descended into,
    but the expressions that belong to the enclosing scope around it are: its
    decorators, base classes, argument defaults and annotations.
    """
    loads, scopes = [], []

    def register(child):
        for decorator in getattr(child, "decorator_list", None) or []:
            visit(decorator)
        if isinstance(child, ast.ClassDef):
            for base in child.bases or []:
                visit(base)
            for keyword in child.keywords or []:
                visit(keyword.value)
        if not isinstance(child, ast.ClassDef):
            for expression in defaults_of(child.args):
                visit(expression)
            for annotation in annotations_of(child.args):
                visit(annotation)
        scopes.append(child)

    def visit(current):
        if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef,
                                ast.ClassDef, ast.Lambda)):
            register(current)
            return
        for child in ast.iter_child_nodes(current):
            if isinstance(child, ast.Name):
                if isinstance(child.ctx, ast.Load):
                    loads.append(child)
            else:
                visit(child)

    visit(node)
    return loads, scopes


def comprehension_names(body):
    """Names a comprehension's for-targets bind.

    A comprehension has a scope of its own, so these names belong to it and
    never to the scope it sits in - but it can read that scope's names, so the
    checker has to know about them to avoid crying wolf.
    """
    out = set()

    def visit(node):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef,
                                  ast.ClassDef, ast.Lambda)):
                continue
            if isinstance(child, ast.comprehension):
                target_names(child.target, out)
            visit(child)

    for node in body:
        visit(node)
    return out


def walk_scope(body, visible, where, extra, problems):
    """Check every name read in this scope, then descend into its children."""
    local, star = scope_locals(body)
    visible = set(visible) | local | comprehension_names(body) | set(extra)
    for node in body:
        loads, scopes = nested(node)
        for use in loads:
            if (use.id in visible or use.id in MODULE_ATTRS or star
                    or is_builtin(use.id)):
                continue
            problems.append((use.lineno, use.id, where))
        for child in scopes:
            name = ("<lambda>" if isinstance(child, ast.Lambda)
                    else child.name)
            arguments = () if isinstance(child, ast.ClassDef) \
                else argument_names(child.args)
            if isinstance(child, ast.ClassDef):
                # a class body sees the names around it, not just its own
                walk_scope(child.body, visible, "%s > %s" % (where, name),
                           arguments, problems)
            elif isinstance(child, ast.Lambda):
                walk_scope([child.body], visible, "%s > %s()" % (where, name),
                           arguments, problems)
            else:
                walk_scope(child.body, visible, "%s > %s()" % (where, name),
                           arguments, problems)


def undefined_names(path):
    """Every (line, name, scope) the file reads but never binds anywhere."""
    with open(path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    module_locals, star = scope_locals(tree.body)
    problems = []
    walk_scope(tree.body, module_locals, os.path.basename(path), (), problems)
    return problems


class UndefinedNameTests(unittest.TestCase):
    """A name read but never bound means dead code, not a typo in a test."""

    # every Python file in the repo, so a new one is covered automatically
    def repo_files(self):
        found = []
        for relative in sorted(os.listdir(REPO)):
            if relative.endswith((".py", ".pyw")):
                found.append(os.path.join(REPO, relative))
        for folder in ("scripts", "test"):
            for base, dirnames, names in os.walk(os.path.join(REPO, folder)):
                dirnames[:] = [d for d in sorted(dirnames) if d != "__pycache__"]
                for name in sorted(names):
                    if name.endswith((".py", ".pyw")):
                        found.append(os.path.join(base, name))
        return found

    def test_no_file_reads_a_name_it_never_binds(self):
        files = self.repo_files()
        self.assertIn(os.path.join(REPO, "tray.pyw"), files)
        self.assertIn(os.path.join(REPO, "scripts", "serve.py"), files)
        for path in files:
            found = undefined_names(path)
            self.assertEqual(found, [],
                             "%s reads names it never binds: %s"
                             % (path, found[:5]))

    def test_the_checker_really_catches_a_dead_module_level_line(self):
        # the shape of the bug: a line indented into a function body after the
        # last real statement, naming things that do not exist anywhere
        source = ("def main():\n"
                  "    return 0\n"
                  "\n\n"
                  "# a leftover\n"
                  "\n"
                  "    globals()[_name] = _with_share(globals()[_name])\n")
        handle = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False)
        try:
            handle.write(source)
            handle.close()
            problems = undefined_names(handle.name)
        finally:
            os.remove(handle.name)
        self.assertEqual(sorted(set(name for _, name, _ in problems)),
                         ["_name", "_with_share"])


class DiscoveryTests(unittest.TestCase):
    """A file discovery skips is a file whose assertions never run."""

    def test_every_test_file_defines_a_discoverable_test_case(self):
        loader = unittest.TestLoader()
        for name in sorted(os.listdir(HERE)):
            if not (name.startswith("test_") and name.endswith(".py")):
                continue
            module = __import__(name[:-3])
            path = getattr(module, "__file__", "")
            self.assertTrue(path.replace(os.sep, "/").endswith("test/" + name),
                            "%s resolved to the wrong module: %s" % (name, path))
            suite = loader.loadTestsFromModule(module)
            count = suite.countTestCases()
            self.assertGreater(count, 0, "%s defines no test cases" % name)


if __name__ == "__main__":
    unittest.main(verbosity=2)

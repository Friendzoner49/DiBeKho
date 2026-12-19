"""Quick check for the Swift mistakes that broke CI before (Windows has no Swift compiler).

Run before every push:  python -X utf8 tools/swift_lint.py
It is a heuristic, not a compiler: a clean run does not replace CI, it only catches the repeat offenders.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
problems = []


def flag(path, no, why):
    problems.append(f"{path.relative_to(ROOT)}:{no}: {why}")


for path in sorted((ROOT / "Sources").rglob("*.swift")) + sorted((ROOT / "Tests").glob("*/*.swift")):
    if "Generated" in path.parts:
        continue
    lines = path.read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        code = line.split("//")[0]
        # 1. 'try' to the right of ?: or ?? ("try cannot appear to the right of a non-assignment operator")
        if re.search(r"(\?\?|&&|\|\||==|\s\+\s)\s*try\s", code):
            flag(path, i + 1, "`try` right of a binary operator: put `try` at the start of the expression")
        # 2. a View function with several statements and no @ViewBuilder / return
        m = re.match(r"\s*(private |fileprivate |static )*func \w+\(.*\) -> some View \{\s*$", code)
        if m:
            indent = len(line) - len(line.lstrip())
            prev = lines[i - 1].strip() if i else ""
            body = []
            for j in range(i + 1, len(lines)):
                cur = lines[j]
                if cur.strip() == "}" and len(cur) - len(cur.lstrip()) == indent:
                    break
                body.append(cur)
            top = [b for b in body if b.strip() and len(b) - len(b.lstrip()) == indent + 4]
            starts_decl = any(re.match(r"\s*(let|var|guard|if|switch|for)\b", b) for b in top)
            has_return = any(re.match(r"\s*return\b", b) for b in top)
            views = [b for b in top if re.match(r"\s*[A-Z]\w*[({]", b)]
            if (starts_decl or len(views) > 1) and not has_return and "@ViewBuilder" not in prev:
                flag(path, i + 1, "`some View` function with statements and no `return`: add @ViewBuilder (or return)")
    # 3. UI.* used in a type that is not @MainActor
    text = "\n".join(lines)
    for m in re.finditer(r"^(?:@MainActor\s*\n)?(?:public |private )?(enum|struct|final class|class) (\w+)[^{\n]*\{", text, re.M):
        header = m.group(0)
        if "@MainActor" in header or "View" in header or "App" in header:
            continue
        start = m.end()
        nxt = re.search(r"^(?:@MainActor\s*\n)?(?:public |private )?(enum|struct|final class|class) \w+", text[start:], re.M)
        block = text[start:start + (nxt.start() if nxt else len(text))]
        if re.search(r"\bUI\.(ask|info|error|open)\(", block) and "@MainActor" not in block:
            line_no = text[: m.start()].count("\n") + 1
            if not text[max(0, m.start() - 15): m.start()].strip().endswith("@MainActor"):
                flag(path, line_no, f"{m.group(2)} calls UI.* but is not @MainActor")



def bare(text):
    """The code without comments and without the plain parts of "..." literals; line numbers stay."""
    text = re.sub(r'"""(.*?)"""', lambda m: '""' + "\n" * m.group(1).count("\n"), text, flags=re.S)
    out = []
    for line in text.split("\n"):
        line = re.sub(r'#"[^"\n]*(?:"(?!#)[^"\n]*)*"#', '""', line)
        line = re.sub(r'"(?:[^"\\\n]|\\[^(\n])*"', '""', line)  # a literal with \(...) holds code: kept
        out.append(re.sub(r"(?<!:)//.*", "", line))
    return "\n".join(out)


def sources(folder):
    return {p: bare(p.read_text(encoding="utf-8")) for p in sorted((ROOT / folder).rglob("*.swift"))}


# 4. a file that uses a name of a module it does not import ("cannot find 'Format' in scope"): new files, and old files
#    that did not need DiBeKhoCore before (PinTicks, DataTable: 30/11/2026)
core, app, tests = sources("Sources/DiBeKhoCore"), sources("Sources/DiBeKhoSwift"), sources("Tests")
types, funcs = set(), set()
for text in core.values():
    types |= set(re.findall(r"^public (?:final |indirect )?(?:enum|struct|class|actor|protocol|typealias) (\w+)", text, re.M))
    funcs |= set(re.findall(r"^public func (\w+)", text, re.M))
for text in app.values():  # the app's own names win
    types -= set(re.findall(r"\b(?:enum|struct|class|actor|protocol|typealias) (\w+)", text))
    funcs -= set(re.findall(r"\bfunc (\w+)", text))
grdb = {"Database", "DatabaseQueue", "StatementArguments", "DatabaseValue", "DatabaseValueConvertible"}
for path, text in {**core, **app, **tests}.items():
    if "Generated" in path.parts:
        continue
    imported = set(re.findall(r"^(?:@testable )?import (\w+)", text, re.M))
    wanted = [("GRDB", grdb, set())]
    if path not in core:
        wanted.append(("DiBeKhoCore", types, funcs))
    for module, names, calls in wanted:
        if module in imported:
            continue
        for no, line in enumerate(text.split("\n"), 1):
            used = [n for n in re.findall(r"(?<![.\w])([A-Z]\w*)\b(?!\s*:)", line) if n in names]
            used += [n for n in re.findall(r"(?<![.\w])(?<!func )([a-z]\w*)\(", line) if n in calls]
            if used:
                flag(path, no, f"{used[0]} is from {module}: add `import {module}`")
                break

# 5. a database read or write in an `async` function or a Task without `await` ("expression is 'async' but is not
#    marked with 'await'"); closures inside are skipped, they may be synchronous
for path, text in {**core, **app}.items():
    if "Generated" in path.parts:
        continue
    depth, inside = 0, []  # inside: (depth of the body, is it async)
    for no, line in enumerate(text.split("\n"), 1):
        if inside and inside[-1][1] and depth >= inside[-1][0]:
            if re.search(r"\btry[?!]?\s+(?!await\b)\w*(?:queue|Queue)\??\.(?:read|write)\b", line):
                flag(path, no, "a database call in an async body: `try await`")
        opened = line.count("{") - line.count("}")
        starts = re.search(r"\bfunc \w+", line) and opened > 0
        if starts:
            inside.append((depth + 1, bool(re.search(r"\)\s*async\b", line))))
        elif re.search(r"\bTask\s*(?:\{|\(.*\)\s*\{)\s*(?:@MainActor)?[^}]*$", line) and opened > 0:
            inside.append((depth + 1, "detached" not in line))
        elif opened > 0 and inside and re.search(r"(\bin\s*$|[\w)]\s*\{\s*$)", line) \
                and not re.match(r"\s*(\}\s*)?(if|else|guard|do|catch|for|while|switch|defer)\b", line):
            inside.append((depth + 1, False))
        depth += opened
        while inside and depth < inside[-1][0]:
            inside.pop()

# 6. the same name declared twice in one scope ("invalid redeclaration of 'docCode'")
for path, text in {**core, **app, **tests}.items():
    if "Generated" in path.parts:
        continue
    scopes = [{}]
    for no, line in enumerate(text.split("\n"), 1):
        if re.match(r"\s*(case\b.*:|default:|#if|#else|#elseif)", line):
            scopes[-1] = {}
        m = re.match(r"\s*(?:@\w+(?:\([^)]*\))?\s+)*(?:(?:public|private|fileprivate|internal|weak|lazy|final)(?:\(set\))?\s+)*"
                     r"(static\s+|class\s+)?(?:let|var)\s+(\w+)\b", line)
        if m and m.group(2) != "_" and line.count("(") >= line.count(")"):
            key = ("static " if m.group(1) else "") + m.group(2)
            if key in scopes[-1]:
                flag(path, no, f"{m.group(2)} is already declared in this scope (line {scopes[-1][key]})")
            scopes[-1][key] = no
        for ch in line:
            if ch == "{":
                scopes.append({})
            elif ch == "}" and len(scopes) > 1:
                scopes.pop()

# 7. a throwing closure given to map & co., with no `try` before the call ("call can throw but is not marked with 'try'")
for path, text in {**core, **app, **tests}.items():
    if "Generated" in path.parts:
        continue
    lines = text.split("\n")
    for i, line in enumerate(lines[:-1]):
        # the brace must really be open at the end of the line (quotes nested in a literal can hide its "}")
        if re.search(r"\.(map|compactMap|flatMap|filter|forEach)\s*\{\s*(?:[\w, ()]+?(?:\s*->\s*[\w?\[\]]+)?\s+in)?\s*$", line) \
                and not re.search(r"\btry\b", line):
            if re.search(r"\btry\s", lines[i + 1]) and not re.match(r"\s*do\b", lines[i + 1]):
                flag(path, i + 1, "the closure throws: put `try` before the call")

print("\n".join(problems) if problems else "swift_lint: nothing suspicious")
sys.exit(1 if problems else 0)

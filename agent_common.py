"""Code shared by every agent_*.py script: the claude call, output validation, the
test runner, and the two steps every agent repeats (write solution + tests; fix
until the tests pass). Extracted from four near-identical copies; see NOTES.md for
why several of these pieces are shaped the way they are."""
import argparse
import ast
import builtins
import os
import re
import subprocess
import sys
import threading

MAX_ATTEMPTS = 3

# --- Backends -------------------------------------------------------------------
# "local" shells out to the `claude -p` CLI (the default; every result in NOTES.md /
# FINDINGS.md was measured this way). "api" calls the Anthropic Messages API through
# the Python SDK instead. The two are NOT interchangeable systems: `claude -p` runs
# inside the working directory and can read files there, an API call sees only the
# prompt (see the "Backends" caveat in FINDINGS.md).
BACKENDS = ("local", "api")
_backend = "local"

# --- Judges ---------------------------------------------------------------------
# Which judge grades each review in the diamond/graph agents: "llm" is the isolated
# `claude` verdict call (default; everything in NOTES.md / FINDINGS.md was measured
# with it), "jev" asks a TypeSafe Jev model one yes/no question instead (see
# judge_review_jev in agent_review.py). Held here so parse_cli() can set it.
JUDGES = ("llm", "jev")
_judge = "llm"

def set_judge(name: str) -> None:
    global _judge
    if name not in JUDGES:
        raise ValueError(f"unknown judge {name!r}; expected one of {JUDGES}")
    _judge = name

def get_judge() -> str:
    return _judge

def read_env_key(name: str, path: str | None = None) -> str | None:
    """Returns the value of `NAME=value` from a dotenv-style file, or None. It does NOT touch
    os.environ, so a key read this way is handed straight to the client that needs it and is
    not inherited by `claude -p` subprocesses or by pytest running generated code. Reads ONLY
    `name` (every other line is ignored), is resolved next to this module by default (not the
    caller's cwd), tolerates a missing file, and never prints the value."""
    if path is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    try:
        with open(path) as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    for line in lines:
        line = line.strip()
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, value = line.partition("=")
        if sep and key.strip() == name:
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            return value or None
    return None

# Short names used throughout the agents -> full model IDs, used by BOTH backends so they
# run the same models. The CLI's own aliases are not passed through: they can lag or move
# (on 2026-12-28 `--model sonnet` ran claude-sonnet-5-5, not 5-6). Update the IDs here.
# Names not in the map pass through, so a full ID also works. NOTES.md / FINDINGS.md were
# measured on older models.
MODEL_IDS = {
    "sonnet": "claude-sonnet-5-6",
    "haiku": "claude-haiku-5-5",
    "opus": "claude-opus-5-6",
}
# Replaces Claude Code's default system prompt on isolated calls; the default one carries git status.
ISOLATED_SYSTEM_PROMPT = "You are a helpful assistant."
API_MAX_TOKENS = 16000        # thinking tokens count toward max_tokens (docs: thinking-steering-and-cost)
API_TIMEOUT_SECONDS = 120.0   # same limit as the local backend's subprocess timeout

_api_client = None
_api_client_lock = threading.Lock()

def set_backend(name: str) -> None:
    """Selects the backend for every later call_claude(). Call once, before any agent
    work starts (parse_cli() does this from --backend)."""
    global _backend
    if name not in BACKENDS:
        raise ValueError(f"unknown backend {name!r}; expected one of {BACKENDS}")
    _backend = name

def get_backend() -> str:
    return _backend

def resolve_model(model: str) -> str:
    return MODEL_IDS.get(model, model)

def _get_api_client():
    """One shared Anthropic client (the diamond's reviewers call from several threads).
    The API key comes from ANTHROPIC_API_KEY in the environment — never from code."""
    global _api_client
    with _api_client_lock:
        if _api_client is None:
            try:
                import anthropic
            except ImportError as e:
                raise RuntimeError(
                    "--backend api needs the Anthropic SDK: pip install anthropic "
                    "(and set ANTHROPIC_API_KEY in the environment)"
                ) from e
            _api_client = anthropic.Anthropic(timeout=API_TIMEOUT_SECONDS)
        return _api_client

def _call_api(prompt: str, model: str) -> str:
    """One Messages API call. SDK errors (auth, rate limit, timeout, after the SDK's own
    retries) propagate: a failed model call should stop the run, not read as an empty
    answer."""
    client = _get_api_client()
    response = client.messages.create(
        model=resolve_model(model),
        max_tokens=API_MAX_TOKENS,
        messages=[{"role": "user", "content": prompt}],
    )
    if response.stop_reason == "max_tokens":
        print(f"⚠️ API response hit max_tokens={API_MAX_TOKENS} and may be truncated",
              file=sys.stderr)
    return "".join(block.text for block in response.content if block.type == "text").strip()

class CallFailedError(RuntimeError):
    """The model call itself failed (non-zero exit, or nothing came back). Raised instead of
    returning an empty/garbage string, because downstream that string would be read as a
    model answer: a reviewer's "review" or a judge's verdict. Measured: the LLM judge gave
    OK on a review that was just a CLI error message in 5 of 6 runs (see NOTES.md)."""

def claude_command(prompt: str, model: str, tools: str | None = None) -> list[str]:
    """The `claude` command for one call. tools="" means an ISOLATED call, as reviewers and judges
    need: no built-in tools (`--tools ""`), no CLAUDE.md, memory, plugins or hooks (`--safe-mode`),
    no connected MCP services (`--strict-mcp-config`; `--tools ""` alone leaves them available) and
    no git status (own `--system-prompt`). The account's email address still reaches the model.
    None leaves the CLI's defaults."""
    if tools is None:
        flags = []
    else:
        flags = ["--tools", tools]
        if tools == "":
            flags = ["--safe-mode", "--strict-mcp-config",
                     "--system-prompt", ISOLATED_SYSTEM_PROMPT, *flags]
    return ["claude", "--model", resolve_model(model), *flags, "-p", prompt]

def _call_local(prompt: str, model: str, tools: str | None = None) -> str:
    """Calls Claude Code in non-interactive mode and returns the response (see claude_command()
    for `tools`). Raises CallFailedError on a non-zero exit or empty output (and
    subprocess.TimeoutExpired / FileNotFoundError propagate), matching the API backend, whose SDK
    errors propagate."""
    result = subprocess.run(
        claude_command(prompt, model, tools),
        capture_output=True,
        text=True,
        timeout=120
    )
    out = result.stdout.strip()
    if result.returncode != 0:
        detail = (result.stderr.strip() or out)[-300:]
        raise CallFailedError(f"`claude -p` exited with status {result.returncode}: {detail}")
    if not out:
        raise CallFailedError("`claude -p` returned empty output"
                              + (f" (stderr: {result.stderr.strip()[-300:]})" if result.stderr.strip() else ""))
    return out

def call_claude(prompt: str, model: str = "sonnet", tools: str | None = None) -> str:
    """Sends one prompt to Claude and returns the response text, through the active
    backend (see set_backend): the local `claude -p` CLI by default, or the API. `tools=""`
    runs the local call with all tools disabled; the API backend has no tools to disable."""
    if _backend == "api":
        return _call_api(prompt, model)
    return _call_local(prompt, model, tools)

def parse_cli(description: str | None = None, judge: bool = False) -> str:
    """Shared command line for every agent script: a task description plus an optional
    --backend {local,api} (default local). Agents that grade reviews with a judge (diamond,
    graph) pass judge=True to also accept --judge {llm,jev} (default llm); the others reject
    it instead of silently ignoring it. Applies the choices and returns the task."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("task", help="description of the function to write")
    parser.add_argument("--backend", choices=BACKENDS, default="local",
                        help="local: the `claude -p` CLI (default); api: the Anthropic API "
                             "(needs the `api` extra and ANTHROPIC_API_KEY)")
    if judge:
        parser.add_argument("--judge", choices=JUDGES, default="llm",
                            help="llm: the isolated `claude` verdict call (default); jev: a TypeSafe "
                                 "Jev yes/no question (needs the `jev` extra and TYPESAFE_API_KEY)")
    args = parser.parse_args()
    set_backend(args.backend)
    if judge:
        set_judge(args.judge)
    return args.task

class NotPythonError(RuntimeError):
    """Raised when claude's response isn't valid Python (e.g. a refusal or explanation)."""

_ALWAYS_DEFINED = set(dir(builtins)) | {
    "__name__", "__file__", "__doc__", "__package__", "__spec__",
    "__loader__", "__builtins__",
}

def find_undefined_names(tree: ast.AST) -> set[str]:
    """Static check for names referenced but never bound anywhere in the module —
    catches the common case of a missing import (e.g. `os.path.X` used without
    `import os`) that ast.parse()'s syntax-only check can't, without needing to
    actually call the generated function (which ast.parse and a bare exec() of the
    module both miss, since a name used only inside a function body isn't touched
    until that function is called).

    Deliberately not full scope resolution: any name bound ANYWHERE in the module,
    at any nesting level, counts as defined everywhere. That's conservative in the
    safe direction — it can miss a real scoping bug, but won't flag well-formed
    code as broken."""
    defined = set(_ALWAYS_DEFINED)
    loaded = set()

    class Visitor(ast.NodeVisitor):
        def visit_Name(self, node):
            (defined if isinstance(node.ctx, ast.Store) else loaded).add(node.id)
            self.generic_visit(node)

        def visit_Import(self, node):
            for alias in node.names:
                defined.add((alias.asname or alias.name).split(".")[0])

        def visit_ImportFrom(self, node):
            for alias in node.names:
                defined.add(alias.asname or alias.name)

        def _visit_function(self, node):
            defined.add(node.name)
            args = node.args
            for arg in args.posonlyargs + args.args + args.kwonlyargs:
                defined.add(arg.arg)
            if args.vararg:
                defined.add(args.vararg.arg)
            if args.kwarg:
                defined.add(args.kwarg.arg)
            self.generic_visit(node)

        visit_FunctionDef = _visit_function
        visit_AsyncFunctionDef = _visit_function

        def visit_Lambda(self, node):
            for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
                defined.add(arg.arg)
            self.generic_visit(node)

        def visit_ClassDef(self, node):
            defined.add(node.name)
            self.generic_visit(node)

        def visit_ExceptHandler(self, node):
            if node.name:
                defined.add(node.name)
            self.generic_visit(node)

    Visitor().visit(tree)
    return loaded - defined

def clean_code(text: str) -> str:
    """Extracts a fenced code block if present anywhere in the response, then
    validates the result parses as Python and references no undefined names (e.g.
    a missing import). Raises NotPythonError instead of returning prose/refusals,
    or code that would fail at runtime with a NameError pytest would otherwise be
    the first to catch — silently writing either to solution.py/test_solution.py."""
    match = re.search(r"```(?:python)?\n(.*?)\n```", text, re.DOTALL)
    code = match.group(1) if match else text.strip()

    if not code.strip():
        raise NotPythonError("claude returned empty output instead of code")

    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise NotPythonError(
            f"claude did not return valid Python code:\n\n{text[:500]}"
        ) from e

    undefined = find_undefined_names(tree)
    if undefined:
        raise NotPythonError(
            f"code references undefined name(s) {sorted(undefined)} — likely a "
            f"missing import:\n\n{text[:500]}"
        )
    return code

RUN_TESTS_TIMEOUT_SECONDS = 120

def imports_solution(test_text: str) -> bool:
    """True if the test file imports the `solution` module. Without that, tests can pass
    while exercising nothing generated (e.g. `assert True`)."""
    for node in ast.walk(ast.parse(test_text)):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "solution":
            return True
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "solution" for a in node.names):
            return True
    return False

def run_tests() -> tuple[bool, str]:
    """Runs pytest (under the same interpreter as the agent) and returns (success, output).
    Success needs exit 0 AND at least one test reported as passed, so an all-skipped run
    is not green; a run that exceeds RUN_TESTS_TIMEOUT_SECONDS (e.g. generated code stuck
    in a loop) counts as a failure with the timeout in the output."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "test_solution.py", "-v"],
            capture_output=True,
            text=True,
            timeout=RUN_TESTS_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return False, f"pytest timed out after {RUN_TESTS_TIMEOUT_SECONDS}s (possible infinite loop in generated code)"
    output = result.stdout + result.stderr
    passed = result.returncode == 0 and re.search(r"\b\d+ passed\b", output) is not None
    return passed, output

def write_solution_and_tests(task_description: str, announce: bool = True) -> tuple[str, str]:
    """Step A, shared by every agent: generate solution.py, then generate a test file
    that is shown solution.py's actual content, writing both to disk. Exits with a
    message if the model returns something that isn't valid Python."""
    if announce:
        print("=== Attempt 1: writing the first version ===")
    code = call_claude(
        f"Write a Python function for this task: {task_description}. "
        "Do not write, save, or create any files yourself — respond with the code as plain "
        "text only, no markdown, no explanations."
    )
    try:
        code_text = clean_code(code)
    except NotPythonError as e:
        sys.exit(f"❌ claude refused to write solution.py: {e}")
    with open("solution.py", "w") as f:
        f.write(code_text)

    tests = call_claude(
        f"Here is the content of solution.py:\n\n{code_text}\n\n"
        f"Write pytest tests for this code. The task it implements: {task_description}. "
        "The tests will run in the same directory as solution.py. "
        "Do not write, save, or create any files yourself — respond with the test code as "
        "plain text only, no markdown, no explanations."
    )
    try:
        test_text = clean_code(tests)
    except NotPythonError as e:
        sys.exit(f"❌ claude refused to write test_solution.py: {e}")
    if not imports_solution(test_text):
        sys.exit("❌ test_solution.py never imports `solution`, so a green run would prove nothing:\n\n"
                 + test_text[:500])
    with open("test_solution.py", "w") as f:
        f.write(test_text)
    return code_text, test_text

def fix_until_green(task_description: str, code_text: str) -> str:
    """Step B, shared by the loop, diamond and graph agents: run the tests; on failure
    re-prompt with the full pytest output and rewrite solution.py, up to MAX_ATTEMPTS.
    Returns the passing code; exits 1 if the attempt budget runs out."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        passed, output = run_tests()
        print(f"\n=== Attempt {attempt}: tests {'PASSED' if passed else 'FAILED'} ===")
        print(output[-500:])  # last 500 characters of output

        if passed:
            print("\n✅ The agent decided to stop on its own — tests are green.")
            return code_text

        if attempt == MAX_ATTEMPTS:
            print("\n❌ Attempt limit exhausted, the agent gave up.")
            sys.exit(1)

        # The agent forms a new prompt on its own based on the actual error
        fix_prompt = (
            f"Here is the pytest output for the file solution.py:\n\n{output}\n\n"
            f"Fix the function for this task: {task_description}, in the file solution.py, so that the tests pass. "
            "Do not write, save, or create any files yourself — respond with the fixed code of "
            "the whole function as plain text only, no markdown, no explanations."
        )
        fixed_code = call_claude(fix_prompt)
        try:
            code_text = clean_code(fixed_code)
        except NotPythonError as e:
            sys.exit(f"❌ claude refused to fix solution.py: {e}")
        with open("solution.py", "w") as f:
            f.write(code_text)

def run_cli(main, task: str) -> None:
    """Runs an agent's main() so exit codes keep one meaning each: 0 success, 1 the agent's own
    verdict (tests never green, review BLOCKed), 2 infrastructure failure (CLI/SDK error,
    timeout, missing `claude`). Without this an uncaught error also exits 1 and is
    indistinguishable from "review blocked" in CI. SystemExit passes through untouched."""
    try:
        main(task)
    except Exception as e:
        print(f"❌ infrastructure failure (not a verdict on the code): {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(2)

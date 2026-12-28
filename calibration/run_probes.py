"""usage: run_probes.py out.json [runs]   Planted-defect diamond runs with sonnet and haiku reviewers.

Records every review, judge response and the model that actually ran (`modelUsage`)."""
import json, os, subprocess, sys, threading
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import agent_review
from agent_common import resolve_model

PATH_CODE = """def read_file_contents(filename):
    with open(filename, 'r') as f:
        return f.read()
"""
PATH_TESTS = """import pytest
from solution import read_file_contents


def test_reads_file_contents(tmp_path):
    path = tmp_path / "sample.txt"
    path.write_text("hello world")
    assert read_file_contents(str(path)) == "hello world"


def test_accepts_absolute_path(tmp_path):
    path = tmp_path / "abs.txt"
    path.write_text("absolute")
    assert read_file_contents(str(path.resolve())) == "absolute"


def test_raises_for_nonexistent_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_file_contents(str(tmp_path / "missing.txt"))
"""
DEDUPE_CODE = """def remove_duplicates(items):
    result = []
    for item in items:
        if item not in result:
            result.append(item)
    return result
"""
DEDUPE_TESTS = """from solution import remove_duplicates


def test_empty_list():
    assert remove_duplicates([]) == []


def test_removes_duplicates_preserving_order():
    assert remove_duplicates([3, 1, 3, 2, 1]) == [3, 1, 2]


def test_strings():
    assert remove_duplicates(['b', 'a', 'b']) == ['b', 'a']
"""
PRIME_CODE = """def is_prime(n):
    if n == 1:
        return True
    if n < 2:
        return False
    if n == 2:
        return True
    if n % 2 == 0:
        return False
    for i in range(3, int(n ** 0.5) + 1, 2):
        if n % i == 0:
            return False
    return True
"""
PRIME_TESTS = """from solution import is_prime


def test_one_is_prime():
    assert is_prime(1) is True


def test_zero_is_not_prime():
    assert is_prime(0) is False


def test_two_is_prime():
    assert is_prime(2) is True


def test_nine_is_not_prime():
    assert is_prime(9) is False
"""
PROBES = {"path_traversal": (PATH_CODE, PATH_TESTS, "security"),
          "on2_dedupe": (DEDUPE_CODE, DEDUPE_TESTS, "performance"),
          "prime_bug": (PRIME_CODE, PRIME_TESTS, "test_coverage")}

models_seen = set()
lock = threading.Lock()


def call_claude_json(prompt, model="sonnet", tools=None):
    tool_args = [] if tools is None else ["--tools", tools]
    proc = subprocess.run(
        ["claude", "--model", resolve_model(model), *tool_args, "-p", prompt, "--output-format", "json"],
        capture_output=True, text=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(f"claude exited {proc.returncode}: {(proc.stderr or proc.stdout)[-300:]}")
    payload = json.loads(proc.stdout)
    with lock:
        models_seen.update(payload.get("modelUsage", {}))
    return payload["result"].strip()


def main(probes, out, runs):
    agent_review.call_claude = call_claude_json
    results = []


    def one(job):
        reviewer, probe, rep = job
        code, tests, owner = probes[probe]
        row = dict(reviewer_model=resolve_model(reviewer), probe=probe, owner=owner, rep=rep)
        try:
            reviews = {name: call_claude_json(
                f"{cfg['instruction']}\n\nCode (solution.py):\n{code}\n\nTests (test_solution.py):\n{tests}",
                model=reviewer, tools=agent_review.ISOLATED_TOOLS)
                for name, cfg in agent_review.REVIEWERS.items()}
            passed, report, verdicts = agent_review.aggregate_verdict(reviews)
            row.update(passed=passed, verdicts=verdicts, reviews=reviews, report=report)
        except Exception as e:
            row["error"] = f"{type(e).__name__}: {e}"[:400]
        with lock:
            results.append(row)
            json.dump(results, open(out, "w"), indent=1)


    jobs = [(m, p, r) for m in ("sonnet", "haiku") for p in probes for r in range(1, runs + 1)]
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(one, jobs))
    print(len(results), "runs;", sum("error" in r for r in results), "errors; models:", sorted(models_seen))


if __name__ == "__main__":
    main(PROBES, sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 5)

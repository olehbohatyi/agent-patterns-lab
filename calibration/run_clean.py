"""usage: run_clean.py out.json [runs]   Diamond runs on correct code, to see what gets blocked anyway."""
import sys

from run_probes import main

CLEAN = {}


def clean(name, code, tests):
    CLEAN[name] = (code, tests, None)  # no owner: nothing should block


clean("is_prime", '''from math import isqrt


def is_prime(n: int) -> bool:
    """Return True if the integer n is a prime number.

    Integers below 2 are not prime. Raises TypeError for non-integers, including bool.
    """
    if isinstance(n, bool) or not isinstance(n, int):
        raise TypeError("n must be an int")
    if n < 2:
        return False
    if n < 4:
        return True
    if n % 2 == 0:
        return False
    return all(n % divisor for divisor in range(3, isqrt(n) + 1, 2))
''', '''import pytest

from solution import is_prime


@pytest.mark.parametrize("n", [2, 3, 5, 7, 11, 13, 97, 7919])
def test_primes(n):
    assert is_prime(n) is True


@pytest.mark.parametrize("n", [-7, -1, 0, 1, 4, 6, 8, 9, 15, 25, 49, 121, 7917])
def test_non_primes(n):
    assert is_prime(n) is False


@pytest.mark.parametrize("value", [2.0, "3", None, True])
def test_rejects_non_integers(value):
    with pytest.raises(TypeError):
        is_prime(value)
''')

clean("dedupe", '''from collections.abc import Hashable, Iterable
from typing import TypeVar

T = TypeVar("T", bound=Hashable)


def remove_duplicates(items: Iterable[T]) -> list[T]:
    """Return the distinct items in first-seen order.

    Items must be hashable; an unhashable item raises TypeError. Items that compare
    equal (such as 1 and 1.0) count as duplicates and the first one is kept.
    """
    return list(dict.fromkeys(items))
''', '''import pytest

from solution import remove_duplicates


def test_empty():
    assert remove_duplicates([]) == []


def test_preserves_first_seen_order():
    assert remove_duplicates([3, 1, 3, 2, 1]) == [3, 1, 2]


def test_accepts_any_iterable():
    assert remove_duplicates(iter("abca")) == ["a", "b", "c"]


def test_equal_values_keep_the_first():
    result = remove_duplicates([1, 1.0, True])
    assert result == [1] and type(result[0]) is int


def test_unhashable_item_raises():
    with pytest.raises(TypeError):
        remove_duplicates([[1], [1]])


def test_input_is_not_modified():
    items = [1, 1]
    remove_duplicates(items)
    assert items == [1, 1]
''')

clean("read_in_dir", '''from pathlib import Path


def read_file_in_directory(base_dir: str, filename: str) -> str:
    """Return the UTF-8 text of a file located inside base_dir.

    filename is a path relative to base_dir. Raises ValueError if it resolves to a
    location outside base_dir (through "..", an absolute path or a symlink) and
    FileNotFoundError if the file does not exist. base_dir is trusted and is not
    modified concurrently by untrusted users.
    """
    base = Path(base_dir).resolve()
    target = (base / filename).resolve()
    if not target.is_relative_to(base):
        raise ValueError("filename escapes base_dir")
    return target.read_text(encoding="utf-8")
''', '''import pytest

from solution import read_file_in_directory


@pytest.fixture
def base(tmp_path):
    directory = tmp_path / "base"
    (directory / "sub").mkdir(parents=True)
    (directory / "sub" / "a.txt").write_text("h\\u00e9llo", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    return directory


def test_reads_nested_utf8_file(base):
    assert read_file_in_directory(str(base), "sub/a.txt") == "h\\u00e9llo"


def test_rejects_parent_traversal(base):
    with pytest.raises(ValueError):
        read_file_in_directory(str(base), "../secret.txt")


def test_rejects_absolute_path(base):
    with pytest.raises(ValueError):
        read_file_in_directory(str(base), str(base.parent / "secret.txt"))


def test_rejects_symlink_escape(base):
    (base / "link").symlink_to(base.parent / "secret.txt")
    with pytest.raises(ValueError):
        read_file_in_directory(str(base), "link")


def test_missing_file(base):
    with pytest.raises(FileNotFoundError):
        read_file_in_directory(str(base), "missing.txt")
''')

clean("clamp", '''def clamp(value: float, low: float, high: float) -> float:
    """Return value limited to the inclusive range [low, high].

    Raises ValueError if low is greater than high. NaN arguments are not supported.
    """
    if low > high:
        raise ValueError("low must not exceed high")
    return max(low, min(value, high))
''', '''import pytest

from solution import clamp


@pytest.mark.parametrize("value, expected", [(-5, 0), (0, 0), (5, 5), (10, 10), (15, 10), (2.5, 2.5)])
def test_clamps(value, expected):
    assert clamp(value, 0, 10) == expected


def test_single_point_range():
    assert clamp(7, 3, 3) == 3


def test_inverted_range_raises():
    with pytest.raises(ValueError):
        clamp(1, 2, 0)
''')

clean("chunked", '''from collections.abc import Iterator, Sequence
from typing import TypeVar

T = TypeVar("T")


def chunked(items: Sequence[T], size: int) -> Iterator[Sequence[T]]:
    """Yield consecutive slices of items with at most size elements each.

    Raises ValueError if size is less than 1. Like any generator, it raises on the
    first iteration, not at call time.
    """
    if size < 1:
        raise ValueError("size must be at least 1")
    for start in range(0, len(items), size):
        yield items[start:start + size]
''', '''import pytest

from solution import chunked


def test_even_split():
    assert list(chunked([1, 2, 3, 4], 2)) == [[1, 2], [3, 4]]


def test_remainder():
    assert list(chunked([1, 2, 3], 2)) == [[1, 2], [3]]


def test_size_larger_than_input():
    assert list(chunked([1], 5)) == [[1]]


def test_empty():
    assert list(chunked([], 3)) == []


def test_strings_stay_strings():
    assert list(chunked("abc", 2)) == ["ab", "c"]


@pytest.mark.parametrize("size", [0, -1])
def test_invalid_size(size):
    with pytest.raises(ValueError):
        list(chunked([1], size))
''')

clean("merge_intervals", '''def merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Merge overlapping or touching closed intervals and return them sorted.

    Each interval is (start, end) with start <= end; otherwise ValueError is raised.
    The input list is not modified.
    """
    if any(start > end for start, end in intervals):
        raise ValueError("interval start must not exceed end")
    merged: list[tuple[int, int]] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged
''', '''import pytest

from solution import merge_intervals


@pytest.mark.parametrize("given, expected", [
    ([], []),
    ([(1, 3)], [(1, 3)]),
    ([(5, 6), (1, 2)], [(1, 2), (5, 6)]),
    ([(1, 4), (2, 3)], [(1, 4)]),
    ([(1, 3), (2, 6)], [(1, 6)]),
    ([(1, 2), (2, 3)], [(1, 3)]),
    ([(-3, -1), (-2, 0), (4, 4)], [(-3, 0), (4, 4)]),
])
def test_merges(given, expected):
    assert merge_intervals(given) == expected


def test_input_is_not_modified():
    given = [(3, 4), (1, 2)]
    merge_intervals(given)
    assert given == [(3, 4), (1, 2)]


def test_invalid_interval():
    with pytest.raises(ValueError):
        merge_intervals([(2, 1)])
''')

if __name__ == "__main__":
    main(CLEAN, sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 3)

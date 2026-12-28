# Over-blocking test: clean code (written before any call)

6 correct functions with tests (`run_clean.py`); three are fixed versions of the planted defects.
Reviewers claude-sonnet-5-6 and claude-haiku-5-5, judge claude-sonnet-5-6, tools disabled.
3 runs per function per reviewer model (36 runs).

Report: runs ending in FAIL per cell, and blocking categories. Every block is then read and sorted
(one rater, Claude, who also wrote the code):
- real: a defect that can be reproduced by running the code, or a behavior plainly wrong per its docstring.
- over-block: style preference, extra test wishes, performance or security concerns that need a
  use the docstring does not describe, or a factually wrong claim.
- debatable: reasonable reviewers could differ; say why.
A rubric-following block on a hedged concern still counts as over-block or debatable here, since the
question is what the pipeline does to correct code. Counts for these functions only, no rates.

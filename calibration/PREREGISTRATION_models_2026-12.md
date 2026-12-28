# Re-test on claude-sonnet-5-6 / claude-haiku-5-5 (written before any call)

Judge: `judge_review_llm` on claude-sonnet-5-6, tools disabled.

A. Frozen corpus (`corpus.json`, 27 reviews, labels unchanged), 3 runs each. Report majority-vote
   agreement with labels, every differing case, and unstable cases. Compare with the earlier
   tools-disabled run on claude-sonnet-5 (26/27).
B. Planted defects, 5 diamond runs per defect per reviewer model (sonnet-5-6, haiku-5-5):
   path traversal (owner: security), O(n^2) dedupe (owner: performance), is_prime(1) (owner:
   test_coverage). Report per cell: runs where the final verdict is FAIL, runs where the owner
   category blocks, and which other categories block.

Claims allowed: counts for these probes only, no rates. 5 runs cannot separate close results.

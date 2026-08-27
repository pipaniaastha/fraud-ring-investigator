"""
Evaluation harness -- FEATURES.md section 6.

Combines the deterministic rules-engine verdict with the AI investigation
layer's conclusion (where one exists) into one final per-transaction
prediction, then scores that prediction against ground truth: confusion
matrix, precision/recall/F1/false-positive-rate, a stated ₹ false-positive
cost methodology, root-cause/cluster-type classification accuracy,
throughput, and the unresolved rate -- shown prominently, never buried.

Nothing here calls a model. It reads whatever rules-engine output and
(optionally) pre-computed AI investigations it's given -- see
src/ai_investigator/run.py for how those are produced, deliberately and
separately, before they cost anything.
"""

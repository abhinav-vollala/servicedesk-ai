# Evaluation results

_Generated 2026-12-19 by `python -m eval.run`. Re-run it to reproduce._

Corpus: 7 documents (3 PDF, 4 TXT; one is staff-only). Two question sets are reported separately: a **development set** (24 answerable, 7 unanswerable, 2 access-control) that the retrieval thresholds were calibrated on, and a **held-out test set** (21 answerable, 8 unanswerable, 2 access-control) written afterwards and never used for tuning. **The test-set numbers are the honest estimate; the development-set numbers are optimistic.** See `backend/eval/README.md` for method and limitations.

## Held-out test set (not used for tuning)

| Metric | lexical (`local-lexical:hashing-v1`) | semantic (`local-semantic:BAAI/bge-small-en-v1.5`) |
|---|---|---|
| Retrieval hit@1 | 100% | 90% |
| Retrieval hit@3 | 100% | 100% |
| Retrieval hit@5 | 100% | 100% |
| Retrieval MRR | 1.00 | 0.95 |
| Answered (answerable questions) | 81% | 71% |
| Answer correctness (key-fact recall) | 81% | 71% |
| Answer faithfulness (heuristic) | 100% | 100% |
| Citation precision | 76% | 62% |
| Citation recall | 81% | 71% |
| Citation validity (matches stored chunk) | 100% | 100% |
| Correct refusals (unanswerable) | 4/8 | 4/8 |
| Staff-only question: employee correctly refused | 2/2 | 2/2 |
| Staff-only question: staff correctly answered | 2/2 | 2/2 |
| Staff-only content leaked to an employee | 0 | 0 |
| Median latency per question | 3 ms | 21 ms |
| Thresholds (similarity / term coverage) | 0.1 / 0.3 | 0.6 / 0.3 |
| Top score, answerable (min / median) | 0.061 / 0.205 | 0.613 / 0.745 |
| Top score, unanswerable (median / max) | 0.158 / 0.295 | 0.668 / 0.755 |

### Failures: lexical

- `t-pwd-1`: rank of expected source = 1, response type = no_answer, key facts present = False
- `t-hw-2`: rank of expected source = 1, response type = no_answer, key facts present = False
- `t-hw-3`: rank of expected source = 1, response type = no_answer, key facts present = False
- `t-net-3`: rank of expected source = 1, response type = no_answer, key facts present = False
- `t-none-1` (unanswerable) was **answered** instead of refused (top score 0.232)
- `t-none-2` (unanswerable) was **answered** instead of refused (top score 0.131)
- `t-none-4` (unanswerable) was **answered** instead of refused (top score 0.254)
- `t-none-7` (unanswerable) was **answered** instead of refused (top score 0.185)
- `t-pwd-1` was refused although answerable (reason: low_coverage)
- `t-hw-2` was refused although answerable (reason: low_coverage)
- `t-hw-3` was refused although answerable (reason: below_score)
- `t-net-3` was refused although answerable (reason: below_score)

### Failures: semantic

- `t-vpn-2`: rank of expected source = 2, response type = answer, key facts present = True
- `t-pwd-1`: rank of expected source = 1, response type = no_answer, key facts present = False
- `t-mail-2`: rank of expected source = 2, response type = answer, key facts present = True
- `t-hw-1`: rank of expected source = 1, response type = no_answer, key facts present = False
- `t-hw-2`: rank of expected source = 1, response type = no_answer, key facts present = False
- `t-hw-3`: rank of expected source = 1, response type = no_answer, key facts present = False
- `t-net-1`: rank of expected source = 1, response type = no_answer, key facts present = False
- `t-net-3`: rank of expected source = 1, response type = no_answer, key facts present = False
- `t-none-1` (unanswerable) was **answered** instead of refused (top score 0.654)
- `t-none-2` (unanswerable) was **answered** instead of refused (top score 0.706)
- `t-none-4` (unanswerable) was **answered** instead of refused (top score 0.755)
- `t-none-7` (unanswerable) was **answered** instead of refused (top score 0.729)
- `t-pwd-1` was refused although answerable (reason: low_coverage)
- `t-hw-1` was refused although answerable (reason: low_coverage)
- `t-hw-2` was refused although answerable (reason: low_coverage)
- `t-hw-3` was refused although answerable (reason: low_coverage)
- `t-net-1` was refused although answerable (reason: low_coverage)
- `t-net-3` was refused although answerable (reason: low_coverage)

## Development set (thresholds were calibrated here)

| Metric | lexical (`local-lexical:hashing-v1`) | semantic (`local-semantic:BAAI/bge-small-en-v1.5`) |
|---|---|---|
| Retrieval hit@1 | 92% | 96% |
| Retrieval hit@3 | 100% | 100% |
| Retrieval hit@5 | 100% | 100% |
| Retrieval MRR | 0.96 | 0.98 |
| Answered (answerable questions) | 92% | 100% |
| Answer correctness (key-fact recall) | 92% | 100% |
| Answer faithfulness (heuristic) | 100% | 100% |
| Citation precision | 85% | 94% |
| Citation recall | 92% | 100% |
| Citation validity (matches stored chunk) | 100% | 100% |
| Correct refusals (unanswerable) | 6/7 | 6/7 |
| Staff-only question: employee correctly refused | 2/2 | 2/2 |
| Staff-only question: staff correctly answered | 2/2 | 2/2 |
| Staff-only content leaked to an employee | 0 | 0 |
| Median latency per question | 3 ms | 19 ms |
| Thresholds (similarity / term coverage) | 0.1 / 0.3 | 0.6 / 0.3 |
| Top score, answerable (min / median) | 0.093 / 0.247 | 0.606 / 0.741 |
| Top score, unanswerable (median / max) | 0.088 / 0.143 | 0.592 / 0.684 |

### Failures: lexical

- `mail-2`: rank of expected source = 2, response type = answer, key facts present = True
- `mail-5`: rank of expected source = 1, response type = no_answer, key facts present = False
- `sw-1`: rank of expected source = 2, response type = no_answer, key facts present = False
- `none-4` (unanswerable) was **answered** instead of refused (top score 0.132)
- `mail-5` was refused although answerable (reason: below_score)
- `sw-1` was refused although answerable (reason: low_coverage)

### Failures: semantic

- `vpn-4`: rank of expected source = 2, response type = answer, key facts present = True
- `none-4` (unanswerable) was **answered** instead of refused (top score 0.684)

## What each gate contributes (ablation)

The real pipeline run with one gate switched off. Higher is better in both columns.

**lexical**

| Configuration | Answerable questions answered | Unanswerable questions refused |
|---|---|---|
| semantic gate only | 96% | 57% |
| coverage gate only | 100% | 86% |
| both gates (default) | 92% | 86% |

**semantic**

| Configuration | Answerable questions answered | Unanswerable questions refused |
|---|---|---|
| semantic gate only | 100% | 57% |
| coverage gate only | 100% | 86% |
| both gates (default) | 100% | 86% |


## Classification (rule-based)

| Set | Items | Category accuracy | Priority accuracy |
|---|---|---|---|
| Development (used to build the rules) | 24 | 100% | 100% |
| **Held-out (not used to tune)** | 30 | **93%** | **87%** |

Held-out mistakes (expected vs predicted, category / priority):

- "Ransomware message on screen, files are being renamed": expected Other / Critical, got Hardware / Critical
- "Excel crashes whenever I open the quarterly workbook": expected Software / Medium, got Software / Low
- "Teams will not let me share my screen in meetings": expected Software / Medium, got Hardware / Medium
- "Where can I find the visitor parking policy?": expected Other / Low, got Other / Medium
- "I need a desk move from floor 2 to floor 4": expected Other / Low, got Other / Medium
- "The coffee machine in the kitchen is broken": expected Other / Low, got Other / Medium

## Threshold sweep (top retrieval score)

**lexical**: fraction of answerable questions kept vs unanswerable questions refused at each cut-off.

| Threshold | Answerable kept | Unanswerable refused |
|---|---|---|
| 0.045 | 100% | 0% |
| 0.076 | 100% | 43% |
| 0.106 | 92% | 57% |
| 0.137 | 88% | 71% |
| 0.168 | 83% | 100% |
| 0.198 | 71% | 100% |
| 0.229 | 54% | 100% |
| 0.26 | 46% | 100% |
| 0.29 | 33% | 100% |
| 0.321 | 33% | 100% |
| 0.352 | 21% | 100% |
| 0.382 | 8% | 100% |
| 0.413 | 4% | 100% |

**semantic**: fraction of answerable questions kept vs unanswerable questions refused at each cut-off.

| Threshold | Answerable kept | Unanswerable refused |
|---|---|---|
| 0.425 | 100% | 0% |
| 0.46 | 100% | 14% |
| 0.496 | 100% | 14% |
| 0.532 | 100% | 14% |
| 0.568 | 100% | 43% |
| 0.604 | 100% | 57% |
| 0.64 | 96% | 71% |
| 0.675 | 88% | 86% |
| 0.711 | 62% | 100% |
| 0.747 | 46% | 100% |
| 0.783 | 38% | 100% |
| 0.819 | 12% | 100% |
| 0.854 | 4% | 100% |


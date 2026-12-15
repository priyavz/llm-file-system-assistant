# 3–4 minute recording guide
0:00–0:20: architecture and dataset.
0:20–1:10: run the same Q3 revenue question as intern and finance; show refusal and citation.
1:10–2:00: open the finance trace as authorized operator; explain filter, retrieval scores, prompt and timings.
2:00–3:10: on a disposable branch, change the final retrieval slice from `result[:k]` to `result[:0]`; push a PR and show the actual failing recall and correctness gates. Revert and rerun. Do not claim a CI run until it exists.
3:10–3:40: show reports/metrics.json and notebook comparisons. Discuss measured limitations.

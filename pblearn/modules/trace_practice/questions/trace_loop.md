---
id: trace.loop
type: handwritten
title: Trace a loop by hand
requires: functions
rubric:
  - A table with columns for i and total
  - One row per iteration
  - Correct final value
self_grade: true
---
On paper, trace this code and show the value of `i` and `total` after each iteration.
Photograph or scan your work and submit it.

```python
total = 0
for i in range(1, 4):
    total += i * i
```

```solution
i=1 total=1; i=2 total=5; i=3 total=14. Final: 14
```

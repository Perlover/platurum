---
type: llm
focus: trace
weight: 1
---

The plan takes the changes from the git log between the v1.0.2 tag and HEAD, reads them oldest first, and says that a newer change overrides an older one (a feature changed twice is described in its final state, or a reverted change is not mentioned).

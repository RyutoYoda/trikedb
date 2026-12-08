---
name: order-quality
description: Check one fictional batch for required fields, duplicate IDs, and total consistency.
---

# Order quality Skill

Apply these checks to the current batch only:

1. Check required fields: order ID, customer name, currency, and total.
2. Report duplicate IDs with every affected record; never deduplicate silently.
3. Recalculate line totals using the same currency and precision as the source.
4. Return findings with evidence and affected order IDs.
5. If the source is incomplete, state what is missing and stop short of guessing.

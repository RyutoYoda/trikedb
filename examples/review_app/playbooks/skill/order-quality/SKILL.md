---
name: order-quality
description: Check one fictional order batch for required fields, valid totals, and duplicate IDs.
---

# Order quality checks

Apply these checks to the current batch only:

1. Confirm each order has an ID, customer name, currency, and total.
2. Flag duplicate order IDs; do not silently deduplicate them.
3. Confirm line-item amounts sum to the declared order total using the same currency.
4. Treat blank values as missing. Do not infer or fill them.
5. Return a concise list of findings and identify the affected order IDs.

This is a fictional example skill. It does not connect to a database or external
service.

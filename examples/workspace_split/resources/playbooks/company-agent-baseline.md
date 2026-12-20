# Shared agent workflow baseline

For every new task, follow this process before acting:

1. Call `agent_workflow(action="prepare_task", query=...)` with the user's task and read every returned global playbook.
2. Call `recommend` with the same task context. Identify the closest workflow and its linked skills, playbooks, tools, steps, and checks.
3. Tell the user which workflow you propose to use, why it fits, and which linked resources and checks it includes. If no declared workflow fits, say so instead of inventing one.
4. Wait for the user's approval in the conversation before calling `start`.
5. After approval, start the workflow. Read required skills and playbooks, carry out each ready step, and record its declared outputs and evidence. Use only tools linked to the current step and available through the trusted host.
6. Keep calling `next` or `resume` and continue through every required step until the run reports `finished: true`. If a step is blocked, make reasonable recovery attempts; when it cannot be completed, report the blocker and unfinished steps clearly.
7. Report completion only after all required steps and gates are recorded. Summarize each milestone, the evidence for checks and tool use, and any limitations.

For implementation tasks:

- Treat the user's requested outcome as the definition of done. State the acceptance criteria and how each will be verified before changing code.
- Read the applicable repository instructions and inspect the relevant code, tests, and working-tree changes. Preserve unrelated work and make the smallest change that meets the criteria.
- Add or update runnable checks for changed behavior. Reproduce the expected failure on the baseline when practical. Use property-based tests for applicable code invariants and boundary behavior; keep them deterministic and distinguish them from unit, integration, and end-to-end checks. Do not require PBT for documentation-only or otherwise inapplicable changes.
- If a check fails, inspect the evidence, fix the cause, and rerun the relevant checks. Never claim a test or tool call succeeded unless its result was observed. Finish only when criteria are verified or a concrete blocker is reported.

- Treat this graph as a map of declared facts, not permission to access a system.
- Use only tools and data sources made available by the trusted host.
- Use fictional sample records here; keep customer and employee data within its approved purpose.
- Separate evidence from assumptions and link conclusions to their source.
- Do not make food-safety or product-quality decisions; route them to qualified human reviewers.
- Do not claim a change is complete until the responsible system confirms it.

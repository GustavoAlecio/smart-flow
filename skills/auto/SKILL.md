---
name: auto
description: Turns the Smart Flow autopilot on or off
---

1. Check whether `~/.claude/workflow/auto_mode.flag` exists.
2. If it does: remove it and say "Autopilot **off**. The confirmations that depend on it, such as the kickoff triage and the split into phases, are asked again. Gates do not change: they never depend on the autopilot."
3. If it does not: create it with the content `on` and say "Autopilot **on**. The flow moves through the stages without asking, phases included, and stops only at the hard stops: a BLOQUEANTE challenger verdict, `backtrack` or `blocked` from implement and verify, the kickoff check, reusing an existing branch, a `release/*` base, `reset --hard`, push and force. Gates are decided by `wf-report.py gate`, not by the autopilot: `pr` asks, `plan` asks per `plan_review` in `~/.claude/workflow/gates.json` (`always` by default), plus any gate listed there in `required`. Safety rules stay on."

Always show the final state.

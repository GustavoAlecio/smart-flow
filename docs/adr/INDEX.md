# ADR Index

> Gerado por `adr-index.py reindex`. Não editar à mão.

| ID | Título | Status | Affects | Supersedes | Superseded by |
|---|---|---|---|---|---|
| [[0001-only-the-pr-gate-asks\|0001]] | Only the pr gate asks; spec, plan and tasks pass on their own and the critic runs once | superseded | `bin/wf-report.py`<br>`agents/gate-critic.md`<br>`skills/challenge-spec/SKILL.md`<br>`skills/plan/SKILL.md`<br>`skills/tasks/SKILL.md`<br>`tests/bin.test.sh` |  | 0031 |
| [[0006-testes-de-workflow-fora-do-g0\|0006]] | Testes de workflow e scripts fora do G0 | superseded | `tests/**`<br>`workflows/**`<br>`bin/**` |  | 0008 |
| [[0008-testes-fora-do-g0-incluem-engine\|0008]] | Testes de workflow, scripts e engine fora do G0 | accepted | `tests/**`<br>`workflows/**`<br>`bin/**`<br>`engine/**` | 0006 |  |
| [[0020-relatorio-de-ciclo-por-contrato\|0020]] | Relatório de ciclo por contrato, escrito só pelo wf-report.py e lido pelo app | accepted | `bin/wf-report.py`<br>`bin/current_json.py`<br>`bin/archive-cycle.sh`<br>`skills/*/SKILL.md`<br>`app/lib/data/report_parser.dart`<br>`app/lib/data/flow_aggregates.dart`<br>`app/lib/features/flow/**` |  |  |
| [[0021-gates-como-pergunta-e-fluxo-com-sessao\|0021]] | Gates do Fluxo como AskUserQuestion decididos por wf-report.py, respondidos no Fluxo com a sessão embutida | superseded | `bin/wf-report.py`<br>`skills/*/SKILL.md`<br>`engine/sessions.mjs`<br>`app/lib/features/flow/**`<br>`app/lib/features/sessions/session_view.dart`<br>`app/lib/data/flow_aggregates.dart`<br>`app/lib/data/session_reducer.dart` |  | 0029 |
| [[0022-identidade-de-ciclo-progressiva-e-sessao-pelo-ambiente\|0022]] | Identidade de ciclo progressiva e sessão pelo ambiente no wf-report.py | accepted | `bin/wf-report.py`<br>`skills/kickoff/SKILL.md`<br>`app/lib/data/workflow_parser.dart` |  |  |
| [[0026-fluxo-smart-orquestrado-pela-engine\|0026]] | Fluxo Smart orquestrado pela engine | accepted | `engine/**`<br>`workflows/*.js`<br>`skills/implement/SKILL.md`<br>`skills/verify/SKILL.md`<br>`skills/plan/SKILL.md`<br>`tests/harness.mjs`<br>`bin/wf-run.sh` |  |  |
| [[0029-gate-como-resumo-de-decisao\|0029]] | Gate do Fluxo como resumo de decisão, com a regra de parada no wf-report.py e sem o piloto | accepted | `bin/wf-report.py`<br>`agents/gate-critic.md`<br>`skills/*/SKILL.md`<br>`docs/smart-flow.md`<br>`tests/bin.test.sh` | 0021 |  |
| [[0030-mapa-de-arquitetura-nos-gates\|0030]] | Mapa de arquitetura nos gates plan e pr, o do plano do autor e o construído do diff | accepted | `bin/wf-report.py`<br>`agents/gate-critic.md`<br>`skills/plan/SKILL.md`<br>`skills/complete/SKILL.md` |  |  |
| [[0031-plan-gate-is-an-interactive-architecture-review\|0031]] | The plan gate is an interactive architecture review; spec and tasks still pass on their own | accepted | `bin/wf-report.py`<br>`bin/plan-review-page.py`<br>`bin/plan-contract.py`<br>`skills/plan/SKILL.md`<br>`workflows/smart-verify.js`<br>`tests/bin.test.sh` | 0001 |  |
| [[0032-plan-review-record\|0032]] | A structural plan is argued by opponents and reviewed as a visual record | accepted | `bin/wf-report.py`<br>`bin/plan-review-page.py`<br>`bin/plan_ata.py`<br>`agents/plan-opponent.md`<br>`agents/plan-moderator.md`<br>`skills/plan/SKILL.md`<br>`tests/bin.test.sh` |  |  |
| [[0033-review-record-is-read-through-diagrams\|0033]] | The plan review record is read through diagrams | accepted | `bin/wf-report.py`<br>`bin/plan-review-page.py`<br>`bin/plan_ata.py`<br>`agents/plan-moderator.md`<br>`skills/plan/SKILL.md`<br>`tests/bin.test.sh` |  |  |

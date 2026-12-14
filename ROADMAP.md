# Contributor roadmap

Pick one issue and comment before starting. The live queues show current status. These proposals have no fixed release dates.

[Unassigned work](https://github.com/Wareeday/ops-audit-agents/issues?q=is%3Aissue+is%3Aopen+no%3Aassignee) · [Assigned work](https://github.com/Wareeday/ops-audit-agents/issues?q=is%3Aissue+is%3Aopen+assignee%3A*) · [In review](https://github.com/Wareeday/ops-audit-agents/pulls) · [Completed](https://github.com/Wareeday/ops-audit-agents/issues?q=is%3Aissue+is%3Aclosed+reason%3Acompleted)

Maintainers can assign an issue when someone volunteers and use a closing reference in the reviewed PR. See [Contributing](CONTRIBUTING.md) for test setup.

## First contributions

- [#1 Document the run lifecycle with a Mermaid diagram](https://github.com/Wareeday/ops-audit-agents/issues/1)
- [#2 Add a configuration reference for local development](https://github.com/Wareeday/ops-audit-agents/issues/2)
- [#3 Write a troubleshooting guide for the first demo](https://github.com/Wareeday/ops-audit-agents/issues/3)
- [#4 Test JSON extraction from model responses](https://github.com/Wareeday/ops-audit-agents/issues/4)
- [#5 Add examples for reading the audit trail](https://github.com/Wareeday/ops-audit-agents/issues/5)

## Reliable demos and test isolation

- [#6 Isolate simulator state between test runs](https://github.com/Wareeday/ops-audit-agents/issues/6)
- [#7 Bound demo polling and surface API errors](https://github.com/Wareeday/ops-audit-agents/issues/7)
- [#8 Make demo approvals explicit and action-aware](https://github.com/Wareeday/ops-audit-agents/issues/8)
- [#9 Validate both Docker Compose profiles](https://github.com/Wareeday/ops-audit-agents/issues/9)
- [#10 Require an isolated database for integration tests](https://github.com/Wareeday/ops-audit-agents/issues/10)

## API and workflow reliability

- [#11 Exercise structured output retries with a scripted model](https://github.com/Wareeday/ops-audit-agents/issues/11)
- [#12 Add pagination to the runs list](https://github.com/Wareeday/ops-audit-agents/issues/12)
- [#13 Build a reproducible incident evaluation suite](https://github.com/Wareeday/ops-audit-agents/issues/13)
- [#14 Prevent duplicate simulated writes after workflow retries](https://github.com/Wareeday/ops-audit-agents/issues/14)

## Observability and integrations

- [#15 Add optional OpenTelemetry spans for workflow stages](https://github.com/Wareeday/ops-audit-agents/issues/15)
- [#16 Build a read-only run history dashboard](https://github.com/Wareeday/ops-audit-agents/issues/16)
- [#17 Design an OIDC identity provider for operator and approver roles](https://github.com/Wareeday/ops-audit-agents/issues/17)
- [#18 Prototype opt-in Slack notifications for pending approvals](https://github.com/Wareeday/ops-audit-agents/issues/18)

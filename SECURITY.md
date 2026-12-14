# Security policy

This project is a demonstration with simulated operations and development authentication. Evaluate changes on the latest main branch. There is no maintained release series yet.

## Reporting a concern

Please keep sensitive findings out of public issues, pull requests and logs. If available, use **Report a vulnerability** in the [Security tab](https://github.com/Wareeday/ops-audit-agents/security/advisories/new). Otherwise, use a private contact listed on the [maintainer profile](https://github.com/Wareeday). If neither is available, open an issue asking for a private reporting channel without describing the finding.

Share the affected commit, expected behavior, impact and a minimal example with synthetic data through the private channel. Remove credentials and personal information. Coordinate disclosure with the maintainer.

## Running the demo

Use an isolated machine, simulated tools and disposable data. Keep local configuration outside Git. Replace demo keys before use and rotate any exposed credentials. The demo trusts a supplied user header. Keep services off public networks. Integration tests reset tables and require a separate database.

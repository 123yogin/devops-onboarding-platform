# Root-cause analyses (RCAs)

Real incidents hit while building this platform. Blameless format: what broke, why, how it was fixed,
and what now stops it from coming back. Each RCA links the commit that fixed it.

| # | Incident | Severity | Area | Fixed in |
|---|---|---|---|---|
| [001](001-jenkins-boot-failure-job-dsl.md) | Jenkins would not start after a Job DSL change | SEV-2 (CI down) | Jenkins / JCasC | 5ef931a |
| [002](002-jcasc-jobs-invisible-first-boot.md) | Jobs created on first boot were invisible (404) | SEV-3 | Jenkins / JCasC | 5ef931a |
| [003](003-runasnonroot-non-numeric-user.md) | First app deploy stuck in CreateContainerConfigError | SEV-3 (one app) | Kubernetes / onboarding | b9cfb77 |
| [004](004-host-firewall-blocks-k8s-api.md) | Jenkins could not reach the Kubernetes API | SEV-3 | Network / firewall | db2a751 |
| [005](005-ansible-false-changes.md) | Playbook reported changes on every run | SEV-4 (trust in automation) | Ansible | b7ee651, 2fa6dfa |
| [006](006-rollback-on-any-failure.md) | Rollback would run on any failure, even failed tests (near miss) | SEV-3 potential | Onboarding pipeline | 892d5ce |

Severity scale used here: SEV-1 user-facing outage, SEV-2 a platform service down, SEV-3 one feature or app
broken, SEV-4 no outage but a guarantee broken. New RCAs: copy [TEMPLATE.md](TEMPLATE.md).

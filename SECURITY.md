# Security Policy

## Supported versions

| Version | Supported |
|---------|-----------|
| 2.0.x   | ✅        |
| < 2.0   | ❌        |

## Reporting a vulnerability

Please do not open a public issue for a security problem.

Report it privately on GitHub: **Security** tab → **Report a vulnerability**
([direct link](https://github.com/aregtech/areg-sdk/security/advisories/new)),
or by email to **info[at]areg[dot]tech**.

Include, as far as you can:
- the affected version or commit, the platform and the compiler;
- the component (`areg`, `mtrouter`, `logcollector`, `logobserver`, code generator, ...);
- steps or a minimal program that reproduce the problem, and what an attacker gains.

You get an answer within 7 days. Once the problem is confirmed, a fix is prepared in private and
released with a GitHub security advisory that credits the reporter, unless you ask otherwise.

## Scope

`mtrouter` and `logcollector` accept TCP connections and do not authenticate or encrypt the traffic.
Run them only on trusted networks or behind a secured channel (VPN, SSH tunnel, firewall rules).
Reports about the missing authentication or encryption as such are known limitations, not vulnerabilities.

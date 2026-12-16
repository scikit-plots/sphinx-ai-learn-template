# Security policy

Report vulnerabilities privately through GitHub's "Report a vulnerability"
(Security tab) — not in public issues. Vulnerabilities in the vendored
extension code belong upstream: https://github.com/scikit-plots/scikit-plots.

What this template does to keep builds safe is described in `DESIGN.md` §5.
In short: docs builds run code, so CI gives them read-only tokens and no
secrets; actions are pinned by commit; vendored code is hash-verified; the
default site makes no AI or third-party calls from readers' browsers.

# Security Policy

## truthlint's security model

truthlint is designed to be safe to run on **untrusted repositories**:

- It never executes, imports or evaluates repository content (no `setup.py`, no npm scripts, no Makefiles).
- It never invokes `git` or any other subprocess.
- YAML is parsed with a safe loader; TOML/JSON with the standard library.
- Symlinks are not followed outside the repository root, and fix edits cannot write outside it.
- It makes no network requests.

If you find a way to make truthlint execute code, read files outside the scanned repository, or write files without
the user's confirmation, please treat it as a vulnerability.

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's
[private vulnerability reporting](https://docs.github.com/en/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)
on this repository. We aim to acknowledge reports within 72 hours.

## Supported versions

Security fixes are released for the latest minor version.

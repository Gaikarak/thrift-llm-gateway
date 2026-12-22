# Security policy

Please report vulnerabilities privately through GitHub: **Security -> Report a vulnerability** on this repository. Do not open a public issue for them.

Running this project:

- Provider API keys are passed to the providers you configure: keep them in environment variables or a secret store and never commit them. The gateway forwards prompts to those providers, and cached answers are served to any caller in the same cache scope.
- Secrets (API keys, DSNs, tokens) belong in environment variables, never in the repository. CodeQL and Dependabot are enabled on this repository.

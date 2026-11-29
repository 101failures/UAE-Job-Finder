# Security and privacy

Run this version locally only. Do not expose its HTTP server to the internet or other users. It does not provide authentication or multi-user isolation. Local SQLite storage, including a UI-saved API key, is not encrypted.

Never post keys, profile databases or private application URLs in a public issue. If you find a vulnerability, use the repository's private vulnerability-reporting option if the maintainer has enabled it. Otherwise open a minimal issue asking for a private contact channel without disclosing exploit details or personal data. Rotate any exposed API key through its provider.

Search providers receive query terms and authentication when configured. No full-profile upload or external LLM processing is implemented. Employer content is untrusted and escaped. Public-URL and localhost checks are best effort; this project is not a hardened public fetch service.

# Validation and limitations

120 Python unit/integration tests pass locally, together with JavaScript syntax and the mock-DOM interface checks. The public edition has offline regression coverage for search query generation, request budgets, resuming collected links, ATS parsing, evidence separation, salary provenance, scoring, persistence, localhost HTTP APIs, origin checks and escaped untrusted text. Public-edition tests additionally cover empty profiles, neutral defaults, nationality uncertainty, career-stage-aware scoring, interest-based matching and query privacy.

Test fixtures are synthetic and never seed the app with vacancies. The JavaScript DOM contract executes interface code against mocked responses; it is not a rendered-browser test. The CI workflow is included but has not run on GitHub yet. Only the installed Python version was run locally; CI covers additional versions/platforms.

No authenticated live search or live certification of every employer reader was completed for this public edition. Search-provider responses, ATS schemas, robots policy, JavaScript-only pages, TLS failures, rate limits and employer-presence evidence can all limit useful results. A larger retrieval limit does not guarantee more qualifying jobs. No real vacancies or historical personal search output are bundled.

The app is intended for local individual use. Its localhost/origin checks and public-URL validation are safeguards, not a hardened public hosting boundary. Do not deploy this version as a shared service. Unknown information stays unknown, and no numeric hiring probability is calculated.


Volume update: new regressions cover per-query Tavily failures without provider-wide abort, diverse role queries, opt-in adjacent-role matching, explicit careers-page link expansion, resumable child links, individual-vacancy URL detection, deduplication, mandatory-filter handling and the conditional Abu Dhabi published-pay lower bound. “Up to”, estimated, non-AED, unknown and insufficient lower bounds are excluded. Additional links are explicitly unverified, with no inferred salary or match score. No claim of increased live yield is made until the updated pipeline is run on the target computer.

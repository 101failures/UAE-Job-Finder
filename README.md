# UAE Role Finder

A local web app for finding UAE tech jobs and comparing them with your own skills and preferences. Search across employers, follow links to company vacancies, and see the evidence behind each result.

Built with **Python, SQLite and vanilla JavaScript**. No Python packages or frontend build required.

> Experimental search tool: coverage depends on the search provider and accessible employer pages. Search hits are leads, not confirmed vacancies. This app uses deterministic matching, not an LLM or a hiring-probability model.

## Get started

1. Install Python 3.10 or newer.
2. Download/extract the repository and open the folder containing `run.py`.
3. On Windows, double-click **Start-Windows.cmd**. Or run:

```sh
python run.py
```

On macOS/Linux use `python3 run.py`. Open **http://127.0.0.1:8765** and keep the terminal running. Stop with Ctrl+C. There is nothing to pip install.

4. Open **Edit my profile** and add your own skills, interests and experience. No name is required. An empty profile is included; no CV or personal search results are bundled.
5. Open **Search backend settings** and enter your own **Tavily API key**, or configure a permitted SearXNG endpoint. Check the provider's current quota and pricing. The app requests basic search results without generated answers, includes a local 500-request monthly guard, and never upgrades your plan. This guard is not an account-wide billing guarantee.
6. Search a title/skill, or enable **Find roles suited to my profile** after adding skills/interests. Set any preferred cities, salary or work arrangement. All emirates are included by default; Abu Dhabi exclusion is optional.

An alternative to storing your key in the UI is a shell environment variable:

```powershell
# Windows PowerShell; applies to this terminal session
$env:TAVILY_API_KEY = "your-own-key"
python run.py
```

```sh
# macOS/Linux
export TAVILY_API_KEY="your-own-key"
python3 run.py
```

The environment variable takes precedence over a saved key. `.env.example` documents the variable; `.env` files are **not loaded automatically**. Never put a real key in source files, issues or screenshots.

## What it does

- Discovers indexed vacancies through Tavily basic search or a configured SearXNG endpoint, with targeted employer/ATS and job-board queries. Experimental Bing RSS and DuckDuckGo HTML backends are disabled by default.
- Reads specific employer vacancies through public JSON-LD and readers for Greenhouse, Lever, SmartRecruiters, Ashby, Workday, Oracle and Taleo. Formats and access can change. Supplemental feeds for three employers are separate from open-web discovery.
- Ranks technical roles using explicit skill overlap and configurable preferences. Profile searches use your entered interests, or skills when interests are empty. Career stage and professional years are optional; unknown experience stays neutral. Technology categories are heuristic and English-oriented, not a general matcher for every occupation.
- Separates qualifying vacancies, location/employer-presence-unverified opportunities, and unresolved indexed leads.
- Saves jobs as Saved, Applied or Hidden locally. You review and submit applications yourself.
- Shows every search query, backend failure and retrieval count. No search runs at startup or on a schedule.


## Maximise application options

Enable **Maximise opportunities** for wider title coverage and more leads to review. This searches adjacent AI/data/software/automation roles earlier, relaxes exact-title matching, and shows individual indexed vacancy links in **More positions to review** even if employer parsing or presence verification failed. These are unverified links, not confirmed open jobs or guaranteed fits. Generic search-result/overview pages are not counted as individual positions, and no pay or location facts are invented from snippets. Required filters and the verification filter hide these unverified links.

A bad site-restricted Tavily response now rejects only that query; later queries continue. Authentication, quota, access blocks and rate limits still stop requests. Legacy experimental backends still stop on invalid-result responses. Public careers/board pages can contribute up to 20 explicit individual vacancy links each, deduplicated inside the 1,000-link processing ceiling. Use **Read more collected links** to expand previously unparsed overview pages and continue remaining links without another search API call. A fresh search is required to run the queries an earlier run skipped.

For a selective Abu Dhabi policy, enable both **Exclude Abu Dhabi emirate** and **Allow Abu Dhabi with employer-published minimum above AED 30,000/month**. The app reads Abu Dhabi pages to check pay but includes them only if an employer-hosted advert publishes a comparable lower bound strictly above AED 30,000/month. AED 30,000 exactly, ranges starting below it, unknown pay, non-AED/incomparable pay, third-party estimates and “up to” amounts cannot qualify. Explicit annual AED base pay is divided by 12. Total compensation without an established base salary does not qualify. This is an advertised-pay check; only an employer's written offer can guarantee your compensation. Indexed Abu Dhabi links with unverified pay remain excluded from the extra-link section.

## Search depth and continuation

| Depth | Queries per enabled provider, up to | Employer pages, up to | Approximate time budget |
| --- | ---: | ---: | --- |
| Quick | 10 | 30 | 3 minutes |
| Standard | 32 | 120 | 7 minutes |
| Wide | 44 | 240 | 15 minutes |

The generated plan may be shorter. Request budgets (350/650/1,200), access failures and in-flight requests affect actual coverage and duration. Up to 600 unique indexed links are retained. Tavily is asked for up to 20 results per query; it may return fewer. Expanding a search consumes provider quota.

**Read more collected links** processes another 100 unread URLs with no new search-provider requests. It still fetches employer pages. **Retry failed pages after fixing access** retries relevant failed URLs; it does not fix TLS, robots, DNS or rate-limit restrictions. Failed backends are displayed explicitly.

**Apply preferences & re-rank** uses existing data without web requests. Run a new search when you change the role you want to discover. Reset restores neutral public defaults, not another person's preferences.

## Evidence and matching

A qualifying UAE opportunity needs both specific vacancy geography and separate evidence of the employer's UAE presence. Remote roles need explicit UAE eligibility. Unclear geography or inaccessible evidence remains unverified. Selecting Required excludes unknown values as well as mismatches. Unknown nationality is displayed as an eligibility gap for national-only adverts; this is not proof of legal eligibility.

Only published vacancy pay is used. Explicit annual AED pay is converted to monthly AED; other currencies or ambiguous periods remain incomparable. No salary estimates or company averages are substituted. Missing publication dates are not invented from feed update dates. An available advert/form cannot guarantee recruitment is still ongoing.

Scores describe alignment, not hiring probability. Profile matching uses listed skills and interests; it does not infer achievements, qualifications or years from project descriptions. Read the original advert before relying on the result.

## Privacy and local storage

Each person runs their own local copy. This is **not** a hosted multi-user service: no authentication, tenant isolation or public deployment support is provided. Keep the server on localhost; do not expose it through a tunnel or port forward. GitHub Pages cannot run the Python backend.

`data/jobs.sqlite3` contains your profile, preferences, API key if saved through the UI, job records, saved states and response cache. The database is **not encrypted**. Search queries (including chosen skills/interests), UAE geography and any configured key go to the selected search provider. Employer pages are fetched directly. Your name, education, work-history paragraphs and full profile are not sent to the search provider. There is no external LLM call, analytics or automatic application.

`data/`, database files, `.env` secrets, caches and diagnostics are excluded by `.gitignore`. Keep the data folder to retain settings during an upgrade. For a fresh start, stop the server and remove or rename that folder. Use `--data-dir PATH` to choose separate local storage; use `--port 8766` if the default port is busy.

## Troubleshooting

- **Python cannot find run.py:** open the extracted folder containing that exact file. On Windows, `cd /d "E:\path\to\uae-role-finder-public"` changes both drive and folder. Ensure it is not named `run.py.py`.
- **No results:** inspect the query audit, provider errors, unread link count, unverified section and active Required filters. A failed source does not establish that no jobs exist.
- **Certificate error:** run `python scripts/diagnose_https.py`; check the computer date/time and network trust configuration. The app keeps TLS verification enabled.
- **403, 429 or a search challenge:** use a supported backend, wait for a rate limit to clear, or review the vacancy manually. No blocks or CAPTCHAs are bypassed.

## Development

```sh
python -m unittest discover -s tests -v
node --check static/app.js
node tests/ui-contract.cjs
```

Node is only needed for optional JavaScript checks, not for running the app. Tests use synthetic fixtures and do not require an API key or real web search. CI runs Python tests on Windows/Linux and checks the JavaScript contract. See [VALIDATION.md](VALIDATION.md) for what has and has not been verified.

```text
uaejobs/          Local server, storage, discovery, parsing and ranking
static/           Browser interface
scripts/          Read-only source/HTTPS diagnostics
tests/            Synthetic fixtures and regression tests
sources.json      Optional supplemental employer feeds
search_providers.json  Default backends and request budgets
```

See [CONTRIBUTING.md](CONTRIBUTING.md) to contribute and [SECURITY.md](SECURITY.md) for safe reporting. Released under the [MIT License](LICENSE).

## Put your copy on GitHub

Create a new empty repository named `uae-role-finder` on your account. Upload the **contents of this project folder**, including `.github`, `.gitignore` and `.env.example`. Uploading the ZIP itself will not create a browsable source repository.

If using Git locally, open a terminal in this folder:

```sh
git init
git add .
git status --short
git commit -m "Initial public release"
git branch -M main
git remote add origin YOUR_REPOSITORY_URL
git push -u origin main
```

Replace `YOUR_REPOSITORY_URL` with the URL of your empty repository. Review the staged files before committing: `data/`, `.env` and database files must be absent. This public package contains no local profile database. Keep your personal installation in its separate folder. CI runs after the push; no provider key is needed for tests.

Suggested repository description: **Local UAE tech-job discovery with profile-based ranking, employer application links and transparent source evidence. Python + SQLite, no LLM required.**

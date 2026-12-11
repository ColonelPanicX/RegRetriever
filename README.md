# RegRetriever 🐕

RegRetriever downloads cybersecurity compliance documentation directly from the
organizations that publish it (NIST, FedRAMP, CISA, DoD, and others), keeps a local copy
current, and converts it into Markdown and JSON that people, scripts, and AI tools can read.

> **What's in a name?** It fetches the regs, so you don't have to go digging for them.

**The publisher is the authority. RegRetriever is the gateway.** RegRetriever ships the
means of retrieving documents, not the documents themselves. Everything it collects comes
from the original publisher into your own environment, and you remain responsible for each
publisher's licensing and usage terms.

RegRetriever is not a compliance platform, scanner, assessment tool, or dashboard. It tells
you what the source material says and where it came from; it does not tell you whether you
are compliant.

## Requirements

- Python 3.9 or later
- [uv](https://docs.astral.sh/uv/) (recommended) or pip
- Microsoft Edge or Google Chrome (optional), used for publishers that block plain HTTP
  clients. Without either, `uv run playwright install chromium` downloads a browser
  (about 150 MB).

## Install

```bash
git clone https://github.com/ColonelPanicX/RegRetriever.git
cd RegRetriever
uv sync
```

## Run

### Desktop app (MVP)

```bash
uv sync --extra gui
uv run regretriever-gui         # or: uv run python -m regretriever.gui
```

Pick frameworks (or single documents) in the Library and press Download. The app saves
everything to one folder, `Documents\RegRetriever` by default (change it in Settings),
shows progress with a Cancel button, and explains anything that needs a look on the
Last results screen. It offers the frameworks rebuilt against the live sites so far:
NIST, FedRAMP, CMMC, DFARS/FAR, DISA and CISA. Settings live in
`%APPDATA%\RegRetriever\settings.json` (`~/.config/regretriever/settings.json` elsewhere).

### Terminal

```bash
uv run regretriever             # launch the TUI
uv run regretriever --version
```

RegRetriever reads and writes its data relative to the directory you launch it from (see
[Output](#output)). Launch it from the same directory every time.

### TUI keys

The left panel lists frameworks by group; the right panel logs what happened.

| Key | Action |
|---|---|
| `s` | Sync the selected framework (on a group header, syncs the group) |
| `g` | Sync the selected framework's group |
| `A` | Sync all tracked frameworks |
| `c` | Check the selected framework without downloading (dry run) |
| `n` | Normalize the selected framework or group |
| `,` | Settings: choose which frameworks to track |
| `q` | Quit |

Group and full syncs run one framework at a time and save a sync report when they finish.

Status icons: `✓` synced, `~` partial, `·` not synced, `M` manual only. Counts show files
on disk against the expected total from the bundled document manifest.

## Supported frameworks

37 frameworks in 8 groups. "Manual" means the publisher does not allow automated download;
see [Manual and user-supplied documents](#manual-and-user-supplied-documents).

**NIST**
| Framework | Source |
|---|---|
| NIST Final Publications | csrc.nist.gov |
| NIST Draft Publications | csrc.nist.gov |
| NIST OSCAL Content | github.com/usnistgov/oscal-content |
| NIST Privacy Framework | nist.gov/privacy-framework |

**FedRAMP**
| Framework | Source |
|---|---|
| FedRAMP (2026 Consolidated Rules, 20x and Rev5, plus legacy Rev5 templates) | fedramp.gov |
| GovRAMP | govrampsecurity.com |

**CISA**
| Framework | Source |
|---|---|
| CISA Binding Operational Directives (active only) | cisa.gov |
| CISA Emergency Directives (active only) | cisa.gov |
| CISA Zero Trust Maturity Model | cisa.gov |
| CISA Known Exploited Vulnerabilities | cisa.gov |

**DoD / Defense**
| Framework | Source |
|---|---|
| CMMC (program guides, memos, CAP, 32 CFR Part 170; Level 3 and Hashing guides watched until DoD republishes them) | dowcio.war.gov / dodcio.defense.gov, cyberab.org, govinfo.gov |
| DISA SRG/STIG Library Compilation | cyber.mil |
| DFARS / FAR cybersecurity, CUI, cloud and supply-chain sections (32, rechecked every run) | ecfr.gov (eCFR API) |
| DoD Zero Trust & Directives | dowcio.war.gov (partly manual) |
| DoD DevSecOps & cATO | dowcio.war.gov |
| DoD ICAM | dowcio.war.gov |
| DoD 8140 Cyberspace Workforce | dowcio.war.gov |
| DoD Cloud Security | dowcio.war.gov |
| NSA Cybersecurity Advisories | media.defense.gov (manual) |
| DCSA NISPOM (32 CFR Part 117) | ecfr.gov (partly manual) |
| CNSS Instructions & Policies | public mirrors of cnss.gov |

**Threat Intel**
| Framework | Source |
|---|---|
| MITRE ATT&CK (STIX 2.1) | github.com/mitre-attack/attack-stix-data |

**Frameworks**
| Framework | Source |
|---|---|
| OWASP ASVS | github.com/OWASP/ASVS |
| CSA Cloud Controls Matrix v4.1 | cloudsecurityalliance.org |
| CIS Controls v8 (Structured Data) | github.com/CISecurity/ControlsAssessmentSpecification |
| PCI DSS v4.0.1 | pcisecuritystandards.org (partly manual) |
| SOC 2 / AICPA Trust Services Criteria | aicpa-cima.com |
| CIS Benchmarks | workbench.cisecurity.org (manual, free account) |

**Policy / Regulatory**
| Framework | Source |
|---|---|
| HIPAA Security Rule | govinfo.gov |
| CJIS Security Policy | fbi.gov |
| OMB Cybersecurity Memoranda | whitehouse.gov |
| Executive Orders (Cybersecurity) | federalregister.gov |
| FTC Safeguards Rule (16 CFR Part 314) | ecfr.gov |

**International Standards**
| Framework | Source |
|---|---|
| ISO/IEC 27000 Series | iso.org (manual, purchase required) |
| IEC 62443 (IACS Security) | iec.ch (manual, purchase required) |
| Common Criteria (ISO/IEC 15408) | commoncriteriaportal.org |
| GDPR (Regulation EU 2016/679) | eur-lex.europa.eu |

## How retrieval works

Each framework has its own downloader in `regretriever/downloaders/`. Downloaders try, in
order:

1. A plain HTTP request. Timeouts, rate limits (429) and server errors (5xx) are retried
   with increasing waits; a refused request (403) is retried once with full browser
   headers.
2. A headless browser (Playwright), when the publisher still refuses plain HTTP. It uses
   the Edge or Chrome already installed, or Playwright's own Chromium. This fallback is a
   permanent part of the design: several government sites serve public documents only
   to browser traffic.
3. The known document URLs in the source catalog, used when a listing page cannot be
   read. Each catalog entry can list mirror URLs, tried in order if the primary fails. The
   TUI log says when this list was used and when it was last verified.
4. Manual acquisition, only when every step above has failed. The log gives the reason.

Every file is checked before it is kept: a PDF must be a PDF, an Office file a valid
archive, and a web page (an error, a bot check, a browser's PDF viewer) is never saved in
place of a document. Downloads go to a temporary file first, so a failed download never
replaces a good copy.

RegRetriever does not bypass logins, paywalls, or other access controls.

### The source catalog

Source pages and known document URLs live in one file,
[`regretriever/data/catalog.json`](regretriever/data/catalog.json), rather than in the
downloader code. The copy bundled with RegRetriever works offline. When online, RegRetriever
also checks the copy on the `main` branch on GitHub (at most once a day) and uses whichever
is newer, so a fixed URL reaches every user without a new release. Set
`REGRETRIEVER_OFFLINE=1` to use the bundled copy only.

**To fix a broken link:** edit that document's `url` (or add a `mirrors` entry) in
`catalog.json`, update its `verified` date and the file's top-level `updated` date, and open
a pull request. The core frameworks (NIST, FedRAMP, CMMC, DISA, CISA) are in the catalog
today; the rest are moving over.

GitHub-hosted sources use the GitHub API. Set `GITHUB_TOKEN` to raise the API rate limit
from 60 to 5,000 requests per hour.

## Manual and user-supplied documents

Some documents cannot be downloaded automatically: paywalled standards (ISO/IEC, IEC
62443), free-account content (CIS Benchmarks), and a few sites that block all automated
access (NSA advisories, some DoD and CMMC documents). For these, the sync report lists the
expected filename and the page to get it from. Place the file in that framework's folder
under `source-content/` using the expected filename.

Documents you supply stay on your machine. RegRetriever never uploads or redistributes them.

## Output

_Renamed from CompliGator. Existing `.compligator-state.json` and
`.compligator-config.json` files are picked up and renamed automatically on first launch._

All paths are relative to the directory you launch RegRetriever from.

```
source-content/                    downloaded files, one folder per framework
source-content/.regretriever-state.json   SHA-256, source URL, size, and time per file
normalized-content/                Markdown + JSON produced by normalize
output/                            sync reports
.regretriever-config.json           TUI settings
```

### Sync reports

Group and full syncs save `output/<group>-sync-report-MM.DD.YYYY.md` with a summary table,
per-document status, and an appendix listing every missing document with its source URL or
error.

### Normalization

Normalize (`n`) converts downloaded files into `normalized-content/<framework>/`:

- **PDF**: text extracted page by page (pymupdf)
- **HTML**: main content split into sections by heading (BeautifulSoup)
- **OSCAL JSON**: catalog controls (statement and guidance) and profile control lists

Each source file produces `<name>.md` (Markdown with YAML front matter) and `<name>.json`
(sections plus full text). ZIP, DOCX, XLSX, XML, and non-OSCAL JSON files are skipped and
reported as unsupported. DISA STIGs are not normalized yet.

## Known limitations

These are tracked and scheduled for the integrity work in the next development phase:

- A file that already exists locally is not re-downloaded, even if the publisher has
  updated it at the same URL. "Check" reports only what is missing locally.
- Downloads are not yet validated by content type, so an error page served with HTTP 200
  can be saved in place of a document.
- Normalized files record the source filename but not its URL or hash, and are not
  regenerated when the source file changes.
- Manual documents you have supplied are still listed as missing in counts and reports.
- PDFs are split by page, not by document section. Scanned (image-only) PDFs produce no
  text; OCR is not included.

Source-specific notes:

- **DISA STIGs**: the downloader probes recent months for the library ZIP filename (about
  350 MB). A change to DISA's naming convention requires a code update.
- **NIST**: a few publications have no direct download link on CSRC and are skipped.

## Development

```bash
uv sync
uv run ruff check regretriever/ scripts/
uv run black --check regretriever/ scripts/
uv run mypy regretriever/
uv run pytest -m "not slow"
```

`scripts/uat-downloaders.py` runs downloaders without the TUI for acceptance testing:

```bash
uv run python scripts/uat-downloaders.py --keys cisa-kev,nist-oscal
```

## License

Apache License 2.0. See [LICENSE](LICENSE).

The license covers RegRetriever's code only. Documents retrieved with RegRetriever remain
under their publishers' terms.

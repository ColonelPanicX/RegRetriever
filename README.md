# RegRetriever 🐕

<p align="center">
  <img src=".github/images/regretriever.png" width="320" alt="The RegRetriever mascot: a golden retriever with glasses and a red bandana, carrying compliance documents in its mouth">
</p>

RegRetriever downloads cybersecurity compliance documents straight from the organizations
that publish them (NIST, FedRAMP, CISA, DoD and others) into one folder on your computer,
and keeps that folder current.

> **Status: early development.** There is no stable release. Pre-releases for testing are on
> the [Releases](https://github.com/ColonelPanicX/RegRetriever/releases) page. Features, file
> layout and the list of supported frameworks are all still changing.

**The publisher is the authority.** RegRetriever ships the means of retrieving documents,
not the documents. Everything it collects comes from the original publisher into your own
environment, and each publisher's terms of use still apply.

RegRetriever is not a compliance platform, scanner, assessment tool or dashboard. It gets
you the source material and tells you where it came from. It does not judge compliance.

## What it does today

- **Desktop app** for Windows and Linux (also runs from source on macOS), built with Qt. Tick
  whole frameworks, a series (NIST SP 800, FIPS and so on) or single documents, press
  Download, and everything lands in one folder: `Documents\RegRetriever` by default. Only
  documents not already on the PC are downloaded. Shows progress with a Cancel button, then
  the results straight away, with an Open folder button for each framework; failures are
  explained in plain English and stay ticked for a one-click retry. Dark, light or system
  appearance, and full keyboard and screen reader support.
- **Command line** for Windows and Linux, on the same engine and settings: list, search and
  download from a terminal or a script.
- **Thirty-five frameworks**, each rebuilt and checked against the live publisher sites since
  December 2026 (see the table below). A full run is roughly 1,600 files and 3 GB, most of
  it the DISA STIG library.
- **Documents you supply.** Standards sold by their publisher or behind a login show as
  placeholders with a link to where to get them; add your own copy and it is kept with the
  rest (see [Documents you supply](#documents-you-supply)).
- **Reliable downloads.** Retries with backoff on rate limits and server errors, a headless
  browser fallback for sites that block plain HTTP clients, and a file check before
  anything is kept. A web page (an error, a bot check) is never saved as a document, and a
  failed download never replaces a good copy.
- **A source catalog.** Known document URLs live in one data file, not in code, so a
  broken link can be fixed without a new version of the app (see
  [The source catalog](#the-source-catalog)).
- **A record per file.** Each downloaded file is logged with its source URL, SHA-256 hash,
  size and download time.

### Supported frameworks

| Group | Framework | Source |
|---|---|---|
| NIST | NIST Final Publications (SP, FIPS, IR, CSWP) | csrc.nist.gov |
| NIST | NIST Draft Publications | csrc.nist.gov |
| NIST | NIST Privacy Framework 1.1 | nist.gov |
| NIST | Risk Management Framework (RMF): core publications, step-by-step guides, roles, control baselines | csrc.nist.gov, nvlpubs.nist.gov |
| NIST | OSCAL content: SP 800-53, 800-171, 800-172, CSF 2.0, SSDF and AI RMF as machine-readable JSON, with the 800-53B baselines | github.com/usnistgov |
| FedRAMP | FedRAMP 20x rules and Rev. 5 templates | fedramp.gov |
| FedRAMP | GovRAMP (formerly StateRAMP): assessment framework, control matrices, overlays, templates and guides | govramp.org |
| DoD / Defense | CMMC program documents and 32 CFR Part 170 | dowcio.war.gov, cyberab.org, govinfo.gov |
| DoD / Defense | DFARS / FAR cybersecurity, CUI, cloud and supply-chain clauses (32 sections) | ecfr.gov (eCFR API) |
| DoD / Defense | DISA SRG/STIG Library Compilation | cyber.mil |
| DoD / Defense | DoD Cloud Computing SRG, cloud authorization guides, playbooks and strategies | cyber.mil, dowcio.war.gov |
| DoD / Defense | DoD RMF: DoDI 8510.01, reciprocity, AI tailoring, acquisition pathways | dowcio.war.gov, esd.whs.mil |
| DoD / Defense | NISPOM (32 CFR Part 117) and 32 CFR Part 2004 | ecfr.gov (eCFR API) |
| DoD / Defense | Zero Trust, DoDI 8500.01 and DoDI 8510.01 (RMF) | dowcio.war.gov, esd.whs.mil |
| DoD / Defense | DevSecOps and continuous ATO | dowcio.war.gov |
| DoD / Defense | Identity, credential and access management (ICAM) | dowcio.war.gov, esd.whs.mil |
| DoD / Defense | DoD 8140 cyber workforce: policies, qualification matrix, guides, memos, DCWF | dowcio.war.gov, cyberworkforce.mil |
| DoD / Defense | CNSS policies, directives and instructions for national security systems, with CNSSI 1253 and its overlays | cnss.gov |
| CISA | Binding Operational Directives (active) | cisa.gov |
| CISA | Emergency Directives (active) | cisa.gov |
| CISA | Known Exploited Vulnerabilities catalog | cisa.gov |
| CISA | Zero Trust Maturity Model | cisa.gov |
| Threat Intel | MITRE ATT&CK: Enterprise, ICS and Mobile (STIX data and spreadsheets), philosophy papers | attack.mitre.org, github.com |
| Threat Intel | NSA cybersecurity advisories and guidance: zero trust, cloud, AI, post-quantum, hardening guides, threat advisories | nsa.gov, media.defense.gov |
| Frameworks | OWASP Application Security Verification Standard (ASVS), as PDF, Word, CSV and JSON | github.com/OWASP |
| Frameworks | CIS Critical Security Controls v8: all 18 Controls with Safeguards and how to measure them | cisecurity.org |
| Frameworks | CSA Cloud Controls Matrix and CAIQ 4.1, implementation guidelines, machine-readable files | cloudsecurityalliance.org |
| Frameworks | Common Criteria: CC:2022, CEM:2022 and errata, and v3.1 Release 5 | commoncriteriaportal.org |
| Policy / Regulatory | OMB memoranda on cybersecurity, privacy and AI now in force, Circular A-130 | whitehouse.gov, archives.gov |
| Policy / Regulatory | Executive orders on cybersecurity, CUI and classified information | federalregister.gov, govinfo.gov |
| Policy / Regulatory | CJIS Security Policy, Requirements Companion Document, use cases | le.fbi.gov |
| Policy / Regulatory | Section 508: ICT standards (36 CFR Part 1194), WCAG 2.0, law, buying, authoring and testing guides, VPAT | ecfr.gov, section508.gov, access-board.gov, w3.org |
| Policy / Regulatory | HIPAA Security, Breach Notification and Privacy Rules, HHS summaries | ecfr.gov, hhs.gov |
| Policy / Regulatory | FTC Safeguards Rule (16 CFR Part 314) and FTC guides | ecfr.gov, ftc.gov |
| Policy / Regulatory | GDPR: consolidated and as adopted, enforcement procedures | publications.europa.eu |

Notes:

- **Regulations from the eCFR** (DFARS / FAR, NISPOM, HIPAA, FTC Safeguards, Section 508) are fetched again on every run, because regulations are amended
  in place. The saved PDF is replaced only when eCFR's text has changed.
- **CMMC:** the Level 3 Scoping Guide, Level 3 Assessment Guide and Hashing Guide are
  listed in 32 CFR Part 170 but are no longer published by DoD. RegRetriever keeps
  checking for them and downloads them if they come back.
- **DISA:** the STIG library is one ZIP of about 350 MB.
- **DoD Cloud Computing SRG:** one ZIP, as DISA publishes it, with the Cloud Service
  Provider SRG, the Mission Owner overview and STIGs, and the revision history. A new
  release replaces the old one. DISA's blank request forms are left out.
- **DoD sites** (dowcio.war.gov, esd.whs.mil, cyberworkforce.mil) refuse plain downloads and
  many server networks. The installed Edge or Chrome is used instead. Too many requests in
  a short time can still get a connection refused for a while; try again later.
- **MITRE ATT&CK:** about 75 MB, most of it the Enterprise STIX file. A new ATT&CK version
  replaces the old one. © The MITRE Corporation, used under its
  [terms of use](https://attack.mitre.org/resources/legal-and-branding/terms-of-use/).
- **NIST RMF** repeats the core publications from the NIST Final Publications, so its folder
  is complete by itself. NIST's SP 800-53 catalog spreadsheets are left out: they are still
  at release 5.1, and 5.2.0 is current. NIST OSCAL has the current controls as data.
- **NIST OSCAL:** the files of NIST's current release, about 27 MB. The SP 800-53 file is at 5.2.0
  and includes the SP 800-53A assessment procedures.
- **OWASP ASVS:** the current stable version in English; a new one replaces it. © OWASP
  Foundation, [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- **CNSS:** only what cnss.gov offers to the public; documents marked FOUO are not. The site's
  certificate comes from the DoD's own authority, so RegRetriever carries the DoD root
  certificate to check it, and uses it for that site only.
- **CIS Controls:** the Controls Assessment Specification from CIS's documentation site, under
  CC BY-NC-ND 4.0. The formatted v8.1 document needs a sign-up, so it is not fetched.
- **CSA CCM:** free for internal reference; CSA requires a license for commercial use. The
  auditing guidelines and the AI Controls Matrix need a login, so they are not fetched.
- **Common Criteria** v3.1 Release 5 stays while the transition to CC:2022 runs, until
  12/31/2027.
- **NSA:** everything on NSA's public list, which goes back to 2014, without its year-in-review
  brochures, second copies and editions NSA has since replaced. NSA's sites need the browser, so
  a first download takes about 15 minutes.
- **GovRAMP:** the organization's bylaws, charters and fee schedule are left out.
- **OMB memos and executive orders** that were rescinded or revoked are left out.
- **Section 508:** the standards build in WCAG 2.0 Level A and AA, so that is the version
  included. The VPAT form is published by the Information Technology Industry Council.

### Documents you supply

| Set | Placeholders |
|---|---|
| ISO/IEC 27000 series | 9: ISO/IEC 27000 to 27005, 27017, 27018, 27701 |
| IEC 62443 | 13 parts, from 62443-1-1 to 62443-6-2 |
| PCI DSS | 13: the standard, summary of changes, ROC template, self-assessment questionnaires |
| SOC 2 | 3: Trust Services Criteria, description criteria, reporting guide |
| CIS Benchmarks | none; add the ones you use |

RegRetriever never bypasses a paywall or login, so it cannot fetch these. Get your own copy
from the publisher, then press **Add file** next to the document (or use `regretriever add`).

- **Any file name and edition will do.** You say which document it is; the copy gets a standard
  name, and your original stays where it was. Placeholders name no edition, because that depends
  on what you bought.
- **Other files** can be added to each set, or put straight into its folder.
- The source list marks them "Supplied by you", with the name your file had.

## Roadmap

Nothing below is promised or dated. The full list of frameworks in scope is still being
decided.

### Features

- **Fuller provenance:** publisher, document ID and revision recorded with each file.
- **Check for updates:** pick up new and revised documents at the same URL while keeping
  the previous copy; a notice when a newer RegRetriever is out.
- **Search** the catalog by title or keyword in the desktop app, as the command line does.
- **Weekly link check:** an automated check of every catalog URL that opens an issue when
  one breaks.
- **Later:** optional conversion of downloaded documents to Markdown, control-level lookup
  and a read-only MCP server for AI tools. Downloading will never depend on any of these.

## Requirements

- Python 3.9 or later and [uv](https://docs.astral.sh/uv/)
- Microsoft Edge or Google Chrome (optional), used for publishers that block plain HTTP
  clients. Without either, `uv run playwright install chromium` downloads a browser
  (about 150 MB). The browser fallback can be turned off in Settings; those few sites then
  fail and every other source still works.

## Install and run

```bash
git clone https://github.com/ColonelPanicX/RegRetriever.git
cd RegRetriever
uv sync --extra gui
uv run regretriever-gui
```

### Windows app

Download the latest pre-release zip from
[Releases](https://github.com/ColonelPanicX/RegRetriever/releases), extract it, and run
`RegRetriever.exe` from the extracted `RegRetriever` folder.

It needs no installation or admin rights. Keep the whole folder together, not just the
`.exe`. The app is not signed, so Windows SmartScreen will warn the first time it runs.

### Linux app

Download `RegRetriever-<version>-linux-x86_64.tar.gz`, extract it, and run `RegRetriever` in
the extracted folder. For 64-bit Intel and AMD systems from 2022 or later (glibc 2.35), such
as Ubuntu 22.04 or Debian 12.

### Command line

Download the `regretriever-cli` archive for your system and run `regretriever` from the
extracted folder, or use `uv run regretriever` from source. It has no desktop libraries, so it
suits servers and scheduled jobs.

```bash
regretriever list                               # every framework, and how much of it you have
regretriever list cmmc                          # the documents in one framework
regretriever search "zero trust"                # find documents by title or file name
regretriever get cmmc hipaa                     # download two frameworks, or update them
regretriever get nist-finals --only "*800-53*"  # just the matching documents
regretriever get --all --folder /srv/docs       # everything, into another folder
regretriever add iso27k my.pdf --as ISO-IEC-27001  # file your own copy of a standard
regretriever folder /srv/docs                   # save documents here from now on
```

`list` and `search` take `--json` for scripts. `get` ends with exit code 0 when all is well, 1
when some documents failed, 2 for a wrong command and 130 when stopped with Ctrl+C.

### Building the apps

GitHub Actions builds and tests all four packages (see `.github/workflows/build.yml`). To
build one yourself, on the system it is for:

```bash
uv sync --extra gui
uv pip install "pyinstaller>=6.10"
uv run --no-sync python packaging/build.py app    # or: cli
```

## Where files go

```
Documents\RegRetriever\            (change it in Settings)
  <framework>\                     documents for people (PDF, Word, Excel, CSV)
    machine-readable\              data files for programs (JSON, XML)
  RegRetriever Sources.csv         every document, downloaded or not, and where it came from
  .regretriever-state.json         source URL, SHA-256, size and time per file
  Reports\                         a report for each run
```

**Web pages are saved as PDF.** Some publishers put documents on web pages rather than in
files (CISA's directives, the eCFR's regulation text). RegRetriever prints these to PDF in a
headless browser (Edge on Windows, Chrome or Chromium elsewhere), without the site's menus,
and puts the source address and the date saved in each page's footer.

**The source list** (`RegRetriever Sources.csv`, rewritten after every run) opens in any
spreadsheet. One row per document: framework, title, file name and folder, whether it is on
this PC, when and how it got there, the source URL and the publisher's page for it, whether
RegRetriever converted it (for example "web page saved as PDF"), its SHA-256, and when the
link was last verified. Use it to check where anything came from, or to go back to the
original.

App settings live in `%APPDATA%\RegRetriever\settings.json` on Windows
(`~/.config/regretriever/settings.json` elsewhere), never in the data folder.

## The source catalog

Source pages and known document URLs are kept in
[`regretriever/data/catalog.json`](regretriever/data/catalog.json). The copy bundled with
RegRetriever works offline. When online, RegRetriever also checks the copy on this
repository's `main` branch (at most once a day) and uses whichever is newer, so a fixed URL
reaches every user without a new release. Set `REGRETRIEVER_OFFLINE=1` to use the bundled
copy only.

Large, changing lists (NIST publications, CISA directives) are read from the publisher's
own listing pages on each run; the catalog holds the source page and any fixed documents.

**To fix a broken link:** edit that document's `url` (or add a `mirrors` entry) in
`catalog.json`, update its `verified` date and the file's top-level `updated` date, and
open a pull request.

## Known limitations

- **Updated documents:** apart from DFARS / FAR, a file already on disk is not downloaded
  again when the publisher replaces it at the same URL. This is next on the roadmap.
- **Some DoD sites** (`media.defense.gov`, parts of `dodcio.defense.gov`) refuse automated
  access from some networks. RegRetriever reports these clearly rather than saving a bad
  file.
- **Normalization:** converting documents to Markdown is not offered yet (see the roadmap).

## Development

```bash
uv sync --extra gui
uv run ruff check regretriever/ scripts/
uv run black --check regretriever/ scripts/
uv run mypy regretriever/
uv run pytest -m "not slow"
```

Branches: feature branches merge into `dev` by pull request; `main` follows `dev` once
changes have been tested.

## License

Apache License 2.0. See [LICENSE](LICENSE).

The desktop app uses Qt for Python (PySide6) under the GNU LGPL version 3. The packaged
apps ship Qt as separate library files, with the license texts and a notice
(`THIRD-PARTY-NOTICES.txt`) next to the program.

The license covers RegRetriever's code only. Documents retrieved with RegRetriever remain
under their publishers' terms.

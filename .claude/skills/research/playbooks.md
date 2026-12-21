# Source playbooks by topic type

Use these during reconnaissance and in researcher briefs. Every URL below can be read with `tools/web.py fetch`.

## Technology, software, AI
- Official docs, changelogs, release notes, GitHub repos (`gh repo view`, `gh release list`, `gh issue list --search`, `gh search code`).
- `tools/web.py discuss` for practitioner experience on HN and Reddit. `tools/web.py papers` for the underlying research.
- Benchmarks: check who ran them and whether the methodology is published. Treat vendor benchmarks as vendor claims.
- Docs sites: `tools/web.py crawl <docs url> --max 30 --out ...`.

## Science, health, medicine
- `tools/web.py papers "<query>" --since 2020`. Prefer systematic reviews and meta-analyses over single studies, and RCTs over observational studies.
- PubMed search: `https://pubmed.ncbi.nlm.nih.gov/?term=<query>&filter=pubt.systematicreview`
- PMC and PubMed article links return clean full text or the abstract, with any retraction or correction notice at the top. A PubMed page marked `abstract only` links to the PMC full text when there is one. Read that before you cite methods or results.
- `[RETRACTED]` in `papers` results marks a retracted paper. Never use one as support.
- Clinical guidelines (WHO, CDC, NIH, NICE), Cochrane reviews, ClinicalTrials.gov (`https://clinicaltrials.gov/search?term=<q>`).
- Journal page blocked or paywalled (The Lancet, Elsevier, OUP often are)? Use **Europe PMC**, which returns abstracts and open full text for most papers:
  - search: `https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI:<doi>&resultType=core&format=json` (or `query=<title words>`)
  - full text, when open access: `https://www.ebi.ac.uk/europepmc/webservices/rest/<PMCID>/fullTextXML`
  - drug labels: DailyMed (`https://dailymed.nlm.nih.gov/dailymed/search.cfm?query=<drug>`). The current label beats news coverage of it.
- Note sample sizes, effect sizes, study type, funding and conflicts of interest. Flag preprints that are not peer-reviewed.
- Health topics: add a note that the report is not medical advice.

## Business, markets, companies, investing
- Primary sources: SEC EDGAR full-text search, which returns JSON with filing IDs (`https://efts.sec.gov/LATEST/search-index?q="<phrase>"&forms=10-K`), company filing lists (`https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&company=<name>&type=10-K`), investor-relations pages, earnings call transcripts, annual reports.
- Market sizes: find the original research firm and its methodology. Market-size numbers vary wildly, so report the range and the sources.
- News with dates: `tools/web.py search "<company> <topic>" --news --time m`.
- Separate company claims from independent analysis.

## Products and buying decisions
- Expert testing (independent test labs and reviewers with published methodology), manufacturer spec sheets.
- Long-term owner experience: `tools/web.py discuss "<product> after 1 year"`, `"<product> problems"`, `"<product> vs <alt>"`.
- Price and availability change quickly, so note the date and the region.

## Current events, politics, policy
- Several outlets across the political spectrum, plus wire services. Recency filters: `--news --time w`.
- Primary documents: bill text (congress.gov, legislation.gov.uk, eur-lex), court opinions, official statements, government data.
- Keep reported facts separate from commentary. Note what is unconfirmed.

## History, culture, people
- Scholarly sources (`papers`), university and museum sites, primary documents and archives (archive.org, national archives), Wikipedia as a map to its own references only (read the references, don't cite Wikipedia alone).
- People: official bios, their own writing and interviews, reputable profiles. Stick to public, professional information.

## Law and regulation
- Statutes and regulations at the source, agency guidance, court decisions. Law varies by jurisdiction and over time, so state both. Add a note that the report is not legal advice.

## Data and statistics
- Official statistics (national statistics offices, World Bank `https://data.worldbank.org`, OECD, Our World in Data, FRED). Report the units, the year and the definition used. Download CSV data when it is available and compute from it rather than quoting third-hand figures.

## Cross-domain comparisons and forecasts
- Define the comparison before collecting numbers. Check geography, time, denominator, selection, measurement method, currency year and whether the values are realized or projected. Keep incompatible estimates separate.
- Show the calculation and test the most uncertain input. For instance, 80 versus 60 is 33% higher using 60 as the base. In the other direction, 60 is 25% lower using 80 as the base.
- For forecasts, start with an observed base rate where available. Give assumptions for each scenario and observable signs that would change the conclusion. Avoid assigning probabilities without a defensible basis.
- For disputed causal claims, compare competing explanations against the same observations. Identify a test that would distinguish them, and say when the available evidence cannot do so.

## Fallbacks for hard-to-get pages
1. `tools/web.py fetch URL --browser`
2. Wayback, which `web.py` tries automatically: `https://web.archive.org/web/<year>/<url>`
3. Playwright MCP browser: navigate, snapshot, click through. The persistent profile allows a manual login once.
4. Look for the same content elsewhere: the author's own site, a preprint server, a press release, syndicated copies.

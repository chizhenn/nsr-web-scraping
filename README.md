# MMC Doctor Scraper

A Python scraper that extracts registered doctor information from the [Malaysian Medical Council (MMC)](https://merits.mmc.gov.my/search) website, using concurrent requests for large-scale collection.

## Data Collected
- Full name, qualification and institution
- Provisional and full registration numbers and dates
- Place(s) of practice with APC details

**Output:** `mmc_doctors.json` and `mmc_doctors.csv`

## How It Works
1. **Collect links:** fetches all search-result pages concurrently to gather doctor profile URLs.
2. **Parse profiles:** processes profiles in concurrent batches and extracts each doctor's details.
3. **Save:** exports the results to JSON and CSV.

Built with `ThreadPoolExecutor` for concurrency, plus configurable workers and delay.

## Usage
| Mode | Command |
|---|---|
| Test (first 3 doctors) | `python mmc_scraper.py --test` |
| Default (10 workers, 0.5s delay) | `python mmc_scraper.py` |
| Safer (lower blocking risk) | `python mmc_scraper.py --workers 5 --delay 1.0` |
| Faster (higher blocking risk) | `python mmc_scraper.py --fast` |

## Requirements
Python 3.8+, `requests`, `beautifulsoup4`, `pandas`

## Notes
- Always run `--test` before a full scrape.
- A full scrape can take several hours. Use the safer settings for long runs.
- Selectors may need updating if the website structure changes.

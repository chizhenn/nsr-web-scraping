# NSR Malaysia Web Scraper

Scrapes specialist information from the National Specialist Register (NSR) Malaysia website (https://www.nsr.org.my/list11.asp).

## Features

- Extracts comprehensive specialist data including credentials, practice locations, and qualifications
- Concurrent scraping for faster performance
- Automatic caching to resume interrupted scrapes
- Progress tracking with batch saving
- Exports data to CSV & JSON format

## Installation

```bash
pip install -r requirements.txt
```

## Usage

**Fast mode (recommended):**
```bash
python nsr_scraper.py --fast --workers 15 --delay 0.5
```

## Options

- `--fast` - Use concurrent scraping (recommended)
- `--workers N` - Number of concurrent workers (default: 10)
- `--delay N` - Delay between requests in seconds (default: 0.5)
- `--batch-size N` - Batch size for progress saving (default: 1000)
- `--no-cache` - Disable caching

## Output

Saves `nsr_specialists.csv` & `nsr_specialists.json` with the following fields:
- index
- nsr_no, title, name, gender, field_of_practice, email
- clinic (name & address)
- basic_degree (basic_degree, awarding_body, year_of_award)
- specialist_degree (specialist_degree, awarding_body, year_of_award)

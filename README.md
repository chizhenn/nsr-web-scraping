# NSR Malaysia Specialist Scraper

A Python scraper that extracts specialist information from the [National Specialist Register (NSR) Malaysia](https://www.nsr.org.my/list11.asp) website.

## Features
- Extracts credentials, practice locations and qualifications
- Concurrent scraping for speed
- Caching to resume interrupted runs
- Batch saving with progress tracking
- Exports to CSV and JSON

## Installation
```bash
pip install -r requirements.txt
```

## Usage
```bash
python nsr_scraper.py --fast --workers 15 --delay 0.5
```

| Option | Description | Default |
|---|---|---|
| `--fast` | Enable concurrent scraping (recommended) | Off |
| `--workers N` | Number of concurrent workers | 10 |
| `--delay N` | Delay between requests (seconds) | 0.5 |
| `--batch-size N` | Records per progress save | 1000 |
| `--no-cache` | Disable caching | Off |

## Output
`nsr_specialists.csv` and `nsr_specialists.json`, with these fields:
- **Profile:** NSR no., title, name, gender, field of practice, email
- **Clinic:** name and address
- **Basic degree:** degree, awarding body, year
- **Specialist degree:** degree, awarding body, year

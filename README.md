# Dice Easy Apply Bot

Automates Dice job search and Easy Apply submissions using Selenium, with optional AI-assisted answers for text fields.

## What this project does
- Logs into Dice and reuses saved cookies when available
- Searches Easy Apply jobs using keyword and location filters
- Filters jobs by recent posting window (`days_posted`)
- Opens application flows and attempts to submit them
- Uploads your resume when a resume file field is detected
- Uses OpenAI, when configured, to generate concise answers for text questions

## Requirements
- Python 3.10+
- Google Chrome installed
- ChromeDriver available by one of these methods:
  - `CHROMEDRIVER_PATH` env var
  - `webdriver.chromedriver_path` in `config.yaml`
  - `chromedriver` on `PATH`


Install dependencies:

```powershell
py -m pip install selenium pyyaml openai
```

## Configuration

### 1) `config.yaml`
Set:
- `credentials.username`
- `credentials.password`
- `search_params.keyword`
- `search_params.location`
- `search_params.max_jobs`
- `search_params.max_pages`
- `search_params.days_posted` (1, 3, or 7)
- `openai.model` (optional)
- `webdriver.chromedriver_path` (optional)
- `webdriver.page_load_timeout` (optional)

### 2) `data.yaml`
Set profile fields used in applications:
- `full_name`, `email`, `phone`, `linkedin`, `github`, etc.
- `resume_path` can be left blank because the script asks for the path at runtime

## Run

```powershell
py applier-dice.py
```

During execution, you will be prompted for:
- Resume file path
- Search keywords
- Dice username/password only if missing in config

## Test

```powershell
python -m unittest discover -s tests -v
```


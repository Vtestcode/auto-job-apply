# Dice Easy Apply Bot

Automates Dice job search and Easy Apply submissions using Selenium, with optional AI-assisted answers for text fields.

## What this project does
- Logs into Dice (reuses saved cookies when available)
- Searches Easy Apply jobs using keyword/location filters
- Filters jobs by recent posting window (`days_posted`)
- Opens application flows and attempts to submit them
- Uploads your resume when a resume file field is detected
- Uses OpenAI (optional) to generate concise answers for text questions

## Project files
- `applier-dice.py`: Main entry point (login, search, apply flow)
- `dice-session-login.py`: Dice login + cookie/session handling
- `dice-search.py`: Job search, date filtering, and application automation
- `ai-integration.py`: Config/data loading and OpenAI helper
- `config.yaml`: Credentials, search settings, OpenAI config, webdriver config
- `data.yaml`: Personal details used while filling forms
- `src/dice_cookies.pkl`: Saved Dice session cookies (auto-created)
- `application.log`: Runtime logs (auto-created)

## Requirements
- Python 3.10+
- Google Chrome (installed)
- ChromeDriver available by one of these methods:
  - `CHROMEDRIVER_PATH` env var, or
  - `webdriver.chromedriver_path` in `config.yaml`, or
  - `chromedriver` on `PATH`

Python packages:
- `selenium`
- `pyyaml`
- `openai`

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

### 2) `data.yaml`
Set profile fields used in applications:
- `full_name`, `email`, `phone`, `linkedin`, `github`, etc.
- `resume_path` can be left blank because the script asks for the path at runtime.

## Run

```powershell
py applier-dice.py
```

During execution, you will be prompted for:
- Resume file path (required)
- Search keywords
- Dice username/password only if missing in config

## Output and logs
- Console output + `application.log`
- Login debug files (if login issues occur): `src/login_debug/`
- Saved session cookies: `src/dice_cookies.pkl`

## Troubleshooting
- `ChromeDriver not found`:
  - Set `CHROMEDRIVER_PATH`, or
  - Put `chromedriver` on PATH, or
  - Fill `webdriver.chromedriver_path` in `config.yaml`
- Login fails:
  - Check credentials
  - Remove `src/dice_cookies.pkl` and retry
- Applications not submitting:
  - Dice UI varies by posting; some flows require manual action

## Security note
`config.yaml` currently stores plain-text credentials/API key. Prefer environment variables for secrets:
- `OPENAI_API_KEY`
- (Recommended) prompt for Dice password at runtime instead of saving it in file

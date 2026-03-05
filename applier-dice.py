import logging
import os
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from shutil import which

from selenium import webdriver
from selenium.common.exceptions import NoSuchDriverException
from selenium.webdriver.chrome.service import Service


def _load_module(filename, module_name):
    src = Path(__file__).with_name(filename)
    spec = spec_from_file_location(module_name, src)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load module from {src}")
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ai_integration = _load_module("ai-integration.py", "ai_integration")
dice_search = _load_module("dice-search.py", "dice_search")
dice_session_login = _load_module("dice-session-login.py", "dice_session_login")


def _as_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _prompt_non_empty(prompt_text):
    while True:
        value = input(prompt_text).strip()
        if value:
            return value
        print("Input cannot be empty. Please try again.")


def _prompt_resume_path():
    while True:
        raw = _prompt_non_empty("Enter full resume file path: ")
        path = Path(raw).expanduser()
        if path.exists() and path.is_file():
            return str(path.resolve())
        print("Resume file not found. Please enter a valid file path.")


def _resolve_chromedriver_path(config):
    webdriver_cfg = config.get("webdriver", {})
    configured = (
        os.getenv("CHROMEDRIVER_PATH")
        or webdriver_cfg.get("chromedriver_path")
        or config.get("chromedriver_path")
    )
    if configured:
        path = Path(configured).expanduser()
        if path.exists():
            if path.is_file():
                return str(path.resolve())
            if path.is_dir():
                candidates = [
                    path / "chromedriver.exe",
                    path / "chromedriver",
                    path / "chromedriver-win64" / "chromedriver.exe",
                ]
                for candidate in candidates:
                    if candidate.exists() and candidate.is_file():
                        return str(candidate.resolve())
        logging.warning("Configured chromedriver path is invalid: %s. Falling back.", configured)

    discovered = which("chromedriver.exe") or which("chromedriver")
    if discovered:
        return discovered

    local_candidates = [Path.cwd() / "chromedriver.exe", Path.cwd() / "drivers" / "chromedriver.exe"]
    for candidate in local_candidates:
        if candidate.exists() and candidate.is_file():
            return str(candidate.resolve())
    return None


def main():
    config = ai_integration.load_config()
    ai_integration.initialize_openai(config)
    data = ai_integration.load_data()
    search = config.get("search_params", {})

    data["resume_path"] = _prompt_resume_path()
    keyword = _prompt_non_empty("Enter search keywords: ")
    location = search.get("location", "Remote")
    max_jobs = _as_int(search.get("max_jobs", 100), 100)
    max_pages = _as_int(search.get("max_pages", 3), 3)
    days_posted = _as_int(search.get("days_posted", 3), 3)

    options = webdriver.ChromeOptions()
    options.add_argument("--start-maximized")

    driver = None
    chromedriver_path = _resolve_chromedriver_path(config)
    try:
        if chromedriver_path:
            driver = webdriver.Chrome(service=Service(executable_path=chromedriver_path), options=options)
            logging.info("Using chromedriver at: %s", chromedriver_path)
        else:
            driver = webdriver.Chrome(service=Service(), options=options)
            logging.info("Using Selenium-managed chromedriver.")
    except NoSuchDriverException as exc:
        raise RuntimeError("ChromeDriver not found. Set CHROMEDRIVER_PATH or add chromedriver to PATH.") from exc

    try:
        creds = config.get("credentials", {})
        username = (creds.get("username", "") or "").strip()
        password = (creds.get("password", "") or "").strip()
        if not username:
            username = _prompt_non_empty("Enter Dice username/email: ")
        if not password:
            password = _prompt_non_empty("Enter Dice password: ")

        dice_session_login.login_to_dice(driver, username, password)
        dice_search.search_jobs(
            driver,
            keyword=keyword,
            location=location,
            max_jobs=max_jobs,
            max_pages=max_pages,
            days_posted=days_posted,
        )
        dice_search.apply_to_jobs(driver, data)
    finally:
        if driver is not None:
            driver.quit()
            logging.info("WebDriver closed.")


if __name__ == "__main__":
    main()

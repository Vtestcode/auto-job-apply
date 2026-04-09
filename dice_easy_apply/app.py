import logging
import os
from pathlib import Path
from shutil import which

from selenium import webdriver
from selenium.common.exceptions import NoSuchDriverException
from selenium.webdriver.chrome.service import Service

from . import ai_integration
from .dice_search import DiceJobAutomation
from .dice_session_login import DiceSessionManager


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

    local_candidates = [
        Path.cwd() / "chromedriver.exe",
        Path.cwd() / "drivers" / "chromedriver.exe",
    ]
    for candidate in local_candidates:
        if candidate.exists() and candidate.is_file():
            return str(candidate.resolve())

    return None


def _build_chrome_options():
    options = webdriver.ChromeOptions()
    options.add_argument("--start-maximized")
    options.page_load_strategy = "eager"
    return options


def main():
    config = ai_integration.load_config()
    ai_integration.initialize_openai(config)
    data = ai_integration.load_data()
    search = config.get("search_params", {})
    webdriver_cfg = config.get("webdriver", {})

    data["resume_path"] = _prompt_resume_path()
    keyword = _prompt_non_empty("Enter search keywords: ")
    location = search.get("location", "Remote")
    max_jobs = _as_int(search.get("max_jobs", 100), 100)
    max_pages = _as_int(search.get("max_pages", 3), 3)
    days_posted = _as_int(search.get("days_posted", 3), 3)
    page_load_timeout = _as_int(webdriver_cfg.get("page_load_timeout", 45), 45)

    options = _build_chrome_options()
    session_manager = DiceSessionManager()
    driver = None
    chromedriver_path = _resolve_chromedriver_path(config)

    def create_driver():
        nonlocal driver
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                pass
        try:
            if chromedriver_path:
                driver = webdriver.Chrome(service=Service(executable_path=chromedriver_path), options=options)
                logging.info("Using chromedriver at: %s", chromedriver_path)
            else:
                driver = webdriver.Chrome(service=Service(), options=options)
                logging.info("Using Selenium-managed chromedriver.")
            driver.set_page_load_timeout(page_load_timeout)
            logging.info("WebDriver page load timeout set to %ss.", page_load_timeout)
        except NoSuchDriverException as exc:
            raise RuntimeError(
                "ChromeDriver not found. Set CHROMEDRIVER_PATH or add chromedriver to PATH."
            ) from exc
        return driver

    try:
        credentials = config.get("credentials", {})
        username = (credentials.get("username", "") or "").strip()
        password = (credentials.get("password", "") or "").strip()
        if not username:
            username = _prompt_non_empty("Enter Dice username/email: ")
        if not password:
            password = _prompt_non_empty("Enter Dice password: ")

        create_driver()
        session_manager.login_to_dice(driver, username, password)

        automation = DiceJobAutomation(driver)
        automation.search_jobs(
            keyword=keyword,
            location=location,
            max_jobs=max_jobs,
            max_pages=max_pages,
            days_posted=days_posted,
        )

        def restart_and_login():
            fresh_driver = create_driver()
            session_manager.login_to_dice(fresh_driver, username, password)
            logging.info("Browser session (re)started and logged in.")
            return fresh_driver

        automation.apply_to_jobs(data, create_driver=restart_and_login)
    finally:
        if driver is not None:
            driver.quit()
            logging.info("WebDriver closed.")

import logging
import pickle
import time
from pathlib import Path

from selenium.common.exceptions import ElementClickInterceptedException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait


COOKIES_PATH = Path("src/dice_cookies.pkl")
DEBUG_DIR = Path("src/login_debug")
DEBUG_DIR.mkdir(parents=True, exist_ok=True)
CONSENT_XPATHS = (
    "//button[contains(., 'Accept')]",
    "//button[contains(., 'I agree')]",
    "//button[contains(., 'Agree')]",
    "//button[contains(., 'Allow all')]",
)
USER_FIELD_SELECTORS = (
    "input[type='email']",
    "input[name='email']",
    "input[name='username']",
    "input[autocomplete='username']",
    "input[id*='email']",
    "input[type='text']",
)
PASSWORD_SELECTORS = (
    "input[type='password']",
    "input[name='password']",
    "input[autocomplete='current-password']",
)
SUBMIT_SELECTORS = (
    "button[data-testid='submit-password']",
    "button[type='submit']",
    "button[id*='sign']",
    "button[id*='login']",
)


def _is_logged_in(driver):
    if "login" in (driver.current_url or "").lower():
        return False
    try:
        driver.find_element(By.CSS_SELECTOR, "[aria-label*='Account'], a[href*='dashboard']")
        return True
    except Exception:
        url = (driver.current_url or "").lower()
        return "job-detail" in url or "home-feed" in url


def _is_auth_home(driver):
    url = (driver.current_url or "").lower()
    return ("home-feed" in url) or ("dashboard" in url and "login" not in url)


def _save_cookies(driver):
    COOKIES_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(COOKIES_PATH, "wb") as f:
        pickle.dump(driver.get_cookies(), f)


def _load_cookies(driver):
    if not COOKIES_PATH.exists():
        return False
    driver.get("https://www.dice.com/")
    with open(COOKIES_PATH, "rb") as f:
        cookies = pickle.load(f)
    for cookie in cookies:
        cookie.pop("sameSite", None)
        try:
            driver.add_cookie(cookie)
        except Exception:
            pass
    driver.get("https://www.dice.com/dashboard")
    return True


def _dismiss_consent_overlay(driver):
    for xp in CONSENT_XPATHS:
        try:
            WebDriverWait(driver, 2).until(EC.element_to_be_clickable((By.XPATH, xp))).click()
            time.sleep(0.5)
            return
        except Exception:
            continue
    try:
        driver.execute_script(
            "var el=document.getElementById('cmpwrapper');"
            "if(el){el.style.pointerEvents='none';el.style.display='none';}"
        )
    except Exception:
        pass


def _safe_click(driver, element):
    try:
        element.click()
    except ElementClickInterceptedException:
        _dismiss_consent_overlay(driver)
        try:
            element.click()
        except Exception:
            driver.execute_script("arguments[0].click();", element)


def _capture_login_debug(driver, reason):
    ts = str(int(time.time()))
    try:
        driver.save_screenshot(str(DEBUG_DIR / f"{ts}_{reason}.png"))
    except Exception:
        pass
    try:
        (DEBUG_DIR / f"{ts}_{reason}.html").write_text(driver.page_source, encoding="utf-8")
    except Exception:
        pass


def _find_first_visible(driver, css_selectors, timeout=10):
    end = time.time() + timeout
    while time.time() < end:
        for selector in css_selectors:
            try:
                elems = driver.find_elements(By.CSS_SELECTOR, selector)
                for el in elems:
                    if el.is_displayed() and el.is_enabled():
                        return el
            except Exception:
                continue
        time.sleep(0.3)
    return None


def login_to_dice(driver, username, password):
    driver.get("https://www.dice.com/dashboard")
    _dismiss_consent_overlay(driver)
    if _is_logged_in(driver):
        logging.info("Already logged in. Skipping login step.")
        _save_cookies(driver)
        return

    if _load_cookies(driver) and _is_logged_in(driver):
        logging.info("Using existing Dice session from cookies.")
        return

    if not username or not password:
        raise RuntimeError("Missing Dice credentials in config.yaml")

    driver.get("https://www.dice.com/dashboard/login")
    _dismiss_consent_overlay(driver)
    if _is_logged_in(driver) or _is_auth_home(driver):
        logging.info("Dice session already authenticated after login redirect.")
        _save_cookies(driver)
        return

    wait = WebDriverWait(driver, 15)
    user_field = _find_first_visible(
        driver,
        USER_FIELD_SELECTORS,
        timeout=10,
    )
    if user_field is not None and user_field.get_attribute("type") != "password":
        try:
            user_field.clear()
        except Exception:
            pass
        user_field.send_keys(username)
        try:
            cont = wait.until(
                EC.element_to_be_clickable((By.XPATH, "//button[contains(., 'Continue') or contains(., 'Next')]"))
            )
            _safe_click(driver, cont)
        except TimeoutException:
            pass

    pwd = _find_first_visible(
        driver,
        PASSWORD_SELECTORS,
        timeout=12,
    )
    if pwd is None:
        if _is_logged_in(driver) or _is_auth_home(driver):
            logging.info("Dice session authenticated; password prompt skipped by site.")
            _save_cookies(driver)
            return
        _capture_login_debug(driver, "password_field_not_found")
        raise TimeoutException(f"Dice login password field not found. URL={driver.current_url}")

    try:
        pwd.clear()
    except Exception:
        pass
    pwd.send_keys(password)

    submit = _find_first_visible(
        driver,
        SUBMIT_SELECTORS,
        timeout=8,
    )
    if submit is None:
        try:
            pwd.submit()
        except Exception:
            _capture_login_debug(driver, "submit_button_not_found")
            raise TimeoutException("No login submit action found")
    else:
        _safe_click(driver, submit)

    WebDriverWait(driver, 20).until(lambda d: _is_logged_in(d))
    _save_cookies(driver)
    logging.info("Dice login successful.")

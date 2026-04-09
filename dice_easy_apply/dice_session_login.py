import logging
import pickle
import time
from pathlib import Path

from selenium.common.exceptions import ElementClickInterceptedException, TimeoutException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait


PROJECT_ROOT = Path(__file__).resolve().parent.parent
RUNTIME_DIR = PROJECT_ROOT / "src"
COOKIES_PATH = RUNTIME_DIR / "dice_cookies.pkl"
DEBUG_DIR = RUNTIME_DIR / "login_debug"
DEBUG_DIR.mkdir(parents=True, exist_ok=True)
DICE_COOKIE_BOOTSTRAP_URL = "https://www.dice.com/robots.txt"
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


class DiceSessionManager:
    def _navigate(self, driver, url, *, label, attempts=2, delay_seconds=2):
        for attempt in range(1, attempts + 1):
            try:
                driver.get(url)
                return True
            except Exception as exc:
                logging.warning(
                    "Navigation failed for %s (attempt %s/%s): %s",
                    label,
                    attempt,
                    attempts,
                    exc,
                )
                try:
                    driver.execute_script("window.stop();")
                except Exception:
                    pass
                if attempt < attempts:
                    time.sleep(delay_seconds)
        return False

    def _is_logged_in(self, driver):
        if "login" in (driver.current_url or "").lower():
            return False
        try:
            driver.find_element(By.CSS_SELECTOR, "[aria-label*='Account'], a[href*='dashboard']")
            return True
        except Exception:
            url = (driver.current_url or "").lower()
            return "job-detail" in url or "home-feed" in url

    def _is_auth_home(self, driver):
        url = (driver.current_url or "").lower()
        return ("home-feed" in url) or ("dashboard" in url and "login" not in url)

    def _save_cookies(self, driver):
        COOKIES_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(COOKIES_PATH, "wb") as handle:
            pickle.dump(driver.get_cookies(), handle)

    def _load_cookies(self, driver):
        if not COOKIES_PATH.exists():
            return False
        if not self._navigate(driver, DICE_COOKIE_BOOTSTRAP_URL, label="dice cookie bootstrap"):
            return False
        with open(COOKIES_PATH, "rb") as handle:
            cookies = pickle.load(handle)
        for cookie in cookies:
            cookie.pop("sameSite", None)
            try:
                driver.add_cookie(cookie)
            except Exception:
                pass
        return self._navigate(driver, "https://www.dice.com/dashboard", label="dice dashboard after cookie restore")

    def _dismiss_consent_overlay(self, driver):
        for xpath in CONSENT_XPATHS:
            try:
                WebDriverWait(driver, 2).until(EC.element_to_be_clickable((By.XPATH, xpath))).click()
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

    def _safe_click(self, driver, element):
        try:
            element.click()
        except ElementClickInterceptedException:
            self._dismiss_consent_overlay(driver)
            try:
                element.click()
            except Exception:
                driver.execute_script("arguments[0].click();", element)

    def _capture_login_debug(self, driver, reason):
        timestamp = str(int(time.time()))
        try:
            driver.save_screenshot(str(DEBUG_DIR / f"{timestamp}_{reason}.png"))
        except Exception:
            pass
        try:
            (DEBUG_DIR / f"{timestamp}_{reason}.html").write_text(driver.page_source, encoding="utf-8")
        except Exception:
            pass

    def _find_first_visible(self, driver, css_selectors, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            for selector in css_selectors:
                try:
                    elements = driver.find_elements(By.CSS_SELECTOR, selector)
                    for element in elements:
                        if element.is_displayed() and element.is_enabled():
                            return element
                except Exception:
                    continue
            time.sleep(0.3)
        return None

    def login_to_dice(self, driver, username, password):
        if not self._navigate(driver, "https://www.dice.com/dashboard", label="dice dashboard"):
            raise TimeoutException("Unable to open Dice dashboard page.")
        self._dismiss_consent_overlay(driver)
        if self._is_logged_in(driver):
            logging.info("Already logged in. Skipping login step.")
            self._save_cookies(driver)
            return

        if self._load_cookies(driver) and self._is_logged_in(driver):
            logging.info("Using existing Dice session from cookies.")
            return

        if not username or not password:
            raise RuntimeError("Missing Dice credentials in config.yaml")

        if not self._navigate(driver, "https://www.dice.com/dashboard/login", label="dice login page"):
            raise TimeoutException("Unable to open Dice login page.")
        self._dismiss_consent_overlay(driver)
        if self._is_logged_in(driver) or self._is_auth_home(driver):
            logging.info("Dice session already authenticated after login redirect.")
            self._save_cookies(driver)
            return

        wait = WebDriverWait(driver, 15)
        user_field = self._find_first_visible(driver, USER_FIELD_SELECTORS, timeout=10)
        if user_field is not None and user_field.get_attribute("type") != "password":
            try:
                user_field.clear()
            except Exception:
                pass
            user_field.send_keys(username)
            try:
                continue_button = wait.until(
                    EC.element_to_be_clickable((By.XPATH, "//button[contains(., 'Continue') or contains(., 'Next')]"))
                )
                self._safe_click(driver, continue_button)
            except TimeoutException:
                pass

        password_field = self._find_first_visible(driver, PASSWORD_SELECTORS, timeout=12)
        if password_field is None:
            if self._is_logged_in(driver) or self._is_auth_home(driver):
                logging.info("Dice session authenticated; password prompt skipped by site.")
                self._save_cookies(driver)
                return
            self._capture_login_debug(driver, "password_field_not_found")
            raise TimeoutException(f"Dice login password field not found. URL={driver.current_url}")

        try:
            password_field.clear()
        except Exception:
            pass
        password_field.send_keys(password)

        submit = self._find_first_visible(driver, SUBMIT_SELECTORS, timeout=8)
        if submit is None:
            try:
                password_field.submit()
            except Exception:
                self._capture_login_debug(driver, "submit_button_not_found")
                raise TimeoutException("No login submit action found")
        else:
            self._safe_click(driver, submit)

        WebDriverWait(driver, 20).until(lambda current_driver: self._is_logged_in(current_driver))
        self._save_cookies(driver)
        logging.info("Dice login successful.")


_DEFAULT_MANAGER = DiceSessionManager()


def login_to_dice(driver, username, password):
    _DEFAULT_MANAGER.login_to_dice(driver, username, password)

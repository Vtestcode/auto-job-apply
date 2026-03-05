import logging
import re
import time
from importlib.util import module_from_spec, spec_from_file_location
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote_plus

from selenium.common.exceptions import TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait


def _load_module(filename, module_name):
    src = Path(__file__).with_name(filename)
    spec = spec_from_file_location(module_name, src)
    if spec is None or spec.loader is None:
        raise ImportError(f"Unable to load module from {src}")
    mod = module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ai_integration = _load_module("ai-integration.py", "ai_integration_for_search")
FOUND_JOB_LINKS = []
_FOUND_JOB_LINK_SET = set()
POSTED_TEXT_XPATH = (
    ".//*[contains(translate(normalize-space(.),"
    "'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'today') "
    "or contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'day ago') "
    "or contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'yesterday') "
    "or contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'hour ago') "
    "or contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'just posted')]"
)


def _extract_wizard_url(page_source):
    match = re.search(r'"/job-applications/[^"]+/wizard"', page_source or "")
    if not match:
        return None
    return "https://www.dice.com" + match.group(0).strip('"')


def _first_clickable(driver, xpaths):
    wait = WebDriverWait(driver, 2)
    for xpath in xpaths:
        try:
            return wait.until(EC.element_to_be_clickable((By.XPATH, xpath)))
        except (TimeoutException, WebDriverException):
            continue
    return None


def _safe_get(driver, url):
    try:
        driver.get(url)
        return True
    except WebDriverException as exc:
        logging.error("WebDriver session lost while loading %s: %s", url, exc)
        return False


def _safe_click_element(driver, element):
    try:
        element.click()
        return True
    except Exception:
        try:
            driver.execute_script("arguments[0].click();", element)
            return True
        except Exception:
            return False


def _apply_posted_date_filter(driver, days_posted):
    if days_posted not in (1, 3, 7):
        return

    choice = {1: "Today", 3: "Last 3 days", 7: "Last 7 days"}[days_posted]
    wait = WebDriverWait(driver, 6)

    try:
        all_filters = _first_clickable(
            driver,
            [
                "//button[contains(., 'All filters')]",
                "//a[contains(., 'All filters')]",
                "//*[self::button or self::a][contains(., 'All filters')]",
            ],
        )
        if not all_filters:
            logging.warning("Could not find 'All filters' button; skipping UI posted-date filter.")
            return
        _safe_click_element(driver, all_filters)

        wait.until(EC.presence_of_element_located((By.XPATH, "//*[contains(., 'Filter Results')]")))

        target = _first_clickable(
            driver,
            [
                f"//label[contains(normalize-space(.), '{choice}')]",
                f"//*[self::label or self::div or self::span][contains(normalize-space(.), '{choice}')]",
            ],
        )
        if target:
            _safe_click_element(driver, target)
        else:
            logging.warning("Could not select posted-date option '%s' in filter panel.", choice)

        # Close filter panel if a close control exists.
        close_btn = _first_clickable(
            driver,
            [
                "//button[@aria-label='Close']",
                "//button[contains(@aria-label,'close')]",
                "//*[self::button][contains(., 'Done') or contains(., 'Apply')]",
            ],
        )
        if close_btn:
            _safe_click_element(driver, close_btn)

        time.sleep(1.5)
    except Exception as exc:
        logging.warning("Failed applying posted-date UI filter (%s): %s", choice, exc)


def _is_within_days(posted_text, days_limit):
    if days_limit is None or days_limit < 0:
        return True
    text = (posted_text or "").strip().lower()
    if not text:
        return False

    if "today" in text or "just posted" in text:
        return True
    if "yesterday" in text:
        return days_limit >= 1

    m_day = re.search(r"(\d+)\s+day", text)
    if m_day:
        return int(m_day.group(1)) <= days_limit

    if re.search(r"\b(\d+)\s+(hour|minute|min)\b", text):
        return True

    # Fallback for explicit dates like "Mar 2, 2026"
    cleaned = re.sub(r"(posted|on|updated|,?\s*usa)$", "", text).strip()
    for fmt in ("%b %d, %Y", "%B %d, %Y"):
        try:
            dt = datetime.strptime(cleaned.title(), fmt).date()
            return dt >= (datetime.now().date() - timedelta(days=days_limit))
        except Exception:
            continue
    return False


def _extract_posted_text(card):
    try:
        nodes = card.find_elements(By.XPATH, POSTED_TEXT_XPATH)
        if nodes:
            return " ".join((n.text or "").strip() for n in nodes if (n.text or "").strip())
    except Exception:
        pass
    return card.text or ""


def search_jobs(driver, keyword, location, max_jobs=100, max_pages=3, days_posted=3):
    global FOUND_JOB_LINKS, _FOUND_JOB_LINK_SET
    FOUND_JOB_LINKS = []
    _FOUND_JOB_LINK_SET = set()
    encoded_keyword = quote_plus(keyword)
    encoded_location = quote_plus(location)
    for page_num in range(1, max_pages + 1):
        url = (
            "https://www.dice.com/jobs"
            f"?q={encoded_keyword}"
            f"&location={encoded_location}"
            "&easyApply=true"
            f"&page={page_num}"
        )
        driver.get(url)
        time.sleep(2)
        _apply_posted_date_filter(driver, days_posted)
        cards = driver.find_elements(By.CSS_SELECTOR, "a[href*='/job-detail/']")
        for card in cards:
            href = card.get_attribute("href")
            if href and "/job-detail/" in href and href not in _FOUND_JOB_LINK_SET:
                try:
                    container = card.find_element(By.XPATH, "./ancestor::*[self::article or self::li or self::div][1]")
                except Exception:
                    container = card
                posted_text = _extract_posted_text(container)
                if _is_within_days(posted_text, days_posted):
                    FOUND_JOB_LINKS.append(href)
                    _FOUND_JOB_LINK_SET.add(href)
            if len(FOUND_JOB_LINKS) >= max_jobs:
                break
        if len(FOUND_JOB_LINKS) >= max_jobs:
            break
    logging.info("Collected %s job links (posted within %s days).", len(FOUND_JOB_LINKS), days_posted)


def _upload_resume_if_present(driver, resume_path):
    if not resume_path:
        return
    resume_file = Path(resume_path).expanduser()
    if not resume_file.exists() or not resume_file.is_file():
        logging.warning("Resume file not found at path: %s", resume_path)
        return
    resolved_resume = str(resume_file.resolve())
    resume_words = ("resume", "cv", "curriculum vitae")
    cover_words = ("cover", "cover letter", "motivation")

    def _ctx(inp):
        attrs = [
            inp.get_attribute("id") or "",
            inp.get_attribute("name") or "",
            inp.get_attribute("aria-label") or "",
            inp.get_attribute("placeholder") or "",
            inp.get_attribute("data-testid") or "",
            inp.get_attribute("accept") or "",
        ]
        input_id = inp.get_attribute("id")
        if input_id:
            try:
                attrs.append(driver.find_element(By.CSS_SELECTOR, f"label[for='{input_id}']").text or "")
            except Exception:
                pass
        return " ".join(attrs).lower()

    def _try_upload(inp):
        try:
            inp.send_keys(resolved_resume)
            time.sleep(0.6)
            current = (inp.get_attribute("value") or "").strip().lower()
            return bool(current)
        except Exception:
            return False

    uploads = driver.find_elements(By.CSS_SELECTOR, "input[type='file']")
    candidates = []
    for upload in uploads:
        if not upload.is_enabled():
            continue
        current = (upload.get_attribute("value") or "").strip()
        if current:
            continue
        context = _ctx(upload)
        is_resume = any(word in context for word in resume_words)
        is_cover = any(word in context for word in cover_words)
        candidates.append((upload, is_resume, is_cover))

    for upload, is_resume, is_cover in candidates:
        if is_resume and not is_cover and _try_upload(upload):
            logging.info("Uploaded resume to resume/CV file field.")
            return
    logging.warning("Resume upload skipped: no explicit resume/CV upload field detected on this step.")


def _fill_basic_fields(driver, data):
    fields = driver.find_elements(By.CSS_SELECTOR, "input, textarea")
    for field in fields:
        try:
            if not field.is_displayed() or not field.is_enabled():
                continue
            current = (field.get_attribute("value") or "").strip()
            if current:
                continue
            ftype = (field.get_attribute("type") or "").lower()
            name = (field.get_attribute("name") or "").lower()
            if "phone" in name or ftype == "tel":
                if data.get("phone"):
                    field.send_keys(data["phone"])
            elif "name" in name:
                if data.get("full_name"):
                    field.send_keys(data["full_name"])
            elif ftype in ("text", "email") or field.tag_name == "textarea":
                label = field.get_attribute("aria-label") or name or "application field"
                answer = ai_integration.get_openai_response(label, data)
                if answer and answer != "NA":
                    field.send_keys(answer)
        except Exception:
            continue


def _complete_application_flow(driver, data):
    for _ in range(10):
        _upload_resume_if_present(driver, data.get("resume_path", ""))
        _fill_basic_fields(driver, data)

        submit = _first_clickable(
            driver,
            [
                "//button[contains(., 'Submit your application')]",
                "//button[contains(., 'Submit application')]",
                "//button[contains(., 'Submit')]",
                "//button[contains(., 'Apply')]",
                "//input[@type='submit']",
            ],
        )
        if submit:
            try:
                submit.click()
            except WebDriverException:
                return False
            time.sleep(2)
            return True

        nxt = _first_clickable(
            driver,
            [
                "//button[contains(., 'Review')]",
                "//button[contains(., 'Continue')]",
                "//button[contains(., 'Next')]",
                "//button[contains(., 'Save and continue')]",
            ],
        )
        if not nxt:
            break
        try:
            nxt.click()
        except WebDriverException:
            return False
        time.sleep(2)
    return False


def _application_started(driver):
    url = (driver.current_url or "").lower()
    if "/job-applications/" in url or "/wizard" in url:
        return True
    markers = [
        "//button[contains(., 'Submit your application')]",
        "//button[contains(., 'Submit application')]",
        "//button[contains(., 'Review')]",
        "//button[contains(., 'Continue')]",
        "//button[contains(., 'Next')]",
    ]
    return _first_clickable(driver, markers) is not None


def _wait_for_application_start(driver, timeout=12):
    end = time.time() + timeout
    while time.time() < end:
        if _application_started(driver):
            return True
        time.sleep(0.5)
    return False


def apply_to_jobs(driver, data):
    applied = 0
    for job_url in FOUND_JOB_LINKS:
        try:
            if not _safe_get(driver, job_url):
                break
            time.sleep(2)
            wizard_url = _extract_wizard_url(driver.page_source)
            btn = _first_clickable(
                driver,
                [
                    "//button[contains(., 'Apply now')]",
                    "//a[contains(., 'Apply now')]",
                    "//button[contains(., 'Apply')]",
                    "//a[contains(., 'Apply')]",
                    "//button[contains(., 'Quick Apply')]",
                ],
            )
            if btn:
                try:
                    btn.click()
                except WebDriverException:
                    continue
                time.sleep(2)
            if wizard_url and "/job-applications/" not in driver.current_url:
                if not _safe_get(driver, wizard_url):
                    break
                time.sleep(2)
            if not _wait_for_application_start(driver, timeout=12):
                logging.warning("Application flow did not start; skipping resume upload on job page: %s", job_url)
                continue
            if _complete_application_flow(driver, data):
                applied += 1
                logging.info("Applied: %s", job_url)
            else:
                logging.warning("Could not complete application flow: %s", job_url)
        except WebDriverException as exc:
            logging.error("WebDriver disconnected while processing %s: %s", job_url, exc)
            break
        except Exception as exc:
            logging.error("Error on job %s: %s", job_url, exc)
    logging.info("Total applications submitted/clicked: %s", applied)

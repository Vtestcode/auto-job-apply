import logging
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus

from selenium.common.exceptions import InvalidSessionIdException, TimeoutException, WebDriverException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from . import ai_integration
from .parsing import extract_wizard_url, is_within_days


_SESSION_DEAD = "SESSION_DEAD"
JOB_CARD_SELECTOR = "a[href*='/job-detail/']"
POSTED_TEXT_XPATH = (
    ".//*[contains(translate(normalize-space(.),"
    "'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'today') "
    "or contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'day ago') "
    "or contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'yesterday') "
    "or contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'hour ago') "
    "or contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'just posted')]"
)



@dataclass
class DiceJobAutomation:
    driver: object
    found_job_links: list[str] = field(default_factory=list)
    _seen_job_links: set[str] = field(default_factory=set)

    def _first_clickable(self, xpaths):
        wait = WebDriverWait(self.driver, 2)
        for xpath in xpaths:
            try:
                return wait.until(EC.element_to_be_clickable((By.XPATH, xpath)))
            except (TimeoutException, WebDriverException):
                continue
        return None

    def _safe_get(self, url, retries=2):
        for attempt in range(1, retries + 1):
            try:
                self.driver.get(url)
                return True
            except TimeoutException:
                logging.warning("Page load timed out (attempt %s/%s) for %s", attempt, retries, url)
                try:
                    self.driver.execute_script("window.stop();")
                except Exception:
                    pass
                if attempt < retries:
                    continue
                return False
            except InvalidSessionIdException as exc:
                logging.error("WebDriver session is dead while loading %s: %s", url, exc)
                return _SESSION_DEAD
            except WebDriverException as exc:
                logging.error("WebDriver error loading %s: %s", url, exc)
                try:
                    self.driver.current_url
                except Exception:
                    return _SESSION_DEAD
                return False
        return False

    def _safe_click_element(self, element):
        try:
            element.click()
            return True
        except Exception:
            try:
                self.driver.execute_script("arguments[0].click();", element)
                return True
            except Exception:
                return False

    def _wait_for_any(self, conditions, timeout=8):
        end = time.time() + timeout
        while time.time() < end:
            for condition in conditions:
                try:
                    if condition():
                        return True
                except Exception:
                    continue
            time.sleep(0.25)
        return False

    def _wait_for_job_results(self, timeout=8):
        return self._wait_for_any(
            [
                lambda: len(self.driver.find_elements(By.CSS_SELECTOR, JOB_CARD_SELECTOR)) > 0,
                lambda: "no jobs" in (self.driver.page_source or "").lower(),
            ],
            timeout=timeout,
        )

    def _wait_for_file_upload(self, input_element, timeout=3):
        end = time.time() + timeout
        while time.time() < end:
            try:
                if (input_element.get_attribute("value") or "").strip():
                    return True
            except Exception:
                return False
            time.sleep(0.2)
        return False

    def _wait_for_page_transition(self, previous_url, timeout=6):
        return self._wait_for_any(
            [
                lambda: self.driver.current_url != previous_url,
                lambda: self._application_started(),
            ],
            timeout=timeout,
        )

    def _apply_posted_date_filter(self, days_posted):
        if days_posted not in (1, 3, 7):
            return

        choice = {1: "Today", 3: "Last 3 days", 7: "Last 7 days"}[days_posted]
        wait = WebDriverWait(self.driver, 6)

        try:
            all_filters = self._first_clickable(
                [
                    "//button[contains(., 'All filters')]",
                    "//a[contains(., 'All filters')]",
                    "//*[self::button or self::a][contains(., 'All filters')]",
                ]
            )
            if not all_filters:
                logging.warning("Could not find 'All filters' button; skipping UI posted-date filter.")
                return
            self._safe_click_element(all_filters)

            wait.until(EC.presence_of_element_located((By.XPATH, "//*[contains(., 'Filter Results')]")))

            target = self._first_clickable(
                [
                    f"//label[contains(normalize-space(.), '{choice}')]",
                    f"//*[self::label or self::div or self::span][contains(normalize-space(.), '{choice}')]",
                ]
            )
            if target:
                self._safe_click_element(target)
            else:
                logging.warning("Could not select posted-date option '%s' in filter panel.", choice)

            close_button = self._first_clickable(
                [
                    "//button[@aria-label='Close']",
                    "//button[contains(@aria-label,'close')]",
                    "//*[self::button][contains(., 'Done') or contains(., 'Apply')]",
                ]
            )
            if close_button:
                self._safe_click_element(close_button)

            self._wait_for_job_results(timeout=6)
        except Exception as exc:
            logging.warning("Failed applying posted-date UI filter (%s): %s", choice, exc)

    def _extract_posted_text(self, card):
        try:
            nodes = card.find_elements(By.XPATH, POSTED_TEXT_XPATH)
            if nodes:
                return " ".join((node.text or "").strip() for node in nodes if (node.text or "").strip())
        except Exception:
            pass
        return card.text or ""

    def search_jobs(self, keyword, location, max_jobs=100, max_pages=3, days_posted=3):
        self.found_job_links = []
        self._seen_job_links = set()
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
            result = self._safe_get(url)
            if result == _SESSION_DEAD:
                logging.error("WebDriver session died during job search on page %s.", page_num)
                break
            if not result:
                logging.warning("Skipping search results page due to load failure: %s", url)
                continue
            self._wait_for_job_results(timeout=8)
            if page_num == 1:
                self._apply_posted_date_filter(days_posted)
                self._wait_for_job_results(timeout=8)

            cards = self.driver.find_elements(By.CSS_SELECTOR, JOB_CARD_SELECTOR)
            for card in cards:
                href = card.get_attribute("href")
                if not href or "/job-detail/" not in href or href in self._seen_job_links:
                    continue
                try:
                    container = card.find_element(By.XPATH, "./ancestor::*[self::article or self::li or self::div][1]")
                except Exception:
                    container = card
                posted_text = self._extract_posted_text(container)
                if is_within_days(posted_text, days_posted):
                    self.found_job_links.append(href)
                    self._seen_job_links.add(href)
                if len(self.found_job_links) >= max_jobs:
                    break
            if len(self.found_job_links) >= max_jobs:
                break

        logging.info("Collected %s job links (posted within %s days).", len(self.found_job_links), days_posted)
        return list(self.found_job_links)

    def _upload_resume_if_present(self, resume_path):
        if not resume_path:
            return True
        resume_file = Path(resume_path).expanduser()
        if not resume_file.exists() or not resume_file.is_file():
            logging.warning("Resume file not found at path: %s", resume_path)
            return True

        resolved_resume = str(resume_file.resolve())
        resume_words = ("resume", "cv", "curriculum vitae")
        cover_words = ("cover", "cover letter", "motivation")

        def context_for(upload):
            attrs = [
                upload.get_attribute("id") or "",
                upload.get_attribute("name") or "",
                upload.get_attribute("aria-label") or "",
                upload.get_attribute("placeholder") or "",
                upload.get_attribute("data-testid") or "",
                upload.get_attribute("accept") or "",
            ]
            input_id = upload.get_attribute("id")
            if input_id:
                try:
                    label = self.driver.find_element(By.CSS_SELECTOR, f"label[for='{input_id}']")
                    attrs.append(label.text or "")
                except Exception:
                    pass
            return " ".join(attrs).lower()

        def try_upload(upload):
            try:
                upload.send_keys(resolved_resume)
                return self._wait_for_file_upload(upload, timeout=3)
            except Exception:
                return False

        uploads = self.driver.find_elements(By.CSS_SELECTOR, "input[type='file']")
        candidates = []
        for upload in uploads:
            if not upload.is_enabled():
                continue
            if (upload.get_attribute("value") or "").strip():
                continue
            context = context_for(upload)
            candidates.append(
                (
                    upload,
                    any(word in context for word in resume_words),
                    any(word in context for word in cover_words),
                )
            )

        for upload, is_resume, is_cover in candidates:
            if is_resume and not is_cover and try_upload(upload):
                logging.info("Uploaded resume to resume/CV file field.")
                return True

        if not uploads:
            return True

        logging.warning("Resume upload skipped: no explicit resume/CV upload field detected on this step.")
        return False

    def _fill_basic_fields(self, data):
        fields = self.driver.find_elements(By.CSS_SELECTOR, "input, textarea")
        for field in fields:
            try:
                if not field.is_displayed() or not field.is_enabled():
                    continue
                if (field.get_attribute("value") or "").strip():
                    continue

                field_type = (field.get_attribute("type") or "").lower()
                name = (field.get_attribute("name") or "").lower()

                if "phone" in name or field_type == "tel":
                    if data.get("phone"):
                        field.send_keys(data["phone"])
                elif "name" in name:
                    if data.get("full_name"):
                        field.send_keys(data["full_name"])
                elif field_type in ("text", "email") or field.tag_name == "textarea":
                    label = field.get_attribute("aria-label") or name or "application field"
                    answer = ai_integration.get_openai_response(label, data)
                    if answer and answer != "NA":
                        field.send_keys(answer)
            except Exception:
                continue

    def _complete_application_flow(self, data):
        resume_uploaded = False
        for _ in range(10):
            if not resume_uploaded:
                resume_uploaded = self._upload_resume_if_present(data.get("resume_path", ""))
            self._fill_basic_fields(data)

            submit = self._first_clickable(
                [
                    "//button[contains(., 'Submit your application')]",
                    "//button[contains(., 'Submit application')]",
                    "//button[contains(., 'Submit')]",
                    "//button[contains(., 'Apply')]",
                    "//input[@type='submit']",
                ]
            )
            if submit:
                current_url = self.driver.current_url
                try:
                    submit.click()
                except WebDriverException:
                    return False
                self._wait_for_page_transition(current_url, timeout=6)
                return True

            next_button = self._first_clickable(
                [
                    "//button[contains(., 'Review')]",
                    "//button[contains(., 'Continue')]",
                    "//button[contains(., 'Next')]",
                    "//button[contains(., 'Save and continue')]",
                ]
            )
            if not next_button:
                break

            current_url = self.driver.current_url
            try:
                next_button.click()
            except WebDriverException:
                return False
            self._wait_for_page_transition(current_url, timeout=6)

        return False

    def _application_started(self):
        url = (self.driver.current_url or "").lower()
        if "/job-applications/" in url or "/wizard" in url:
            return True
        markers = [
            "//button[contains(., 'Submit your application')]",
            "//button[contains(., 'Submit application')]",
            "//button[contains(., 'Review')]",
            "//button[contains(., 'Continue')]",
            "//button[contains(., 'Next')]",
        ]
        return self._first_clickable(markers) is not None

    def _wait_for_application_start(self, timeout=12):
        end = time.time() + timeout
        while time.time() < end:
            if self._application_started():
                return True
            time.sleep(0.5)
        return False

    def _is_session_alive(self):
        try:
            self.driver.current_url
            return True
        except Exception:
            return False

    def apply_to_jobs(self, data, create_driver=None):
        applied = 0
        restart_every = 20
        since_restart = 0

        for job_url in self.found_job_links:
            if create_driver and since_restart >= restart_every:
                logging.info("Proactive browser restart after %s jobs to keep session healthy.", since_restart)
                try:
                    self.driver = create_driver()
                    since_restart = 0
                except Exception as exc:
                    logging.error("Failed to restart browser proactively: %s", exc)
                    break

            try:
                result = self._safe_get(job_url)
                if result == _SESSION_DEAD:
                    if create_driver:
                        logging.info("Restarting browser after session death...")
                        try:
                            self.driver = create_driver()
                            since_restart = 0
                        except Exception as exc:
                            logging.error("Failed to restart browser: %s", exc)
                            break
                        result = self._safe_get(job_url)
                        if result is not True:
                            logging.warning("Skipping job after browser restart: %s", job_url)
                            continue
                    else:
                        logging.error("WebDriver session is dead and no restart callback. Stopping.")
                        break
                if not result:
                    logging.warning("Skipping job due to load failure: %s", job_url)
                    continue

                self._wait_for_any(
                    [
                        lambda: extract_wizard_url(self.driver.page_source) is not None,
                        lambda: self._first_clickable(
                            [
                                "//button[contains(., 'Apply now')]",
                                "//a[contains(., 'Apply now')]",
                                "//button[contains(., 'Apply')]",
                                "//a[contains(., 'Apply')]",
                                "//button[contains(., 'Quick Apply')]",
                            ]
                        )
                        is not None,
                    ],
                    timeout=6,
                )

                wizard_url = extract_wizard_url(self.driver.page_source)
                apply_button = self._first_clickable(
                    [
                        "//button[contains(., 'Apply now')]",
                        "//a[contains(., 'Apply now')]",
                        "//button[contains(., 'Apply')]",
                        "//a[contains(., 'Apply')]",
                        "//button[contains(., 'Quick Apply')]",
                    ]
                )
                if apply_button:
                    current_url = self.driver.current_url
                    try:
                        apply_button.click()
                    except WebDriverException:
                        continue
                    self._wait_for_page_transition(current_url, timeout=6)

                if wizard_url and "/job-applications/" not in self.driver.current_url:
                    wizard_result = self._safe_get(wizard_url)
                    if wizard_result == _SESSION_DEAD:
                        if create_driver:
                            logging.info("Restarting browser after session death on wizard...")
                            try:
                                self.driver = create_driver()
                                since_restart = 0
                            except Exception as exc:
                                logging.error("Failed to restart browser: %s", exc)
                                break
                        else:
                            logging.error("WebDriver session is dead. Stopping.")
                            break
                        continue
                    if not wizard_result:
                        logging.warning("Skipping job due to wizard load failure: %s", job_url)
                        continue
                    self._wait_for_application_start(timeout=8)

                if not self._wait_for_application_start(timeout=12):
                    logging.warning("Application flow did not start; skipping resume upload on job page: %s", job_url)
                    since_restart += 1
                    continue

                if self._complete_application_flow(data):
                    applied += 1
                    logging.info("Applied: %s (total: %s)", job_url, applied)
                else:
                    logging.warning("Could not complete application flow: %s", job_url)

                since_restart += 1
            except WebDriverException as exc:
                logging.error("WebDriver error on %s: %s", job_url, exc)
                if not self._is_session_alive():
                    if create_driver:
                        logging.info("Restarting browser after WebDriver exception...")
                        try:
                            self.driver = create_driver()
                            since_restart = 0
                        except Exception as restart_exc:
                            logging.error("Failed to restart browser: %s", restart_exc)
                            break
                    else:
                        logging.error("WebDriver session is dead. Stopping.")
                        break
                continue
            except Exception as exc:
                logging.error("Error on job %s: %s", job_url, exc)

        logging.info("Total applications submitted/clicked: %s", applied)
        return applied


def search_jobs(driver, keyword, location, max_jobs=100, max_pages=3, days_posted=3):
    automation = DiceJobAutomation(driver)
    return automation.search_jobs(keyword, location, max_jobs=max_jobs, max_pages=max_pages, days_posted=days_posted)


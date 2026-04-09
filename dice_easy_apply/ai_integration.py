import json
import logging
import os
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

import yaml

try:
    from openai import OpenAI
except ImportError:
    OpenAI = None


PROJECT_ROOT = Path(__file__).resolve().parent.parent
_ROOT_LOGGER = logging.getLogger()
if not _ROOT_LOGGER.handlers:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=[
            RotatingFileHandler(PROJECT_ROOT / "application.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"),
            logging.StreamHandler(),
        ],
    )

_client = None
_model = "gpt-4o-mini"
_cached_data_id = None
_cached_data_payload = ""
_answer_cache = {}


def _resolve_input_path(path_str, default_name):
    raw = Path(path_str) if path_str else Path(default_name)
    if raw.is_absolute():
        return raw

    project_candidate = PROJECT_ROOT / raw
    if project_candidate.exists():
        return project_candidate

    return PROJECT_ROOT / raw.name


def _load_yaml_file(path_str, default_name):
    resolved = _resolve_input_path(path_str, default_name)
    with open(resolved, "r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}, resolved


def load_config(config_path="config.yaml"):
    try:
        config, resolved = _load_yaml_file(config_path, "config.yaml")
        logging.info("Configuration loaded successfully from %s.", resolved)
        return config
    except Exception as exc:
        logging.error("Failed to load config %s: %s", config_path, exc)
        return {}


def initialize_openai(config):
    global _client, _model
    try:
        api_key = os.getenv("OPENAI_API_KEY", config.get("openai", {}).get("api_key", ""))
        _model = config.get("openai", {}).get("model", "gpt-4o-mini")
        if api_key and OpenAI is not None:
            _client = OpenAI(api_key=api_key)
            logging.info("OpenAI initialized successfully.")
        elif api_key:
            logging.warning("OPENAI_API_KEY is set, but the openai package is not installed.")
        else:
            logging.warning("OpenAI API key not found.")
    except Exception as exc:
        logging.error("Error initializing OpenAI: %s", exc)
        _client = None


def load_data(data_path="data.yaml"):
    try:
        data, resolved = _load_yaml_file(data_path, "data.yaml")
        logging.info("Personal data loaded successfully from %s.", resolved)
        return data
    except Exception as exc:
        logging.error("Failed to load data %s: %s", data_path, exc)
        return {}


def _serialize_data_payload(data):
    global _cached_data_id, _cached_data_payload
    current_id = id(data)
    if current_id == _cached_data_id:
        return _cached_data_payload

    _cached_data_payload = json.dumps(data, indent=2, sort_keys=True)
    _cached_data_id = current_id
    return _cached_data_payload


def get_openai_response(question, data, retries=2, delay=2):
    if _client is None:
        return "NA"

    payload = _serialize_data_payload(data)
    cache_key = (_model, question.strip().lower(), payload)
    if cache_key in _answer_cache:
        return _answer_cache[cache_key]

    prompt = (
        "You help fill job application forms.\n\n"
        f"Personal data:\n{payload}\n\n"
        f"Question:\n\"{question}\"\n\n"
        "Return a concise direct answer."
    )

    for attempt in range(1, retries + 1):
        try:
            response = _client.chat.completions.create(
                model=_model,
                messages=[
                    {"role": "system", "content": "You answer job application questions concisely."},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                max_tokens=120,
            )
            answer = (response.choices[0].message.content or "").strip()
            final_answer = answer or "NA"
            _answer_cache[cache_key] = final_answer
            return final_answer
        except Exception as exc:
            logging.error("Attempt %s failed: %s", attempt, exc)
            if attempt < retries:
                time.sleep(delay)

    return "NA"

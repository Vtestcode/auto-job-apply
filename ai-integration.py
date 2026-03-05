import json
import logging
import os
import time
from pathlib import Path

import yaml
from openai import OpenAI


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler("application.log"), logging.StreamHandler()],
)

_client = None
_model = "gpt-4o-mini"
_cached_data_id = None
_cached_data_payload = ""


def _resolve_input_path(path_str, default_name):
    raw = Path(path_str) if path_str else Path(default_name)
    if raw.is_absolute():
        return raw
    cwd_candidate = Path.cwd() / raw
    if cwd_candidate.exists():
        return cwd_candidate
    return Path(__file__).resolve().parent / raw.name


def load_config(config_path="config.yaml"):
    resolved = _resolve_input_path(config_path, "config.yaml")
    try:
        with open(resolved, "r", encoding="utf-8") as file:
            config = yaml.safe_load(file) or {}
        logging.info("Configuration loaded successfully.")
        return config
    except Exception as exc:
        logging.error("Failed to load config %s: %s", resolved, exc)
        return {}


def initialize_openai(config):
    global _client, _model
    try:
        api_key = os.getenv("OPENAI_API_KEY", config.get("openai", {}).get("api_key", ""))
        _model = config.get("openai", {}).get("model", "gpt-4o-mini")
        if api_key:
            _client = OpenAI(api_key=api_key)
            logging.info("OpenAI initialized successfully.")
        else:
            logging.warning("OpenAI API key not found.")
    except Exception as exc:
        logging.error("Error initializing OpenAI: %s", exc)
        _client = None


def load_data(data_path="data.yaml"):
    resolved = _resolve_input_path(data_path, "data.yaml")
    try:
        with open(resolved, "r", encoding="utf-8") as file:
            data = yaml.safe_load(file) or {}
        logging.info("Personal data loaded successfully from data.yaml.")
        return data
    except Exception as exc:
        logging.error("Failed to load data %s: %s", resolved, exc)
        return {}


def _serialize_data_payload(data):
    global _cached_data_id, _cached_data_payload
    current_id = id(data)
    if current_id == _cached_data_id:
        return _cached_data_payload
    _cached_data_payload = json.dumps(data, indent=2)
    _cached_data_id = current_id
    return _cached_data_payload


def get_openai_response(question, data, retries=2, delay=2):
    if _client is None:
        return "NA"
    payload = _serialize_data_payload(data)
    prompt = (
        "You help fill job application forms.\n\n"
        f"Personal data:\n{payload}\n\n"
        f"Question:\n\"{question}\"\n\n"
        "Return a concise direct answer."
    )
    for attempt in range(1, retries + 1):
        try:
            resp = _client.chat.completions.create(
                model=_model,
                messages=[
                    {"role": "system", "content": "You answer job application questions concisely."},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                max_tokens=120,
            )
            answer = (resp.choices[0].message.content or "").strip()
            return answer or "NA"
        except Exception as exc:
            logging.error("Attempt %s failed: %s", attempt, exc)
            if attempt < retries:
                time.sleep(delay)
    return "NA"

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import dice_easy_apply.ai_integration as ai_integration


class AiIntegrationTests(unittest.TestCase):
    def test_load_config_reads_relative_file(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            config_path = Path(tmpdir) / "config.yaml"
            config_path.write_text("search_params:\n  location: Remote\n", encoding="utf-8")
            config = ai_integration.load_config(str(config_path))
        self.assertEqual(config["search_params"]["location"], "Remote")

    def test_get_openai_response_uses_cache(self):
        ai_integration._answer_cache.clear()
        ai_integration._cached_data_id = None
        ai_integration._cached_data_payload = ""
        ai_integration._model = "test-model"

        response = type(
            "Response",
            (),
            {
                "choices": [
                    type(
                        "Choice",
                        (),
                        {"message": type("Message", (), {"content": "Short answer"})()},
                    )()
                ]
            },
        )()
        client = type(
            "Client",
            (),
            {
                "chat": type(
                    "Chat",
                    (),
                    {"completions": type("Completions", (), {"create": staticmethod(lambda **_: response)})()},
                )()
            },
        )()

        with patch.object(ai_integration, "_client", client):
            first = ai_integration.get_openai_response("What is your name?", {"full_name": "Taylor"})
            second = ai_integration.get_openai_response("What is your name?", {"full_name": "Taylor"})

        self.assertEqual(first, "Short answer")
        self.assertEqual(second, "Short answer")
        self.assertEqual(len(ai_integration._answer_cache), 1)


if __name__ == "__main__":
    unittest.main()


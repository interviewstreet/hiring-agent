import time
import unittest
from unittest.mock import MagicMock, patch

import github


def make_response(status_code, remaining, json_data=None):
    response = MagicMock()
    response.status_code = status_code
    response.headers = {
        "X-RateLimit-Remaining": str(remaining),
        "X-RateLimit-Limit": "60",
        "X-RateLimit-Reset": str(int(time.time()) + 30),
    }
    response.json.return_value = json_data or {}
    return response


@patch("github.DEVELOPMENT_MODE", False)
@patch("github.time.sleep")
@patch("github.requests.get")
class FetchGithubApiRateLimitTest(unittest.TestCase):
    URL = "https://api.github.com/users/octocat"

    def test_retries_after_rate_limited_response(self, mock_get, mock_sleep):
        mock_get.side_effect = [
            make_response(403, remaining=0),
            make_response(200, remaining=59, json_data={"login": "octocat"}),
        ]

        status, data = github._fetch_github_api(self.URL)

        self.assertEqual(status, 200)
        self.assertEqual(data, {"login": "octocat"})
        self.assertEqual(mock_get.call_count, 2)
        mock_sleep.assert_called_once()

    def test_gives_up_after_max_retries(self, mock_get, mock_sleep):
        mock_get.side_effect = lambda *a, **k: make_response(403, remaining=0)

        status, data = github._fetch_github_api(self.URL)

        self.assertEqual(status, 403)
        self.assertEqual(data, {})
        self.assertEqual(mock_get.call_count, github.MAX_RATE_LIMIT_RETRIES + 1)

    def test_no_retry_on_success_with_low_remaining(self, mock_get, mock_sleep):
        mock_get.return_value = make_response(
            200, remaining=5, json_data={"login": "octocat"}
        )

        status, data = github._fetch_github_api(self.URL)

        self.assertEqual(status, 200)
        self.assertEqual(data, {"login": "octocat"})
        self.assertEqual(mock_get.call_count, 1)


if __name__ == "__main__":
    unittest.main()

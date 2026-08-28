import unittest
from unittest.mock import patch

from app.core.system_info import get_system_info


class GetSystemInfoTests(unittest.TestCase):
    @patch("app.core.system_info.platform.machine", return_value="armv7l")
    @patch("app.core.system_info.platform.release", return_value="6.12.0-test")
    @patch("app.core.system_info.platform.system", return_value="Linux")
    @patch("app.core.system_info.platform.python_version", return_value="3.13.5")
    @patch("app.core.system_info.socket.gethostname", return_value="osyn-test")
    def test_returns_expected_system_information(
        self,
        _mock_hostname,
        _mock_python_version,
        _mock_system,
        _mock_release,
        _mock_machine,
    ):
        self.assertEqual(
            get_system_info(),
            {
                "Hostname": "osyn-test",
                "Python": "3.13.5",
                "Systeme": "Linux 6.12.0-test",
                "Machine": "armv7l",
            },
        )


if __name__ == "__main__":
    unittest.main()

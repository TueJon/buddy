import json
import unittest
from unittest.mock import patch

from buddy.pulse import selected_source


class SourceTests(unittest.TestCase):
    @patch("buddy.pulse.shutil.which", return_value="/bin/mock")
    @patch("buddy.pulse.subprocess.check_output")
    def test_select_one_capture_device(self, read, _which):
        devices = [
            {"name": "one", "description": "Example USB input"},
            {"name": "two", "description": "Other USB input"},
            {"name": "sink.monitor", "description": "Example USB output"},
        ]
        read.return_value = json.dumps(devices)
        self.assertEqual(selected_source("example"), ("one", "Example USB input"))
        self.assertIsNone(selected_source("usb"))
        self.assertIsNone(selected_source("output"))
        self.assertIsNone(selected_source("missing"))
        read.side_effect = [json.dumps(devices), "two"]
        self.assertEqual(selected_source(""), ("two", "Other USB input"))

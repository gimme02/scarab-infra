import os
import subprocess
import sys
import unittest
from unittest.mock import patch
from scripts.image_identity import configure_image_tags, image_tag_for
from scripts.local_runner import local_process_limit
from scripts.utilities import prepare_docker_image, finish_simulation


class SimulationRuntimeTests(unittest.TestCase):
    def test_limits_and_default(self):
        self.assertEqual(local_process_limit({}, 20), 18)
        self.assertEqual(local_process_limit({"max_concurrent_simulations": 10}, 20), 10)
        self.assertEqual(local_process_limit({"max_concurrent_simulations": 99}, 20), 18)
        self.assertEqual(local_process_limit({}, 1), 1)
        for value in (0, -1, True, "10", 1.5):
            with self.assertRaises(ValueError):
                local_process_limit({"max_concurrent_simulations": value}, 20)

    @patch.dict(os.environ, {}, clear=False)
    def test_pin_propagates_to_child_and_is_cleared(self):
        configure_image_tags({"image_tags": {"allbench_traces": "spec2017:ff98248c2dbc"}})
        self.assertEqual(image_tag_for("allbench_traces"), "spec2017:ff98248c2dbc")
        child = subprocess.check_output([sys.executable, "-c",
            "from scripts.image_identity import image_tag_for; print(image_tag_for('allbench_traces'))"], text=True)
        self.assertEqual(child.strip(), "spec2017:ff98248c2dbc")
        configure_image_tags({})
        with patch("scripts.image_identity.image_content_hash", return_value="abc123"):
            self.assertEqual(image_tag_for("allbench_traces"), "allbench_traces:abc123")

    @patch.dict(os.environ, {}, clear=False)
    def test_invalid_pin_rejected(self):
        for tags in ([], {"x": "x:latest"}, {"x": "untagged"}, {"x": "x:tag;bad"}, {"../x": "x:tag"}):
            with self.assertRaises(ValueError):
                configure_image_tags({"image_tags": tags})

    @patch.dict(os.environ, {}, clear=False)
    def test_missing_pin_never_triggers_build(self):
        configure_image_tags({"image_tags": {"allbench_traces": "spec2017:ff98248c2dbc"}})
        with patch("scripts.utilities.use_apptainer", return_value=False), \
             patch("scripts.utilities.image_exist", return_value=False), \
             patch("scripts.utilities.subprocess.run") as run:
            with self.assertRaisesRegex(RuntimeError, "not available locally"):
                prepare_docker_image("allbench_traces", "spec2017:ff98248c2dbc")
            run.assert_not_called()

    @patch.dict(os.environ, {}, clear=False)
    def test_cleanup_keeps_pinned_runtime(self):
        configure_image_tags({"image_tags": {"allbench_traces": "spec2017:ff98248c2dbc"}})
        with patch("scripts.utilities.use_apptainer", return_value=False), \
             patch("scripts.utilities.os.system") as system:
            finish_simulation("u", "/tmp", "/tmp/d.json", "/tmp", "e",
                              ["spec2017:ff98248c2dbc"], dont_collect=True)
            system.assert_not_called()
            finish_simulation("u", "/tmp", "/tmp/d.json", "/tmp", "e",
                              ["spec2017:ff98248c2dbc", "other:abc"], dont_collect=True)
            system.assert_called_once_with("scripts/docker_cleaner.py --images other:abc")

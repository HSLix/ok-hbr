import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pyappify
from ok.ui.qt.about.MirrorChyan import setup_mirrorchyan

from main import main


class UpdateEntryTest(unittest.TestCase):
    def test_source_disables_updates(self):
        with patch.dict(os.environ), patch("ok.OK") as app:
            os.environ.pop("OK_DISABLE_PYAPPIFY", None)
            os.environ.pop("PYAPPIFY_PACKAGE_DIR", None)
            main()
            app.return_value.start.assert_called_once()
            self.assertEqual(os.environ["OK_DISABLE_PYAPPIFY"], "1")

    def test_package_exposes_both_sources(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ), patch("ok.OK") as app:
            os.environ.pop("OK_DISABLE_PYAPPIFY", None)
            os.environ["PYAPPIFY_PACKAGE_DIR"] = folder
            # 即使安装清单只提供 GitHub，框架也应从 config.py 注册 Mirror 酱。
            manifest = Path(folder, "pyappify-package.json")
            manifest.write_text(json.dumps({"repository": "HSLix/ok-hbr"}), encoding="utf-8")
            main()
            config = app.call_args.args[0]
            info = setup_mirrorchyan(config, pyappify)
            self.assertIsNotNone(info)
            self.assertEqual(info["sources"], ["github", "mirrorchyan"])
            self.assertEqual(info["mirrorchyan_rid"], "ok-hbr")

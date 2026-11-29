import os
import re
import unittest

from modules import version
from modules.webui import Api

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class ProjectTest(unittest.TestCase):
    def test_files_exist(self):
        for rel in ("df_redeem_tool.pyw", "requirements.txt", "web/index.html", "web/style.css", "web/app.js",
                    "fonts/NotoSansTC-Regular.ttf", "fonts/NotoSansTC-Bold.ttf", "assets/icon.ico", "assets/logo.png"):
            self.assertTrue(os.path.exists(os.path.join(ROOT, rel)), rel)

    def test_every_js_element_id_exists_in_html(self):
        html, js = read("web", "index.html"), read("web", "app.js")
        ids = set(re.findall(r'id="([^"]+)"', html))
        used = set(re.findall(r'\$\("([A-Za-z0-9_-]+)"\)', js))
        self.assertEqual(sorted(used - ids), [])

    def test_every_api_call_from_js_exists_in_python(self):
        js = read("web", "app.js")
        called = set(re.findall(r"api\(\)\.([A-Za-z_]+)", js)) | set(re.findall(r"window\.pywebview\.api\.([A-Za-z_]+)", js))
        called |= set(re.findall(r"\ba\.([a-z_]+)\(", js))  # reportError 裡的 a.report_error
        python = {n for n in dir(Api) if not n.startswith("_")}
        self.assertEqual(sorted(n for n in called if n not in python), [])

    def test_every_python_event_is_handled_by_js(self):
        py = read("modules", "webui.py") + read("modules", "winshell.py")
        js = read("web", "app.js")
        emitted = set(re.findall(r'_emit\(\s*type="([a-z_]+)"', py))
        handled = set(re.findall(r'e\.type === "([a-z_]+)"', js))
        self.assertEqual(sorted(emitted - handled), [])

    def test_crash_folder_name_and_no_always_on_logs_folder(self):
        for name in os.listdir(os.path.join(ROOT, "modules")):
            if name.endswith(".py"):
                self.assertNotIn('"logs"', read("modules", name), name)
        self.assertIn('DIR_NAME = "crash_log"', read("modules", "crashlog.py"))

    def test_changelog_top_matches_version(self):
        self.assertTrue(read("CHANGELOG.md").lstrip().startswith(f"## {version.APP_VERSION}"))


if __name__ == "__main__":
    unittest.main()

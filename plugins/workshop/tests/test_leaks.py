import isolation  # noqa: F401
import ast
import itertools
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workshop import leaks  # noqa: E402

# Joined at run time, so no line here looks like a secret to GitHub or to workshop's own scan.
BODY = "a1B2c3D4e5F6g7H8i9J0" * 4
VALUE = "Zq8v" + "N2rT5kLp9XwB3mHd7s"
ROOT = Path(__file__).resolve().parents[3]
# Made-up secrets in the tests themselves.
ALLOWED = {
    ("plugins/workshop/tests/test_doctor.py", "a password in a URL"),
    ("plugins/workshop/tests/test_gate_background.py", "a private key"),
    ("plugins/workshop/tests/test_looks_hold_no_jira_token.py", "a password or token"),
    ("plugins/workshop/tests/test_short_decisions.py", "a private key"),
    ("plugins/workshop/tests/test_suggestion_places.py", "a password or token"),
    ("plugins/workshop/tests/test_suggestion_places.py", "a private key"),
}


class Shapes(unittest.TestCase):
    def test_each_shape_is_matched(self):
        lines = {
            "a GitHub token": ["x = " + "ghp_" + BODY[:36], "gho_" + BODY[:36], "github_" + "pat_" + BODY[:70]],
            "an Anthropic key": ["sk-" + "ant-api03-" + BODY[:40]],
            "an AWS access key": ["AKIA" + "IOSFODNN7EXAMPLE", "id: " + "ASIA" + "IOSFODNN7EXAMPLE"],
            "a Slack token": ["xox" + "b-1234567890-" + BODY[:24]],
            "a Jira token": ["ATA" + "TT3xFfGF0" + BODY[:60]],
            "a private key": ["-----BEGIN " + "PRIVATE KEY-----", "-----BEGIN OPENSSH " + "PRIVATE KEY-----"],
            "a password or token": [f'token = "{VALUE}"', f"secret: {VALUE}", f"password = {VALUE}", f'  "api_key": "{VALUE}",', f"DB_PASSWORD={VALUE}", f'token: str = "{VALUE}"', f'config["client_secret"] = "{VALUE}"'],
        }
        for kind, examples in lines.items():
            for line in examples:
                with self.subTest(line=line):
                    self.assertEqual(leaks.kind_of(line), kind)

    def test_a_value_of_any_length_is_matched(self):
        self.assertEqual(leaks.kind_of("DB_PASSWORD=" + VALUE * 5000), "a password or token")

    def test_what_only_resembles_one_passes(self):
        for line in (
            '"integrity": "sha512-' + BODY + '==",',
            'hash = "sha256:' + "9f86d081884c7d65" * 4 + '"',
            '{ name = "secretstorage", hash = "sha256:' + "9f86d081884c7d65" * 4 + '" }',
            'token = os.environ["GITHUB_TOKEN"]',
            "token = self.tools.agent_token_v2",
            "secret = fetch_oauth2_secret",
            "password_hash = hashlib.sha256(raw).hexdigest()",
            'password = "changeme"',
            'token_url = "https://example.test/oauth2/token"',
            "secret_path = /run/secrets/app1/database",
            "password: ${DATABASE_PASSWORD_2}",
            "max_tokens = 4096",
        ):
            with self.subTest(line=line):
                self.assertEqual(leaks.kind_of(line), "")

    def test_only_a_bracket_or_a_dot_after_a_value_marks_it_as_code(self):
        for after in "$<>?&|:`{\\":
            with self.subTest(after=after):
                self.assertEqual(leaks.kind_of(f"token = {VALUE}{after}"), "a password or token")
        for line in ("token = make_token_v2(name)", "token = make_the_token_v2_for(name)", f"token = {VALUE}(name)", f"token = {VALUE}[0]", "token = self.tools.agent_token_v2"):
            with self.subTest(line=line):
                self.assertEqual(leaks.kind_of(line), "")

    def test_punctuation_before_a_mark_leaves_a_code_name_code(self):
        for after in ("->x", "=>x", "!?", ">", "$", "…", ":", "{", "|", "<T>"):
            with self.subTest(after=after):
                self.assertEqual(leaks.kind_of(f"token = self.tools.agent_token_v2{after}"), "")
        self.assertEqual(leaks.kind_of("token = self.tools.agent_token_v2->next_token_v2_value"), "")
        for line in (f"token = {VALUE}->x", f'token = "{VALUE}`"', f"Authorization: Bearer abc.def_1~{VALUE}", f"token = self.tools.agent_token_v2:{VALUE}"):
            with self.subTest(line=line):
                self.assertTrue(leaks.kind_of(line))

    def test_a_code_name_is_a_start_and_parts_of_up_to_15_characters(self):
        whole = re.compile(r"[A-Za-z_]\w{0,15}(?:[._]\w{1,15})+")  # the same rule as one pattern, which is slow on many parts
        for size in range(6):
            for pieces in itertools.product(("_", ".", "a", "1", "b" * 14, "c" * 15, "!"), repeat=size):
                value = "".join(pieces)
                self.assertEqual(leaks.is_code_name(value), bool(whole.fullmatch(value)), value)

    def test_a_name_behind_a_value_that_is_none_is_still_read(self):
        for line in (f"token=/var/lib/abcdefghij$password={VALUE}", f'token={"a" * 40}$secret": {VALUE}'):
            with self.subTest(line=line):
                self.assertEqual(leaks.kind_of(line), "a password or token")

    def test_a_placeholder_in_a_url_is_no_password(self):
        for word in ("password", "<password>", "PASSWORD", "changeme", "xxxxxx", "******", "%s"):
            with self.subTest(word=word):
                self.assertEqual(leaks.kind_of("postgres://me:" + word + "@db.test"), "")
        for word in ("hunter" + "2", "password1", VALUE):
            with self.subTest(word=word):
                self.assertEqual(leaks.kind_of("postgres://me:" + word + "@db.test"), "a password in a URL")


class Repo(unittest.TestCase):
    def test_no_tracked_file_holds_a_find_that_is_not_allowed(self):
        found = set()
        for path in subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\0"):
            if (ROOT / path).is_file():
                found |= {(path, kind) for line in (ROOT / path).read_text(encoding="utf-8", errors="replace").split("\n") if (kind := leaks.kind_of(line))}
        self.assertEqual(found - ALLOWED, set())

    def test_the_list_imports_shell_and_the_standard_library_alone(self):
        for node in ast.walk(ast.parse(Path(leaks.__file__).read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom) and node.level:
                self.assertEqual(node.module, "shell")
            elif isinstance(node, (ast.Import, ast.ImportFrom)):
                for name in [node.module] if isinstance(node, ast.ImportFrom) else [one.name for one in node.names]:
                    self.assertIn(name.split(".")[0], sys.stdlib_module_names)


if __name__ == "__main__":
    unittest.main()

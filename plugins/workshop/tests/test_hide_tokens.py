import isolation  # noqa: F401
import json
import math
import random
import re
import string
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from test_leaks import BODY, VALUE  # noqa: E402
from test_one_off_settings import reading  # noqa: E402
from test_read_token import repo, started  # noqa: E402
from workshop import commit_check, leaks  # noqa: E402
from workshop.features import hide_tokens  # noqa: E402
from workshop.store import Store  # noqa: E402
from workshop.tools import Tools, agent_settings  # noqa: E402
from workshop.transcripts import transcripts  # noqa: E402

BIN = Path(__file__).resolve().parents[1] / "bin" / "workshop"
PEM = "\n".join([BODY[:64]] * 3)
# Joined at run time, so no line here looks like a secret to GitHub or to workshop's own scan.
SECRETS = {
    "GitHub": "gh" + "p_" + BODY[:36],
    "long GitHub": "gh" + "s_" + BODY[:70],
    "fine-grained GitHub": "github_" + "pat_" + BODY[:70],
    "Anthropic": "sk-" + "ant-api03-" + BODY[:40],
    "AWS": "AKIA" + "IOSFODNN7EXAMPLE",
    "Slack": "xox" + "b-1234567890-" + BODY[:24],
    "Jira": "ATA" + "TT3xFfGF0" + BODY[:60],
    "Slack browser": "xox" + "c-1234567890-" + BODY[:24],
    "Bitbucket": "ATC" + "TT3xFfGN0" + BODY[:60],
    "Google": "AI" + "za" + BODY[:35],
    "OpenAI": "sk-" + "proj-" + BODY[:40],
    "old OpenAI": "sk-" + BODY[:20] + "T3Blbk" + "FJ" + BODY[:20],
    "Stripe": "sk_" + "live_" + BODY[:24],
    "Stripe webhook": "whs" + "ec_" + BODY[:32],
    "npm": "np" + "m_" + BODY[:36],
    "PyPI": "py" + "pi-" + BODY * 2,
    "GitLab": "glp" + "at-" + BODY[:20],
    "Grafana": "gls" + "a_" + BODY[:32] + "_a1b2c3d4",
    "JWT": "ey" + "J" + BODY[:30] + ".ey" + "J" + BODY[:40] + "." + BODY[:43],
    "private key": "-----BEGIN OPENSSH " + f"PRIVATE KEY-----\n{PEM}\n-----END OPENSSH " + "PRIVATE KEY-----",
    "narrow private key": "-----BEGIN " + "PRIVATE KEY-----\n" + "\n".join([BODY[:50]] * 3) + "\n-----END " + "PRIVATE KEY-----",
    "cut private key": "-----BEGIN " + f"PRIVATE KEY-----\n{PEM}",
}
KINDS = {
    **dict.fromkeys(("GitHub", "long GitHub", "fine-grained GitHub"), "a GitHub token"),
    "Anthropic": "an Anthropic key",
    "AWS": "an AWS access key",
    **dict.fromkeys(("Slack", "Slack browser"), "a Slack token"),
    "Slack webhook": "a Slack webhook",
    "Jira": "a Jira token",
    "Bitbucket": "a Bitbucket token",
    "Google": "a Google key",
    **dict.fromkeys(("OpenAI", "old OpenAI"), "an OpenAI key"),
    **dict.fromkeys(("Stripe", "Stripe webhook"), "a Stripe key"),
    "npm": "an npm token",
    "PyPI": "a PyPI token",
    **dict.fromkeys(("GitLab", "Grafana"), "a GitLab or Grafana token"),
    "JWT": "a JSON web token",
    **dict.fromkeys(("private key", "narrow private key", "cut private key"), "a private key"),
    "bearer": "a bearer token",
    "URL password": "a password in a URL",
}
# Each as the text before the secret, the secret and the text after it.
SAMPLES = {label: ("", secret, "") for label, secret in SECRETS.items()} | {
    "Slack webhook": ("https://hooks.slack" + ".com/", "services/T0000000A/B0000000A/" + BODY[:24], ""),
    "bearer": ("Authorization: Bearer ", VALUE, ""),
    "URL password": ("postgres://me:", "hunter" + "2", "@db.test"),
}
BROKE = {"type": "hook_non_blocking_error", "hookEvent": "PostToolUse", "command": hide_tokens.HOOK, "stderr": "Failed with non-blocking status code: x"}


def bash(text):
    return {"stdout": text, "stderr": "", "interrupted": False, "isImage": False}


def mcp(text):
    return [{"type": "text", "text": text}, {"type": "text", "text": "b"}]


def read(text):
    return {"type": "text", "file": {"filePath": "/w/a", "content": text, "numLines": 3, "startLine": 1, "totalLines": 3}}


def hook(said):
    """The hook as Claude Code runs it."""
    done = subprocess.run([str(BIN), "hide-tokens"], input=said if isinstance(said, str) else json.dumps(said), capture_output=True, text=True)
    return done.returncode, done.stdout, done.stderr


def replaced(response):
    code, out, err = hook({"hook_event_name": "PostToolUse", "tool_name": "T", "tool_response": response})
    assert (code, err) == (0, ""), err
    return json.loads(out)["hookSpecificOutput"]["updatedToolOutput"] if out else None


class Hides(unittest.TestCase):
    def test_each_kind_goes_from_a_bash_a_read_and_an_mcp_result_and_the_rest_stays(self):
        for kind, secret in SECRETS.items():
            tail = "" if kind == "cut private key" else " after\n"
            for shape in (bash, read, mcp):
                with self.subTest(kind=kind, shape=shape.__name__):
                    self.assertEqual(replaced(shape(f"before {secret}{tail}")), shape(f"before <hidden secret>{tail}"))

    def test_a_secret_behind_other_text_goes_and_so_does_a_value_set_on_a_secret_name(self):
        for before in ("\x1b[32m", "\\n", "x_", "+", "a\n+", "a\\n+", "https://a.test/"):
            for kind in ("GitHub", "Google", "Stripe", "OpenAI", "old OpenAI"):
                self.assertEqual(hide_tokens.hide(before + SECRETS[kind]), before + "<hidden secret>")
        self.assertEqual(hide_tokens.hide(f'A=1\nDB_PASSWORD={VALUE}\n"api_key": "{VALUE}",\n'), 'A=1\nDB_PASSWORD=<hidden secret>\n"api_key": "<hidden secret>",\n')
        self.assertEqual(hide_tokens.hide(f"DB_PASSWORD={VALUE * 5000} x"), "DB_PASSWORD=<hidden secret> x")

    def test_a_result_with_no_token_is_left_alone(self):
        text = 'max_tokens = 4096\ntoken = os.environ["GITHUB_TOKEN"]\nghp_short\nit starts with -----BEGIN ' + "PRIVATE KEY-----, then base64\n"
        for response in (bash(text), read(text), mcp(text), text, None, 3):
            self.assertIsNone(replaced(response))


class OneList(unittest.TestCase):
    def test_every_shape_has_a_sample_that_both_parts_find(self):
        self.assertEqual(SAMPLES.keys(), KINDS.keys())
        for kind, shape in leaks.SHAPES:
            with self.subTest(shape=shape.pattern):
                self.assertTrue(any(KINDS[label] == kind and shape.search("".join(parts)) for label, parts in SAMPLES.items()), "no sample for this shape")
        for label, (before, secret, after) in SAMPLES.items():
            with self.subTest(label=label):
                text = before + secret + after
                self.assertEqual(next((kind for line in text.split("\n") if (kind := leaks.kind_of(line))), ""), KINDS[label])
                hidden = hide_tokens.hide(text)
                self.assertEqual(hidden, before + "<hidden secret>" + after)
                self.assertEqual(hide_tokens.hide(hidden), hidden)

    def test_the_commit_check_names_the_place_and_no_token(self):
        work = Path(tempfile.mkdtemp())
        subprocess.run(["git", "init", "-q"], cwd=work, check=True)
        (work / "a").write_text("x\n" + SECRETS["GitLab"] + "\n")
        subprocess.run(["git", "add", "a"], cwd=work, check=True)
        self.assertEqual(commit_check.refused_lines(work, False), ["a:2"])

    def test_a_value_followed_by_another_character_is_hidden_whole(self):
        for tail in ("$" + BODY[:20], "<b", "?x", "&y=1", "{z"):
            with self.subTest(tail=tail):
                self.assertEqual(hide_tokens.hide(f"token = {VALUE}{tail} x"), "token = <hidden secret> x")
        text = "token = make_token_v2(name)\ntoken = make_the_token_v2_for(name)"
        self.assertEqual(hide_tokens.hide(text), text)

    def test_a_uuid_before_punctuation_stays(self):
        uuid = "6f1c2a9e-" + "3b4d-4c5e-8f70-1a2b3c4d5e6f"
        for tail in ("`", ":", "?.value", "->x"):
            with self.subTest(tail=tail):
                self.assertEqual(hide_tokens.hide(f"token = {uuid}{tail}"), f"token = {uuid}{tail}")
        for before in (uuid, "self.tools.agent_token_v2"):
            with self.subTest(before=before):
                self.assertEqual(hide_tokens.hide(f"token = {before}:{VALUE}"), "token = <hidden secret>")
        self.assertEqual(hide_tokens.hide(f'token = "{uuid}:{VALUE}"'), 'token = "<hidden secret>"')

    def test_a_placeholder_password_in_a_url_stays(self):
        for word in ("password", "<password>", "changeme"):
            text = "postgres://me:" + word + "@db.test"
            self.assertEqual(hide_tokens.hide(text), text)


class Before:
    """The two lists as they were, apart, to hold the one list against."""

    SHAPES = (
        r"\bgh[pousr]_[A-Za-z0-9]{36}|\bgithub_pat_[A-Za-z0-9_]{60,}",
        r"\bsk-ant-[A-Za-z0-9_-]{20,}",
        r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b",
        r"\bxox[abposr]-[A-Za-z0-9-]{10,}|\bxapp-\d-[A-Za-z0-9-]{10,}",
        r"\bATATT3[A-Za-z0-9_=+/-]{20,}",
    )
    HEADER = r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----"
    ASSIGNED = re.compile(r"(?i)(?:token|secret|passw(?:or)?d|api[_-]?key)[\w-]{0,64}[\"'\]]*\s*(?::\s*\w+\s*)?(?::=|=>|[:=])\s*([\"']?)([\w+/=.!@#%^&*-]{16,}+)([^\s\"',;)}\]]?)")
    START = r"(?:(?<![A-Za-z0-9+])|(?<=\\[nrt])|(?<=\dm)|(?m:(?<=^\+))|(?<=\\n\+))"
    SECRET = re.compile("|".join([
        *(rf"(?:{shape})[\w-]*".replace(r"\b", "") for shape in SHAPES),
        r"gl(?:pat-|sa_)[\w-]{20,}",
        r"(?:xox[cde]|xwfp)-[\w%-]{10,}",
        r"(?<=hooks\.slack\.com/)(?:services|workflows|triggers)/[\w/+]{20,}",
        r"ATCTT3[\w=+/-]{20,}",
        rf"{START}AIza[\w-]{{35}}",
        rf"{START}sk-(?:(?:proj|svcacct|admin)-(?=[a-z_-]{{0,99}}[A-Z0-9])[\w-]{{20,}}|[A-Za-z0-9]{{20}}T3BlbkFJ[A-Za-z0-9]{{20}})",
        rf"{START}(?:[rs]k_(?:live|test)|whsec)_(?=[A-Za-z]{{0,99}}\d)[A-Za-z0-9+/=]{{16,}}",
        r"npm_[A-Za-z0-9]{36}",
        r"pypi-[\w-]{85,}",
    ]))

    @classmethod
    def is_value(cls, quote, value, after=""):
        if after or value.startswith((".", "/")) or not (re.search(r"[A-Za-z]", value) and re.search(r"\d", value)):
            return False
        random_enough = -sum(n / len(value) * math.log2(n / len(value)) for n in Counter(value).values()) >= 3.0
        return random_enough and (bool(quote) or not re.fullmatch(r"[A-Za-z_]\w{0,15}(?:[._]\w{1,15})+", value))

    @classmethod
    def found(cls, line):
        return any(re.search(shape, line) for shape in (*cls.SHAPES, cls.HEADER)) or any(cls.is_value(*one) for one in cls.ASSIGNED.findall(line))

    @classmethod
    def hide(cls, text):
        def value(found):
            name = found[0][: found.start(2) - found.start()]
            return name + "<hidden secret>" if cls.is_value(*found.groups()) and not hide_tokens.NOT_SECRET.search(name) and not hide_tokens.UUID.fullmatch(found[2]) else found[0]

        key = re.compile(rf"{cls.HEADER}((?:[^-]|-(?!----))*+)({cls.HEADER.replace('BEGIN', 'END')})?")
        text = key.sub(hide_tokens._key, cls.SECRET.sub("<hidden secret>", text))
        text = re.sub(r"eyJ[\w-]{15,}+(\.[\w-]{10,}+\.[\w-]++)?", lambda found: "<hidden secret>" if found[1] else found[0], text)
        text = re.sub(r"(?i)(bearer\s+)([\w.~+/=-]{16,}+)", lambda found: found[1] + "<hidden secret>" if cls.is_value("", found[2]) else found[0], text)
        text = re.sub(r"(://[^\s:/@\"'<>]{0,64}:)(?!\d{1,5}[?#,;])[^\s/@\"'<>${}]{1,256}(?=@(?!sha\d+:))", r"\1<hidden secret>", text)
        return "\n".join(cls.ASSIGNED.sub(value, line) if re.search(r"(?i)token|secret|passw|api[_-]?key", line) else line for line in text.split("\n"))


def generated(count):
    """Texts joined from the samples, names and odd characters, the same on each run."""
    pick = random.Random(1629)
    pieces = [part for label, parts in SAMPLES.items() for part in (parts[1], "".join(parts))]
    pieces += ["token", "password", "api_key", "secret_id", "=", ": ", " ", "\n", '"', "'", "$", "<", ">", "(", "[", ".", "&", "/", "+", "-", "_", "\\n", "://", "a:", "@", "Bearer ", "<hidden secret>", VALUE, "/srv/", "aaaaaaaaaaaaaaaa"]
    for _ in range(count):
        yield "".join(pick.choice(pieces) if pick.random() < 0.8 else "".join(pick.choices(string.printable, k=pick.randint(1, 20))) for _ in range(pick.randint(1, 9)))


class Rules(unittest.TestCase):
    def test_hiding_twice_is_hiding_once(self):
        for text in generated(5000):
            once = hide_tokens.hide(text)
            self.assertEqual(hide_tokens.hide(once), once, repr(text))

    def test_kind_of_gives_a_kind_or_nothing(self):
        kinds = {"", "a password or token", *(kind for kind, _ in leaks.SHAPES)}
        for text in generated(3000):
            for line in text.split("\n"):
                self.assertIn(leaks.kind_of(line), kinds, repr(line))

    def test_what_was_found_is_found_and_what_was_hidden_stays_hidden(self):
        for text in generated(5000):
            for line in text.split("\n"):
                if Before.found(line):
                    self.assertTrue(leaks.kind_of(line), repr(line))
            then, now = (hidden.replace("<hidden secret>", "") for hidden in (Before.hide(text), hide_tokens.hide(text)))
            rest = iter(then)
            self.assertTrue(all(char in rest for char in now), repr(text))


class Known(unittest.TestCase):
    def test_only_the_secret_part_goes(self):
        hook = "https://hooks.slack" + ".com/"
        for text, secret in (
            (f"{hook}%s ok", "services/T0000000A/B0000000A/" + BODY[:24]),
            ('-H "Authorization: Bearer %s" x', VALUE),
            ("postgres://me:%s@db.test:5432/app", "hunter2"),
            ("postgres://me:%s@db.test", "12345"),
            ("https://:%s@host/x", VALUE),
        ):
            with self.subTest(text=text):
                self.assertEqual(hide_tokens.hide(text % secret), text % "<hidden secret>")

    def test_what_only_resembles_one_stays(self):
        for text in ("Bearer authentication_is_needed", "Bearer ${TOKEN}", "postgres://me:${PASS}@db", "http://h:80/a@b", "git@github.com:a/b", "https://a.test/x:y", "docker://alpine:3.19@sha256:" + "9f86d081884c7d65" * 4, "http://localhost:3000?email=a@b", "http://localhost:3000#a@b", "src/sk-admin-dashboard-components/a.js", "tests/sk_test_internationalisation", "YWJj+" + SECRETS["Google"], "task-admin-" + "panel" * 6, "risk_test_" + "a" * 24, "x" + SECRETS["Google"], "npm_config_cache"):
            with self.subTest(text=text):
                self.assertEqual(hide_tokens.hide(text), text)


class Bounds(unittest.TestCase):
    def test_no_long_line_built_to_hurt_a_pattern_holds_the_hook_up(self):
        header = "-----BEGIN " + "PRIVATE KEY-----"
        pieces = ("token", "token=", "token:", "token: a ", "token'", "token ", "secret-", "password=a$", "ey" + "J", "ey" + "J" + "a" * 15 + ".", "-----BEGIN ", header, header + "a" * 60, header + "a" * 59 + ".", "gh" + "p_", "sk-" + "ant-", "xox" + "b-", "glp" + "at-", "ATA" + "TT3", "AI" + "za", "sk-" + "proj-", "token=aaaaaaaaaaaaaaaa$", "password=abcdefghijklmnop<", "token=" + "a1b2c3d4e5f6g7h8$token", "npm_", "py" + "pi-", "bearer ", "bearer a1", "://", "://a:", "://a:a1", "hooks.slack.com/services/", "A", "a1", "-", " ", '"')
        for piece in pieces:
            for end in ("", "$", "."):
                with self.subTest(piece=piece, end=end):
                    began = time.monotonic()
                    self.assertNotIn(SECRETS["GitHub"], hide_tokens.hide((piece * 300_000)[:300_000] + end + "\n" + SECRETS["GitHub"]))
                    self.assertLess(time.monotonic() - began, 5)  # a tenth of this is usual, and the hook has 30
                    began = time.monotonic()
                    leaks.kind_of((piece * 300_000)[:300_000] + end)
                    self.assertLess(time.monotonic() - began, 5)

    def test_a_name_of_many_short_parts_holds_nothing_up(self):
        for before in ("to" + "ken = a1234567_", "to" + "ken = abcdefgh12345678?", "Bearer " + "a1234567_"):
            for between in ("_", ".", "__"):
                with self.subTest(before=before, between=between):
                    text = before + between.join(string.ascii_letters[n % 52] + str(n % 10) for n in range(100_000)) + "! x"
                    began = time.monotonic()
                    hide_tokens.hide(text)
                    leaks.kind_of(text)
                    self.assertLess(time.monotonic() - began, 5)

    def test_a_key_header_near_a_hash_and_an_id_or_a_hash_of_a_token_stay(self):
        uuid, sha = "6f1c2a9e-" + "3b4d-4c5e-8f70-1a2b3c4d5e6f", "9f86d081884c7d65" * 4
        header, footer = ("-----" + word + " PRIVATE KEY-----" for word in ("BEGIN", "END"))
        for text in (f"{header}\nsha256 {sha}\nrest", f"{header} {sha} {footer} rest", f"{header} /srv/data/projects/workshop/plugins/workshop/tests/keys {footer}", f"token_id: {uuid}", f"token: {uuid}", f'token_hash = "{sha}"', f'"secret-id": "{VALUE}"'):
            with self.subTest(text=text):
                self.assertEqual(hide_tokens.hide(text), text)

    def test_a_key_takes_no_more_with_it_than_its_footer_or_a_set_length(self):
        rest = "plain words\n" * 5000
        self.assertEqual(hide_tokens.hide(SECRETS["private key"] + rest), "<hidden secret>" + rest)
        cut = hide_tokens.hide(SECRETS["cut private key"] + "\n" + rest)
        self.assertNotIn(BODY[:64], cut)
        self.assertGreater(len(cut), len(rest) - hide_tokens.LONGEST_KEY)


class Doctor(unittest.TestCase):
    def test_it_warns_and_passes_where_another_hook_can_rewrite_the_output(self):
        home, checkout = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        (checkout / ".claude").mkdir()
        mine = {"hooks": [{"type": "command", "command": "mine S3CRET"}]}

        def look(yours, repos):
            (home / "settings.json").write_text(json.dumps(yours))
            (checkout / ".claude" / "settings.json").write_text(json.dumps(repos))
            with mock.patch.dict("os.environ", {"CLAUDE_CONFIG_DIR": str(home)}):
                found = hide_tokens.doctor({"repos": {"r": {"path": str(checkout)}}})
            self.assertTrue(all(one.ok for one in found))
            return "".join(one.note for one in found)

        bare = {"hooks": [{"type": "command", "command": "workshop hide-tokens"}]}
        for quiet in ({}, [], {"hooks": 3}, {"hooks": {"PostToolUse": 3, "Stop": [mine]}}, {"hooks": agent_settings()["hooks"]}, {"hooks": {"PostToolUse": [bare]}}):
            self.assertEqual(look(quiet, quiet), "")
        note = look({"hooks": {"PostToolUse": [mine]}}, {"hooks": {"PostToolUse": [{"hooks": [{"type": "http", "url": "x"}]}]}})
        for said in ("warning: ", str(home / "settings.json"), str(checkout / ".claude" / "settings.json"), "updatedToolOutput"):
            self.assertIn(said, note)
        self.assertNotIn("S3CRET", note)


class SaysSo(unittest.TestCase):
    def test_a_failed_call_that_printed_a_token_fails_the_hook_without_repeating_it(self):
        code, out, err = hook({"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "error": f"Exit code 1\n{SECRETS['GitHub']}"})
        self.assertEqual((code, out, err.strip()), (1, "", hide_tokens.FAILED_CALL))
        self.assertEqual(hook({"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "error": "Exit code 1"}), (0, "", ""))

    def test_a_broken_hook_exits_1_and_never_quotes_its_input(self):
        for said in (SECRETS["GitHub"], f'["{SECRETS["GitHub"]}"]'):
            code, out, err = hook(said)
            self.assertEqual((code, out), (1, ""))
            self.assertNotIn(SECRETS["GitHub"], err)

    def test_the_run_logs_each_one_once_and_notifies(self):
        engine = mock.Mock()
        engine.store = Store(Path(tempfile.mkdtemp()))
        run = mock.Mock(repo="r", key="5", worktree=tempfile.mkdtemp())
        notes = [
            BROKE, BROKE,
            BROKE | {"hookEvent": "PostToolUseFailure", "stderr": f"Failed with non-blocking status code: {hide_tokens.FAILED_CALL}"},
            {"type": "hook_cancelled", "hookEvent": "PostToolUse"},
            BROKE | {"command": "mine"}, {"type": "hook_cancelled", "hookEvent": "Stop"}, {"type": "hook_success", "command": hide_tokens.HOOK},
        ]
        log = transcripts(Path(run.worktree)) / "s" / "subagents" / "a.jsonl"
        log.parent.mkdir(parents=True)
        log.write_text("".join(json.dumps({"attachment": note}) + "\n" for note in notes) + '{"attachment": {"type": "hook_')

        def look():
            with mock.patch.object(engine.store, "all", return_value=[run]):
                if found := hide_tokens.consult(engine, {}):
                    hide_tokens.settle(engine, json.loads(json.dumps(found)))  # keep the trip through JSON: docs/reference/operator.md, "Saved looks"

        look()
        look()
        logged = engine.store.history()
        self.assertEqual([(e["type"], e["repo"], e["key"], e["why"]) for e in logged], [("output_unhidden", "r", "5", why) for why in ("broke", "failed call", "stopped")])
        engine.tools.notify.assert_called_once()
        with log.open("a") as out:
            out.write('cancelled", "hookEvent": "PostToolUse"}}\n')
        look()
        self.assertEqual(len(engine.store.history()), 4)
        with log.open("a") as out:
            out.writelines(json.dumps({"attachment": note | {"command": "workshop hide-tokens"}}) + "\n" for note in notes[1:3])
        look()
        self.assertEqual([e["why"] for e in engine.store.history()[4:]], ["broke", "failed call"])
        self.assertEqual(engine.tools.notify.call_count, 3)


class Settings(unittest.TestCase):
    def held(self, settings):
        return [settings["hooks"][event][-1]["hooks"][0]["command"] for event in ("PostToolUse", "PostToolUseFailure")]

    def test_every_agent_holds_the_hook_for_every_tool_and_a_resume_too(self):
        work = repo()
        flag, *_ = started(Tools(), work, False, before=json.dumps({"hooks": {"PostToolUse": [{"hooks": [{"type": "command", "command": "mine"}]}]}}))
        local = json.loads((work / ".claude" / "settings.local.json").read_text())
        for settings in (agent_settings(), json.loads(flag.read_text()), local):
            self.assertEqual(self.held(settings), ["~/.local/bin/workshop hide-tokens"] * 2)
            self.assertNotIn("matcher", settings["hooks"]["PostToolUse"][-1])
        self.assertEqual(local["hooks"]["PostToolUse"][0]["hooks"][0]["command"], "mine")

    def test_a_single_call_holds_it_with_a_connector_too(self):
        for tool in ("Read", "mcp__jira__get"):
            with reading() as (_, found):
                Tools().claude("hi", "haiku", [tool])
            self.assertEqual(self.held(found[-1]), ["~/.local/bin/workshop hide-tokens"] * 2)

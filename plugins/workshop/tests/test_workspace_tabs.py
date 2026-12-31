import isolation  # noqa: F401

import contextlib
import io
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from workshop.__main__ import main
from workshop.shell import ToolError
from workshop.tools import Tools, handover

THREE = ["Dashboard", "Principal", "CLI"]


class Herdr:
    """Keeps the tabs of each workspace in order, and answers the calls of the CLI and of the socket."""

    def __init__(self):
        self.spaces, self.tabs, self.made = [], {}, 0
        self.principals, self.notices, self.closed, self.refuses = [], [], [], set()

    def space(self, label):
        self.made += 1
        self.spaces.append({"workspace_id": f"w{self.made}", "label": label, "active_tab_id": ""})
        self.tabs[f"w{self.made}"] = []
        return f"w{self.made}"

    def tab(self, space, label, focus=False):
        self.made += 1
        tab = {"tab_id": f"{space}:t{self.made}", "pane_id": f"{space}:p{self.made}", "label": label, "running": ["zsh"]}
        self.tabs[space].append(tab)
        one = next(s for s in self.spaces if s["workspace_id"] == space)
        if focus or not one["active_tab_id"]:
            one["active_tab_id"] = tab["tab_id"]
        return tab

    def board(self):
        return next(s for s in self.spaces if s["label"] == "workshop")

    def labels(self):
        return [tab["label"] for tab in self.tabs[self.board()["workspace_id"]]]

    def front(self):
        return self.find("tab_id", self.board()["active_tab_id"])[1]["label"]

    def find(self, key, value):
        return next((space, tab) for space, tabs in self.tabs.items() for tab in tabs if tab[key] == value)

    def call(self, *argv, **kwargs):
        flags = dict(zip(argv, argv[1:]))
        match argv[1:3]:
            case ("workspace", "list"):
                return {"result": {"workspaces": [dict(one) for one in self.spaces]}}
            case ("workspace", "create"):
                space = self.space(flags["--label"])
                tab = self.tab(space, "1")
                return {"result": {"workspace": {"workspace_id": space}, "tab": tab, "root_pane": tab}}
            case ("tab", "list") | ("pane", "list"):
                tabs = [dict(tab) for tab in self.tabs[flags["--workspace"]]]
                return {"result": {"tabs": tabs, "panes": tabs}}
            case ("tab", "create"):
                return {"result": {"root_pane": self.tab(flags["--workspace"], flags["--label"], "--focus" in argv)}}
            case ("tab", "rename"):
                self.find("tab_id", argv[3])[1]["label"] = argv[4]
            case ("tab", "focus"):
                space, _ = self.find("tab_id", argv[3])
                next(s for s in self.spaces if s["workspace_id"] == space)["active_tab_id"] = argv[3]
            case ("tab", "close"):
                self.closed.append(self.labels())
                space, tab = self.find("tab_id", argv[3])
                self.tabs[space].remove(tab)
            case ("pane", "process-info"):
                return {"result": {"process_info": {"foreground_processes": [{"argv": self.find("pane_id", flags["--pane"])[1]["running"]}]}}}
            case ("pane", "run"):
                self.principals += [argv[4]] if argv[4].startswith("claude ") else []
                self.find("pane_id", argv[3])[1]["running"] = argv[4].removeprefix("exec ").split()
            case ("notification", "show"):
                self.notices.append(argv)
                return mock.Mock(stdout="")
            case ("workspace", "focus"):
                pass
            case _:
                raise AssertionError(argv)
        return ""

    def answer(self, request):
        method, params = request["method"], request["params"]
        if method in self.refuses:
            return {"error": {"code": "refused"}}
        if method == "tab.list":
            return {"result": {"tabs": self.tabs[params["workspace_id"]]}}
        if method == "tab.move":
            space, tab = self.find("tab_id", params["tab_id"])
            self.tabs[space].remove(tab)
            self.tabs[space].insert(params["insert_index"], tab)
        return {"result": {}}

    def socket(self, *args):
        server = mock.MagicMock()
        inside = server.__enter__.return_value
        inside.makefile.return_value.__enter__.return_value.readline.side_effect = lambda: json.dumps(self.answer(json.loads(inside.sendall.call_args.args[0]))).encode() + b"\n"
        return server


class WorkspaceTabs(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        (self.home / "config.toml").write_text('[principal]\nname = "Boss"\nremote_control = true\n[repos]\n', encoding="utf-8")
        self.enterContext(mock.patch.dict("os.environ", {"HOME": folder.name, "XDG_STATE_HOME": folder.name, "WORKSHOP_CONFIG": str(self.home / "config.toml")}))
        self.herdr = Herdr()
        for name, stand_in in (("run", "call"), ("run_json", "call"), ("socket.socket", "socket"), ("herdr_run", "call")):
            self.enterContext(mock.patch(f"workshop.tools.{name}", side_effect=lambda *a, stand_in=stand_in, **k: getattr(self.herdr, stand_in)(*(a[0] if isinstance(a[0], list) else a), **k)))

    def workshop(self, *argv):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            code = main(list(argv))
        return code, errors.getvalue()

    def ok(self, *argv):
        self.assertEqual(self.workshop(*argv), (0, ""))

    def handover(self):
        handover().parent.mkdir(parents=True, exist_ok=True)
        handover().write_text("Carry on.", encoding="utf-8")

    def board_space(self, *labels):
        space = self.herdr.space("workshop")
        return [self.herdr.tab(space, label) for label in labels]

    def test_a_new_workspace_has_the_three_with_the_board_in_front(self):
        self.ok("open-board")
        self.assertEqual((self.herdr.labels(), self.herdr.front(), len(self.herdr.principals)), (THREE, "Dashboard", 1))

    def test_only_what_is_missing_is_made(self):
        self.board_space("mine", "CLI")
        self.ok("open-board")
        self.assertEqual(self.herdr.labels(), [*THREE, "mine"])

    def test_a_board_brought_back_is_first(self):
        self.board_space("Principal", "CLI")
        self.ok("open-board")
        self.assertEqual(self.herdr.labels(), THREE)

    def test_lead_puts_the_principal_second_and_in_front(self):
        self.board_space("CLI", "Dashboard")
        self.ok("lead")
        self.assertEqual((self.herdr.labels(), self.herdr.front()), (THREE, "Principal"))

    def test_a_fresh_principal_is_in_place_before_the_old_tab_closes(self):
        self.handover()
        self.board_space("Principal", "CLI", "Dashboard")
        self.ok("lead", "--fresh", "--now")
        self.assertEqual((self.herdr.closed, self.herdr.labels(), self.herdr.front()), ([[*THREE, "Principal"]], THREE, "Principal"))

    def test_a_second_press_keeps_your_tab_in_front(self):
        self.ok("open-board")
        self.herdr.tab(self.herdr.board()["workspace_id"], "mine", focus=True)
        self.ok("open-board")
        self.assertEqual((self.herdr.labels(), self.herdr.front(), len(self.herdr.principals)), ([*THREE, "mine"], "mine", 1))

    def test_a_shell_tab_that_exists_gets_nothing_typed_in_it(self):
        *_, shell = self.board_space("Dashboard", "CLI")
        self.ok("open-board")
        self.ok("lead")
        self.assertEqual((self.herdr.labels(), shell["running"]), (THREE, ["zsh"]))

    def test_your_tabs_and_lead_tabs_stay_after_the_three(self):
        self.board_space("mine", "Lead x", "CLI", "Principal", "Dashboard")
        self.ok("open-board")
        self.assertEqual(self.herdr.labels(), [*THREE, "mine", "Lead x"])

    def test_no_other_opener_starts_a_principal(self):
        tools = Tools()
        tools.open_board()  # what the ready popup calls
        self.herdr.board()["focused"] = True
        tools.back_to_board(f"{self.herdr.board()['workspace_id']}:p1")
        tools.open_workstream_lead(self.home / "lead", "brief", None, None, "Lead x")
        self.assertEqual(self.herdr.labels(), ["Dashboard", "Lead x"])

    def test_a_refused_move_still_opens_the_tabs(self):
        for refused in ("tab.move", "tab.list"):
            with self.subTest(refused=refused):
                self.herdr = Herdr()
                self.herdr.refuses = {refused}
                self.board_space("mine")
                self.ok("open-board")
                self.assertEqual(sorted(self.herdr.labels()), sorted([*THREE, "mine"]))

    def test_a_principal_that_cannot_start_leaves_the_rest_and_says_why(self):
        with mock.patch.object(Tools, "open_principal", side_effect=ToolError("no token")):
            code, errors = self.workshop("open-board")
        self.assertEqual((code, self.herdr.labels(), self.herdr.front()), (1, ["Dashboard", "CLI"], "Dashboard"))
        self.assertIn("no token", errors)
        self.assertIn("no token", " ".join(self.herdr.notices[0]))

    def test_open_board_starts_the_principal_as_lead_would(self):
        started = []
        for command in ("open-board", "lead"):
            self.herdr = Herdr()
            (self.home / "workshop" / "principal" / "handover-read").unlink(missing_ok=True)
            self.handover()
            self.ok(command)
            started.append(self.herdr.principals)
        self.assertEqual(*started)
        self.assertIn("--name Boss --remote-control", started[0][0])

    def scattered(self, seed, commands):
        random_ = random.Random(seed)
        for case in range(150):
            self.herdr = Herdr()
            labels = random_.sample([*THREE, "mine", "Lead x"], random_.randint(0, 5))
            if labels or random_.random() < 0.5:
                self.board_space(*labels)
            run = random_.choices(["open-board", "lead"], k=commands)
            with self.subTest(case=case, labels=labels, run=run):
                yield run

    def test_either_command_leaves_the_three_first_and_in_order(self):
        for run in self.scattered(1639, 3):
            for command in run:
                self.ok(command)
                there = [label for label in THREE if label in self.herdr.labels()]
                self.assertEqual(self.herdr.labels()[: len(there)], there)

    def test_a_command_run_twice_leaves_what_it_left_once(self):
        for (command,) in self.scattered(1784, 1):
            self.ok(command)
            once = self.herdr.labels()
            self.ok(command)
            self.assertEqual(self.herdr.labels(), once)
            self.assertEqual({once.count(label) for label in THREE} - {0, 1}, set())


if __name__ == "__main__":
    unittest.main()

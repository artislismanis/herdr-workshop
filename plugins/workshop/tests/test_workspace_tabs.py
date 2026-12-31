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
from workshop.tools import Tools

THREE = ["Dashboard", "Principal", "CLI"]


class Herdr:
    """Keeps the tabs of each workspace in order, and answers the calls of the CLI and of the socket."""

    def __init__(self):
        self.spaces, self.tabs, self.made = [], {}, 0
        self.typed, self.notices = [], []
        self.refuses = set()

    def space(self, label):
        self.made += 1
        self.spaces.append({"workspace_id": f"w{self.made}", "label": label, "active_tab_id": ""})
        self.tabs[f"w{self.made}"] = []
        return self.spaces[-1]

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
        return next(t["label"] for t in self.tabs[self.board()["workspace_id"]] if t["tab_id"] == self.board()["active_tab_id"])

    def find(self, key, value):
        return next((space, tab) for space, tabs in self.tabs.items() for tab in tabs if tab[key] == value)

    def run_json(self, *argv):
        flags = dict(zip(argv, argv[1:]))
        match argv[1:3]:
            case ("workspace", "list"):
                return {"result": {"workspaces": [dict(one) for one in self.spaces]}}
            case ("workspace", "create"):
                space = self.space(flags["--label"])["workspace_id"]
                tab = self.tab(space, "1", focus=True)
                return {"result": {"workspace": {"workspace_id": space}, "tab": tab, "root_pane": tab}}
            case ("tab", "list"):
                return {"result": {"tabs": [dict(tab) for tab in self.tabs[flags["--workspace"]]]}}
            case ("tab", "create"):
                return {"result": {"root_pane": self.tab(flags["--workspace"], flags["--label"], "--focus" in argv)}}
            case ("pane", "list"):
                return {"result": {"panes": [dict(tab) for tab in self.tabs[flags["--workspace"]]]}}
            case ("pane", "process-info"):
                return {"result": {"process_info": {"foreground_processes": [{"argv": self.find("pane_id", flags["--pane"])[1]["running"]}]}}}
        raise AssertionError(argv)

    def run(self, *argv, **kwargs):
        match argv[1:3]:
            case ("tab", "create"):
                self.run_json(*argv)
            case ("tab", "rename"):
                self.find("tab_id", argv[3])[1]["label"] = argv[4]
            case ("tab", "focus"):
                space, _ = self.find("tab_id", argv[3])
                next(s for s in self.spaces if s["workspace_id"] == space)["active_tab_id"] = argv[3]
            case ("tab", "close"):
                space, tab = self.find("tab_id", argv[3])
                self.tabs[space].remove(tab)
            case ("pane", "run"):
                self.typed.append(argv[4])
                self.find("pane_id", argv[3])[1]["running"] = argv[4].removeprefix("exec ").split()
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

    def notify(self, argv, **kwargs):
        self.notices.append(argv)
        return mock.Mock(stdout="")

    def principals(self):
        return [line for line in self.typed if line.startswith("claude ")]


class Case(unittest.TestCase):
    CONFIG = "[repos]\n"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        (self.home / "config.toml").write_text(self.CONFIG, encoding="utf-8")
        self.enterContext(mock.patch.dict("os.environ", {"HOME": folder.name, "XDG_STATE_HOME": folder.name, "WORKSHOP_CONFIG": str(self.home / "config.toml")}))
        self.fresh_herdr()
        self.enterContext(mock.patch("workshop.tools.run", side_effect=lambda *a, **k: self.herdr.run(*a, **k)))
        self.enterContext(mock.patch("workshop.tools.run_json", side_effect=lambda *a, **k: self.herdr.run_json(*a)))
        self.enterContext(mock.patch("workshop.tools.socket.socket", side_effect=lambda *a: self.herdr.socket()))
        self.enterContext(mock.patch("workshop.tools.herdr_run", side_effect=lambda *a, **k: self.herdr.notify(*a, **k)))

    def fresh_herdr(self):
        self.herdr = Herdr()

    def workshop(self, *argv):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors), contextlib.redirect_stdout(io.StringIO()):
            code = main(list(argv))
        return code, errors.getvalue()

    def ok(self, *argv):
        self.assertEqual(self.workshop(*argv), (0, ""))

    def handover(self):
        from workshop.tools import handover

        handover().parent.mkdir(parents=True, exist_ok=True)
        handover().write_text("Carry on.", encoding="utf-8")

    def board_space(self, *labels):
        space = self.herdr.space("workshop")["workspace_id"]
        return [self.herdr.tab(space, label) for label in labels]


class WorkspaceTabs(Case):
    def test_a_new_workspace_has_the_three_with_the_board_in_front(self):
        self.ok("open-board")
        self.assertEqual((self.herdr.labels(), self.herdr.front(), len(self.herdr.principals())), (THREE, "Dashboard", 1))

    def test_only_what_is_missing_is_made(self):
        self.board_space("mine", "CLI")
        self.ok("open-board")
        self.assertEqual(self.herdr.labels(), [*THREE, "mine"])

    def test_a_board_brought_back_is_first(self):
        self.board_space("Principal", "CLI")
        self.ok("open-board")
        self.assertEqual(self.herdr.labels(), THREE)

    def test_lead_puts_the_principal_second_and_in_front(self):
        for argv, start in ((["lead"], ["CLI", "Dashboard"]), (["lead", "--fresh", "--now"], ["Principal", "CLI", "Dashboard"])):
            with self.subTest(argv=argv):
                self.fresh_herdr()
                self.handover()
                self.board_space(*start)
                self.ok(*argv)
                self.assertEqual((self.herdr.labels(), self.herdr.front()), (THREE, "Principal"))

    def test_the_old_principal_tab_closes_after_the_new_one_is_in_place(self):
        self.handover()
        self.board_space("Dashboard", "Principal", "CLI")
        seen = []
        run = self.herdr.run
        self.herdr.run = lambda *a, **k: seen.append(self.herdr.labels()) if a[1:3] == ("tab", "close") else run(*a, **k)
        self.ok("lead", "--fresh", "--now")
        self.assertEqual(seen, [[*THREE, "Principal"]])

    def test_a_second_press_keeps_your_tab_in_front(self):
        self.ok("open-board")
        space = self.herdr.board()["workspace_id"]
        self.herdr.tab(space, "mine", focus=True)
        self.ok("open-board")
        self.assertEqual((self.herdr.labels(), self.herdr.front(), len(self.herdr.principals())), ([*THREE, "mine"], "mine", 1))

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
                self.fresh_herdr()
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


class PrincipalSettings(Case):
    CONFIG = '[principal]\nname = "Boss"\nremote_control = true\n[repos]\n'

    def test_open_board_starts_it_as_lead_would(self):
        self.handover()
        self.ok("open-board")
        by_board = self.herdr.principals()
        self.fresh_herdr()
        (self.home / "workshop" / "principal" / "handover-read").unlink(missing_ok=True)
        self.handover()
        self.ok("lead")
        self.assertEqual(by_board, self.herdr.principals())
        self.assertIn("--name Boss --remote-control", by_board[0])


class Rules(Case):
    """Over many workspaces and commands, from a fixed seed."""

    def scattered(self, random_):
        self.fresh_herdr()
        labels = [label for label in [*THREE, "mine", "Lead x", "other"] if random_.random() < 0.5]
        random_.shuffle(labels)
        if random_.random() < 0.8:
            self.board_space(*labels)

    def test_either_command_leaves_the_three_first_and_in_order(self):
        random_ = random.Random(1639)
        for case in range(150):
            self.scattered(random_)
            commands = [random_.choice(["open-board", "lead"]) for _ in range(random_.randint(1, 3))]
            with self.subTest(case=case, commands=commands):
                for command in commands:
                    self.ok(command)
                    labels = self.herdr.labels()
                    there = [label for label in THREE if label in labels]
                    self.assertEqual(labels[: len(there)], there)

    def test_a_command_run_twice_leaves_what_it_left_once(self):
        random_ = random.Random(1784)
        for case in range(150):
            self.scattered(random_)
            command = random_.choice(["open-board", "lead"])
            with self.subTest(case=case, command=command):
                self.ok(command)
                once = self.herdr.labels()
                self.ok(command)
                self.assertEqual(self.herdr.labels(), once)
                self.assertEqual([once.count(label) <= 1 for label in THREE], [True] * 3)


if __name__ == "__main__":
    unittest.main()

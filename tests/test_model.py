import unittest

from packlink_check.model import (
    DIRECTORY,
    FILE,
    MAX_HOPS,
    MAX_PARTS,
    MAX_PATH,
    InputError,
    Tree,
    link,
    relative_name,
    resolve,
)


class TreeTests(unittest.TestCase):
    def test_collapses_redundant_separators_and_dots(self):
        self.assertEqual(relative_name("./a/./b//c"), "a/b/c")
        self.assertEqual(relative_name(".", allow_root=True), "")
        self.assertEqual(relative_name("./.hidden/文件"), ".hidden/文件")

    def test_ambiguous_names_rejected(self):
        for value in (
            "",
            ".",
            "./",
            "..",
            "/etc/passwd",
            "dir/../target",
            "a\x00b",
            "C:foo",
            "./D:/",
            r"\\remote\folder",
            r"sub\file",
            "/" * 12,
            "a" * (MAX_PATH + 1),
            "/".join(["a"] * (MAX_PARTS + 1)),
        ):
            with self.subTest(value=value), self.assertRaises(InputError):
                relative_name(value)

    def test_conflicting_entries_in_any_order(self):
        for entries in (
            [("x", FILE), ("x", FILE)],
            [("x", link(".")), ("x/child", FILE)],
            [("x/child", FILE), ("x", link("other"))],
            [("x", FILE), ("x/y/z", FILE)],
            [("x/", FILE)],
        ):
            tree = Tree(10)
            with self.subTest(entries=entries), self.assertRaises(InputError):
                for name, node in entries:
                    tree.add(name, node)

    def test_directories_can_follow_contents(self):
        tree = Tree(3)
        tree.add("a/b/f", FILE)
        tree.add(".", DIRECTORY)
        tree.add("a", DIRECTORY)
        tree.add("a/b", DIRECTORY)
        self.assertEqual(len(tree.entries), 4)
        with self.assertRaises(InputError):
            tree.add("g", FILE)
        self.assertIs(tree.subtree("."), tree)
        self.assertEqual(tree.subtree("a").entries["b/f"], FILE)
        with self.assertRaises(InputError):
            tree.subtree("a/b/f")

    def test_link_metadata_limits(self):
        for value in ("", "hi\x00", "x" * (MAX_PATH + 1), "a/" * MAX_PARTS):
            with self.subTest(value=value), self.assertRaises(InputError):
                link(value)


class ResolveTests(unittest.TestCase):
    def setUp(self):
        self.tree = Tree(500)
        self.tree.add("store/real/bin.js", FILE)
        self.tree.add("node_modules/alias", link("../store/real"))
        self.tree.add("bin", link("node_modules/alias/bin.js"))
        self.tree.add("here", link("."))

    def test_multi_hop_and_directory_links(self):
        self.tree.add("store/real/up", link("../.."))
        for path in (
            "bin",
            "node_modules/alias",
            "node_modules/alias/bin.js",
            "here/here/bin",
            "store/real/up/bin",
            "here",
        ):
            with self.subTest(path=path):
                self.assertIsNone(resolve(self.tree, path))

    def test_uses_physical_dotdot_after_link(self):
        self.tree.add("store/expected", FILE)
        self.tree.add("good", link("node_modules/alias/../expected"))
        self.tree.add("bad", link("node_modules/alias/../alias/bin.js"))
        self.assertIsNone(resolve(self.tree, "good"))
        failure = resolve(self.tree, "bad")
        self.assertEqual(failure.code, "missing")
        self.assertEqual(failure.at, "store/alias")
        self.assertEqual([s.path for s in failure.chain], ["bad", "node_modules/alias"])

    def test_no_lexical_shortcuts(self):
        for value in ("bin/..", "bin/.", "bin/", "bin//x", "store/real/bin.js/foo"):
            tree = Tree(10)
            tree.add("store/real/bin.js", FILE)
            tree.add("bin", link("store/real/bin.js"))
            tree.add("bad", link(value))
            with self.subTest(value=value):
                self.assertEqual(resolve(tree, "bad").code, "not-directory")
        self.tree.add("absent", link("does-not-exist/../bin"))
        self.assertEqual(resolve(self.tree, "absent").code, "missing")

    def test_escaping_root_even_if_path_could_reenter(self):
        self.tree.add("node_modules/dependency", link("../../artifact/store"))
        self.tree.add("downstream", link("node_modules/dependency/real/bin.js"))
        issue = resolve(self.tree, "downstream")
        self.assertEqual(issue.code, "outside")
        self.assertEqual(issue.at, "node_modules/dependency")
        self.assertEqual(len(issue.chain), 2)

    def test_absolute_paths_redacted(self):
        targets = [
            "/private/secret",
            r"C:\private\secret",
            "C:secret",
            r"\\host\secret",
            r"\secret",
        ]
        for index, target in enumerate(targets):
            name = str(index)
            self.tree.add(name, link(target))
            with self.subTest(target=target):
                issue = resolve(self.tree, name)
                self.assertEqual(issue.code, "absolute")
                self.assertNotIn("secret", repr(issue))

    def test_dotdot_after_inner_link_blames_outer_target(self):
        self.tree.add("bad", link("here/../escape"))
        issue = resolve(self.tree, "bad")
        self.assertEqual((issue.code, issue.at), ("outside", "bad"))

    def test_ambiguous_archive_separators(self):
        self.tree.add("bad", link(r"store\real"))
        self.assertEqual(resolve(self.tree, "bad").code, "backslash")

    def test_cycle_and_growing_cycle(self):
        self.tree.add("a", link("b"))
        self.tree.add("b", link("a/bin"))
        self.tree.add("self", link("self"))
        self.tree.add("grow", link("grow/more"))
        for name in ("a", "b", "self", "grow"):
            with self.subTest(name=name):
                self.assertEqual(resolve(self.tree, name).code, "cycle")

    def test_hop_limit(self):
        self.tree.add("x0", FILE)
        for i in range(1, MAX_HOPS + 2):
            self.tree.add(f"x{i}", link(f"x{i - 1}"))
        self.assertIsNone(resolve(self.tree, f"x{MAX_HOPS}"))
        self.assertEqual(resolve(self.tree, f"x{MAX_HOPS + 1}").code, "hop-limit")

    def test_spelling_hint_only_if_unambiguous(self):
        issue = resolve(self.tree, "Store/real/bin.js")
        self.assertEqual(issue.code, "case-mismatch")
        self.assertEqual(issue.suggestion, "store")
        self.tree.add("STORE", DIRECTORY)
        self.assertEqual(resolve(self.tree, "Store").code, "missing")

    def test_subtree_changes_relocation_boundary(self):
        self.assertIsNone(resolve(self.tree, "node_modules/alias"))
        self.assertEqual(resolve(self.tree.subtree("node_modules"), "alias").code, "outside")
        with self.assertRaises(InputError):
            self.tree.subtree("node_modules/alias")

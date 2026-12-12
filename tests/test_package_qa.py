"""Adversarial handoff checks using independent ZIP fixtures and synthetic Git pairs."""
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from studio import capsule, example, workflow
from studio.errors import StudioError


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture(*paths, change=None, raw_change=None, payload=b"demo", compressed=False):
    """Serialize a fresh package with valid CRCs, even for inconsistent claims."""
    items = [dict(path=p, kind="ignored", size=len(payload), sha256=sha(payload),
                  executable=False) for p in paths]
    manifest = dict(format="agent-handoff/1", head="a" * 40, tree="b" * 40, items=items)
    if change:
        change(manifest)
    raw = (json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
           + "\n").encode()
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        members = [("manifest.json", raw_change(raw) if raw_change else raw)]
        members.extend(("payload/" + path, payload) for path in paths)
        for name, data in members:
            member = ZipInfo(name)
            member.create_system = 3
            member.external_attr = (stat.S_IFREG | 0o600) << 16
            if compressed:
                member.compress_type = ZIP_DEFLATED
            archive.writestr(member, data)
    return stream.getvalue()


class PackageProfileTests(unittest.TestCase):
    def reject(self, data):
        with self.assertRaises(StudioError):
            capsule.read(io.BytesIO(data), len(data))

    def test_member_headers_and_end_record(self):
        data = fixture("dist/app")
        manifest, digest = capsule.read(io.BytesIO(data), len(data))
        self.assertEqual(digest, sha(data))
        self.assertEqual(manifest["items"][0]["path"], "dist/app")
        central = data.index(b"PK\x01\x02")
        for field, offset in {
            "local extraction version": 4, "local flags": 6, "local time": 10,
            "local CRC": 14, "local length": 22, "local filename": 30,
            "central date": central + 14, "member disk": central + 34,
            "member mode": central + 40, "header offset": central + 42,
            "record count": -12, "directory length": -10, "payload bytes": central - 1,
        }.items():
            with self.subTest(field=field):
                damaged = bytearray(data)
                damaged[offset] ^= 1
                self.reject(damaged)
        for case in (data[:-1], b"stub" + data, data + b"trailer",
                     fixture("dist/app", compressed=True)):
            self.reject(case)
        # Duplicate both filename records without changing any payload or CRC.
        pair = fixture("dist/a", "dist/b")
        self.reject(pair.replace(b"payload/dist/b", b"payload/dist/a"))

    def test_reject_even_when_crcs_are_correct(self):
        for updates in ({"executable": 1}, {"kind": "tracked"}, {"path": "dist/other"},
                        {"size": 5}, {"sha256": "0" * 64}, {"command": "untrusted"}):
            with self.subTest(updates=updates):
                self.reject(fixture("dist/app", change=lambda m: m["items"][0].update(updates)))
        self.reject(fixture("dist/app", change=lambda m: m.update(head="0" * 40)))
        self.reject(fixture("dist/app", change=lambda m: m.update(tree="b" * 64)))
        self.reject(fixture("dist/app", change=lambda m: m["items"].append(m["items"][0])))
        self.reject(fixture("dist/app", raw_change=lambda raw: b'{"head":"duplicate",' + raw[1:]))
        self.reject(fixture("dist/app", payload=b"EXAMPLE_API_KEY=synthetic"))

    def test_portable_name_conflicts_and_unsafe_imports(self):
        for names in (("DIST/App", "dist/app"), ("dist/cafe\u0301", "dist/café"),
                      ("dist/app", "dist/app/file"), ("A/file", "a"), ("z", "a"),
                      ("../outside",), ("dist/.env",), ("dist/AGENTS.md",)):
            with self.subTest(names=names):
                self.reject(fixture(*names))


@unittest.skipUnless(sys.platform in ("darwin", "linux"), "POSIX worktree support")
class PackageWorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        pair = example.create(self.base / "practice")
        self.source, self.receiver = Path(pair["source"]), Path(pair["receiver"])
        self.out = Path(pair["out"])
        self.studio = workflow.Studio()

    def preview(self, names, compare=True):
        scan = self.studio.scan(self.source, self.receiver if compare else "")
        return self.studio.preview(scan["scan_id"], names)

    def test_selected_only_deterministic_non_executable_and_pinned(self):
        name = "dist/工具 1"
        data = b"synthetic artifact"
        (self.source / name).write_bytes(data)
        (self.source / name).chmod(0o700)
        (self.source / "dist/extra").write_bytes(b"EXAMPLE_API_KEY=synthetic")
        selection = [name, "checks/render.txt"]
        with patch.object(workflow, "measure", wraps=workflow.measure) as measured:
            preview = self.preview(selection, compare=False)
            self.assertEqual([c.args[1] for c in measured.call_args_list], sorted(selection))
        self.assertEqual(preview["counts"], {"unchecked": 2})
        self.assertEqual(preview["verdict"], "INCOMPLETE")
        # The final exclusion summary must still account for new, unreviewed files.
        (self.source / "late.txt").write_bytes(b"unreviewed")
        result = self.studio.pack(preview["preview_id"], self.out)
        archive = Path(result["package"])
        raw = archive.read_bytes()
        self.assertEqual(result["digest"], sha(raw))
        sender = json.loads(Path(result["report"]).read_bytes())
        self.assertEqual(sender["excluded_counts"]["not_selected"], 4)
        self.assertNotIn("late.txt", json.dumps(sender))
        with ZipFile(archive) as z:
            self.assertEqual(z.namelist(), ["manifest.json", "payload/checks/render.txt",
                                            "payload/" + name])
            self.assertEqual(z.read("payload/" + name), data)
            self.assertEqual(z.getinfo("payload/" + name).external_attr >> 16,
                             stat.S_IFREG | 0o600)
            item = json.loads(z.read("manifest.json"))["items"][1]
            self.assertTrue(item["executable"])
            self.assertEqual(item["sha256"], sha(data))
        self.assertNotIn(str(self.source).encode(), raw)
        with self.assertRaises(StudioError):
            self.studio.pack(preview["preview_id"], self.base / "reuse")
        other = self.preview(selection[::-1], compare=False)
        repeat = self.studio.pack(other["preview_id"], self.base / "repeat")
        self.assertEqual(Path(repeat["package"]).read_bytes(), raw)
        with patch.object(workflow.repo, "inspect_repo", side_effect=AssertionError("early scan")):
            for bad_pin in ("broken", "0" * 64):
                with self.assertRaises(StudioError):
                    workflow.verify(archive, self.receiver, bad_pin, self.base / "failed")
        self.assertFalse((self.base / "failed").exists())

    def test_stale_preview_refuses_same_size_mode_and_receiver_changes(self):
        name = "checks/render.txt"
        source, receiver = self.source / name, self.receiver / name
        for mutation in ("source bytes", "source mode", "receiver bytes"):
            with self.subTest(mutation=mutation):
                review = self.preview([name])
                if mutation == "source mode":
                    source.chmod(source.stat().st_mode ^ stat.S_IXUSR)
                else:
                    path = source if mutation == "source bytes" else receiver
                    path.write_bytes(b"x" * path.stat().st_size)
                with self.assertRaises(StudioError):
                    self.studio.pack(review["preview_id"], self.out)
                self.assertFalse(self.out.exists())

    def test_independent_verification_checks_mode_bytes_and_commit(self):
        name = "dist/model.txt"
        source, receiver = self.source / name, self.receiver / name
        source.chmod(0o700)
        source_data = source.read_bytes()
        preview = self.preview([name])
        self.assertEqual(preview["items"][0]["reason"], "bytes")
        result = self.studio.pack(preview["preview_id"], self.out)
        package = Path(result["package"])
        self.source.rename(self.base / "offline")
        receiver.write_bytes(source_data)
        receiver.chmod(0o600)
        mode = workflow.verify(package, self.receiver)
        self.assertFalse(mode["pinned"])
        self.assertEqual(mode["verdict"], "DRIFT")
        self.assertEqual(mode["items"][0]["reason"], "mode")
        self.assertEqual(mode["items"][0]["receiver_sha256"], sha(source_data))
        receiver.chmod(0o700)
        proof = self.base / "proof"
        match = workflow.verify(package, self.receiver, result["digest"].upper(), proof)
        self.assertTrue(match["pinned"])
        self.assertEqual(match["verdict"], "MATCH")
        self.assertNotIn(name, match["note"])
        self.assertIn(sha(package.read_bytes()), match["note"])
        self.assertEqual(json.loads((proof / "report.json").read_bytes()),
                         {k: v for k, v in match.items() if k not in ("report", "note")})
        self.assertEqual((proof / "handoff.txt").read_text(encoding="utf-8"), match["note"])
        self.assertFalse((proof / "handoff.zip").exists())
        for folder in (proof, self.out):
            sums = (folder / "SHA256SUMS").read_text(encoding="ascii").splitlines()
            self.assertEqual(sorted(sums), sorted(sha(p.read_bytes()) + "  " + p.name
                             for p in folder.iterdir() if p.name != "SHA256SUMS"))
        subprocess.run(
            ["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
             "-c", "core.hooksPath=" + os.devnull, "commit", "--allow-empty", "-qm", "advance"],
            env={"PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1",
                 "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ALLOW_PROTOCOL": ""},
            cwd=self.receiver, check=True, stdin=subprocess.DEVNULL)
        drift = workflow.verify(package, self.receiver)
        self.assertEqual(drift["counts"], {"match": 1})
        self.assertEqual(drift["source_tree"], drift["receiver_tree"])
        self.assertNotEqual(drift["source_head"], drift["receiver_head"])
        self.assertEqual(drift["verdict"], "DRIFT")

    def test_receiver_distinguishes_missing_file_from_occupied_directory(self):
        name = "dist/viewer.html"
        preview = self.preview([name])
        self.assertEqual(preview["counts"], {"missing": 1})
        result = self.studio.pack(preview["preview_id"], self.out)
        (self.receiver / name).mkdir()
        conflict = workflow.verify(result["package"], self.receiver)
        self.assertEqual(conflict["counts"], {"blocked": 1})
        self.assertEqual(conflict["verdict"], "INCOMPLETE")
        self.assertEqual(list((self.receiver / name).iterdir()), [])

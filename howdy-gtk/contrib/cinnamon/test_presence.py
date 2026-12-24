import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class TestPresence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        with patch.dict(os.environ, HOME=temp.name, XDG_RUNTIME_DIR=temp.name):
            self.app = runpy.run_path(str(Path(__file__).with_name("mint-presence")))
        self.p = self.app["Presence"]()
        self.settings = self.app["settings"]

    def test_absence_and_return(self):
        for t in range(60):
            self.assertIsNone(self.p.step(t, False, 10+t, False))
        self.assertEqual(self.p.step(60, False, 70, False), "lock")
        self.assertIsNone(self.p.step(62, True, 0, None))
        self.assertIsNone(self.p.step(63, True, 0, True))
        self.assertEqual(self.p.step(64, True, 0, True), "wake")

    def test_reset(self):
        self.settings["absence"] = 10
        for t, seen, idle in [(0,False,9),(9,True,18),(11,False,20),(15,None,24),
                              (21,False,30),(29,False,1),(32,False,12),(55,False,35)]:
            self.assertIsNone(self.p.step(t, False, idle, seen))
        self.assertEqual(self.p.step(65, False, 45, False), "lock")

    def test_disabled(self):
        self.settings["lock"] = False
        for t in range(100):
            self.assertIsNone(self.p.step(t, False, 10+t, False))

    def test_validation(self):
        for key, value in (("absence",0),("interval",11),("idle",True),("auth",1)):
            with self.assertRaises(ValueError):
                self.app["validate"](dict(self.settings, **{key:value}))

    def test_save(self):
        self.app["config"].parent.mkdir()
        self.settings["absence"] = 90
        self.app["write"](self.settings)
        self.assertEqual(self.app["read"]()["absence"],90)

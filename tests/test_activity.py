import unittest

from trainings_installer.activity import HISTORY, MB, Activity
from trainings_installer.report import Reporter


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


class ActivityTest(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = Clock()
        self.a = Activity(self.clock)

    def feed(self, mb_per_s: float, seconds: float, total: int, label: str = "ide.zip") -> None:
        for _ in range(int(seconds * 4)):
            self.clock.t += 0.25
            self.a.update(min(self.a.done + int(mb_per_s * MB / 4), total), total, label)

    def test_counter_speed_and_eta(self):
        self.a.update(0, 311 * MB, "ide.zip")
        self.feed(2, 10, 311 * MB)
        self.assertAlmostEqual(self.a.speed() / MB, 2, delta=0.2)
        self.assertRegex(self.a.text(), r"^ide\.zip: 20,0 / 311 MB · [12],\d MB/s · noch ca\. 3 min$")

    def test_stall_is_visible(self):
        self.a.update(0, 311 * MB, "ide.zip")
        self.feed(2, 3, 311 * MB)
        self.clock.t += 12
        self.assertIn("wartet auf Daten (12 s)", self.a.text())
        self.assertEqual(self.a.bars()[-1], 0)
        self.assertEqual(self.a.speed(), 0)

    def test_complete_download_is_not_stalled(self):
        self.a.update(0, 10 * MB, "git.7z")
        self.feed(5, 3, 10 * MB, "git.7z")
        self.clock.t += 120   # danach z. B. lange Git-Klone ohne Fortschritt
        self.assertEqual(self.a.stalled(), 0)
        self.assertEqual(self.a.text(), "git.7z: 10,0 / 10,0 MB · fertig")

    def test_new_download_resets(self):
        self.a.update(0, 10 * MB, "a.zip")
        self.feed(5, 1, 10 * MB, "a.zip")
        self.a.update(MB, 50 * MB, "b.zip")
        self.assertEqual((self.a.label, self.a.done), ("b.zip", MB))
        self.assertTrue(self.a.text().startswith("b.zip: 1,0 / 50,0 MB"))

    def test_bars_scale_and_history(self):
        self.a.update(0, 100 * MB, "x")
        self.feed(1, 2, 100 * MB, "x")
        self.feed(4, 2, 100 * MB, "x")
        bars = self.a.bars()
        self.assertEqual(len(bars), HISTORY)
        self.assertEqual(max(bars), 1.0)
        self.assertAlmostEqual(bars[-6], 0.25, delta=0.01)
        self.clock.t += 3600   # lange Pause: Diagramm leer, kein Hängen
        self.assertEqual(max(self.a.bars()), 0)

    def test_files(self):
        self.a.update(200, 4000, "4diac IDE entpacken", unit="files")
        self.clock.t += 1
        self.a.update(1000, 4000, "4diac IDE entpacken", unit="files")
        self.assertEqual(self.a.text(), "4diac IDE entpacken: 1000 / 4000 Dateien · 800 Dateien/s")
        self.clock.t += 30
        self.assertEqual(self.a.stalled(), 0)

    def test_long_label_shortened(self):
        self.a.update(0, MB, "x" * 80)
        self.assertLessEqual(len(self.a.text().split(":")[0]), 32)

    def test_reporter_passes_label_and_unit(self):
        got = []
        rep = Reporter(on_progress=lambda *a: got.append(a))
        rep.progress(1, 2, "f.zip")
        rep.progress(3, 4, "Firmware", unit="files")
        self.assertEqual(got, [(1, 2, "f.zip", "bytes"), (3, 4, "Firmware", "files")])


if __name__ == "__main__":
    unittest.main()

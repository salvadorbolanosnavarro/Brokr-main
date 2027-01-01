import shutil
import subprocess
import unittest
from pathlib import Path


class DayTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'node unavailable')
    def test_priority_and_slot_races(self):
        subprocess.run(['node', str(Path(__file__).with_name('check_cecil_day.cjs'))], check=True)

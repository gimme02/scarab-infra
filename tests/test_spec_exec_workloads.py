import importlib.util
from pathlib import Path
import unittest
spec=importlib.util.spec_from_file_location('spec_export',Path(__file__).parents[1]/'common/scripts/export_spec2026_workloads.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)

class SpecCommandTests(unittest.TestCase):
    def test_preserve_stdin_and_program_output_argument(self):
        line='-i in -o out -e err ../run/b_base.exec-m64 -o result < in > out 2>> err'
        self.assertEqual(module.command_args(line,'_base.exec-m64'),['../run/b_base.exec-m64','-o','result','<','in'])
    def test_quoted_arguments(self):
        line='-o log ../run/b_base.exec-m64 "a b" 6e > log'
        self.assertEqual(module.command_args(line,'_base.exec-m64')[-2:],['a b','6e'])
    def test_reject_compound_command(self):
        with self.assertRaises(ValueError):
            module.command_args('-o log ../run/b_base.exec-m64 && another','_base.exec-m64')

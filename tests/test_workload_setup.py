import tempfile
import unittest
from pathlib import Path
from scripts.workload_setup import validate

class WorkloadSetupTests(unittest.TestCase):
    def descriptor(self):
        return dict(descriptor_type='workload_setup',workload='gapbs',experiment='exec_setup_v001',root_dir='/tmp/research/project',application_dir='/tmp/research/applications',jobs=4)
    def test_known_setup(self):
        self.assertEqual(validate(self.descriptor()),4)
    def test_reject_unsafe_paths_and_names(self):
        for key,value in [('application_dir','/'),('root_dir','relative'),('experiment','../elsewhere'),('workload','unknown'),('jobs',True),('jobs',0)]:
            d=self.descriptor();d[key]=value
            with self.assertRaises(ValueError):validate(d)
    def test_spec_requires_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=self.descriptor();d.update(workload='spec2017',source_dir=tmp)
            with self.assertRaises(ValueError):validate(d)
            (Path(tmp)/'install.sh').touch()
            self.assertEqual(validate(d),4)

    def test_inputs_phase_requires_spec(self):
        d=self.descriptor(); d['phase']='inputs'
        with self.assertRaises(ValueError): validate(d)
        d['workload']='spec2017'
        self.assertEqual(validate(d),4)
        d['phase']='unknown'
        with self.assertRaises(ValueError): validate(d)

    def test_spec2026_install_requires_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            d=self.descriptor();d.update(workload='spec2026',phase='install',source_dir=tmp)
            with self.assertRaises(ValueError):validate(d)
            (Path(tmp)/'install.sh').touch()
            self.assertEqual(validate(d),4)
    def test_spec2026_build_without_media(self):
        d=self.descriptor();d.update(workload='spec2026',phase='build')
        self.assertEqual(validate(d),4)
        d['phase']='inputs'
        with self.assertRaises(ValueError):validate(d)

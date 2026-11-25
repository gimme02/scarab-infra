import unittest
from scripts.launcher_identity import matches_launcher


class LauncherIdentityTest(unittest.TestCase):
    def check(self, args, expected, kind='simulation'):
        self.assertEqual(matches_launcher(args, kind, 'exp_v001', '/research/infra'), expected)

    def test_current_launchers(self):
        for interpreter in ['python3', '/env/bin/python', '/usr/bin/python3.11']:
            self.check([interpreter, '/research/infra/sci', '--sim', 'exp_v001'], True)
        self.check(['/research/infra/sci', '--sim', 'exp_v001.json'], True)
        self.check(['python3', '/research/infra/sci', '--trace', 'exp_v001'], True, 'trace')

    def test_no_other_descriptor_interface_or_action(self):
        for args in [
            ['python3', '/research/infra/sci', '--sim', 'exp_v001_extra'],
            ['python3', '/other/infra/sci', '--sim', 'exp_v001'],
            ['python3', '/research/infra/sci', '--status', 'exp_v001'],
            ['python3', '/research/infra/sci', '--kill', 'exp_v001'],
            ['bash', '-c', 'python3 /research/infra/sci --sim exp_v001'],
            ['echo', '/research/infra/sci', '--sim', 'exp_v001'],
            [],
        ]:
            self.check(args, False)

    def test_legacy_exact_descriptor(self):
        prefix=['python3', '-m', 'scripts.run_simulation', '-dbg', '3', '-d']
        self.check(prefix+['/research/infra/json/exp_v001.json'], True)
        self.check(prefix+['/research/infra/json/exp_v001.json.extra'], False)
        self.check(prefix+['/other/infra/json/exp_v001.json'], False)
        self.check(prefix+['/research/infra/json/exp_v001.json', '--kill'], False)


if __name__ == '__main__':
    unittest.main()

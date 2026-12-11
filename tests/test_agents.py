"""The agents module: cloning and installing the private agent-kit."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from test_extended import TemporaryHome
from test_setup import setup


class AgentKitTests(TemporaryHome):
    def setUp(self):
        super().setUp()
        self.kit = self.home / 'Dev/agent-kit'
        os.environ.pop('DOTFILES_AGENT_KIT_DIR', None)

    def fake_kit(self):
        # A checkout whose installer records how it was called, like the real one's links.
        (self.kit / '.git').mkdir(parents=True)
        script = self.kit / 'install.sh'
        script.write_text('#!/bin/sh\necho "$HOME ${1:-link}" >> "$HOME/kit-calls"\n'
                          'mkdir -p "$HOME/.agents/skills"\n')
        script.chmod(0o755)

    def calls(self):
        return (self.home / 'kit-calls').read_text().split('\n')[:-1]

    def test_existing_checkout_is_installed_into_the_selected_home(self):
        self.fake_kit()
        with contextlib.redirect_stdout(io.StringIO()):
            setup.install_agent_kit(self.home)
        self.assertEqual(self.calls(), [str(self.home) + ' link'])

    def test_third_party_skills_restored_only_on_a_new_machine(self):
        self.fake_kit()
        (self.kit / 'install.sh').write_text('#!/bin/sh\necho "${1:-link}" >> "$HOME/kit-calls"\n')
        with patch.object(setup.shutil, 'which', return_value='/mock/npx'), contextlib.redirect_stdout(io.StringIO()):
            setup.install_agent_kit(self.home)
        self.assertEqual(self.calls(), ['link', '--restore-vendor'])
        (self.home / '.agents/skills').mkdir(parents=True)
        (self.home / 'kit-calls').unlink()
        with contextlib.redirect_stdout(io.StringIO()):
            setup.install_agent_kit(self.home)
        self.assertEqual(self.calls(), ['link'])

    def test_missing_checkout_without_gh_login_is_skipped_with_a_note(self):
        unauthenticated = subprocess.CompletedProcess([], 1)
        with patch.object(setup.subprocess, 'run', return_value=unauthenticated), \
                patch.object(setup, 'run') as run, contextlib.redirect_stdout(io.StringIO()) as output:
            setup.install_agent_kit(self.home)
        run.assert_not_called()
        self.assertIn('gh auth login', output.getvalue())
        self.assertFalse(self.kit.exists())

    def test_missing_checkout_is_cloned_with_gh(self):
        authenticated = subprocess.CompletedProcess([], 0)
        def clone(*args, **kwargs):
            if args[0] == 'gh':
                Path(args[4]).mkdir()
                (Path(args[4]) / '.git').mkdir()
        with patch.object(setup.subprocess, 'run', return_value=authenticated), \
                patch.object(setup.shutil, 'which', return_value='/mock/gh'), \
                patch.object(setup, 'run', side_effect=clone) as run:
            setup.install_agent_kit(self.home)
        self.assertEqual(run.call_args_list[0].args[:4], ('gh', 'repo', 'clone', 'SenZmaKi/agent-kit'))
        self.assertTrue((self.kit / '.git').exists())
        self.assertEqual(run.call_args_list[1].args[0], self.kit / 'install.sh')

    def test_non_git_directory_is_refused(self):
        self.kit.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, 'non-Git agent-kit'):
            setup.install_agent_kit(self.home)

    def test_kit_location_can_be_overridden(self):
        with patch.dict(os.environ, {'DOTFILES_AGENT_KIT_DIR': str(self.home / 'elsewhere')}):
            self.assertEqual(setup.agent_kit_dir(self.home), self.home / 'elsewhere')

    def test_only_full_install_runs_the_kit(self):
        def main(*args):
            with patch('sys.argv', ['setup', *args, '--home', str(self.home)]), \
                    patch.object(setup, 'install_packages'), patch.object(setup, 'install_plugins'), \
                    patch.object(setup, 'cm'), patch.object(setup, 'install_agent_kit') as kit, \
                    contextlib.redirect_stdout(io.StringIO()):
                setup.main()
            return kit
        self.assertTrue(main('install', '--modules', 'agents').called)
        self.assertFalse(main('install', '--modules', 'agents', '--configs-only').called)
        self.assertFalse(main('apply', '--modules', 'agents').called)

    def test_doctor_reports_missing_and_linked_kit(self):
        def doctor():
            with patch.object(setup.shutil, 'which', return_value='/mock/x'), contextlib.redirect_stdout(io.StringIO()) as out:
                failed = setup.doctor(['agents'], self.home, self.state)
            return failed, out.getvalue()
        failed, output = doctor()
        self.assertTrue(failed)
        self.assertIn('FAIL agent-kit checkout', output)
        self.fake_kit()
        (self.kit / 'AGENTS.md').write_text('')
        (self.home / '.codex').mkdir()
        (self.home / '.codex/AGENTS.md').symlink_to(self.kit / 'AGENTS.md')
        (self.home / '.claude').mkdir()
        hook = 'python3 ' + str(self.kit / 'hooks/guard.py')
        (self.home / '.claude/settings.json').write_text(json.dumps({'hooks': {'PreToolUse': [{'hooks': [{'command': hook}]}]}}))
        failed, output = doctor()
        self.assertFalse(failed, output)


if __name__ == '__main__':
    unittest.main()

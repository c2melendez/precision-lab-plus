"""Exercise the shared browser install mechanism without network or product tests."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name('browser-tools.sh')


class BrowserToolsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.script = self.root / 'scripts/certification/browser-tools.sh'
        self.script.parent.mkdir(parents=True)
        shutil.copyfile(SCRIPT, self.script)
        self.app = self.root / 'frontend'
        (self.app / 'node_modules/rollup').mkdir(parents=True)
        (self.app / 'package.json').write_text('{}')
        self.lock = self.app / 'package-lock.json'
        self.lock.write_text('{"packages":{"node_modules/rollup":{"version":"4.65.0"}}}')
        (self.app / 'node_modules/rollup/package.json').write_text('{"version":"4.65.0"}')
        self.before = self.lock.read_bytes()
        self.runner = self.root / 'runner'
        self.runner.mkdir()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.log = self.root / 'calls'
        npm = self.bin / 'npm'
        npm.write_text('''#!/usr/bin/env python3
import json, os, pathlib, sys
p=pathlib.Path.cwd()
with open(os.environ['CALLS'],'a') as f: f.write(str(p)+' '+str(sys.argv[1:])+'\\n')
if os.environ.get('NPM_FAIL'): sys.exit(42)
deps=json.loads((p/'package.json').read_text())['dependencies']
packages={}
for name,version in deps.items():
    m=p/'node_modules'/name; m.mkdir(parents=True)
    v='0.0.0' if os.environ.get('WRONG_VERSION') and name=='playwright' else version
    (m/'package.json').write_text(json.dumps({'version':v}))
    packages['node_modules/'+name]={'version':v}
b=p/'node_modules/.bin'; b.mkdir(parents=True)
f=b/'playwright'; f.write_text('#!/bin/sh\\nexit 0\\n'); f.chmod(0o755)
(p/'package-lock.json').write_text(json.dumps({'packages':packages}))
''')
        npm.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.bin)+':'+os.environ['PATH'], RUNNER_TEMP=str(self.runner), CALLS=str(self.log))

    def invoke(self, profile='playwright-axe', cwd=None, **extra):
        return subprocess.run(['bash', str(self.script), profile], cwd=cwd or self.app,
                              env=dict(self.env, **extra), capture_output=True, text=True)

    def test_isolates_graph_preserves_lock_and_links_exact_tools(self):
        result = self.invoke('playwright-rollup-axe')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.lock.read_bytes(), self.before)
        self.assertEqual(len(self.log.read_text().splitlines()), 1)
        self.assertTrue(self.log.read_text().startswith(str(self.runner)+'/sci-browser-tools.'))
        for name in ('playwright', 'playwright-core', '@playwright/test', '@axe-core/playwright', '.bin/playwright'):
            self.assertTrue((self.app/'node_modules'/name).is_symlink())
        self.assertIn('app lock unchanged', result.stdout)

    def test_playwright_only_does_not_install_axe(self):
        result = self.invoke('playwright')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.app/'node_modules/@axe-core/playwright').exists())

    def test_collision_fails_without_mutation_or_network(self):
        (self.app/'node_modules/playwright').mkdir()
        self.assertEqual(self.invoke().returncode, 67)
        self.assertFalse(self.log.exists())
        self.assertEqual(self.lock.read_bytes(), self.before)

    def test_wrong_version_fails_before_linking(self):
        result = self.invoke(WRONG_VERSION='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.app/'node_modules/playwright').exists())
        self.assertEqual(self.lock.read_bytes(), self.before)

    def test_install_error_propagates_without_links(self):
        self.assertEqual(self.invoke(NPM_FAIL='1').returncode, 42)
        self.assertFalse((self.app/'node_modules/playwright').exists())
        self.assertEqual(self.lock.read_bytes(), self.before)

    def test_wrong_rollup_or_directory_fails_before_npm(self):
        (self.app/'node_modules/rollup/package.json').write_text('{"version":"0.0.0"}')
        self.assertNotEqual(self.invoke('playwright-rollup-axe').returncode, 0)
        self.assertEqual(self.invoke(cwd=self.root).returncode, 65)
        self.assertFalse(self.log.exists())

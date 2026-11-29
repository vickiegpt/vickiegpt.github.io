"""Guard the browser chat's credential destination and text response handling."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]


class HomepageAssistantTests(unittest.TestCase):
    def run_node(self, assertions):
        result = subprocess.run(
            ['node', '-e', "const assert = require('node:assert/strict'); const {normalizeApiBase, readReply} = require('./assets/assistant.js');\n" + assertions],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_credentials_only_go_to_explicit_https_base(self):
        self.run_node(r"""
          assert.equal(normalizeApiBase('https://workspace.zettai.us'), 'https://workspace.zettai.us/v1');
          assert.equal(normalizeApiBase(' https://example.com/proxy/v1/ '), 'https://example.com/proxy/v1');
          assert.equal(normalizeApiBase('https://example.com/v1/chat/completions'), 'https://example.com/v1');
          for (const url of ['http://example.com/v1', 'javascript:alert(1)', '/api', 'https://user:secret@example.com', 'https://example.com/v1?key=secret', 'https://example.com/#key']) {
            assert.throws(() => normalizeApiBase(url), url);
          }
        """)

    def test_extracts_text_and_refusals_without_inventing_a_reply(self):
        self.run_node(r"""
          assert.equal(readReply({choices:[{message:{content:' Hello '}}]}), 'Hello');
          assert.equal(readReply({choices:[{message:{content:[{type:'text',text:'A'},{type:'image_url',image_url:'ignored'},{type:'text',text:'B'}]}}]}), 'A\nB');
          assert.equal(readReply({choices:[{message:{content:null,refusal:'Cannot help with that.'}}]}), 'Cannot help with that.');
          for (const body of [{}, {choices:[]}, {choices:[{message:{content:'  '}}]}, {choices:[{message:{tool_calls:[{}]}}]}]) {
            assert.throws(() => readReply(body), /emptyReply/);
          }
        """)


if __name__ == '__main__':
    unittest.main()

"""python -m unittest test_workflow_file   (no network: the reader only)"""

import unittest

import workflow_file as wf

CI = """\
# the checks
name: ci
on:
  push: {branches: [main, 'rel/*']}   # both
  pull_request:
permissions:
  contents: read
jobs:
  tests:
    if: ${{ !github.event.repository.private }}
    strategy:
      matrix:
        python: [
          "3.12",   # the floor
          3.13,
        ]
    steps:
    - uses: actions/checkout@v4 # a tag
      with:
        fetch-depth: 0
    -   name: "say: \\"hi\\" # there"
        run: |
          echo "a: b"

            indented
          # quiet
    - run: >-
        one
        two

        three
      env:
        URL: http://x/#y
    - name: a name
        on two lines
  off:
    if: false
    steps: [{run: gitleaks detect}]
"""


class Parse(unittest.TestCase):
    def test_a_whole_workflow(self):
        doc = wf.read(CI)
        self.assertEqual(doc["on"], {"push": {"branches": ["main", "rel/*"]}, "pull_request": ""})
        tests = doc["jobs"]["tests"]
        self.assertEqual(tests["strategy"]["matrix"]["python"], ["3.12", "3.13"])
        self.assertEqual(tests["steps"], [
            {"uses": "actions/checkout@v4", "with": {"fetch-depth": "0"}},
            {"name": 'say: "hi" # there', "run": 'echo "a: b"\n\n  indented\n# quiet'},
            {"run": "one two\nthree", "env": {"URL": "http://x/#y"}},
            {"name": "a name on two lines"}])

    def test_what_it_does_not_know_is_refused(self):
        for text in ("a: &x 1\n", "a: *x\n", "a: !t 1\n", "a:\n  <<: b\n", "a: 1\n---\nb: 2\n", "a:\n\tb: 1\n",
                     "a: 1\na: 2\n", "a: [1, 2\n", "a: 'b\n", "a: b: c\n", "a: 1\n  b: 2\n", "- a\nb: 1\n", "a: {b: [}\n",
                     "a: " + "[" * 5000):
            with self.assertRaises(wf.Unreadable, msg=text[:30]):
                wf.parse(text)

    def test_windows_line_ends_and_a_byte_order_mark(self):
        self.assertEqual(wf.parse("\ufeffa: 1\r\nb:\r\n  - c\r\n"), {"a": "1", "b": ["c"]})

    def test_a_file_that_is_not_a_workflow(self):
        for text in ("", "- a\n", "jobs: [a]\n", "jobs:\n  a: b\n", "jobs:\n  a:\n    steps: [b]\n"):
            with self.assertRaises(wf.Unreadable, msg=text):
                wf.read(text)


class Meaning(unittest.TestCase):
    def test_the_three_forms_of_on(self):
        for text in ("on: push\n", "on: [push]\n", "on:\n  - push\n", "on:\n  push:\n    paths: [x]\n", "'on': push\n"):
            self.assertEqual(wf.triggers(wf.read(text)), {"push"}, text)

    def test_only_what_can_run_is_live(self):
        text = wf.live_text(wf.read(CI))
        self.assertIn('run: echo "a: b"', text)
        for word in ("gitleaks", "quiet", "a tag", "the checks", "rel/"):
            self.assertNotIn(word, text)

    def test_a_job_that_waits_on_a_disabled_one_is_off_unless_it_asks_about_the_status(self):
        doc = wf.read("jobs:\n  a: {if: false, steps: []}\n  b: {needs: a}\n  c: {needs: [b]}\n"
                      "  d:\n    needs: a\n    if: always()\n  e: {if: 'false || x'}\n")
        self.assertEqual(sorted(wf.live_jobs(doc)), ["d", "e"])


if __name__ == "__main__":
    unittest.main()

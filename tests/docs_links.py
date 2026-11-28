#!/usr/bin/env python3
"""Check local Markdown links in important discovery and Native documents."""
from pathlib import Path
import re
import unittest
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


def _github_path_matches(pattern, rel_path):
    """Match a POSIX relative path against a GitHub Actions path-filter glob."""
    regex = ['^']
    i = 0
    while i < len(pattern):
        if pattern.startswith('**/', i):
            regex.append('(?:.*/)?')
            i += 3
        elif pattern.startswith('**', i):
            regex.append('.*')
            i += 2
        elif pattern[i] == '*':
            regex.append('[^/]*')
            i += 1
        elif pattern[i] == '?':
            regex.append('[^/]')
            i += 1
        else:
            regex.append(re.escape(pattern[i]))
            i += 1
    regex.append('$')
    return re.match(''.join(regex), rel_path) is not None


class DocumentationLinks(unittest.TestCase):
    def _checked_documents_and_targets(self):
        documents = [ROOT / 'README.md', ROOT / 'STEPS.md', *sorted((ROOT / 'docs').rglob('*.md'))]
        targets = []
        for document in documents:
            for target in re.findall(r'\[[^\]]*\]\(([^)]+)\)', document.read_text(encoding='utf-8')):
                target = target.split(' "', 1)[0].strip('<>')
                url = urlsplit(target)
                if url.scheme or url.netloc or not url.path:
                    continue
                targets.append((document, target, document.parent / unquote(url.path)))
        return documents, targets

    def test_important_local_targets(self):
        _, targets = self._checked_documents_and_targets()
        for document, target, resolved in targets:
            with self.subTest(document=document.relative_to(ROOT), target=target):
                self.assertTrue(resolved.exists(), 'broken local documentation link')

    def test_host_workflow_triggers_on_checked_docs_and_linked_targets(self):
        workflow = (ROOT / '.github/workflows/host.yml').read_text(encoding='utf-8')
        documents, targets = self._checked_documents_and_targets()
        required_paths = {doc.resolve().relative_to(ROOT.resolve()).as_posix() for doc in documents}
        for _, _, resolved in targets:
            required_paths.add(resolved.resolve().relative_to(ROOT.resolve()).as_posix())
        # Ensure representative root-level and nested linked targets are explicitly covered
        # so deleting any docs-only link target still triggers host.yml CI.
        for representative in ('GATEWAY.md', 'rules.md', 'distribution/ios/README.md', 'ios/MOOSApp/README.md'):
            self.assertIn(representative, required_paths)
        for event in ('push', 'pull_request'):
            match = re.search(rf'(?m)^  {event}:\n    paths: \[([^\]]+)\]', workflow)
            self.assertIsNotNone(match, f'missing {event} paths trigger in host.yml')
            patterns = [item.strip().strip("'\"") for item in match.group(1).split(',')]
            for rel_path in sorted(required_paths):
                with self.subTest(event=event, path=rel_path):
                    self.assertTrue(
                        any(_github_path_matches(pattern, rel_path) for pattern in patterns),
                        f'host.yml {event} paths trigger does not match {rel_path}',
                    )


if __name__ == '__main__':
    unittest.main()

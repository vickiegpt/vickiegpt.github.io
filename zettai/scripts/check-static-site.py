"""Check local links and prevent runtime/private files entering the Pages artifact."""
from html.parser import HTMLParser
from pathlib import Path
import sys
from urllib.parse import unquote, urlsplit


class Page(HTMLParser):
    def __init__(self, path):
        super().__init__()
        self.path, self.links, self.ids = path, [], set()
        self.feed(path.read_text())

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if 'id' in attrs:
            assert attrs['id'] not in self.ids, f'Duplicate id: {self.path}: {attrs["id"]}'
            self.ids.add(attrs['id'])
        for attr in ('href', 'src'):
            if attr in attrs:
                self.links.append(attrs[attr])


root = Path(sys.argv[1] if len(sys.argv) > 1 else 'dist').resolve()
pages = {path.resolve(): Page(path) for path in root.rglob('*.html')}
for path in root.rglob('*'):
    assert not any(part in {'.git', 'api', 'node_modules', '__pycache__'} for part in path.relative_to(root).parts), f'Unexpected artifact: {path}'
    assert not any(token in path.name for token in ('.sqlite', '.bak', '.env')), f'Private artifact: {path}'
for path, page in pages.items():
    for link in page.links:
        url = urlsplit(link)
        if url.scheme or url.netloc:
            continue
        if url.path:
            target = (root / unquote(url.path).lstrip('/') if url.path.startswith('/') else path.parent / unquote(url.path)).resolve()
            assert target.is_relative_to(root), f'Link escapes site: {path}: {link}'
            if target.is_dir():
                target /= 'index.html'
        else:
            target = path
        assert target.exists(), f'Broken link: {path}: {link}'
        if url.fragment and target in pages:
            assert unquote(url.fragment) in pages[target].ids, f'Missing anchor: {path}: {link}'
print(f'Validated {len(pages)} HTML pages, local links, anchors, and public artifact contents.')

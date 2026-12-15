#!/usr/bin/env python3
"""Insert saved publication date/time fields into existing news review pages.
Run from the repository root. No network access or archive changes.
"""
import argparse
import csv
import json
import re
from datetime import datetime
from html import escape, unescape
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

START = '<!-- publication-fields:start -->'
END = '<!-- publication-fields:end -->'
BLOCK = re.compile(re.escape(START) + r'.*?' + re.escape(END), re.S)
TITLE = re.compile(r'<textarea\b[^>]*\bid=[\"\']title[\"\'][^>]*>.*?</textarea>\s*</div>', re.S | re.I)
SOURCE = re.compile(r'<textarea\b[^>]*\bid=[\"\']source[\"\'][^>]*>(.*?)</textarea>', re.S | re.I)
HOSTS = {'www.giveto.pitt.edu', 'giveto.pitt.edu', 'www.alumni.pitt.edu', 'alumni.pitt.edu'}


def identity(url):
    u = urlsplit(url.strip())
    pid = parse_qs(u.query).get('pgid', [''])[0]
    if u.hostname in HOSTS and pid.isdigit():
        return 'pitt-' + pid
    return url.strip().split('#')[0]


def field(id_, label, value):
    button = (f'<button data-copy="{id_}" type="button">Copy text</button>' if value else '')
    return (f'<div class="field"><div class="field-head"><label for="{id_}">{label}</label>{button}</div>'
            f'<textarea id="{id_}" readonly="" rows="1">{escape(value)}</textarea></div>')


def plan(root, slug, group):
    archive = root / 'Pitt News Backup' / group
    report = archive / 'publication-dates.csv'
    if not report.is_file():
        print(f'{group}: no saved publication report; skipped.')
        return [], 0, 0
    with report.open(encoding='utf-8-sig', newline='') as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError(f'Empty report: {report}')
    changes, seen, ready, review = [], set(), 0, 0
    for row in rows:
        match = re.match(r'^(\d+) - ', row['folder'])
        if not match:
            raise ValueError(f'Invalid story folder: {row["folder"]}')
        number = match.group(1)
        page = root / slug / number / 'index.html'
        if page in seen:
            raise ValueError(f'Duplicate review page: {page}')
        seen.add(page)
        original = page.read_bytes().decode('utf-8')
        source = SOURCE.search(original)
        if not source or identity(unescape(source.group(1))) != identity(row['url']):
            raise ValueError(f'Source URL mismatch: {page}')
        date = row.get('published_date', '').strip()
        time = row.get('published_time', '').strip()
        if date or time:
            metadata_path = archive / row['folder'] / 'publication.json'
            metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
            if (date, time) != (metadata.get('published_date', ''), metadata.get('published_time', '')):
                raise ValueError(f'Publication CSV and sidecar disagree: {metadata_path}')
            if not date or datetime.strptime(date, '%m/%d/%Y').strftime('%m/%d/%Y') != date:
                raise ValueError(f'Invalid date: {page}')
            if time and datetime.strptime(time, '%I:%M:%S %p').strftime('%I:%M:%S %p') != time:
                raise ValueError(f'Invalid time: {page}')
        if date and time and row['status'] == 'ready':
            ready += 1
            note = ''
        else:
            review += 1
            note = '<p class="notice small">Publication timestamp incomplete or unavailable. Verify against the original source.</p>'
        block = START + field('published-date', 'Publication date', date) + field('published-time', 'Publication time', time) + note + END
        if original.count(START) != original.count(END) or original.count(START) > 1:
            raise ValueError(f'Invalid publication field markers: {page}')
        clean = BLOCK.sub('', original)
        if len(TITLE.findall(clean)) != 1:
            raise ValueError(f'Expected exactly one article title field: {page}')
        updated = TITLE.sub(lambda m: m.group(0) + block, clean, count=1)
        if updated != original:
            changes.append((page, updated))
    actual = {p for p in (root / slug).glob('*/index.html') if p.parent.name.isdigit()}
    if actual != seen:
        raise ValueError(f'{group}: report and review page inventory differ ({len(seen)} vs {len(actual)}). No files written.')
    print(f'{group}: {ready} complete timestamps, {review} need review, {len(changes)} pages to update.')
    return changes, ready, review


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    root = args.root.resolve()
    if not (root / 'static' / 'app.js').is_file():
        parser.error('Run from the pitt-news-backup repository root.')
    changes = []
    for slug, group in [('giving', 'Giving News'), ('alumni', 'Alumni News')]:
        items, _, _ = plan(root, slug, group)
        changes.extend(items)
    if args.dry_run:
        print(f'Preview only: {len(changes)} pages. No files written.')
        return
    for path, content in changes:
        path.write_bytes(content.encode('utf-8'))
    print(f'Updated {len(changes)} review pages. Archive files unchanged. Nothing published.')


if __name__ == '__main__':
    main()

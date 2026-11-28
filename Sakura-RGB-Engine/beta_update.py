"""Check the dedicated engine beta channel; never execute downloaded code."""
import json
import re
import sys
import urllib.request
from pathlib import Path

PREFIX = 'rgb-engine-windows-beta-'
REPO = 'trollingmemz-jpg/Sakura-Dashboard'
ASSET = 'Sakura-RGB-Engine-Beta.exe'

def build_number():
    try:
        return int((Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parent)) / 'beta-build.txt').read_text().strip())
    except (OSError, ValueError):
        return None

def check():
    current = build_number()
    if current is None:
        raise ValueError('Build number unavailable; use the releases page.')
    req = urllib.request.Request('https://api.github.com/repos/' + REPO + '/releases?per_page=100',
        headers={'Accept':'application/vnd.github+json','User-Agent':'Sakura-RGB-Engine-Beta'})
    with urllib.request.urlopen(req, timeout=10) as response:
        releases = json.loads(response.read(8*1024*1024))
    candidates = []
    for release in releases:
        tag = release.get('tag_name','')
        match = re.fullmatch(PREFIX + r'(\d+)', tag)
        if not match or release.get('draft') or not release.get('prerelease'):
            continue
        if not any(a.get('name') == ASSET for a in release.get('assets',[])):
            continue
        number = int(match.group(1))
        if number > current:
            candidates.append(number)
    if not candidates:
        return None
    number = max(candidates)
    return number, 'https://github.com/' + REPO + '/releases/tag/' + PREFIX + str(number)

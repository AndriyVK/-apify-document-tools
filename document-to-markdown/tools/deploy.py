"""Creates or updates the Actor on Apify from this folder and builds it.

Usage: python tools/deploy.py [--no-build] [--tag beta]
--tag beta builds under the "beta" tag: the public "latest" build stays as it is until a build is tagged latest.
Auth: APIFY_TOKEN env var, or none when a proxy adds the Authorization header (Claude cloud network secret).
The Actor is created private; publishing in the Store is a separate, manual step.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request

API = 'https://api.apify.com/v2'
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ['Dockerfile', '.dockerignore', 'requirements.txt', 'README.md',
         '.actor/actor.json', '.actor/input_schema.json', '.actor/dataset_schema.json', '.actor/output_schema.json',
         'src/__init__.py', 'src/__main__.py', 'src/main.py', 'src/convert.py', 'src/codes.py', 'src/columns.py',
         'src/ruled.py',
         'src/links.py', 'src/pages.py', 'src/contrast.py']


def _headers():
    headers = {'Content-Type': 'application/json'}
    if os.environ.get('APIFY_TOKEN'):
        headers['Authorization'] = 'Bearer ' + os.environ['APIFY_TOKEN']
    return headers


def raw(path):
    with urllib.request.urlopen(urllib.request.Request(API + path, headers=_headers()), timeout=120) as r:
        return r.read().decode('utf-8', 'replace')


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(4):
        req = urllib.request.Request(API + path, method=method, headers=_headers(), data=data)
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                out = json.loads(r.read() or b'{}')
                return out.get('data') if isinstance(out, dict) else out  # dataset items come as a bare list
        except urllib.error.HTTPError as e:
            # A brief Apify gateway outage (502 on 21.12.2026) stopped the weekly report half-way: retry reads.
            if e.code in (502, 503, 504) and method == 'GET' and attempt < 3:
                time.sleep(5 * (attempt + 1))
                continue
            sys.exit(f'{method} {path}: HTTP {e.code} {e.read().decode()[:500]}')


def main():
    meta = json.load(open(os.path.join(ROOT, '.actor/actor.json')))
    version = meta['version']
    sources = [{'name': f, 'format': 'TEXT', 'content': open(os.path.join(ROOT, f), encoding='utf-8').read()}
               for f in FILES]
    ver = {'versionNumber': version, 'sourceType': 'SOURCE_FILES', 'buildTag': 'latest', 'sourceFiles': sources}
    me = call('GET', '/users/me')
    mine = call('GET', '/acts?my=1&limit=1000')['items']
    act = next((a for a in mine if a['name'] == meta['name']), None)
    props = {'title': meta['title'], 'description': meta['description'],
             'defaultRunOptions': {'build': 'latest', 'memoryMbytes': 2048, 'timeoutSecs': 3600}}
    if act is None:
        act = call('POST', '/acts', {'name': meta['name'], 'isPublic': False, 'versions': [ver], **props})
        print(f"created {me['username']}/{meta['name']} ({act['id']})")
    else:
        # The public title and description change at once, so only with --props and the owner's consent
        if '--props' in sys.argv:
            call('PUT', f"/acts/{act['id']}", props)
        call('PUT', f"/acts/{act['id']}/versions/{version}", ver)
        print(f"updated {me['username']}/{meta['name']} ({act['id']}) version {version}")
    if '--no-build' in sys.argv:
        return
    # A build is released only by moving the latest tag to it, with the owner's consent
    tag = sys.argv[sys.argv.index('--tag') + 1] if '--tag' in sys.argv else 'test'
    build = call('POST', f"/acts/{act['id']}/builds?version={version}&tag={tag}&waitForFinish=60")
    while build['status'] in ('READY', 'RUNNING'):
        time.sleep(15)
        build = call('GET', f"/actor-builds/{build['id']}?waitForFinish=60")
    print(f"build {build['buildNumber']} [{tag}]: {build['status']} "
          f"({build.get('stats', {}).get('computeUnits', 0):.3f} CU)")
    if build['status'] != 'SUCCEEDED':
        print(raw(f"/logs/{build['id']}")[-4000:])
        sys.exit(1)


if __name__ == '__main__':
    main()

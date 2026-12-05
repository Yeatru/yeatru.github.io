#!/usr/bin/env python3
"""Submit URLs to Google via the Indexing API.

One-time setup:
  1. Google Cloud Console -> create a project -> enable "Web Search Indexing API".
  2. Create a service account, download its JSON key.
  3. In Search Console (www.yeatru.com) -> Settings -> Users and permissions ->
     add the service account email as an Owner.

Install deps:
  pip install google-auth requests

Usage:
  # Submit specific URLs (created or updated pages)
  python _dev/submit_indexing.py https://www.yeatru.com/blog-a.html https://www.yeatru.com/blog-b.html

  # Submit URLs listed in a text file (one per line)
  python _dev/submit_indexing.py --file urls.txt

  # Submit .html files added/changed in the last commit (run from repo root)
  python _dev/submit_indexing.py --git HEAD~1

  # Notify Google that pages were removed
  python _dev/submit_indexing.py --remove https://www.yeatru.com/old-page.html

Key lookup order: --key flag > GOOGLE_APPLICATION_CREDENTIALS env var.
Note: default quota is 200 publish requests/day per Google Cloud project.
Run this on your own machine; Google API hosts are unreachable from some CI sandboxes.
"""

import argparse
import os
import subprocess
import sys
import time

API_ENDPOINT = "https://indexing.googleapis.com/v3/urlNotifications:publish"
SCOPES = ["https://www.googleapis.com/auth/indexing"]
BASE_URL = "https://www.yeatru.com/"
SKIP_FILES = {"404.html"}


def urls_from_git(rev):
    """Map added/modified .html files between rev and HEAD to live URLs."""
    out = subprocess.run(
        ["git", "diff", "--name-only", "--diff-filter=AM", rev, "HEAD", "--", "*.html"],
        check=True, capture_output=True, text=True,
    ).stdout
    urls = []
    for path in out.splitlines():
        path = path.strip()
        if not path or path.startswith("_") or "/_" in path:
            continue  # skip _dev/, _nondeploy_pages/ etc.
        name = path.rsplit("/", 1)[-1]
        if name in SKIP_FILES or name.startswith("google"):
            continue  # 404 and Search Console verification files
        urls.append(BASE_URL + path)
    return urls


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("urls", nargs="*", help="Absolute URLs to submit")
    p.add_argument("--file", help="Text file with one URL per line")
    p.add_argument("--git", metavar="REV", help="Submit .html files added/changed since REV (e.g. HEAD~1)")
    p.add_argument("--key", default=os.environ.get("GOOGLE_APPLICATION_CREDENTIALS"),
                   help="Path to service account JSON key (or set GOOGLE_APPLICATION_CREDENTIALS)")
    p.add_argument("--remove", action="store_true", help="Send URL_DELETED instead of URL_UPDATED")
    args = p.parse_args()

    urls = list(args.urls)
    if args.file:
        with open(args.file, encoding="utf-8") as f:
            urls += [line.strip() for line in f if line.strip() and not line.startswith("#")]
    if args.git:
        urls += urls_from_git(args.git)
    urls = list(dict.fromkeys(urls))  # dedupe, keep order
    if not urls:
        p.error("no URLs given (pass URLs, --file, or --git)")
    if not args.key:
        p.error("service account key required: --key service-account.json or GOOGLE_APPLICATION_CREDENTIALS")

    try:
        from google.auth.transport.requests import AuthorizedSession
        from google.oauth2 import service_account
    except ImportError:
        sys.exit("Missing dependencies. Run: pip install google-auth requests")

    creds = service_account.Credentials.from_service_account_file(args.key, scopes=SCOPES)
    session = AuthorizedSession(creds)
    action = "URL_DELETED" if args.remove else "URL_UPDATED"
    failures = 0

    for url in urls:
        try:
            resp = session.post(API_ENDPOINT, json={"url": url, "type": action}, timeout=30)
        except Exception as exc:
            print(f"ERROR  {url}  ({exc})")
            failures += 1
            continue
        if resp.status_code == 200:
            print(f"OK     {action}  {url}")
        else:
            print(f"FAIL   {resp.status_code}  {url}  {resp.text[:300]}")
            failures += 1
        time.sleep(0.6)  # stay well under per-second rate limits

    print(f"\nDone: {len(urls) - failures}/{len(urls)} succeeded.")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()

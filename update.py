import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from zipfile import BadZipFile, ZipFile

import requests

TRANSLATIONS_PAGE = "https://winscp.net/eng/translations.php"
DOWNLOAD_BASE = "https://winscp.net/translations/dll"
VERSION_PATTERN = r"\d+\.\d+\.\d+(?:\.\d+)?"


class TranslationLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.packages = {}

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        href = dict(attrs).get("href", "")
        url = urljoin(TRANSLATIONS_PAGE, href)
        parsed = urlparse(url)
        match = re.fullmatch(
            rf"/translations/dll/({VERSION_PATTERN})/([a-z0-9]+)\.zip",
            parsed.path,
        )
        if parsed.scheme == "https" and parsed.netloc == "winscp.net" and match:
            version, language = match.groups()
            self.packages[language] = (version, url)


def calculate_file_hash(file_path):
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as file:
        for chunk in iter(lambda: file.read(65536), b""):
            sha256.update(chunk)
    return sha256.hexdigest()


def download_file(url, local_filename):
    with requests.get(url, stream=True, timeout=60) as response:
        response.raise_for_status()
        with open(local_filename, "wb") as file:
            for chunk in response.iter_content(chunk_size=8192):
                file.write(chunk)
    return local_filename


def make_manifest(language, version, url, file_hash):
    return {
        "version": version,
        "description": f"Install {language} translations of winscp",
        "homepage": "https://winscp.net/translations.php",
        "license": "GPL-3.0-or-later",
        "url": url,
        "hash": file_hash,
        "post_install": [
            'if(Test-Path "$(appdir winscp)\\$version\\WinSCP.exe"){'
            f'Copy-Item "$original_dir\\WinSCP.{language}" '
            '"$(appdir winscp)\\$version\\"}else{Write-Error "Please install winscp first"}'
        ],
        "post_uninstall": [
            f'if(Test-Path "$(appdir winscp)\\$version\\WinSCP.{language}")'
            f'{{Remove-Item "$(appdir winscp)\\$version\\WinSCP.{language}"}}'
        ],
    }


def generate_manifests(version=None, output_dir=Path(".")):
    response = requests.get(TRANSLATIONS_PAGE, timeout=60)
    response.raise_for_status()
    parser = TranslationLinks()
    parser.feed(response.text)
    if not parser.packages:
        raise ValueError("No translation download links found on the official page")

    version = version or max(
        (published_version for published_version, _ in parser.packages.values()),
        key=lambda value: tuple(int(part) for part in value.split(".")),
    )

    # Download and validate every package before modifying any manifest.
    manifests = {}
    with tempfile.TemporaryDirectory() as temp_dir:
        for language in sorted(parser.packages):
            url = f"{DOWNLOAD_BASE}/{version}/{language}.zip"
            archive = Path(temp_dir) / f"{language}.zip"
            print(f"Downloading {language}: {url}", flush=True)
            try:
                download_file(url, archive)
            except requests.HTTPError as error:
                if error.response is not None and error.response.status_code in (404, 410):
                    print(f"::warning::Missing translation package for {language} ({version}): {url}", flush=True)
                    continue
                raise
            with ZipFile(archive) as package:
                if f"winscp.{language}" not in {name.lower() for name in package.namelist()}:
                    print(f"::warning::Missing WinSCP.{language} in {url}; skipping translation", flush=True)
                    continue
                if package.testzip() is not None:
                    raise ValueError(f"Corrupt ZIP: {url}")
            manifests[language] = make_manifest(
                language, version, url, calculate_file_hash(archive)
            )

    if not manifests:
        raise ValueError(f"No translation packages available for {version}")

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    for language, manifest in manifests.items():
        path = output_dir / f"winscp-{language}.json"
        path.write_text(json.dumps(manifest, indent=4, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Generated {len(manifests)} manifests for {version} in {output_dir}")
    return version


def main():
    parser = argparse.ArgumentParser(description="Generate Scoop manifests for all WinSCP translations")
    parser.add_argument("version", nargs="?", help="WinSCP version (default: latest version on the official translation page)")
    parser.add_argument("--output-dir", type=Path, default=Path("."))
    args = parser.parse_args()
    if args.version and not re.fullmatch(VERSION_PATTERN, args.version):
        parser.error("version must have the form 6.7.2 or 6.7.2.1")
    try:
        version = generate_manifests(args.version, args.output_dir)
        if output_path := os.environ.get("GITHUB_OUTPUT"):
            with open(output_path, "a", encoding="utf-8") as output:
                output.write(f"version={version}\n")
    except (requests.RequestException, OSError, ValueError, BadZipFile) as error:
        parser.exit(1, f"Failed to generate manifests: {error}\n")


if __name__ == "__main__":
    main()

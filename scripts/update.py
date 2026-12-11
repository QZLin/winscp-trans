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
        self.language_names = {}
        self._language = None
        self._in_name = False
        self._name_parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._language = dict(attrs).get("id")
        elif tag == "b" and self._language:
            self._in_name = True
            self._name_parts = []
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

    def handle_data(self, data):
        if self._in_name:
            self._name_parts.append(data)

    def handle_endtag(self, tag):
        if tag == "b" and self._in_name:
            name = " ".join("".join(self._name_parts).split())
            if name:
                self.language_names[self._language] = name
            self._in_name = False
        elif tag == "tr":
            self._language = None
            self._in_name = False


def calculate_file_hash(file_path):
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as file:
        for chunk in iter(lambda: file.read(65536), b""):
            sha256.update(chunk)
    return sha256.hexdigest()


def download_file(url, local_filename, cache_dir=None):
    headers = {"Cache-Control": "no-cache"}
    cached_file = metadata_file = None
    metadata = {}
    if cache_dir is not None:
        cache_dir = Path(cache_dir)
        cache_dir.mkdir(parents=True, exist_ok=True)
        key = hashlib.sha256(url.encode("utf-8")).hexdigest()
        cached_file = cache_dir / f"{key}.zip"
        metadata_file = cache_dir / f"{key}.json"
        try:
            metadata = json.loads(metadata_file.read_text(encoding="utf-8"))
            valid = (
                isinstance(metadata, dict)
                and metadata.get("url") == url
                and cached_file.is_file()
                and calculate_file_hash(cached_file) == metadata.get("sha256")
            )
            if not valid:
                metadata = {}
        except (OSError, ValueError):
            metadata = {}
        if metadata.get("etag"):
            headers["If-None-Match"] = metadata["etag"]
        elif metadata.get("last_modified"):
            headers["If-Modified-Since"] = metadata["last_modified"]

    with requests.get(url, stream=True, timeout=60, headers=headers) as response:
        if response.status_code == 304:
            if not metadata or not any(key in headers for key in ("If-None-Match", "If-Modified-Since")):
                raise ValueError(f"Unexpected HTTP 304 without a validated cache: {url}")
            Path(local_filename).write_bytes(cached_file.read_bytes())
            print(f"Cache revalidated: {url}", flush=True)
            return local_filename
        response.raise_for_status()
        with open(local_filename, "wb") as file:
            for chunk in response.iter_content(chunk_size=8192):
                file.write(chunk)
        if cached_file is not None:
            metadata = {
                "url": url,
                "sha256": calculate_file_hash(local_filename),
                "etag": response.headers.get("ETag"),
                "last_modified": response.headers.get("Last-Modified"),
            }
            # Atomic replacements prevent interrupted writes from being reused.
            with tempfile.NamedTemporaryFile(dir=cache_dir, delete=False) as file:
                temp_body = Path(file.name)
                file.write(Path(local_filename).read_bytes())
            temp_body.replace(cached_file)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=cache_dir, delete=False) as file:
                temp_metadata = Path(file.name)
                json.dump(metadata, file)
            temp_metadata.replace(metadata_file)
    return local_filename


def make_manifest(language, version, url, file_hash, language_name=None):
    return {
        "version": version,
        "description": f"{language_name or language} translation for WinSCP",
        "homepage": "https://winscp.net/translations.php",
        "license": "GPL-3.0-or-later",
        "suggest": {"WinSCP": "extras/winscp"},
        "url": url,
        "hash": file_hash,
        "pre_install": [
            "$winscp_dir = currentdir 'winscp' $global",
            "if (!(Test-Path -LiteralPath \"$winscp_dir\\WinSCP.exe\" -PathType Leaf)) {",
            "    throw 'Please install WinSCP first: scoop install extras/winscp (use -g for a global installation).'",
            "}",
            "$winscp_manifest = Join-Path $winscp_dir 'scoop-manifest.json'",
            "if (!(Test-Path -LiteralPath $winscp_manifest -PathType Leaf)) { $winscp_manifest = Join-Path $winscp_dir 'manifest.json' }",
            "$winscp_version = (Get-Content -LiteralPath $winscp_manifest -Raw -ErrorAction Stop | ConvertFrom-Json).version",
            "if ($winscp_version -ne $version) {",
            "    throw \"WinSCP version $winscp_version does not match translation version $version.\"",
            "}",
        ],
        "post_install": [
            "$translations = Join-Path (currentdir 'winscp' $global) 'Translations'",
            "New-Item -ItemType Directory -Path $translations -Force -ErrorAction Stop | Out-Null",
            f"Copy-Item -LiteralPath \"$dir\\WinSCP.{language}\" -Destination $translations -Force -ErrorAction Stop",
        ],
        "pre_uninstall": [
            f"$source = Join-Path $dir 'WinSCP.{language}'",
            f"$target = Join-Path (persistdir 'winscp' $global) 'Translations\\WinSCP.{language}'",
            "if ((Test-Path -LiteralPath $source -PathType Leaf) -and (Test-Path -LiteralPath $target -PathType Leaf)) {",
            "    $source_hash = (Get-FileHash -LiteralPath $source -Algorithm SHA256 -ErrorAction Stop).Hash",
            "    $target_hash = (Get-FileHash -LiteralPath $target -Algorithm SHA256 -ErrorAction Stop).Hash",
            "    if ($source_hash -eq $target_hash) {",
            "        Remove-Item -LiteralPath $target -Force -ErrorAction Stop",
            "    } else {",
            "        Write-Warning \"Keeping modified translation file: $target\"",
            "    }",
            "}",
        ],
    }


def generate_manifests(version=None, output_dir=Path("."), cache_dir=None):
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
                download_file(url, archive, cache_dir)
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
                language, version, url, calculate_file_hash(archive), parser.language_names.get(language)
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
    parser.add_argument("--cache-dir", type=Path, default=Path(".cache/winscp"), help="Conditional HTTP download cache directory")
    args = parser.parse_args()
    if args.version and not re.fullmatch(VERSION_PATTERN, args.version):
        parser.error("version must have the form 6.7.2 or 6.7.2.1")
    try:
        version = generate_manifests(args.version, args.output_dir, args.cache_dir)
        if output_path := os.environ.get("GITHUB_OUTPUT"):
            with open(output_path, "a", encoding="utf-8") as output:
                output.write(f"version={version}\n")
    except (requests.RequestException, OSError, ValueError, BadZipFile) as error:
        parser.exit(1, f"Failed to generate manifests: {error}\n")


if __name__ == "__main__":
    main()

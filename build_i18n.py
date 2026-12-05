#!/usr/bin/env python3
"""Build static es/fr/ru/ar versions of the four core pages."""

import json
import re
import subprocess
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from bs4 import BeautifulSoup, Comment, NavigableString

ROOT = Path(__file__).resolve().parent
SITE_ROOT = ROOT / "site"
SITE = "https://www.yeatru.com"
PAGES = ("index.html", "product-sourcing.html", "about.html", "contact.html")
LANGS = ("es", "fr", "ru", "ar")
ALL_LANGS = ("en",) + LANGS
LOCALES = {"en": "en_US", "es": "es_ES", "fr": "fr_FR", "ru": "ru_RU", "ar": "ar_SA"}
LANG_NAMES = {"en": "English", "es": "Español", "fr": "Français", "ru": "Русский", "ar": "العربية"}
TODAY = date.today().isoformat()


def localized_path(page, lang):
    suffix = "" if page == "index.html" else page
    if lang == "en":
        return "/" + suffix
    return f"/{lang}/" + suffix


def page_url(page, lang):
    return SITE + localized_path(page, lang)


def legacy_page_url(page, lang):
    if page == "index.html":
        return page_url(page, lang)
    prefix = SITE if lang == "en" else SITE + "/" + lang
    return prefix + "/" + page[:-5]


def normalize(text):
    return re.sub(r"\s+", " ", text or "").strip()


def extract_js_object(path, declaration):
    text = path.read_text(encoding="utf-8")
    start = text.index(declaration) + len(declaration)
    start = text.index("{", start)
    depth = 0
    quote = None
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in "'\"`":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                literal = text[start:index + 1]
                script = "let s='';process.stdin.on('data',d=>s+=d);process.stdin.on('end',()=>process.stdout.write(JSON.stringify(eval('('+s+')'))));"
                result = subprocess.run(
                    ["node", "-e", script], input=literal, text=True,
                    capture_output=True, check=True,
                )
                return json.loads(result.stdout)
    raise ValueError(f"Unclosed object {declaration} in {path}")


def flatten(value, prefix="", output=None):
    if output is None:
        output = {}
    for key, item in value.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(item, dict):
            flatten(item, path, output)
        elif isinstance(item, str):
            output[path] = item
    return output


def load_dictionaries():
    dictionaries = {lang: {} for lang in ALL_LANGS}
    resources = extract_js_object(SITE_ROOT / "app.js", "const translationResources=")
    for lang in ALL_LANGS:
        dictionaries[lang].update(flatten(resources.get(lang, {}).get("translation", {})))
    for path in sorted(SITE_ROOT.glob("i18n-*.js")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"const\s+(I18N_[A-Z0-9_]+)\s*=", text):
            resources = extract_js_object(path, match.group(0))
            for lang in ALL_LANGS:
                dictionaries[lang].update(flatten(resources.get(lang, {})))
    return dictionaries


def load_supplements():
    supplements = {page: {"metadata": {}, "texts": {}} for page in PAGES}
    for path in sorted((ROOT / "i18n" / "supplement").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        page = "index.html" if path.stem.startswith("index-") else path.stem + ".html"
        if page not in supplements:
            raise ValueError(f"Unknown supplement target: {path.name}")
        for key, values in data.get("metadata", {}).items():
            supplements[page]["metadata"].setdefault(key, {}).update(values)
        for source, values in data.get("texts", {}).items():
            supplements[page]["texts"].setdefault(source, {}).update(values)
    shared_path = ROOT / "i18n" / "attributes.json"
    if shared_path.exists():
        shared = json.loads(shared_path.read_text(encoding="utf-8"))
        for page in PAGES:
            for source, values in shared.get("texts", {}).items():
                target = supplements[page]["texts"].setdefault(source, {})
                for lang, value in values.items():
                    target.setdefault(lang, value)
    return supplements


def set_meta(soup, attribute, key, content):
    tag = soup.find("meta", attrs={attribute: key})
    if tag and content:
        tag["content"] = content


def update_json_ld(soup, page, lang):
    source_url = page_url(page, "en")
    target_url = page_url(page, lang)

    def visit(value):
        if isinstance(value, dict):
            return {key: visit(item) for key, item in value.items()}
        if isinstance(value, list):
            return [visit(item) for item in value]
        if isinstance(value, str) and page != "index.html":
            if value == source_url:
                return target_url
            if value.startswith(source_url + "#"):
                return target_url + value[len(source_url):]
        return value

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text()
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            continue

        def update_language(value):
            if isinstance(value, dict):
                for key, item in value.items():
                    if key == "inLanguage":
                        value[key] = lang
                    else:
                        update_language(item)
            elif isinstance(value, list):
                for item in value:
                    update_language(item)

        data = visit(data)
        update_language(data)
        script.string = json.dumps(data, ensure_ascii=False, separators=(",", ":"))


def update_seo(soup, page, lang, metadata):
    soup.html["lang"] = lang
    soup.html["dir"] = "rtl" if lang == "ar" else "ltr"
    classes = soup.body.get("class", [])
    if lang == "ar" and "rtl" not in classes:
        classes.append("rtl")
    if lang != "ar":
        classes = [item for item in classes if item != "rtl"]
    soup.body["class"] = classes

    title = metadata.get("title", {}).get(lang)
    description = metadata.get("description", {}).get(lang)
    if title and soup.title:
        soup.title.string = title
    set_meta(soup, "name", "description", description)
    set_meta(soup, "property", "og:title", metadata.get("og:title", {}).get(lang) or title)
    set_meta(soup, "property", "og:description", metadata.get("og:description", {}).get(lang) or description)
    set_meta(soup, "name", "twitter:title", metadata.get("twitter:title", {}).get(lang) or title)
    set_meta(soup, "name", "twitter:description", metadata.get("twitter:description", {}).get(lang) or description)
    set_meta(soup, "property", "og:image:alt", metadata.get("og:image:alt", {}).get(lang))

    target_url = page_url(page, lang)
    canonical = soup.find("link", rel="canonical")
    if not canonical:
        canonical = soup.new_tag("link", rel="canonical")
        soup.head.append(canonical)
    canonical["href"] = target_url
    set_meta(soup, "property", "og:url", target_url)
    set_meta(soup, "name", "twitter:url", target_url)

    for tag in list(soup.find_all("link", attrs={"hreflang": True})):
        tag.decompose()
    anchor = canonical
    for hreflang in ALL_LANGS + ("x-default",):
        link = soup.new_tag("link", rel="alternate", hreflang=hreflang)
        link["href"] = page_url(page, "en" if hreflang == "x-default" else hreflang)
        anchor.insert_after(link)
        anchor = link

    locale = soup.find("meta", attrs={"property": "og:locale"})
    if locale:
        locale["content"] = LOCALES[lang]
        for tag in list(soup.find_all("meta", attrs={"property": "og:locale:alternate"})):
            tag.decompose()
        anchor = locale
        for other in ALL_LANGS:
            if other == lang:
                continue
            tag = soup.new_tag("meta", property="og:locale:alternate", content=LOCALES[other])
            anchor.insert_after(tag)
            anchor = tag
    update_json_ld(soup, page, lang)


def translate_data_i18n(soup, dictionary):
    translated = 0
    missing = []
    for element in soup.select("[data-i18n]"):
        key = element.get("data-i18n")
        value = dictionary.get(key)
        if value is None:
            missing.append(key)
            continue
        direct_text = [
            node for node in element.children
            if isinstance(node, NavigableString) and normalize(str(node))
        ]
        if element.find(True, recursive=False):
            if direct_text:
                direct_text[-1].replace_with(NavigableString(" " + value))
            else:
                element.append(NavigableString(" " + value))
        else:
            element.clear()
            element.append(NavigableString(value))
        translated += 1
    for element in soup.select("[data-i18n-placeholder]"):
        key = element.get("data-i18n-placeholder")
        value = dictionary.get(key)
        if value is None:
            missing.append(key)
        else:
            element["placeholder"] = value
            translated += 1
    if missing:
        raise KeyError("Missing translations: " + ", ".join(sorted(set(missing))))
    return translated


def translate_hardcoded(soup, page, lang, supplement, reverse_english, dictionary):
    stats = {"supplement": 0, "reused": 0, "untranslated": []}
    text_map = supplement["texts"]

    def translation(source):
        source = normalize(source)
        values = text_map.get(source, {})
        if values.get(lang):
            return values[lang], "supplement"
        key = reverse_english.get(source)
        if key and dictionary.get(key):
            return dictionary[key], "reused"
        return None, None

    for node in list(soup.body.find_all(string=True)):
        if isinstance(node, Comment) or node.parent.name in ("script", "style", "noscript", "svg"):
            continue
        if node.find_parent(attrs={"data-i18n": True}):
            continue
        source = normalize(str(node))
        if not source:
            continue
        value, method = translation(source)
        if value:
            raw = str(node)
            leading = re.match(r"^\s*", raw).group(0)
            trailing = re.search(r"\s*$", raw).group(0)
            node.replace_with(NavigableString(leading + value + trailing))
            stats[method] += 1
        elif re.search(r"[A-Za-z]{3}", source) and source not in LANG_NAMES.values():
            stats["untranslated"].append(source)

    for element in soup.find_all(True):
        for attribute in ("alt", "title", "aria-label", "placeholder", "data-label"):
            source = element.get(attribute)
            if not source or element.get(f"data-i18n-{attribute}"):
                continue
            value, method = translation(source)
            if value:
                element[attribute] = value
                stats[method] += 1
    current = soup.find(id="current-lang")
    if current:
        current.string = LANG_NAMES[lang]
    return stats


def localize_url(value, lang):
    raw = value.strip()
    if not raw or raw.startswith(("#", "//")):
        return value
    parts = urlsplit(raw)
    if parts.scheme and parts.scheme not in ("http", "https"):
        return value
    if parts.netloc and parts.netloc not in ("www.yeatru.com", "yeatru.com"):
        return value
    if parts.scheme and not parts.netloc:
        return value
    path = parts.path
    if not path:
        path = "/"
    elif not path.startswith("/"):
        path = "/" + path.lstrip("./")
    if path in ("/", "/index.html"):
        path = localized_path("index.html", lang)
    else:
        basename = path.rsplit("/", 1)[-1]
        core_page = basename if basename in PAGES else basename + ".html"
        if path == "/" + basename and core_page in PAGES:
            path = localized_path(core_page, lang)
    return urlunsplit(("", "", path, parts.query, parts.fragment))


def rewrite_urls(soup, page, lang):
    base = soup.new_tag("base", href="/")
    charset = soup.find("meta", charset=True)
    if charset:
        charset.insert_after(base)
    else:
        soup.head.insert(0, base)
    for element in soup.find_all(True):
        if element.name == "base":
            continue
        for attribute in ("href", "src", "action", "poster", "data-src"):
            if element.get(attribute):
                element[attribute] = localize_url(element[attribute], lang)
        if element.get("srcset") and not element["srcset"].lstrip().startswith("data:"):
            candidates = []
            for candidate in element["srcset"].split(","):
                pieces = candidate.strip().split(None, 1)
                url = localize_url(pieces[0], lang)
                candidates.append(url + (" " + pieces[1] if len(pieces) > 1 else ""))
            element["srcset"] = ", ".join(candidates)
    for anchor in soup.find_all("a", href=True):
        if anchor["href"].startswith("#"):
            anchor["href"] = localized_path(page, lang) + anchor["href"]
    for script in soup.find_all("script"):
        if script.get("src") or not script.string:
            continue
        raw = str(script.string)
        for core_page in PAGES:
            target = localized_path(core_page, lang)
            raw = re.sub(
                r"([\"'])(?:\./)?" + re.escape(core_page) + r"\1",
                lambda match: match.group(1) + target + match.group(1),
                raw,
            )
        script.string = raw
    source_url = page_url(page, "en")
    target_url = page_url(page, lang)
    for field in soup.find_all("input", attrs={"name": "_next"}):
        value = field.get("value", "")
        if value.startswith(source_url):
            field["value"] = target_url + value[len(source_url):]
    for anchor in soup.select("a[data-lang]"):
        target_lang = anchor["data-lang"]
        anchor["href"] = localized_path(page, target_lang)
        if target_lang == lang:
            anchor["aria-current"] = "true"
        elif "aria-current" in anchor.attrs:
            del anchor["aria-current"]


def build_page(page, lang, dictionaries, reverse_english, supplements):
    soup = BeautifulSoup((SITE_ROOT / page).read_text(encoding="utf-8"), "html.parser")
    translated = translate_data_i18n(soup, dictionaries[lang])
    stats = translate_hardcoded(
        soup, page, lang, supplements[page], reverse_english, dictionaries[lang]
    )
    rewrite_urls(soup, page, lang)
    update_seo(soup, page, lang, supplements[page]["metadata"])
    output = SITE_ROOT / lang / page
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(str(soup), encoding="utf-8")
    print(
        f"{output.relative_to(SITE_ROOT)}: {translated} dictionary, "
        f"{stats['supplement']} supplemental, {stats['reused']} reused; "
        f"{len(stats['untranslated'])} unmapped text nodes"
    )


def update_english_source(page):
    path = SITE_ROOT / page
    text = path.read_text(encoding="utf-8")
    if page != "index.html":
        canonical_url = page_url(page, "en")
        text = re.sub(re.escape(canonical_url) + r"(?:\.html)+", canonical_url, text)
        text = re.sub(re.escape(legacy_page_url(page, "en")) + r"(?!\.html\b)", canonical_url, text)
    text = re.sub(r'(?m)^[ \t]*<link\s+rel="alternate"\s+hreflang="[^"]+"[^>]*>[ \t]*(?:\n|$)', "", text)
    links = []
    for lang in ALL_LANGS + ("x-default",):
        target = page_url(page, "en" if lang == "x-default" else lang)
        links.append(f' <link rel="alternate" hreflang="{lang}" href="{target}">')
    canonical = re.search(r'(?m)^\s*<link\s+rel="canonical"[^>]*>', text)
    if not canonical:
        raise ValueError(f"Canonical link missing in {page}")
    text = text[:canonical.end()] + "\n" + "\n".join(links) + text[canonical.end():]

    def language_link(match):
        return f'href="{localized_path(page, match.group(1))}"'

    text = re.sub(r'href="[^"]*"(?=\s+data-lang="(en|es|fr|ru|ar)")', language_link, text)
    text = text.replace("app.js?v=20261204a", "app.js?v=20261204d")
    text = text.replace("app.js?v=20261204b", "app.js?v=20261204d")
    text = text.replace("app.js?v=20261204c", "app.js?v=20261204d")
    path.write_text(text, encoding="utf-8")


def sitemap_entry(page, lang, changefreq, priority):
    url = page_url(page, lang)
    lines = ["<url>", f"<loc>{url}</loc>"]
    for hreflang in ALL_LANGS + ("x-default",):
        target = page_url(page, "en" if hreflang == "x-default" else hreflang)
        lines.append(f'<xhtml:link rel="alternate" hreflang="{hreflang}" href="{target}"/>')
    lines.extend([
        f"<lastmod>{TODAY}</lastmod>",
        f"<changefreq>{changefreq}</changefreq>",
        f"<priority>{priority}</priority>",
        "</url>",
    ])
    return "\n".join(lines)


def update_sitemap():
    path = SITE_ROOT / "sitemap-static.xml"
    text = path.read_text(encoding="utf-8")
    if 'xmlns:xhtml=' not in text:
        text = text.replace(
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">',
        )
    for page in PAGES:
        for lang in LANGS:
            for candidate in (page_url(page, lang), legacy_page_url(page, lang)):
                url = re.escape(candidate)
                text = re.sub(r"\n?<url>\s*<loc>" + url + r"</loc>.*?</url>", "", text, flags=re.S)
        english_urls = "(?:" + "|".join(
            re.escape(candidate) for candidate in (page_url(page, "en"), legacy_page_url(page, "en"))
        ) + ")"
        pattern = r"<url>\s*<loc>" + english_urls + r"</loc>.*?</url>"
        match = re.search(pattern, text, flags=re.S)
        if not match:
            raise ValueError(f"Sitemap URL missing: {page_url(page, 'en')}")
        old = match.group(0)
        frequency = re.search(r"<changefreq>(.*?)</changefreq>", old)
        priority = re.search(r"<priority>(.*?)</priority>", old)
        frequency = frequency.group(1) if frequency else "weekly"
        priority = priority.group(1) if priority else "0.7"
        entries = [sitemap_entry(page, lang, frequency, priority) for lang in ALL_LANGS]
        text = text[:match.start()] + "\n".join(entries) + text[match.end():]
    path.write_text(text, encoding="utf-8")
    index_path = SITE_ROOT / "sitemap.xml"
    index_text = index_path.read_text(encoding="utf-8")
    index_text = re.sub(
        r"(<loc>https://www\.yeatru\.com/sitemap-static\.xml</loc>\s*<lastmod>)[^<]+(</lastmod>)",
        lambda match: match.group(1) + TODAY + match.group(2),
        index_text,
        count=1,
    )
    index_path.write_text(index_text, encoding="utf-8")


def main():
    dictionaries = load_dictionaries()
    reverse_english = {}
    for key, value in dictionaries["en"].items():
        reverse_english.setdefault(normalize(value), key)
    supplements = load_supplements()
    for page in PAGES:
        update_english_source(page)
    for page in PAGES:
        for lang in LANGS:
            build_page(page, lang, dictionaries, reverse_english, supplements)
    update_sitemap()
    print(f"Built {len(PAGES) * len(LANGS)} localized pages and updated sitemap-static.xml")


if __name__ == "__main__":
    main()

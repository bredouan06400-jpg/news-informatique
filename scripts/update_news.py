#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Robot autonome de mise à jour du site News Informatique (v2).

Exécuté par GitHub Actions (.github/workflows/update-news.yml), sans IA ni PC :
  1. lit les flux RSS des sources hardware + les flux YouTube de chaînes hardware ;
  2. classe chaque news (GPU, CPU, mémoire, écrans, logiciels, marché), détecte
     les rumeurs, écarte les bons plans et le hors-sujet ;
  3. cumule les news dans data/news.json et ne garde qu'un mois d'historique ;
  4. régénère TOUTE la page index.html depuis scripts/template.html :
     semaine courante, À la une, sections avec image récente, rumeurs,
     vidéos récentes, archives des 4 semaines précédentes ;
  5. met à jour data/latest.json (alerte PWA) et la version du service worker.

Bibliothèque standard uniquement. Options : --force (régénère même sans
nouveauté), --offline (n'interroge pas le réseau, régénère depuis news.json).
"""

import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "data" / "news.json"
LATEST_FILE = ROOT / "data" / "latest.json"
TEMPLATE = ROOT / "scripts" / "template.html"
INDEX = ROOT / "index.html"
SW = ROOT / "sw.js"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")

# (nom affiché, url du flux, langue)
FEEDS = [
    ("Cowcotland",        "https://feeds.feedburner.com/cowcotland", "fr"),
    ("Hardware & Co",     "https://hardwareand.co/actualites?format=feed&type=rss", "fr"),
    ("Tom's Hardware FR", "https://www.tomshardware.fr/feed/", "fr"),
    ("Les Numériques",    "https://www.lesnumeriques.com/rss.xml", "fr"),
    ("Clubic",            "https://www.clubic.com/feed/news.rss", "fr"),
    ("01net",             "https://www.01net.com/feed/", "fr"),
    ("Frandroid",         "https://www.frandroid.com/feed", "fr"),
    ("Tom's Hardware",    "https://www.tomshardware.com/feeds/all", "en"),
    ("TechPowerUp",       "https://www.techpowerup.com/rss/news", "en"),
    ("Phoronix",          "https://www.phoronix.com/rss.php", "en"),
    ("The Verge",         "https://www.theverge.com/rss/index.xml", "en"),
]

# Chaînes YouTube hardware (identifiants vérifiés via leur flux officiel)
YOUTUBE = [
    ("Hardware Unboxed", "UCI8iQa1hv7oV_Z8D35vVuSg"),
    ("Gamers Nexus",     "UChIs72whgZI9w6d6FhwGGHA"),
    ("Linus Tech Tips",  "UCXuqSBlHAE6Xw-yeJA0Tunw"),
    ("JayzTwoCents",     "UCkWQ0gDrqOCarmUKmppD7GQ"),
    ("Digital Foundry",  "UC9PBzalIcEQCsiIkq36PyUA"),
]

# (clé, emoji, titre de section, image de secours, poids « À la une », motifs)
CATEGORIES = [
    ("gpu", "🎮", "GPU & Cartes graphiques", "assets/img/gpu_rtx50_computex.jpg", 3, [
        r"geforce", r"radeon", r"\brtx\b", r"\brx ?\d{4}", r"rdna", r"\bgpus?\b",
        r"cartes? graphiques?", r"graphics cards?", r"\bdlss", r"\bfsr\b", r"intel arc\b",
        r"\barc b\d{3}", r"blackwell", r"\bvram\b"]),
    ("cpu", "🧠", "CPU & Plateformes", "assets/img/cpu_5800x3d.jpg", 3, [
        r"ryzen", r"core ultra", r"processeurs?", r"processors?", r"\bcpus?\b", r"\bzen ?\d",
        r"nova lake", r"panther lake", r"arrow lake", r"lunar lake", r"threadripper",
        r"\bepyc", r"\bxeon", r"snapdragon x", r"\bx3d\b", r"cartes? mères?", r"motherboards?",
        r"chipset", r"\bam[45]\b", r"\blga ?\d{4}", r"\bapus?\b"]),
    ("memoire", "💾", "Stockage & Mémoire", "assets/img/ram_ddr5_prix.jpg", 2, [
        r"\bl?ddr\d", r"\bram\b", r"\bdram\b", r"mémoire vive", r"\bmemory\b", r"\bssds?\b",
        r"nvme", r"\bnand\b", r"\bhdds?\b", r"disques? durs?", r"\bhbm\d?", r"\bstockage\b",
        r"\bstorage\b", r"\bmicron\b", r"sk ?hynix", r"\bcxmt\b"]),
    ("ecrans", "🖥️", "Périphériques & Écrans", "assets/img/ecran_rog_pg32ucwm.png", 1, [
        r"\bécrans?\b", r"moniteurs?", r"\bmonitors?\b", r"\boled\b", r"qd-oled",
        r"claviers?", r"keyboards?", r"\bsouris\b", r"\bmouse\b", r"\bmice\b",
        r"casques? gaming", r"gaming headsets?", r"webcams?", r"manettes?", r"\bcontrollers?\b"]),
    ("logiciel", "🛠️", "Logiciels, Drivers & Sécurité", None, 2, [
        r"\bdrivers?\b", r"\bpilotes?\b", r"adrenalin", r"game ready", r"sécurité", r"security",
        r"\bfailles?\b", r"vulnérabilit", r"vulnerab", r"\bexploits?\b", r"\bcve-", r"\bpatch",
        r"windows 1[012]\b", r"\blinux\b", r"\bkernel\b", r"\bnoyau\b", r"firmware",
        r"\bbios\b", r"microcode", r"ransomware", r"malware", r"piratage", r"\bhack"]),
    ("marche", "🏢", "Entreprises & Marché", None, 1, [
        r"\btsmc\b", r"\bintel\b", r"\bamd\b", r"\bnvidia\b", r"qualcomm", r"semi-?conducteurs?",
        r"semiconductors?", r"\bfonderies?\b", r"\bfoundry\b", r"acquisition", r"\brachat\b",
        r"pénurie", r"shortage", r"tarifs? douaniers", r"\btariffs?\b", r"\bpuces?\b", r"\bchips?\b"]),
]
CAT = {c[0]: c for c in CATEGORIES}
CAT_RE = {c[0]: [re.compile(p, re.I) for p in c[5]] for c in CATEGORIES}

# Hors sujet ou publicité déguisée (testé sur le titre)
EXCLUDE_RE = re.compile("|".join([
    r"bons? plans?", r"\bpromos?\b", r"code promo", r"\bsoldes\b", r"black friday", r"cyber monday",
    r"french days", r"prime day", r"\bdeals?\b", r"% off", r"vente flash", r"meilleur prix",
    r"prix (?:cassé|choc|fou|mini)", r"à moins de \d", r"\bsmartphones?\b", r"\biphone",
    r"galaxy [szaf]\d", r"\bpixel \d", r"téléviseurs?", r"\btv\b", r"forfaits?", r"box internet",
    r"netflix", r"disney\+", r"\bfilms?\b", r"voitures?", r"trottinettes?", r"aspirateurs?",
    r"\bvélos?\b", r"montres? connectées?", r"smartwatch", r"tablettes?", r"\bipad", r"airpods",
    r"écouteurs", r"sponsoris", r"\bsponsored\b", r"podcast", r"horoscope", r"\bquiz\b",
    r"giveaway", r"concours", r"passe à (?:seulement|\d)", r"seulement \d+ ?€", r"moins de \d+ ?(?:€|euros|\$)",
    r"\d+ ?€ (?:de )?(?:moins|réduction)", r"cadeaux? de noël", r"idées? cadeaux?", r"à prix (?:abordable|réduit|cassé)",
    r"notre comparatif", r"^comment ", r"\btuto", r"\bwhatsapp\b", r"\binstagram\b", r"\btiktok\b",
    r"\bsnapchat\b", r"\bchatgpt\b", r"\bgpt-?\d", r"\bps5\b", r"\bxbox\b", r"switch 2", r"\bnintendo\b",
    r"\bdiscounts?\b", r"\bsave \$", r"\$\d+ off", r"\bnow (?:only )?\$\d", r"lowest price", r"\bon sale\b",
    r"\(-\d+ ?%\)", r"est à \d+(?:[,.]\d+)? ?€", r"\bmotorola\b", r"\boneplus\b"]), re.I)

RUMOR_RE = re.compile(r"rumeur|rumou?r|\bleaks?\b|\bleaked\b|\bfuites?\b|reportedly|allegedly|"
                      r"\bserait\b|\bauraient?\b|pourrait arriver|spotted|aperçu", re.I)
HOT_RE = [re.compile(p, re.I) for p in [
    r"\blance\b|\blancement", r"launch", r"annonce", r"announce", r"officiel", r"official",
    r"dévoile", r"unveil", r"disponible", r"available", r"benchmark", r"\btest\b", r"review",
    r"record", r"faille", r"vulnerab", r"\bprix\b", r"\bprice", r"pénurie", r"shortage",
    r"rtx \d{4}", r"rx \d{4}", r"ryzen", r"core ultra", r"geforce", r"radeon"]]

BOILERPLATE_RE = re.compile(
    r"(?:The post|L[’']article|Cet article) .{0,400}?(?:appeared first on|est apparu en premier sur|"
    r"a été publié en premier sur|est apparu d'abord sur).*$|Continue reading.*$|Read more.*$|"
    r"Lire la suite.*$|\[(?:…|\.\.\.)\]", re.I | re.S)
IMG_RE = re.compile(r"<img[^>]+src=[\"']([^\"']+)[\"']", re.I)
A_NS = "{http://www.w3.org/2005/Atom}"
MEDIA_NS = "{http://search.yahoo.com/mrss/}"
CONTENT_ENC = "{http://purl.org/rss/1.0/modules/content/}encoded"
FB_ORIGLINK = "{http://rssnamespace.org/feedburner/ext/1.0}origLink"
YT_NS = "{http://www.youtube.com/xml/schemas/2015}"

MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août",
        "septembre", "octobre", "novembre", "décembre"]
MOIS_COURT = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août",
              "sept.", "oct.", "nov.", "déc."]

KEEP_WEEKS = 4          # semaines précédentes conservées (≈ 1 mois)
ROLLING_DAYS = 7        # fenêtre des sections principales
PER_SECTION = 8
PER_ARCHIVE_CAT = 10
VIDEO_DAYS = 10
MAX_VIDEOS = 4


# ---------------------------------------------------------------- utilitaires
def paris(dt):
    """Convertit en heure de Paris (zoneinfo si dispo, sinon règle CET/CEST)."""
    try:
        from zoneinfo import ZoneInfo
        return dt.astimezone(ZoneInfo("Europe/Paris"))
    except Exception:
        y = dt.year

        def last_sunday(month):
            d = datetime(y, month, 31, 1, tzinfo=timezone.utc)
            while d.weekday() != 6:
                d -= timedelta(days=1)
            return d
        off = 2 if last_sunday(3) <= dt.astimezone(timezone.utc) < last_sunday(10) else 1
        return dt.astimezone(timezone(timedelta(hours=off)))


def fetch(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return r.read()


def strip_tags(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def summarize(raw):
    text = BOILERPLATE_RE.sub("", strip_tags(raw)).strip()
    if len(text) > 230:
        text = text[:230].rsplit(" ", 1)[0] + "…"
    return text


def parse_date(value):
    if not value:
        return None
    value = value.strip()
    dt = None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def clean_url(u):
    if not u:
        return None
    u = html.unescape(u.strip())
    if u.startswith("//"):
        u = "https:" + u
    if u.startswith("http://"):
        u = "https://" + u[7:]
    return u if u.startswith("https://") else None


def find_image(el, texts):
    for child in el.iter():
        tag = child.tag if isinstance(child.tag, str) else ""
        url = child.attrib.get("url")
        if not url:
            continue
        typ = child.attrib.get("type", "")
        is_media = tag.startswith(MEDIA_NS)
        is_encl = tag.endswith("enclosure")
        if not (is_media or is_encl):
            continue
        if is_encl and typ and not typ.startswith("image"):
            continue
        if (typ.startswith("image") or child.attrib.get("medium") == "image"
                or tag.endswith("thumbnail")
                or re.search(r"\.(jpe?g|png|webp|gif)(\?|$)", url, re.I)):
            u = clean_url(url)
            if u:
                return u
    for t in texts:
        m = IMG_RE.search(t or "")
        if m:
            u = clean_url(m.group(1))
            if u:
                return u
    return None


# ------------------------------------------------------ traduction en français
MAX_TRANSLATIONS = 250   # par passage ; le reste est traduit au passage suivant
TR_FAILS = [0]


def translate_fr(texts):
    """Traduit une liste de textes anglais en français (service gratuit de Google
    Traduction). Retourne None en cas d'échec : l'original est alors conservé."""
    if TR_FAILS[0] >= 5:  # service indisponible : on n'insiste pas pendant ce passage
        return None
    q = "\n".join(re.sub(r"\s+", " ", t or "").strip() or "." for t in texts)
    url = "https://translate.googleapis.com/translate_a/single?" + urllib.parse.urlencode(
        {"client": "gtx", "sl": "en", "tl": "fr", "dt": "t", "q": q})
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8"))
        out = "".join(seg[0] for seg in data[0] if seg and seg[0])
        parts = [p.strip() for p in out.split("\n")]
        if len(parts) != len(texts):
            raise ValueError("découpage inattendu")
        TR_FAILS[0] = 0
        time.sleep(0.25)  # reste courtois avec le service
        return parts
    except Exception as e:
        TR_FAILS[0] += 1
        print(f"[!!] traduction : {e}", file=sys.stderr)
        return None


def translate_all(items, videos):
    """Traduit les news et titres de vidéos anglais pas encore traduits."""
    done = 0
    for it in items:
        if it["lang"] == "fr" or it.get("tr") or done >= MAX_TRANSLATIONS:
            continue
        res = translate_fr([it.get("orig_title", it["title"]), it.get("orig_summary", it["summary"])])
        if res:
            it.setdefault("orig_title", it["title"])
            it.setdefault("orig_summary", it["summary"])
            it["title"], it["summary"], it["tr"] = res[0], (res[1] if it["orig_summary"] else ""), True
            done += 1
    for v in videos:
        if v.get("tr") or done >= MAX_TRANSLATIONS:
            continue
        res = translate_fr([v.get("orig_title", v["title"])])
        if res:
            v.setdefault("orig_title", v["title"])
            v["title"], v["tr"] = res[0], True
            done += 1
    return done


def title_key(title):
    return re.sub(r"\W+", "", title.lower())[:70]


def item_id(link):
    return hashlib.sha1(link.encode("utf-8")).hexdigest()[:16]


# ------------------------------------------------------------ classification
def classify(title, summary):
    """Retourne (catégorie, rumeur) ou (None, False) si hors sujet."""
    if EXCLUDE_RE.search(title):
        return None, False
    best, best_score, best_title = None, 0, 0
    for key in CAT:
        t_hits = sum(1 for p in CAT_RE[key] if p.search(title))
        s_hits = sum(1 for p in CAT_RE[key] if p.search(summary))
        score = 3 * t_hits + s_hits
        if score > best_score:
            best, best_score, best_title = key, score, t_hits
    if best is None or (best_title == 0 and best_score < 2):
        return None, False
    return best, bool(RUMOR_RE.search(title))


BRANDS = set("""nvidia amd intel geforce radeon ryzen rtx arc zen nova lake ddr5 ddr6 lpddr6 ssd nvme
oled qd-oled windows linux tsmc micron samsung qualcomm snapdragon apple asus msi gigabyte corsair
kioxia hynix steam epyc xeon threadripper blackwell rubin rdna fsr dlss adrenalin raptor arrow panther
olympic medusa strix""".split())
CORR = {}  # id -> nombre d'autres sources traitant du même sujet (calculé à chaque passage)


def topic_tokens(title):
    words = re.findall(r"[a-z0-9][a-z0-9+\-]+", title.lower())
    return {w for w in words if (len(w) >= 3 and any(c.isdigit() for c in w)) or w in BRANDS}


def compute_corroboration(items):
    """Compte, pour chaque news, les AUTRES sources qui parlent du même produit/sujet."""
    toks = {i["id"]: topic_tokens(i["title"]) for i in items}
    CORR.clear()
    for a in items:
        ta, srcs = toks[a["id"]], set()
        for b in items:
            if b["source"] == a["source"] or b["source"] in srcs:
                continue
            common = ta & toks[b["id"]]
            if len(common) >= 3 or (len(common) >= 2 and any(any(c.isdigit() for c in w) for w in common)):
                srcs.add(b["source"])
        CORR[a["id"]] = len(srcs)


def score(item, now):
    s = CAT[item["cat"]][4]
    s += 2 * sum(1 for p in HOT_RE if p.search(item["title"]))
    s += 3 * min(CORR.get(item["id"], 0), 3)          # sujet repris par plusieurs sources
    s += 2 if item["lang"] == "fr" else 0
    s += 1 if item.get("image") else -6
    age_h = (now - datetime.fromisoformat(item["date"])).total_seconds() / 3600
    s += 3 if age_h < 48 else (1 if age_h < 96 else 0)
    s -= 2 if item.get("rumor") else 0
    s -= 3 if item["title"].startswith(("«", '"', "“")) else 0  # tribunes / citations
    s -= 4 if AI_TOOL_RE.search(item["title"]) else 0            # anecdotes d'outils IA, pas du hardware
    return s


AI_TOOL_RE = re.compile(r"\bclaude\b|\bgemini\b|\bcopilot\b|\bopenai\b|\bia générative\b|\bchatbot", re.I)


# ----------------------------------------------------------------- collecte
def parse_feed(source, lang, raw):
    root = ET.fromstring(raw)
    out = []
    for it in root.iter("item"):  # RSS 2.0
        title = strip_tags(it.findtext("title"))
        link = (it.findtext(FB_ORIGLINK) or it.findtext("link") or "").strip()
        desc = it.findtext("description") or ""
        enc = it.findtext(CONTENT_ENC) or ""
        date = parse_date(it.findtext("pubDate") or it.findtext("{http://purl.org/dc/elements/1.1/}date"))
        out.append((title, link, date, desc or enc, find_image(it, [desc, enc])))
    for e in root.iter(A_NS + "entry"):  # Atom
        title = strip_tags(e.findtext(A_NS + "title"))
        link_el = e.find(A_NS + "link[@rel='alternate']")
        if link_el is None:
            link_el = e.find(A_NS + "link")
        link = (link_el.get("href") or "").strip() if link_el is not None else ""
        date = parse_date(e.findtext(A_NS + "published") or e.findtext(A_NS + "updated"))
        content = e.findtext(A_NS + "content") or ""
        summ = e.findtext(A_NS + "summary") or ""
        out.append((title, link, date, summ or content, find_image(e, [content, summ])))

    items = []
    for title, link, date, desc, img in out:
        title = re.sub(r"^\((?:PR|Sponsored)\)\s*", "", title or "", flags=re.I)
        link = clean_url(link)
        if not (title and link and date):
            continue
        summary = summarize(desc)
        cat, rumor = classify(title, summary)
        if not cat:
            continue
        items.append({"id": item_id(link), "title": title, "link": link, "source": source,
                      "lang": lang, "date": date.isoformat(), "summary": summary,
                      "image": img, "cat": cat, "rumor": rumor})
    return items


def collect_news():
    items, ok = [], []
    for source, url, lang in FEEDS:
        try:
            got = parse_feed(source, lang, fetch(url))
            print(f"[ok] {source}: {len(got)} news pertinentes")
            items.extend(got)
            ok.append(source)
        except Exception as e:  # un flux en panne ne bloque pas le robot
            print(f"[!!] {source}: {e}", file=sys.stderr)
    return items, ok


def collect_videos():
    vids = []
    for channel, cid in YOUTUBE:
        try:
            root = ET.fromstring(fetch(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}"))
        except Exception as e:
            print(f"[!!] YouTube {channel}: {e}", file=sys.stderr)
            continue
        n = 0
        for e in root.iter(A_NS + "entry"):
            vid = (e.findtext(YT_NS + "videoId") or "").strip()
            link_el = e.find(A_NS + "link")
            href = link_el.get("href", "") if link_el is not None else ""
            date = parse_date(e.findtext(A_NS + "published"))
            title = strip_tags(e.findtext(A_NS + "title"))
            if not re.fullmatch(r"[A-Za-z0-9_-]{11}", vid) or "/shorts/" in href or not date:
                continue
            vids.append({"id": vid, "title": title, "channel": channel, "date": date.isoformat()})
            n += 1
        print(f"[ok] YouTube {channel}: {n} vidéos")
    return vids


# ------------------------------------------------------------------- rendu
def esc(s):
    return html.escape(s or "", quote=True)


def d_long(dt):
    p = paris(dt)
    return f"{p.day} {MOIS[p.month - 1]} {p.year}"


def d_short(dt):
    p = paris(dt)
    return f"{p.day} {MOIS_COURT[p.month - 1]}"


def dt_of(item):
    return datetime.fromisoformat(item["date"])


def img_tag(src, fallback, alt=""):
    if fallback:
        onerr = f"this.onerror=null;this.src='{fallback}'"
    else:
        onerr = "this.onerror=null;this.closest('figure,a').style.display='none'"
    return (f'<img src="{esc(src)}" alt="{esc(alt)}" loading="lazy" decoding="async" '
            f'referrerpolicy="no-referrer" onerror="{onerr}">')


def lang_chip(item):
    if item["lang"] == "fr":
        return ""
    if item.get("tr"):
        return (' <span class="lang" title="Traduit automatiquement de l\'anglais — titre original : '
                f'{esc(item.get("orig_title", ""))}">EN→FR</span>')
    return ' <span class="lang">EN</span>'


def badges(item):
    out = ""
    if item.get("rumor"):
        out += ' <span class="badge rumeur">Rumeur</span>'
    return out + lang_chip(item)


def render_une(une):
    cards = []
    for it in une:
        c = CAT[it["cat"]]
        img = it.get("image") or c[3]
        en = lang_chip(it)
        cards.append(
            '      <article class="card une">\n'
            f'        <a class="une-img" href="{esc(it["link"])}" target="_blank" rel="noopener">'
            f'{img_tag(img, c[3], it["title"])}</a>\n'
            '        <div class="une-body">\n'
            f'          <span class="badge {"rumeur" if it.get("rumor") else "cat"}">'
            f'{"Rumeur · " if it.get("rumor") else ""}{c[1]} {esc(c[2])}</span>\n'
            f'          <h3><a href="{esc(it["link"])}" target="_blank" rel="noopener">{esc(it["title"])}</a>'
            f'{en}</h3>\n'
            f'          <p>{esc(it["summary"])}</p>\n'
            f'          <span class="src">Source : {esc(it["source"])} — {d_long(dt_of(it))}</span>\n'
            '        </div>\n'
            '      </article>')
    return "\n".join(cards) or '      <p class="empty">Aucune news marquante pour le moment.</p>'


def render_li(it):
    return ('      <li' + (' class="rumeur"' if it.get("rumor") else '') + '>\n'
            f'        <b><a href="{esc(it["link"])}" target="_blank" rel="noopener">{esc(it["title"])}</a></b>'
            f'{badges(it)}\n'
            + (f'        <p>{esc(it["summary"])}</p>\n' if it["summary"] else '')
            + f'        <span class="src">{esc(it["source"])} — {d_long(dt_of(it))}</span>\n'
            '      </li>')


def render_sections(recent, exclude_ids, now):
    nav, blocks = [], []
    for key, emoji, label, fallback, _w, _p in CATEGORIES:
        sel = [i for i in recent if i["cat"] == key and i["id"] not in exclude_ids]
        sel.sort(key=lambda i: (score(i, now), i["date"]), reverse=True)
        sel = sel[:PER_SECTION]
        nav.append(f'      <li><a href="#{key}">{emoji} {esc(label.split(" & ")[0].split(",")[0])}</a></li>')
        lead = next((i for i in sel if i.get("image")), None)
        if lead:
            fig = ('      <figure>\n'
                   f'        <a href="{esc(lead["link"])}" target="_blank" rel="noopener">'
                   f'{img_tag(lead["image"], fallback, lead["title"])}</a>\n'
                   f'        <figcaption>{esc(lead["title"])} — image : {esc(lead["source"])}</figcaption>\n'
                   '      </figure>\n')
        elif fallback:
            fig = ('      <figure>\n'
                   f'        <img src="{fallback}" alt="" loading="lazy">\n'
                   f'        <figcaption>{esc(label)}</figcaption>\n'
                   '      </figure>\n')
        else:
            fig = ""
        body = ("\n".join(render_li(i) for i in sel) if sel else
                '      <li><p class="empty">Aucune news marquante dans cette catégorie ces 7 derniers jours.</p></li>')
        blocks.append(
            f'  <section id="{key}">\n'
            f'    <h2>{emoji} {esc(label)} <span class="tag">{len(sel)} news · 7 derniers jours</span></h2>\n'
            f'    <div class="cat{"" if fig else " noimg"}">\n{fig}'
            f'      <ul class="news">\n{body}\n      </ul>\n'
            '    </div>\n'
            '  </section>\n')
    return "\n".join(nav), "\n".join(blocks)


def render_rumeurs(recent, now):
    rum = sorted([i for i in recent if i.get("rumor")],
                 key=lambda i: (score(i, now), i["date"]), reverse=True)[:PER_SECTION]
    if not rum:
        return '    <p class="empty">Aucune rumeur notable ces 7 derniers jours.</p>'
    return '    <ul class="news">\n' + "\n".join(render_li(i) for i in rum) + '\n    </ul>'


def render_videos(videos, now):
    def orig(v):
        return v.get("orig_title", v["title"])

    def hardware(v):  # vidéo dont le titre (original) parle de matériel
        return any(p.search(orig(v)) for k in CAT for p in CAT_RE[k])
    recent = [v for v in videos if now - datetime.fromisoformat(v["date"]) <= timedelta(days=VIDEO_DAYS)
              and not EXCLUDE_RE.search(orig(v))]
    recent.sort(key=lambda v: (hardware(v), v["date"]), reverse=True)
    picked, seen = [], set()
    for v in recent:  # une vidéo par chaîne d'abord, puis complète
        if v["channel"] not in seen:
            picked.append(v)
            seen.add(v["channel"])
        if len(picked) == MAX_VIDEOS:
            break
    for v in recent:
        if len(picked) >= MAX_VIDEOS:
            break
        if v not in picked:
            picked.append(v)
    if not picked:
        return '      <p class="empty">Pas de nouvelle vidéo ces 10 derniers jours.</p>'
    cards = []
    for v in picked:
        vid = esc(v["id"])
        cards.append(
            '      <div class="video-card">\n'
            f'        <button class="yt-lite" data-id="{vid}" aria-label="Lire la vidéo : {esc(v["title"])}">'
            f'<img src="https://i.ytimg.com/vi/{vid}/hqdefault.jpg" alt="" loading="lazy" decoding="async">'
            '<span class="play">▶</span></button>\n'
            f'        <div class="vc-body"><b>{esc(v["title"])}</b>'
            f'<p>{esc(v["channel"])} — {d_long(datetime.fromisoformat(v["date"]))} · '
            f'<a href="https://www.youtube.com/watch?v={vid}" target="_blank" rel="noopener">Ouvrir sur YouTube</a></p></div>\n'
            '      </div>')
    return "\n".join(cards)


def week_bounds(monday):
    sunday = monday + timedelta(days=6)
    if monday.month == sunday.month:
        rng = f"du {monday.day} au {sunday.day} {MOIS[sunday.month - 1]} {sunday.year}"
    else:
        rng = (f"du {monday.day} {MOIS[monday.month - 1]}"
               f"{' ' + str(monday.year) if monday.year != sunday.year else ''}"
               f" au {sunday.day} {MOIS[sunday.month - 1]} {sunday.year}")
    return rng


def render_archives(items, cur_monday, now):
    out = []
    for w in range(1, KEEP_WEEKS + 1):
        start = cur_monday - timedelta(weeks=w)
        end = start + timedelta(weeks=1)
        week_items = [i for i in items if start <= paris(dt_of(i)) < end]
        iso = start.isocalendar()
        parts = []
        for key, emoji, label, _f, _w, _p in CATEGORIES:
            sel = sorted([i for i in week_items if i["cat"] == key],
                         key=lambda i: (score(i, now), i["date"]), reverse=True)[:PER_ARCHIVE_CAT]
            if not sel:
                continue
            lis = "\n".join(
                f'          <li><a href="{esc(i["link"])}" target="_blank" rel="noopener">{esc(i["title"])}</a>'
                f'{badges(i)}<span class="src">{esc(i["source"])} · {d_short(dt_of(i))}</span></li>'
                for i in sel)
            parts.append(f'        <h4>{emoji} {esc(label)}</h4>\n        <ul class="mini">\n{lis}\n        </ul>')
        body = "\n".join(parts) or '        <p class="empty">Pas de news archivée pour cette semaine.</p>'
        out.append(
            f'    <details class="week"{" open" if w == 1 else ""}>\n'
            f'      <summary>Semaine {iso[1]} — {week_bounds(start)} '
            f'<span class="tag">{len(week_items)} news</span></summary>\n'
            f'      <div class="week-body">\n{body}\n      </div>\n'
            '    </details>')
    return "\n".join(out)


def pick_une(recent, now):
    ranked = sorted([i for i in recent if i.get("image")],
                    key=lambda i: (score(i, now), i["date"]), reverse=True)
    une, cats, sources = [], set(), set()
    for strict in (True, False):  # catégories et sources différentes d'abord
        for i in ranked:
            if len(une) == 3:
                break
            if i in une:
                continue
            if strict and (i["cat"] in cats or i["source"] in sources):
                continue
            une.append(i)
            cats.add(i["cat"])
            sources.add(i["source"])
    return une


# ----------------------------------------------------------------- principal
def main(argv):
    force = "--force" in argv
    offline = "--offline" in argv
    now = datetime.now(timezone.utc)
    now_p = paris(now)
    cur_monday = (now_p - timedelta(days=now_p.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    iso = now_p.isocalendar()
    edition = f"{iso[0]}-S{iso[1]:02d}"

    old = {"items": [], "videos": [], "edition": None}
    if DATA_FILE.exists():
        old = json.loads(DATA_FILE.read_text(encoding="utf-8"))

    if offline:
        fresh, ok_sources, fresh_videos = [], old.get("sources", []), []
    else:
        fresh, ok_sources = collect_news()
        fresh_videos = collect_videos()
        if not fresh and not old["items"]:
            print("Aucune source n'a répondu : page laissée intacte.")
            return 0

    # fusion + dé-duplication (même lien ou même titre)
    by_id, keys = {}, set()
    for it in old["items"] + fresh:
        it["title"] = re.sub(r"^\((?:PR|Sponsored)\)\s*", "", it["title"], flags=re.I)
        # classement toujours fait sur le texte ORIGINAL (règles FR + EN fiables)
        cat, rumor = classify(it.get("orig_title", it["title"]), it.get("orig_summary", it["summary"]))
        if not cat:
            continue
        it["cat"], it["rumor"] = cat, rumor
        k = title_key(it["title"])
        if it["id"] in by_id:
            if not by_id[it["id"]].get("image") and it.get("image"):
                by_id[it["id"]]["image"] = it["image"]
            continue
        if k in keys:
            continue
        by_id[it["id"]] = it
        keys.add(k)
        keys.add(title_key(it.get("orig_title", it["title"])))

    cutoff = cur_monday - timedelta(weeks=KEEP_WEEKS)
    items = [i for i in by_id.values()
             if cutoff <= paris(dt_of(i)) and dt_of(i) <= now + timedelta(hours=12)]
    items.sort(key=lambda i: i["date"], reverse=True)

    vids = {v["id"]: v for v in fresh_videos + old.get("videos", [])}  # garde la version déjà traduite
    videos = sorted([v for v in vids.values()
                     if now - datetime.fromisoformat(v["date"]) <= timedelta(days=21)],
                    key=lambda v: v["date"], reverse=True)

    translated = 0 if offline else translate_all(items, videos)
    if translated:
        print(f"[ok] Traduction : {translated} textes traduits en français")

    old_ids = {i["id"] for i in old["items"]}
    new_count = len({i["id"] for i in items} - old_ids)
    new_videos = len({v["id"] for v in videos} - {v["id"] for v in old.get("videos", [])})
    template_changed = "GENERATED-BY-ROBOT v2" not in INDEX.read_text(encoding="utf-8")
    if not (force or new_count or new_videos or translated or old.get("edition") != edition
            or template_changed):
        print("Aucune nouveauté : rien n'est modifié (pas de fausse alerte).")
        return 0

    recent = [i for i in items if now - dt_of(i) <= timedelta(days=ROLLING_DAYS)]
    compute_corroboration(items)
    une = pick_une(recent, now)
    nav, sections = render_sections(recent, {i["id"] for i in une}, now)
    sunday = cur_monday + timedelta(days=6)
    week_title = f"Semaine {iso[1]}"
    week_range = (f"Du lundi {cur_monday.day}"
                  f"{' ' + MOIS[cur_monday.month - 1] if cur_monday.month != sunday.month else ''}"
                  f" au dimanche {sunday.day} {MOIS[sunday.month - 1]} {sunday.year} · semaine en cours")
    updated = f"{d_long(now)} à {now_p:%H:%M} (automatique)"
    sources_txt = " · ".join(esc(s) for s in ok_sources) + \
        " — Vidéos : " + " · ".join(esc(c) for c, _ in YOUTUBE)

    page = TEMPLATE.read_text(encoding="utf-8")
    repl = {
        "WEEK_TITLE": week_title, "WEEK_RANGE": week_range, "UPDATED": updated,
        "NAV": nav, "UNE": render_une(une), "SECTIONS": sections,
        "RUMEURS": render_rumeurs(recent, now), "VIDEOS": render_videos(videos, now),
        "ARCHIVES": render_archives(items, cur_monday, now), "SOURCES": sources_txt,
    }
    for k, v in repl.items():
        if f"<!--@{k}@-->" not in page:
            print(f"ERREUR : marqueur {k} absent du gabarit", file=sys.stderr)
            return 1
        page = page.replace(f"<!--@{k}@-->", v)
    INDEX.write_text(page, encoding="utf-8", newline="\n")

    DATA_FILE.write_text(json.dumps({
        "edition": edition, "updated": now.isoformat(timespec="seconds"),
        "sources": ok_sources, "items": items, "videos": videos,
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")

    headline = une[0]["title"] if une else "De nouvelles news sont disponibles"
    LATEST_FILE.write_text(json.dumps({
        "edition": edition, "updated": now.strftime("%Y-%m-%dT%H:%M"),
        "titre": f"{week_title} : {headline}"[:150],
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    sw, n = re.subn(r"const VERSION = '[^']+';",
                    f"const VERSION = '{edition}-{now:%Y%m%dT%H%M}';",
                    SW.read_text(encoding="utf-8"), count=1)
    if n != 1:
        print("ERREUR : constante VERSION introuvable dans sw.js", file=sys.stderr)
        return 1
    SW.write_text(sw, encoding="utf-8", newline="\n")

    print(f"MAJ effectuée : {edition}, {len(items)} news sur 1 mois "
          f"({new_count} nouvelles, {len(recent)} sur 7 jours), {len(videos)} vidéos ({new_videos} nouvelles).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

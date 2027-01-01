"""Reads a shop's product page and turns it into wardrobe details. The person checks them before saving.

The address comes from a person or an AI, so this only ever connects to public internet addresses:
never to Home Assistant, the router or anything else on the home network."""
import base64, http.client, io, ipaddress, json, re, socket, ssl, time, zlib
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit

from PIL import Image, ImageOps
import ai_reader
from db import Invalid

AGENT = "Mozilla/5.0 (compatible; HomeInventory/0.4; +https://github.com/shadibasyuni/home-inventory)"
PAGE_LIMIT, PHOTO_LIMIT = 6 * 1024 * 1024, 15 * 1024 * 1024
BLOCKED = "This shop doesn't let apps read its pages. Take a screenshot of the page and use that instead."
# Last matching word in the product name wins, so "shirt dress" is a dress and "suit jacket" a jacket.
TYPES = [("T-shirt", "t-shirt tshirt tee"), ("Polo", "polo"), ("Shirt", "shirt overshirt"), ("Top", "blouse top camisole vest bodysuit"),
         ("Knitwear", "jumper sweater cardigan knit knitwear sweatshirt hoodie half-zip quarter-zip pullover"),
         ("Trousers", "trouser chino jean legging pant jogger"), ("Skirt", "skirt"), ("Shorts", "shorts"),
         ("Dress", "dress jumpsuit gown"), ("Suit", "suit tuxedo"), ("Jacket", "jacket blazer gilet waistcoat"),
         ("Coat", "coat overcoat parka raincoat mac anorak trench"),
         ("Shoes", "shoe boot trainer loafer derby derbies brogue sandal heel sneaker pump espadrille mule"),
         ("Accessory", "belt scarf tie hat cap glove sock bag sunglasses beanie")]
DEFAULTS = {"Shirt": (1, 3, "work,date"), "Polo": (1, 3, "work,weekend"), "T-shirt": (1, 2, "weekend"), "Top": (1, 3, "weekend,date"),
            "Knitwear": (3, 3, "date,weekend"), "Trousers": (2, 3, "work,weekend"), "Skirt": (1, 3, "work,date"),
            "Shorts": (1, 2, "holiday,weekend"), "Dress": (1, 4, "date,event"), "Suit": (2, 5, "event"), "Jacket": (2, 4, "date,event"),
            "Coat": (4, 3, "work,date,weekend"), "Shoes": (2, 3, "weekend,date"), "Accessory": (0, 3, ""), "Sport": (1, 1, "sport")}
COLOURS = ("light blue,dark blue,pale blue,sky blue,royal blue,navy,blue,teal,dark brown,light brown,brown,tan,camel,stone,beige,cream,ecru,"
           "ivory,off white,white,black,charcoal,light grey,dark grey,mid grey,grey,gray,silver,forest green,dark green,light green,olive,khaki,"
           "sage,green,burgundy,maroon,wine,red,pale pink,light pink,pink,rust,orange,coral,mustard,yellow,gold,lilac,purple,plum,indigo").split(",")


def _public(host, port):
    try:
        found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise Invalid("That website couldn't be found. Check the link.")
    for *_, addr in found:
        ip = ipaddress.ip_address(addr[0].split("%")[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_global or ip.is_multicast:
            raise Invalid("That link doesn't go to a public website.")
    return found[0][4][0]


def _connect(parts, timeout):
    """Connect to the exact address that was checked, so it can't change between the check and the visit."""
    secure = parts.scheme == "https"
    port = parts.port or (443 if secure else 80)
    sock = socket.create_connection((_public(parts.hostname, port), port), timeout=timeout)
    if secure:
        try:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=parts.hostname)
        except BaseException:
            sock.close()
            raise
    conn = http.client.HTTPConnection(parts.hostname, port, timeout=timeout)
    conn.sock = sock
    return conn


def fetch(url, accept, limit):
    """Returns (final address, content type, bytes), following up to 5 redirects."""
    end = time.monotonic() + 25
    for _ in range(6):
        try:
            parts = urlsplit(url.strip())
            ok = parts.scheme in ("http", "https") and parts.hostname and not parts.username and parts.port in (None, 80, 443)
        except ValueError:
            ok = False
        if not ok:
            raise Invalid("Paste a full web address, starting with https://")
        conn = None
        try:
            conn = _connect(parts, 10)
            path = urlunsplit(("", "", parts.path or "/", parts.query, ""))
            path = re.sub(r"[^\x21-\x7e]", lambda m: "".join(f"%{b:02X}" for b in m[0].encode()), path)
            conn.request("GET", path, headers={"User-Agent": AGENT, "Accept": accept, "Accept-Language": "en-GB,en;q=0.8",
                                               "Accept-Encoding": "gzip", "Connection": "close"})
            r = conn.getresponse()
            if r.status in (301, 302, 303, 307, 308) and r.getheader("Location"):
                url = urljoin(url, r.getheader("Location"))
                continue
            if r.status in (401, 403, 405, 429, 503):
                raise Invalid(BLOCKED)
            if r.status in (404, 410):
                raise Invalid("The shop says that page no longer exists.")
            if r.status != 200:
                raise Invalid(f"The shop's website had a problem (code {r.status}). Try again later.")
            raw = bytearray()
            while chunk := r.read(65536):
                raw += chunk
                if len(raw) > limit or time.monotonic() > end:
                    raise Invalid("That page is too big or too slow to read.")
            raw = bytes(raw)
            if r.getheader("Content-Encoding", "").lower() == "gzip":
                d = zlib.decompressobj(31)
                raw = d.decompress(raw, limit)
                if d.unconsumed_tail:
                    raise Invalid("That page is too big or too slow to read.")
            return url, r.getheader("Content-Type", ""), raw
        except (OSError, http.client.HTTPException, zlib.error):
            raise Invalid("The shop's website didn't respond properly. Check the link, or try again later.")
        finally:
            if conn:
                conn.close()
    raise Invalid("That link redirects too many times.")


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta, self.data, self.title, self._in, self._buf = {}, [], "", None, []
        self.words, self.images, self._skip = [], [], 0

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in ("script", "style", "noscript", "svg", "template"):
            self._skip += 1
        elif tag == "img" and len(self.images) < 60:
            src = a.get("src") or a.get("data-src") or a.get("srcset", "").split(" ")[0]
            if src and not src.startswith("data:"):
                self.images.append(src)
        if tag == "meta":
            k = (a.get("property") or a.get("name") or a.get("itemprop") or "").lower()
            if k and a.get("content"):
                self.meta.setdefault(k, a["content"].strip())
        elif tag == "title" or tag == "script" and "ld+json" in a.get("type", "").lower():
            self._in, self._buf = tag, []

    def handle_data(self, d):
        if self._in:
            self._buf.append(d)
        elif not self._skip and d.strip():
            self.words.append(d.strip())

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg", "template"):
            self._skip = max(0, self._skip - 1)
        if tag != self._in:
            return
        text, self._in = "".join(self._buf).strip(), None
        if tag == "title":
            self.title = self.title or text
        else:
            try:
                self.data.append(json.loads(text, strict=False))
            except (ValueError, RecursionError):
                pass


def _is(node, *kinds):
    t = node.get("@type")
    return any(str(x).rsplit("/", 1)[-1] in kinds for x in (t if isinstance(t, list) else [t]))


def _products(node, depth=0):
    if depth > 8:
        return
    if isinstance(node, list):
        for n in node[:200]:
            yield from _products(n, depth + 1)
    elif isinstance(node, dict):
        if _is(node, "Product", "ProductGroup"):
            yield node
        else:
            for k in ("@graph", "mainEntity", "itemListElement", "item"):
                yield from _products(node.get(k), depth + 1)


def _text(v):
    if isinstance(v, list):
        v = v[0] if v else ""
    if isinstance(v, dict):
        v = v.get("name") or v.get("url") or v.get("contentUrl") or v.get("@id") or ""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(v or ""))).strip()


def _price(v):
    m = re.search(r"\d[\d,]*(?:\.\d+)?", str(v or ""))
    n = float(m[0].replace(",", "")) if m else 0
    return round(n, 2) if 0 < n < 100000 else None


def _offer(p):
    for o in (p.get("offers") if isinstance(p.get("offers"), list) else [p.get("offers")]):
        if not isinstance(o, dict):
            continue
        spec = o.get("priceSpecification")
        spec = (spec[0] if isinstance(spec, list) and spec else spec) or {}
        spec = spec if isinstance(spec, dict) else {}
        n = _price(o.get("price") or o.get("lowPrice") or spec.get("price"))
        if n:
            return n, _text(o.get("priceCurrency") or spec.get("priceCurrency")).upper()
    return None, ""


def _bare(url):
    s = urlsplit(url)
    return s.path.rstrip("/"), s.query


def guess_type(name):
    low, best = re.sub(r"\bpolo[ -]shirt", "polo", re.sub(r"\bt[ -]?shirt", "tshirt", name.lower())), (-1, "")
    if re.search(r"\b(running|training|football|tennis|gym|sports?)\b", low):
        return "Sport"
    for kind, words in TYPES:
        for w in words.split():
            for m in re.finditer(rf"\b{re.escape(w)}(?:s|es)?\b", low):
                best = max(best, (m.start(), kind))
    return best[1]


def guess_colour(*texts):
    for t in texts:
        low = re.sub(r"[-_/]+", " ", (t or "").lower())
        hits = [(m.start(), -len(c), c) for c in COLOURS if (m := re.search(rf"\b{c}\b", low))]
        if hits:
            return min(hits)[2].replace("gray", "grey").capitalize()
    return ""


def _open_page(html):
    page = _Page()
    try:
        page.feed(html)
        page.close()
    except (AssertionError, ValueError, RecursionError):
        pass
    return page


def parse(url, html):
    page = _open_page(html)
    m, found = page.meta, list(_products(page.data))
    p = next((x for x in found if _text(x.get("name"))), {})
    variants = [v for v in p.get("hasVariant") or [] if isinstance(v, dict)] if isinstance(p.get("hasVariant"), list) else []
    if variants:
        # Choose the colour the link points at, if the page says which that is.
        same = lambda v: any(_bare(urljoin(url, _text(u))) == _bare(url) for u in (v.get("url"), (v.get("offers") or {}).get("url") if isinstance(v.get("offers"), dict) else None) if u)
        v = next((v for v in variants if same(v)), None)
        p = {**p, **{k: x for k, x in (v or {k: variants[0][k] for k in ("offers", "image") if k in variants[0] and k not in p}).items() if x and k != "name"}}
    name = _text(p.get("name")) or _text(m.get("og:title")) or _text(page.title)
    shop = _text(m.get("og:site_name")) or re.sub(r"^www\.", "", urlsplit(url).hostname or "")
    if not p:
        name = re.split(r"\s+[|–—]\s+", name)[0]
    if not name or re.search(r"access denied|just a moment|robot|captcha|attention required", name, re.I):
        raise Invalid(BLOCKED)
    price, money = _offer(p)
    if not price:
        price = _price(m.get("product:price:amount") or m.get("og:price:amount"))
        money = (m.get("product:price:currency") or m.get("og:price:currency") or "").upper()
    path = urlsplit(url).path
    kind = guess_type(name) or guess_type(_text(p.get("category"))) or guess_type(path.replace("-", " "))
    colour = _text(p.get("color")) or _text(m.get("product:color"))
    colour = colour if 0 < len(colour) <= 40 else guess_colour(name, path)
    warmth, dress, tags = DEFAULTS.get(kind, (2, 3, ""))
    tips = []
    if price and money not in ("GBP", ""):
        tips.append(f"The page's price is in {money}, so it was left out.")
        price = None
    if not kind:
        tips.append("Choose the type.")
    image = _text(p.get("image")) or m.get("og:image:secure_url") or m.get("og:image") or m.get("twitter:image") or ""
    return {"name": name[:120], "brand": (_text(p.get("brand")) or m.get("product:brand", ""))[:80], "shop": shop[:80], "colour": colour,
            "price": price, "category": kind, "warmth": warmth, "formality": dress, "occasions": tags, "link": url[:1000],
            "tips": tips, "image": urljoin(url, image) if image else ""}


def photo(url):
    """The product photo, shrunk to a JPEG, or None. A missing photo never stops the rest."""
    try:
        raw = fetch(url, "image/jpeg,image/png,image/webp", PHOTO_LIMIT)[2]
        with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((1000, 1000))
            im = im.convert("RGBA")
            im = Image.alpha_composite(Image.new("RGBA", im.size, "white"), im).convert("RGB")
        out = io.BytesIO()
        im.save(out, "JPEG", quality=85)
        return out.getvalue()
    except (Invalid, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def _ask_claude(url, html, rules):
    """Claude's reading of the page, keeping the shop's own price, brand and photo where the page states them."""
    page = _open_page(html)
    text = re.sub(r"\s+", " ", " ".join(page.words))
    if re.search(r"access denied|just a moment|captcha|attention required", page.title, re.I):
        raise Invalid(BLOCKED)
    facts = json.dumps({"title": page.title, "meta": {k: v[:400] for k, v in page.meta.items() if re.match(r"og:|product:|twitter:|description$", k)},
                        "products": list(_products(page.data))[:3]}, ensure_ascii=False)[:14000]
    images = [rules["image"]] if rules and rules["image"] else []
    for p in _products(page.data):
        for v in [p, *(p.get("hasVariant") if isinstance(p.get("hasVariant"), list) else [])]:
            got = v.get("image") if isinstance(v, dict) else None
            images += [_text(i) for i in (got if isinstance(got, list) else [got])]
    images = list(dict.fromkeys(urljoin(url, i) for i in images + page.images if i and len(i) < 600))[:25]
    d, image = ai_reader.from_page(url, facts, text[:9000], images)
    shop = rules["shop"] if rules else re.sub(r"^www\.", "", urlsplit(url).hostname or "")
    if rules:
        d["price"], d["brand"] = rules["price"] or d["price"], rules["brand"] or d["brand"]
    return {**d, "shop": shop, "link": url[:1000], "image": image or (images[0] if rules and images else "")}


def look_up(url):
    """Product details plus the photo as bytes."""
    m = re.search(r"https?://\S+", str(url or ""))   # share buttons often add words around the link
    final, kind, raw = fetch(m[0] if m else str(url or ""), "text/html,application/xhtml+xml", PAGE_LIMIT)
    if "html" not in kind.lower():
        raise Invalid("That link isn't a shop page.")
    charset = re.search(r"charset=[\"']?([\w-]+)", kind, re.I)
    try:
        html = raw.decode(charset[1] if charset else "utf-8", "replace")
    except LookupError:
        html = raw.decode("utf-8", "replace")
    try:
        d = parse(final, html)
    except Invalid:
        d = None
        if not ai_reader.ready():
            raise
    if ai_reader.ready():
        try:
            d = _ask_claude(final, html, d)
        except Invalid as e:
            if not d:
                raise
            d["tips"].append(f"Filled in without Claude: {e}")
    return d, photo(d.pop("image")) if d["image"] else (d.pop("image"), None)[1]


def for_page(url):
    d, pic = look_up(url)
    if not pic:
        d["tips"].append("The photo couldn't be fetched, so add your own.")
    return {**d, "photo": "data:image/jpeg;base64," + base64.b64encode(pic).decode() if pic else None}

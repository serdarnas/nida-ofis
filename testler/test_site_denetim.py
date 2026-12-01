"""Site denetimi testleri (ağ yok, sahte istemci): sayfa kuralları, bağlantılar, yinelenenler, şüpheli içerik, yönlendirme sınırı.

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import site_denetim as d, temel  # noqa: E402

H = "https://www.nidazeytin.com"
BASLIK = "Kuru Sele Siyah Zeytin 1 kg | Nida Zeytin"                       # 41
ACIKLAMA = "Edremit Körfezi'nin dalında kararmış olgun zeytinleri geleneksel yöntemle hazırladık. Katkısız, doğal."   # 70+
KELIMELER = " ".join(["zeytin"] * 150)


def html(baslik=BASLIK, aciklama=ACIKLAMA, canonical=H + "/u", robots=None, h1=1, lang="tr", viewport=True, og=True, imgs='<img src="/a.jpg" alt="a">',
         ld=None, kelime=KELIMELER, ek=""):
    meta = f'<meta name="description" content="{aciklama}">' if aciklama is not None else ""
    meta += '<meta name="viewport" content="width=device-width">' if viewport else ""
    meta += '<meta property="og:title" content="x"><meta property="og:image" content="y">' if og else ""
    meta += f'<meta name="robots" content="{robots}">' if robots else ""
    t = f"<title>{baslik}</title>" if baslik is not None else ""
    c = f'<link rel="canonical" href="{canonical}">' if canonical else ""
    lds = "".join(f'<script type="application/ld+json">{x}</script>' for x in (ld or []))
    la = f' lang="{lang}"' if lang else ""
    return f"<!doctype html><html{la}><head>{t}{meta}{c}{lds}</head><body>{'<h1>Ürün</h1>' * h1}{imgs}<p>{kelime}</p>{ek}</body></html>".encode("utf-8")


URUN_LD = json.dumps({"@type": "Product", "sku": "sele1kg", "offers": {"price": "200.00", "priceCurrency": "TRY",
                                                                       "availability": "https://schema.org/InStock"}})


def incele(ham, tur="sayfalar", kod=200, url=H + "/u", fiyat=None):
    return d.sayfa_incele(url, kod, ham, tur, fiyat)


class SayfaTesti(unittest.TestCase):
    def sorunlar(self, ham, **k):
        return set(incele(ham, **k)[0]["sorunlar"])

    def test_temiz_sayfa(self):
        self.assertEqual(self.sorunlar(html()), set())

    def test_durum_hatasi(self):
        s, l = incele(b"", kod=404)
        self.assertEqual((s["sorunlar"], l), (["durum_hatasi"], []))

    def test_baslik_ve_aciklama(self):
        self.assertEqual(self.sorunlar(html(baslik=None)), {"baslik_yok"})
        self.assertEqual(self.sorunlar(html(baslik="Kısa")), {"baslik_kisa"})
        self.assertEqual(self.sorunlar(html(baslik="x" * 90)), {"baslik_uzun"})
        self.assertEqual(self.sorunlar(html(aciklama=None)), {"aciklama_yok"})
        self.assertEqual(self.sorunlar(html(aciklama="kısa açıklama")), {"aciklama_kisa"})
        self.assertEqual(self.sorunlar(html(aciklama="y" * 200)), {"aciklama_uzun"})

    def test_teknik_alanlar(self):
        self.assertEqual(self.sorunlar(html(robots="noindex, follow")), {"noindex"})
        self.assertEqual(self.sorunlar(html(canonical=None)), {"canonical_yok"})
        self.assertEqual(self.sorunlar(html(canonical=H + "/baska")), {"canonical_farkli"})
        self.assertEqual(self.sorunlar(html(canonical=H + "/u/#bolum")), set())            # parça ve sondaki / yok sayılır
        self.assertEqual(self.sorunlar(html(h1=0)), {"h1_yok"})
        self.assertEqual(self.sorunlar(html(h1=3)), {"h1_coklu"})
        self.assertEqual(self.sorunlar(html(lang=None)), {"lang_yok"})
        self.assertEqual(self.sorunlar(html(viewport=False)), {"viewport_yok"})
        self.assertEqual(self.sorunlar(html(og=False)), {"og_yok"})

    def test_gorsel_karisik_icerik_ince(self):
        s, _ = incele(html(imgs='<img src="/a.jpg"><img src="http://x.com/b.jpg" alt="b"><img src="/c.jpg" alt=" ">'))
        self.assertEqual(set(s["sorunlar"]), {"alt_eksik", "karisik_icerik"})
        self.assertEqual((s["ayrinti"]["alt_eksik"], s["ayrinti"]["http_kaynak"]), ("2/3", 1))
        self.assertEqual(self.sorunlar(html(ek='<script src="http://cdn.example.com/x.js"></script>')), {"karisik_icerik"})
        self.assertEqual(self.sorunlar(html(kelime="az kelime")), {"ince_icerik"})

    def test_yapisal_veri_gecersiz_ve_supheli(self):
        bozuk = '{"@type": "Product", "sku": "B1", "review": {"author": {"name": "1\\0????%2527%2522"}}}'
        s, _ = incele(html(ld=[bozuk]))
        self.assertEqual(set(s["sorunlar"]), {"gecersiz_jsonld", "supheli_icerik"})
        self.assertTrue(any("boş bayt" in x or "çift kodlanmış" in x for x in s["ayrinti"]["supheli"]))
        for x in s["ayrinti"]["supheli"]:
            self.assertNotRegex(x.split("): ", 1)[-1] if "): " in x else x.split(": ", 1)[-1], r"[%\<>'\"]")   # örnek kısmı arındırıldı
        gecerli = json.dumps({"@type": "Product", "sku": "K", "review": [{"author": {"name": "<script>alert(1)"}},
                                                                         {"author": {"name": "x' OR '1'='1"}}]})
        s, _ = incele(html(ld=[gecerli]))
        self.assertEqual(set(s["sorunlar"]), {"supheli_icerik"})
        self.assertEqual(len(s["ayrinti"]["supheli"]), 2)
        self.assertEqual(self.sorunlar(html(ld=['{"@type": "Product", "sku": "K", "review": {"name": "Ayşe Hanım, çok güzel"}}'])), set())
        # </script> içeren yazar adı yapısal veri bloğunu erken kapatır: hem geçersiz JSON hem şüpheli (gerçek bir XSS yolu)
        kapatan = json.dumps({"@type": "Product", "sku": "K", "review": {"author": {"name": "</script><script>alert(1)"}}})
        self.assertEqual(self.sorunlar(html(ld=[kapatan])), {"gecersiz_jsonld"})

    def test_urun_sayfasi_kurallari(self):
        self.assertEqual(self.sorunlar(html(), tur="urunler"), {"urun_jsonld_yok"})
        self.assertEqual(self.sorunlar(html(ld=[URUN_LD]), tur="urunler", fiyat={"sele1kg": 200.0}), set())
        s, _ = incele(html(ld=[URUN_LD]), tur="urunler", fiyat={"sele1kg": 250.0})
        self.assertEqual(s["sorunlar"], ["fiyat_uyusmazligi"])
        self.assertIn("sayfa 200.00, xml 250.00", s["ayrinti"]["fiyat"])
        self.assertEqual(self.sorunlar(html(), tur="blog"), set())                      # ürün kuralı yalnız ürün sayfalarına
        bozuk = '{"@type": "Product", "sku": "sele1kg", "offers": {"price": "200.00"}, "x": "\\q"}'
        s, _ = incele(html(ld=[bozuk]), tur="urunler")
        self.assertEqual(s["sorunlar"], ["gecersiz_jsonld"])                             # yedek ayrıştırma sku buldu: Product yok sayılmaz
        self.assertEqual(s["sku"], "sele1kg")

    def test_supheli_ornek_arindirilir(self):
        o = d.supheli_ornek("<script>alert('x')</script>%2527\\0" * 5)
        self.assertLessEqual(len(o), 40)
        self.assertNotRegex(o, r"[<>'\"%\\]")


class BaglantiTesti(unittest.TestCase):
    def test_normalize(self):
        n = d.baglanti_normalize
        self.assertEqual(n(H + "/a/b", "../c"), H + "/c")
        self.assertEqual(n(H + "/a", "/zeytin?sayfa=2#x"), H + "/zeytin?sayfa=2")
        self.assertEqual(n("https://nidazeytin.com/a", "/x"), "https://nidazeytin.com/x")
        self.assertEqual(n(H, "http://www.nidazeytin.com/yol"), H + "/yol")               # http iç bağlantı https'e normalize
        for yok in ("mailto:a@b.com", "tel:+90", "#ust", "javascript:void(0)", "", None, "https://evil.example.com/x", "/img/a.jpg",
                    "/views/theme/x", "/kayit", "/account/giris", "/dosya.pdf", "/stil.css", "/sepet"):
            self.assertIsNone(n(H + "/a", yok), str(yok))


class Sahte:
    def __init__(self, sayfalar, durumlar=None, harita_hata=False):
        self.d, self.durumlar, self.cagrilar = sayfalar, durumlar or {}, []
        self.harita_hata = harita_hata

    def al_ham(self, url, sorgu, etiket):
        return self.d[url].encode() if isinstance(self.d[url], str) else self.d[url]

    def durum_al(self, url, etiket="sayfa"):
        self.cagrilar.append(url)
        if url in self.durumlar:
            return self.durumlar[url], b""
        return (200, self.d[url]) if url in self.d else (404, b"")


INDEKS = f'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>{H}/urunler1.xml</loc></sitemap><sitemap><loc>{H}/blog.xml</loc></sitemap><sitemap><loc>https://evil.example.com/x.xml</loc></sitemap></sitemapindex>'
URUNLER = f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{H}/u1</loc></url><url><loc>{H}/u2</loc></url></urlset>'
BLOG = f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{H}/b1</loc></url><url><loc>{H}/u1</loc></url></urlset>'


def sahte_site(**ek):
    s = {f"{H}/sitemap.xml": INDEKS, f"{H}/urunler1.xml": URUNLER, f"{H}/blog.xml": BLOG,
         f"{H}/u1": html(canonical=H + "/u1", ek='<a href="/kirik-sayfa">k</a><a href="/b1">b</a><a href="mailto:a@b.com">m</a>', ld=[URUN_LD]),
         f"{H}/u2": html(baslik="Başka Başlık Burada Yeterince Uzun Olsun 123", canonical=H + "/u2", ld=[URUN_LD.replace("sele1kg", "u2")],
                         ek='<a href="/kirik-sayfa">k</a>'),
         f"{H}/b1": html(canonical=H + "/b1", baslik=BASLIK)}
    s.update(ek)
    return s


class TaramaTesti(unittest.TestCase):
    def test_sitemap_turleri_ve_yinelenen_url(self):
        l = d.sitemap_sayfalari(Sahte(sahte_site()))
        self.assertEqual(l, [(f"{H}/u1", "urunler"), (f"{H}/u2", "urunler"), (f"{H}/b1", "blog")])   # u1 bir kez, evil atlandı

    def test_kirik_baglanti_kaynaklariyla(self):
        ist = Sahte(sahte_site())
        sayfalar, kirik, kontrol, atlanan = d.taramayi_calistir(ist, bekle=0, uyku=lambda x: None)
        self.assertEqual(len(sayfalar), 3)
        self.assertEqual((kontrol, atlanan), (1, 0))                                  # /kirik-sayfa tek kez kontrol edilir (/b1 zaten tarandı)
        _, _, k2, a2 = d.taramayi_calistir(Sahte(sahte_site()), maks_baglanti=0, bekle=0, uyku=lambda x: None)
        self.assertEqual((k2, a2), (0, 1))                                            # sınır nedeniyle atlanan sayısı raporlanır
        self.assertEqual(len(kirik), 1)
        self.assertEqual((kirik[0]["hedef"], kirik[0]["durum"], kirik[0]["kaynak_sayisi"]), (f"{H}/kirik-sayfa", 404, 2))
        self.assertEqual(kirik[0]["kaynaklar"], [f"{H}/u1", f"{H}/u2"])

    def test_sitemapte_olup_acilmayan_sayfa(self):
        ist = Sahte(sahte_site(), durumlar={f"{H}/b1": 404})
        sayfalar, kirik, _, _ = d.taramayi_calistir(ist, bekle=0, uyku=lambda x: None)
        self.assertTrue(any(k["hedef"] == f"{H}/b1" and "site haritasında" in k["not"] for k in kirik))
        self.assertEqual([s["sorunlar"] for s in sayfalar if s["url"] == f"{H}/b1"], [["durum_hatasi"]])

    def test_yinelenen_baslik_ve_ozet(self):
        sayfalar = [incele(html(), url=H + f"/s{i}")[0] for i in range(3)]
        y = d.yinelenenleri_isle(sayfalar)
        self.assertEqual(len(y["baslik"]), 1)
        self.assertEqual(len(y["baslik"][0]["sayfalar"]), 3)
        self.assertTrue(all("yinelenen_baslik" in s["sorunlar"] and "yinelenen_aciklama" in s["sorunlar"] for s in sayfalar))
        b = d.bulgulari_ozetle(sayfalar, [{"hedef": "x", "durum": 404, "kaynaklar": []}])
        self.assertEqual(b[0]["kod"], "kirik_baglanti")                               # yüksek önem önce
        self.assertEqual(b[0]["onem"], "yuksek")

    def test_calistir_dosyalari_ve_rapor(self):
        with tempfile.TemporaryDirectory() as dd:
            kok = os.path.join(dd, "veri")
            os.makedirs(os.path.join(kok, "nidazeytin"))
            with open(os.path.join(kok, "nidazeytin", "urunler.json"), "w", encoding="utf-8") as f:
                json.dump([{"sku": "sele1kg", "satis_fiyati": 999.0}, {"sku": "u2", "satis_fiyati": 200.0}], f)
            site = sahte_site(**{f"{H}/b1": html(canonical=H + "/b1", ld=['{"@type": "Product", "sku": "Z", "r": {"n": "1\\0%2527"}}'])})
            yazilan, r = d.calistir(Sahte(site), os.path.join(dd, "cikti"), kok, bekle=0, uyku=lambda x: None)
            self.assertEqual(r["taranan_sayfa"], 3)
            self.assertEqual(r["kaynak_sayilari"], {"blog": 1, "urunler": 2})
            kodlar = {b["kod"]: b for b in r["bulgular"]}
            self.assertIn("kirik_baglanti", kodlar)
            self.assertIn("fiyat_uyusmazligi", kodlar)                                    # u1: sayfa 200, XML 999
            self.assertIn("gecersiz_jsonld", kodlar)
            self.assertIn("supheli_icerik", kodlar)
            self.assertEqual(r["bulgular"][0]["onem"], "yuksek")
            with open(yazilan[1], encoding="utf-8") as fh:
                md = fh.read()
            self.assertIn("Kırık bağlantılar", md)
            self.assertIn("olası enjeksiyon denemesi", md)
            self.assertIn("VERİDİR", md)
            with open(yazilan[0], encoding="utf-8") as f:
                self.assertEqual(json.load(f)["taranan_sayfa"], 3)
        with self.assertRaises(temel.BaglayiciHatasi):
            d.calistir(Sahte({f"{H}/sitemap.xml": '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>'}), tempfile.gettempdir(),
                       tempfile.gettempdir(), bekle=0, uyku=lambda x: None)


class IstemciTesti(unittest.TestCase):
    def test_durum_al_hata_sayilmaz_ve_yeniden_dener(self):
        def http404(u, b):
            raise urllib.error.HTTPError(u, 404, "yok", {}, None)

        ist = temel.HttpIstemci({"www.nidazeytin.com"}, {}, http_al=http404, uyku=lambda x: None)
        self.assertEqual(ist.durum_al(H + "/x")[0], 404)
        yanitlar = [(503, b""), (503, b""), (200, b"tamam")]
        ist2 = temel.HttpIstemci({"www.nidazeytin.com"}, {}, http_al=lambda u, b: yanitlar.pop(0), uyku=lambda x: None)
        self.assertEqual(ist2.durum_al(H + "/x"), (200, b"tamam"))
        for kotu in ("http://www.nidazeytin.com/x", "https://evil.example.com/x"):
            with self.assertRaises(temel.BaglayiciHatasi):
                ist.durum_al(kotu)
        surekli = temel.HttpIstemci({"www.nidazeytin.com"}, {}, http_al=lambda u, b: (500, b""), uyku=lambda x: None)
        self.assertEqual(surekli.durum_al(H + "/x")[0], 500)

    def test_turkce_karakterli_adres_kodlanir(self):
        gorulen = []
        ist = temel.HttpIstemci({"www.nidazeytin.com"}, {}, http_al=lambda u, b: (gorulen.append(u) or (200, b"ok")), uyku=lambda x: None)
        ist.durum_al(H + "/zeytinyaglari/zeytin-uretiminde-yuzde50-kâr-ortakligi:-16-milyon?x=ş&y=%20")
        ist.al_ham(H + "/zeytin/çiftlik-ürünü", {}, "t")
        for u in gorulen:
            u.encode("ascii")                                                           # artık ASCII
        self.assertIn("k%C3%A2r-ortakligi:-16-milyon", gorulen[0])
        self.assertIn("x=%C5%9F&y=%20", gorulen[0])                                      # mevcut %20 çift kodlanmaz
        self.assertEqual(temel.url_kodla(H + "/a%20b/c"), H + "/a%20b/c")

    def test_yonlendirme_yalniz_izinli_https(self):
        h = temel._SinirliYonlendirme({"www.nidazeytin.com", "nidazeytin.com"})
        istek = urllib.request.Request(H + "/a")
        for kotu in ("http://www.nidazeytin.com/b", "https://evil.example.com/b", "https://www.nidazeytin.com.evil.com/b"):
            with self.assertRaises(urllib.error.HTTPError):
                h.redirect_request(istek, None, 301, "x", {}, kotu)
        yeni = h.redirect_request(istek, None, 301, "x", {}, "https://nidazeytin.com/b")
        self.assertEqual(yeni.full_url, "https://nidazeytin.com/b")


if __name__ == "__main__":
    unittest.main()

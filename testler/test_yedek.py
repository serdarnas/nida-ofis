"""Yedek/geri yükleme testleri: zip, manifest, sır dosyası hariç, zip-slip, hash doğrulama, saklama sınırı, zamanlayıcı bağlantısı.

python -m unittest discover -s testler -v
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import yedek as y  # noqa: E402
import zamanlayici as z  # noqa: E402

SIMDI = datetime(2026, 12, 2, 10, 0, 0)
SIR = "SUPER-GIZLI-ANAHTAR"


class Temel(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.kok = self.t.name

    def yaz(self, yol, icerik="x"):
        p = os.path.join(self.kok, *yol.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(icerik if isinstance(icerik, bytes) else icerik.encode("utf-8"))

    def oku(self, yol):
        with open(os.path.join(self.kok, *yol.split("/")), "rb") as f:
            return f.read()

    def doldur(self):
        for yol, ic in (("veri/urunler.local.csv", "sku,birim_maliyet_tl\nA1,60\n"), ("veri/analiz.json", '{"hedef_marj": 0.2}'), ("veri/teklif.json", "{}"),
                        ("veri/ithal/trendyol/hakedis.csv", "a;b\n1;2\n"), ("hafiza/web-seo.md", "- [2026-12-01] not"), ("durum/oneriler.json", '{"oneriler": []}'),
                        ("cikti/teklifler/T-1-otel.html", "<html>"), ("zamanlama.json", '{"etkin": true}'),
                        # yedeğe GİRMEMESİ gerekenler:
                        (".env", f"TRENDYOL_API_SECRET={SIR}\n"), (".env.local", SIR), ("hafiza/gizli.txt", "x"), ("durum/oneriler.lock", ""), ("durum/x.tmp", "x"),
                        ("veri/urunler.csv", "sku\n"), ("veri/trendyol/ozet.json", "{}"), ("cikti/seo/a.csv", "x"), ("baglayicilar/x.py", "kod")):
            self.yaz(yol, ic)


class GunlukTesti(Temel):
    def test_yoksa_alir_tazeyse_almaz_eskiyse_yeniler(self):
        self.doldur()
        t0 = datetime(2026, 12, 1, 3, 0, 0)
        self.assertTrue(y.gunluk_gerekirse(self.kok, simdi=t0))                       # hiç yedek yok -> alır
        self.assertIsNone(y.gunluk_gerekirse(self.kok, simdi=t0 + timedelta(hours=5)))   # taze -> almaz
        self.assertTrue(y.gunluk_gerekirse(self.kok, simdi=t0 + timedelta(hours=25)))    # 24 saatten eski -> yeniler

    def test_yedeklenecek_dosya_yoksa_none(self):
        self.assertIsNone(y.gunluk_gerekirse(self.kok, simdi=datetime(2026, 12, 1)))


class YolTesti(unittest.TestCase):
    def test_varsayilan_kok_kalici_veri_koku(self):
        # Docker'da veri /app/data altındadır; yedek repo klasörüne bakarsa boş kalır ve yedekler redeploy'da silinir
        import ortak
        self.assertEqual(y.KOK, ortak.DATA_KOK)

    def test_izinli_yol(self):
        for ok in ("veri/urunler.local.csv", "veri/analiz.json", "zamanlama.json", "veri/ithal/pttavm/siparisler.xlsx", "hafiza/x.md", "durum/oneriler.json", "cikti/teklifler/T-1.html"):
            self.assertTrue(y.izinli_yol(ok), ok)
        for kotu in (".env", "veri/.env", ".env.local", "../x", "veri/../.env", "/etc/passwd", "C:\\x", "C:/x", "veri/ithal/../../.env", "hafiza/x.txt",
                     "durum/a.lock", "durum/a.tmp", "durum/oneriler.json.tmp", "baglayicilar/x.py", "veri/urunler.csv", "veri/trendyol/ozet.json", "", "durum"):
            self.assertFalse(y.izinli_yol(kotu), kotu)


class OlusturTesti(Temel):
    def test_icerik_ve_manifest_ve_sir_yok(self):
        self.doldur()
        zip_yolu = y.olustur(self.kok, simdi=SIMDI)
        self.assertEqual(os.path.basename(zip_yolu), "ofis-yedek-20261202-100000.zip")
        with zipfile.ZipFile(zip_yolu) as zf:
            adlar = set(zf.namelist())
            m = json.loads(zf.read("manifest.json"))
            self.assertEqual(adlar - {"manifest.json"}, {"veri/urunler.local.csv", "veri/analiz.json", "veri/teklif.json", "veri/ithal/trendyol/hakedis.csv", "hafiza/web-seo.md",
                                                         "durum/oneriler.json", "cikti/teklifler/T-1-otel.html", "zamanlama.json"})
            for d in m["dosyalar"]:
                self.assertEqual(hashlib.sha256(zf.read(d["yol"])).hexdigest(), d["sha256"])
            self.assertIn(".env", m["uyari"])
            toplam = b"".join(zf.read(n) for n in zf.namelist())
        self.assertNotIn(SIR.encode(), toplam)                                          # sır hiçbir yerde yok
        self.assertEqual(y.yedeklenecekler(self.kok), sorted(adlar - {"manifest.json"}))

    def test_dosya_yoksa_none_ve_gecici_kalmaz(self):
        self.assertIsNone(y.olustur(self.kok, simdi=SIMDI))
        self.yaz(".env", SIR)                                                           # yalnız sır varsa yine yedek yok
        self.assertIsNone(y.olustur(self.kok, simdi=SIMDI))
        self.yaz("veri/analiz.json", "{}")
        y.olustur(self.kok, simdi=SIMDI)
        self.assertEqual([f for f in os.listdir(os.path.join(self.kok, "yedekler")) if f.endswith(".tmp")], [])

    def test_saklama_yalniz_kendi_desenini_siler(self):
        self.yaz("veri/analiz.json", "{}")
        self.yaz("yedekler/notlarim.txt", "silinmez")
        self.yaz("yedekler/ofis-yedek-eski.zip", "desene uymaz: silinmez")
        for i in range(12):
            y.olustur(self.kok, simdi=SIMDI + timedelta(minutes=i), sakla=10)
        l = y.listele(self.kok)
        self.assertEqual(len(l), 10)
        self.assertEqual(l[0]["zaman"], "2026-12-02T10:02:00")                           # en eski 2 yedek silindi
        self.assertTrue(os.path.isfile(os.path.join(self.kok, "yedekler", "notlarim.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.kok, "yedekler", "ofis-yedek-eski.zip")))

    def test_son_yedek(self):
        self.assertEqual(y.son_yedek(self.kok, simdi=SIMDI), {"var": False, "yas_saat": None, "dosya": None})
        self.yaz("veri/analiz.json", "{}")
        y.olustur(self.kok, simdi=SIMDI - timedelta(hours=5))
        s = y.son_yedek(self.kok, simdi=SIMDI)
        self.assertEqual((s["var"], s["yas_saat"], s["adet"]), (True, 5.0, 1))


class GeriYuklemeTesti(Temel):
    def hazirla(self):
        self.doldur()
        return y.olustur(self.kok, simdi=SIMDI)

    def test_plan_yazmaz_onayla_yazar_ve_ezilenleri_korur(self):
        zip_yolu = self.hazirla()
        self.yaz("veri/urunler.local.csv", "sku,birim_maliyet_tl\nA1,999\n")            # sonradan bozuldu
        os.remove(os.path.join(self.kok, "veri", "teklif.json"))                         # silindi
        once = self.oku("veri/urunler.local.csv")
        plan = y.geri_yukle(zip_yolu, self.kok, onayla=False, simdi=SIMDI)
        self.assertEqual((plan["degisecek"], plan["yeni"]), (["veri/urunler.local.csv"], ["veri/teklif.json"]))
        self.assertEqual(len(plan["ayni"]), 6)
        self.assertEqual(self.oku("veri/urunler.local.csv"), once)                       # plan hiçbir şey yazmadı
        self.assertFalse(os.path.isfile(os.path.join(self.kok, "veri", "teklif.json")))
        plan = y.geri_yukle(zip_yolu, self.kok, onayla=True, simdi=SIMDI)
        self.assertEqual(self.oku("veri/urunler.local.csv"), b"sku,birim_maliyet_tl\nA1,60\n")
        self.assertTrue(os.path.isfile(os.path.join(self.kok, "veri", "teklif.json")))
        kopya = os.path.join(self.kok, plan["ezilen_dosyalarin_kopyasi"], "veri", "urunler.local.csv")
        with open(kopya, "rb") as f:
            self.assertEqual(f.read(), once)                                             # ezilen dosya önce kopyalandı
        self.assertEqual(self.oku(".env"), f"TRENDYOL_API_SECRET={SIR}\n".encode())     # sır dosyasına hiç dokunulmadı

    def _kotu_zip(self, dosyalar, manifest_dosyalar):
        yol = os.path.join(self.kok, "kotu.zip")
        with zipfile.ZipFile(yol, "w") as zf:
            zf.writestr("manifest.json", json.dumps({"dosyalar": manifest_dosyalar}))
            for ad, ic in dosyalar.items():
                zf.writestr(ad, ic)
        return yol

    def test_bozuk_ve_zararli_yedekler_reddedilir(self):
        h = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
        for ad, dosyalar, m, parca in (
                ("zip-slip", {"../kacak.txt": b"x"}, [{"yol": "../kacak.txt", "sha256": h(b"x")}], "izinsiz yol"),
                ("env", {".env": b"x"}, [{"yol": ".env", "sha256": h(b"x")}], "izinsiz yol"),
                ("mutlak", {"/tmp/x": b"x"}, [{"yol": "/tmp/x", "sha256": h(b"x")}], "izinsiz yol"),
                ("izinsiz konum", {"baglayicilar/x.py": b"x"}, [{"yol": "baglayicilar/x.py", "sha256": h(b"x")}], "izinsiz yol"),
                ("hash", {"veri/analiz.json": b"{}"}, [{"yol": "veri/analiz.json", "sha256": "0" * 64}], "özet uyuşmuyor"),
                ("eksik üye", {}, [{"yol": "veri/analiz.json", "sha256": h(b"{}")}], "zip içinde yok")):
            self.yaz("veri/analiz.json", '{"orijinal": true}')
            with self.assertRaises(y.YedekHatasi, msg=ad) as cm:
                y.geri_yukle(self._kotu_zip(dosyalar, m), self.kok, onayla=True, simdi=SIMDI)
            self.assertIn(parca, str(cm.exception))
            self.assertEqual(self.oku("veri/analiz.json"), b'{"orijinal": true}')        # hiçbir şey yazılmadı
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.kok), "kacak.txt")))
        yol = os.path.join(self.kok, "manifestsiz.zip")
        with zipfile.ZipFile(yol, "w") as zf:
            zf.writestr("baska.txt", "x")
        with self.assertRaises(y.YedekHatasi):
            y.geri_yukle(yol, self.kok)
        with open(os.path.join(self.kok, "zip-degil.zip"), "wb") as f:
            f.write(b"bu zip degil")
        with self.assertRaises(y.YedekHatasi):
            y.geri_yukle(os.path.join(self.kok, "zip-degil.zip"), self.kok)

    def test_onaysiz_degisiklik_sayisi_ayni_ise_kopya_yok(self):
        zip_yolu = self.hazirla()
        plan = y.geri_yukle(zip_yolu, self.kok, onayla=True, simdi=SIMDI)
        self.assertEqual((plan["yeni"], plan["degisecek"], plan["ezilen_dosyalarin_kopyasi"]), ([], [], None))


class ZamanlayiciYedekTesti(unittest.TestCase):
    def kur(self, yedek_fn):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.olaylar, self.simdi = [], [datetime(2026, 12, 1, 9, 0)]
        return z.Zamanlayici(ayar_fn=lambda: z._birlestir(z.VARSAYILAN, {"etkin": True}), gorev_baslat=lambda *a, **k: None, olay_yaz=self.olaylar.append,
                             calistir=lambda c, t: (0, ""), simdi_fn=lambda: self.simdi[0], veri_kok=os.path.join(self.t.name, "veri"),
                             durum_dosyasi=os.path.join(self.t.name, "durum.json"), gunluk_dizin=os.path.join(self.t.name, "gunluk"), ortam={},
                             oneri_dizin=os.path.join(self.t.name, "oneri"), aylik_dizin=os.path.join(self.t.name, "aylik"), katalog={}, hafizaya=False,
                             yedek_fn=yedek_fn)

    def test_gunde_bir_kez_hata_dusurmez_varsayilan_kapali(self):
        cagrilar = []
        zm = self.kur(lambda simdi: cagrilar.append(simdi) or "C:/x/ofis-yedek-1.zip")
        self.assertEqual(zm.tik()["yedek"], "ofis-yedek-1.zip")
        self.assertEqual(zm.tik().get("yedek"), None)                                    # aynı gün ikinci kez yok
        self.simdi[0] = datetime(2026, 12, 2, 9, 0)
        zm.tik()
        self.assertEqual(len(cagrilar), 2)                                               # ertesi gün yeniden
        self.assertTrue(any(o.get("alt") == "yedek" for o in self.olaylar))
        def patlayan(simdi):
            raise OSError("disk dolu")
        zm = self.kur(patlayan)
        self.assertEqual(zm.tik()["yedek"], "hata: OSError")                              # yedek hatası zamanlayıcıyı düşürmez
        self.assertTrue(any(o.get("alt") == "hata" and "yedek" in o.get("detay", "") for o in self.olaylar))
        self.assertNotIn("yedek", self.kur(None).tik())                                  # yedek_fn verilmezse hiç yedeklemez (testler gerçek klasöre yazmaz)


if __name__ == "__main__":
    unittest.main()

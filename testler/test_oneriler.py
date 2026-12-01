"""Karar defteri testleri (öneri akışı, sipariş defteri, ölçüm, aylık özet, API): ağ/model yok, geçici dizinler.

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ortak  # noqa: E402
import oneriler as o  # noqa: E402

SIMDI = datetime(2026, 12, 20, 9, 0)


class Temel(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.d = os.path.join(self.t.name, "durum")
        self.kok = os.path.join(self.t.name, "veri")
        self.hafiza = os.path.join(self.t.name, "hafiza")
        os.makedirs(self.kok)
        p = mock.patch.object(ortak, "HAFIZA_DIZINI", self.hafiza)
        p.start()
        self.addCleanup(p.stop)

    def defter(self, satirlar, kapsam="2026-11-01", kanal="trendyol"):
        """satirlar: (tarih, sku, adet, tutar, durum)"""
        d = {"siparisler": {}, "kapsam_baslangic": {kanal: kapsam}}
        for i, (t, sku, adet, tutar, durum) in enumerate(satirlar):
            d["siparisler"][f"{kanal}:{i}"] = {"k": kanal, "t": t, "d": durum, "tutar": tutar, "s": [[sku, adet, tutar]]}
        o._yaz("siparis_defteri.json", d, self.d)
        return d

    def uygulanmis(self, kanal="trendyol", sku=("NZ-YAG-EH-1L",), uyg="2026-12-01", **ek):
        ids = o.kaydet("pazaryeri-tr", "k1", [{"baslik": "Fiyatı düşür", "tur": "fiyat", "kanal": kanal, "sku": list(sku)}],
                       simdi=SIMDI, dizin=self.d)
        o.karar(ids[0], "onayla", dizin=self.d)
        return o.uygulandi(ids[0], uyg, simdi=SIMDI, dizin=self.d, veri_kok=self.kok, **ek)


class OneriAkisiTesti(Temel):
    def test_oneri_blogu_ayrilir_ve_kaydedilir(self):
        metin = ("Kısa özet.\n<oneriler>[{\"baslik\": \"Fiyatı 170 TL'ye çek\", \"tur\": \"fiyat\", \"kanal\": \"trendyol\", "
                 "\"sku\": [\"NZ-YAG-EH-1L\"], \"beklenen_etki\": \"marj %15\"}, {\"baslik\": \"x\", \"tur\": \"saçma\", \"kanal\": \"yok\"}]</oneriler>")
        temiz, idler = o.cikti_kaydi("pazaryeri-tr", "k1", metin, "cikti/pazaryeri-tr/k1.md", SIMDI, self.d)
        self.assertEqual(temiz, "Kısa özet.")
        self.assertEqual(len(idler), 2)
        l = o.liste(self.d)
        self.assertEqual((l[0]["tur"], l[0]["kanal"], l[0]["durum"]), ("fiyat", "trendyol", "bekliyor"))
        self.assertEqual((l[1]["tur"], l[1]["kanal"]), ("diger", None))       # geçersiz tür/kanal normalize
        self.assertTrue(o.ID_DESENI.match(l[0]["id"]))

    def test_blok_yoksa_ya_da_bozuksa_tek_genel_kayit(self):
        for metin in ("# Haftalık plan\nicerik", "x <oneriler>{bozuk</oneriler>", "<oneriler>[]</oneriler>"):
            _, idler = o.cikti_kaydi("sosyal-medya", metin[:5], metin, None, SIMDI, self.d)
            self.assertEqual(len(idler), 1)
        self.assertTrue(all(x["tur"] == "genel" for x in o.liste(self.d)))
        self.assertIn("Haftalık plan", o.liste(self.d)[0]["baslik"])

    def test_tekrar_ve_ust_sinir(self):
        l = [{"baslik": f"öneri {i}"} for i in range(9)]
        self.assertEqual(len(o.kaydet("a", "k1", l, simdi=SIMDI, dizin=self.d)), o.MAKS_ONERI_KOSU)
        self.assertEqual(o.kaydet("a", "k1", l, simdi=SIMDI, dizin=self.d), [])     # aynı koşu+başlık tekrar eklenmez

    def test_kararlar_ve_gecis_kurallari(self):
        i = o.kaydet("a", "k1", [{"baslik": "x", "kanal": "n11"}], simdi=SIMDI, dizin=self.d)[0]
        with self.assertRaises(ValueError):
            o.uygulandi(i, dizin=self.d, simdi=SIMDI, veri_kok=self.kok)          # onaysız uygulanamaz
        self.assertEqual(o.karar(i, "onayla", "tamam", dizin=self.d)["durum"], "onaylandi")
        self.assertEqual(o.karar(i, "ac", baslik="Yeni başlık", dizin=self.d)["baslik"], "Yeni başlık")
        self.assertEqual(o.karar(i, "reddet", dizin=self.d)["durum"], "reddedildi")
        with self.assertRaises(ValueError):
            o.karar(i, "onayla", dizin=self.d)                                      # reddedilen doğrudan onaylanamaz
        self.assertEqual(o.karar(i, "ac", dizin=self.d)["durum"], "bekliyor")
        with self.assertRaises(ValueError):
            o.karar(i, "sil", dizin=self.d)
        with self.assertRaises(KeyError):
            o.karar("o-20260101-000000-abcd", "onayla", dizin=self.d)

    def test_gelecek_tarihli_uygulama_reddedilir(self):
        i = o.kaydet("a", "k1", [{"baslik": "x", "kanal": "n11"}], simdi=SIMDI, dizin=self.d)[0]
        o.karar(i, "onayla", dizin=self.d)
        with self.assertRaises(ValueError):
            o.uygulandi(i, "2027-01-01", simdi=SIMDI, dizin=self.d, veri_kok=self.kok)

    def test_karne(self):
        for n, d in enumerate(("onayla", "reddet", None)):
            i = o.kaydet("a", f"k{n}", [{"baslik": f"b{n}"}], simdi=SIMDI, dizin=self.d)[0]
            if d:
                o.karar(i, d, dizin=self.d)
        k = o.karne(dizin=self.d)["a"]
        self.assertEqual((k["onerilen"], k["onaylanan"], k["reddedilen"], k["uygulanan"]), (3, 1, 1, 0))


class DefterTesti(Temel):
    def siparisler(self, kanal, satirlar):
        yol = os.path.join(self.kok, kanal)
        os.makedirs(yol, exist_ok=True)
        with open(os.path.join(yol, "siparisler.json"), "w", encoding="utf-8") as f:
            json.dump(satirlar, f)

    def p(self, no, tarih, durum="Delivered", sku="TY-1", adet=1, tutar=100.0):
        return {"siparis_no": no, "paket_id": no, "tarih": tarih, "durum": durum, "odenen_tutar": tutar,
                "customer": "GIZLI", "satirlar": [{"sku": sku, "barkod": "", "adet": adet, "tutar": tutar}]}

    def test_guncelleme_tekillestirir_eslestirir_ve_durumu_gunceller(self):
        katalog = {"NZ-YAG-EH-1L": {"sku": "NZ-YAG-EH-1L", "trendyol_kodu": "TY-1", "barkod": ""}}
        self.siparisler("trendyol", [self.p("A", "2026-11-20T10:00:00"), self.p("B", "20.11.2026"), self.p("C", "yok")])
        s = o.defter_guncelle(self.d, self.kok, katalog)
        self.assertEqual(s, {"eklenen": 2, "guncellenen": 0, "tarihsiz": 1})
        self.siparisler("trendyol", [self.p("A", "2026-11-20T10:00:00", durum="Cancelled"), self.p("D", "2026-11-25")])
        s = o.defter_guncelle(self.d, self.kok, katalog)
        self.assertEqual((s["eklenen"], s["guncellenen"]), (1, 1))
        d = o.defter_oku(self.d)
        self.assertEqual(len(d["siparisler"]), 3)                                   # A, B, D: tekrar çoğalmadı
        self.assertEqual(d["siparisler"]["trendyol:A"]["d"], "Cancelled")           # durum güncellendi
        self.assertEqual(d["siparisler"]["trendyol:A"]["s"][0][0], "NZ-YAG-EH-1L")  # kanal kodu kataloğa eşlendi
        self.assertEqual(d["kapsam_baslangic"]["trendyol"], "2026-11-20")
        self.assertNotIn("GIZLI", json.dumps(d))                                    # müşteri verisi defterde yok

    def test_satis_penceresi(self):
        d = self.defter([("2026-12-01", "A", 2, 200, "Delivered"), ("2026-12-02", "B", 1, 50, "Delivered"),
                         ("2026-12-02", "A", 5, 500, "Cancelled"), ("2026-12-03", "A", 1, 90, "Returned"),
                         ("2026-12-10", "A", 3, 300, "Shipped"), ("2026-11-30", "A", 9, 900, "Delivered")])
        p = o.satis_penceresi(d, "trendyol", ["A"], date(2026, 12, 1), date(2026, 12, 10))
        self.assertEqual((p["adet"], p["ciro"], p["siparis"], p["iptal_siparis"]), (2, 200.0, 1, 1))   # bitiş hariç, iptal/iade sayılmaz
        self.assertEqual(p["gun"], 9)
        tum = o.satis_penceresi(d, "trendyol", [], date(2026, 12, 1), date(2026, 12, 11))
        self.assertEqual(tum["adet"], 6)
        kisit = o.satis_penceresi(d, "trendyol", [], date(2026, 10, 1), date(2026, 12, 1))
        self.assertEqual(kisit["gun"], 30)                                           # kapsam 11/01'den başladığı için kırpıldı


class OlcumTesti(Temel):
    def doldur(self, once_adet, sonra_adet, kapsam="2026-11-01"):
        satirlar = [((date(2026, 12, 1) + timedelta(days=i)).isoformat(), "NZ-YAG-EH-1L", sonra_adet, sonra_adet * 100.0, "Delivered")
                    for i in range(-14, 14) if i >= 0] + \
                   [((date(2026, 12, 1) + timedelta(days=i)).isoformat(), "NZ-YAG-EH-1L", once_adet, once_adet * 100.0, "Delivered")
                    for i in range(-14, 0)]
        return self.defter(satirlar, kapsam)

    def test_iyilesti_kotulesti_belirsiz(self):
        for once, sonra, beklenen, degisim in ((1, 2, "iyilesti", 1.0), (2, 1, "kotulesti", -0.5), (10, 10, "belirsiz", 0.0)):
            self.doldur(once, sonra)
            o._yaz("oneriler.json", {"oneriler": []}, self.d)
            oneri = self.uygulanmis(uyg="2026-12-01")
            self.assertTrue(oneri["uygulama"]["taban"]["olculebilir"])
            self.assertEqual(oneri["uygulama"]["taban"]["adet"], once * 14)
            biten = o.olcum_calistir(datetime(2026, 12, 20), self.d, self.kok, hafizaya=False)
            self.assertEqual(biten, [oneri["id"]])
            s = [x for x in o.liste(self.d) if x["id"] == oneri["id"]][0]
            self.assertEqual((s["durum"], s["olcum"]["hukum"], s["olcum"]["adet_degisim_orani"]), ("olculdu", beklenen, degisim))
            self.assertIn("Belirti, kanıt değil", s["olcum"]["not"])

    def test_vadesi_gelmemis_olculmez(self):
        self.doldur(1, 2)
        self.uygulanmis(uyg="2026-12-10")
        self.assertEqual(o.olcum_calistir(datetime(2026, 12, 20), self.d, self.kok, hafizaya=False), [])
        self.assertEqual(o.liste(self.d)[0]["durum"], "uygulandi")

    def test_yetersiz_kapsam_yetersiz_veri_der(self):
        self.doldur(1, 2, kapsam="2026-11-30")          # taban penceresinde yalnız 1 gün veri
        self.uygulanmis(uyg="2026-12-01")
        o.olcum_calistir(datetime(2026, 12, 20), self.d, self.kok, hafizaya=False)
        s = o.liste(self.d)[0]["olcum"]
        self.assertEqual(s["hukum"], "yetersiz_veri")
        self.assertIn("yetersiz", s["not"])

    def test_genel_oneri_olculemez(self):
        self.doldur(1, 2)
        i = o.kaydet("a", "k1", [{"baslik": "genel", "tur": "genel"}], simdi=SIMDI, dizin=self.d)[0]
        o.karar(i, "onayla", dizin=self.d)
        o.uygulandi(i, "2026-12-01", simdi=SIMDI, dizin=self.d, veri_kok=self.kok)
        o.olcum_calistir(datetime(2026, 12, 20), self.d, self.kok, hafizaya=False)
        self.assertEqual(o.liste(self.d)[0]["olcum"]["hukum"], "olculemez")

    def test_sonuc_ajan_hafizasina_yazilir_yalniz_anlamli_hukumde(self):
        self.doldur(1, 2)
        oneri = self.uygulanmis(uyg="2026-12-01")
        o.olcum_calistir(datetime(2026, 12, 20), self.d, self.kok, hafizaya=True)
        with open(os.path.join(self.hafiza, "pazaryeri-tr.md"), encoding="utf-8") as f:
            m = f.read()
        self.assertIn(oneri["id"], m)
        self.assertIn("iyilesti", m)
        self.assertIn("nedensellik değil", m)
        # yetersiz veri hafızaya yazılmaz
        self.doldur(1, 2, kapsam="2026-11-30")
        o._yaz("oneriler.json", {"oneriler": []}, self.d)
        os.remove(os.path.join(self.hafiza, "pazaryeri-tr.md"))
        self.uygulanmis(uyg="2026-12-01")
        o.olcum_calistir(datetime(2026, 12, 20), self.d, self.kok, hafizaya=True)
        self.assertFalse(os.path.exists(os.path.join(self.hafiza, "pazaryeri-tr.md")))

    def test_iki_kez_olculmez(self):
        self.doldur(1, 2)
        self.uygulanmis(uyg="2026-12-01")
        self.assertEqual(len(o.olcum_calistir(datetime(2026, 12, 20), self.d, self.kok, hafizaya=False)), 1)
        self.assertEqual(o.olcum_calistir(datetime(2026, 12, 21), self.d, self.kok, hafizaya=False), [])


class AylikTesti(Temel):
    def test_aylik_ozet(self):
        self.defter([("2026-11-05", "A", 1, 100, "Delivered"), ("2026-12-03", "A", 2, 300, "Delivered"),
                     ("2026-12-04", "B", 1, 50, "Delivered"), ("2026-12-05", "A", 1, 80, "Cancelled")])
        i = o.kaydet("pazaryeri-tr", "k1", [{"baslik": "Öneri", "kanal": "trendyol"}], simdi=SIMDI, dizin=self.d)[0]
        o.karar(i, "onayla", dizin=self.d)
        md = o.aylik_ozet("2026-12", self.d, self.kok)
        self.assertIn("model çağrılmadı", md)
        self.assertIn("| trendyol | 2 | 3 | 350.00 | %+250 | %33.3 |", md)         # 350 vs 100 önceki ay; 1/3 iptal
        self.assertIn("A (300 TL)", md)
        self.assertIn("Reklam verisi bu sürümde yok", md)
        self.assertIn("| pazaryeri-tr | 1 | 1 | 0 |", md)
        ocak = o.aylik_ozet("2027-01", self.d, self.kok)                              # yıl atlama: önceki ay Aralık
        self.assertIn("bu ayda defterde sipariş yok", ocak)
        self.assertEqual(o._ay_araligi("2026-12"), (date(2026, 12, 1), date(2027, 1, 1)))


class SunucuApiTesti(Temel):
    def setUp(self):
        super().setUp()
        import sunucu
        for ad, deger in (("DURUM_DIZINI", self.d), ("OLAYLAR", os.path.join(self.t.name, "olaylar.jsonl")),
                          ("CIKTI_DIZINI", os.path.join(self.t.name, "cikti"))):
            p = mock.patch.object(ortak, ad, deger)
            p.start()
            self.addCleanup(p.stop)
        os.makedirs(os.path.join(self.t.name, "cikti"))

        class Sessiz(sunucu.Isleyici):
            def log_message(self, *a):
                pass

        self.sunucu = ThreadingHTTPServer(("127.0.0.1", 0), Sessiz)
        self.sunucu.daemon_threads = True
        threading.Thread(target=self.sunucu.serve_forever, daemon=True).start()
        self.addCleanup(self.sunucu.server_close)
        self.addCleanup(self.sunucu.shutdown)
        self.taban = f"http://127.0.0.1:{self.sunucu.server_address[1]}"
        self.cikti_yolu = os.path.join(self.t.name, "cikti", "a.md")
        with open(self.cikti_yolu, "w", encoding="utf-8") as f:
            f.write("# Ajan çıktısı\nİçerik")
        self.oid = o.kaydet("pazaryeri-tr", "k1", [{"baslik": "Fiyat öner", "tur": "fiyat", "kanal": "trendyol"}],
                            self.cikti_yolu, simdi=SIMDI)[0]

    def istek(self, yol, govde=None):
        veri = json.dumps(govde).encode() if govde is not None else None
        r = urllib.request.Request(self.taban + yol, data=veri, headers={"Content-Type": "application/json"} if veri else {})
        try:
            with urllib.request.urlopen(r) as y:
                return y.status, y.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8")

    def test_liste_karar_uygulandi_akisi(self):
        kod, g = self.istek("/api/oneriler")
        self.assertEqual(kod, 200)
        j = json.loads(g)
        self.assertEqual(j["oneriler"][0]["id"], self.oid)
        self.assertEqual(j["karne"]["pazaryeri-tr"]["onerilen"], 1)
        self.assertEqual(j["olcum_gun"], 14)
        self.assertEqual(self.istek("/api/oneri/uygulandi", {"id": self.oid})[0], 409)          # önce onay
        kod, g = self.istek("/api/oneri/karar", {"id": self.oid, "karar": "onayla", "not": "tamam"})
        self.assertEqual((kod, json.loads(g)["oneri"]["durum"]), (200, "onaylandi"))
        kod, g = self.istek("/api/oneri/uygulandi", {"id": self.oid, "tarih": date.today().isoformat()})
        self.assertEqual((kod, json.loads(g)["oneri"]["durum"]), (200, "uygulandi"))
        with open(os.path.join(self.t.name, "olaylar.jsonl"), encoding="utf-8") as f:
            olaylar = f.read()
        self.assertEqual(olaylar.count('"oneri_karari"'), 2)

    def test_hata_kodlari(self):
        self.assertEqual(self.istek("/api/oneri/karar", {"id": "../../x", "karar": "onayla"})[0], 400)
        self.assertEqual(self.istek("/api/oneri/karar", {"id": "o-20260101-000000-abcd", "karar": "onayla"})[0], 404)
        self.assertEqual(self.istek("/api/oneri/karar", {"id": self.oid, "karar": "sil"})[0], 409)
        self.assertEqual(self.istek("/api/oneri/karar", {"id": self.oid, "karar": "onayla", "not": 5})[0], 400)
        self.assertEqual(self.istek("/api/oneri/uygulandi", {"id": self.oid, "tarih": 5})[0], 400)

    def test_cikti_ucu_yalniz_cikti_dizini(self):
        kod, g = self.istek(f"/api/oneri/cikti?id={self.oid}")
        self.assertEqual((kod, "Ajan çıktısı" in g), (200, True))
        kotu = o.kaydet("a", "k9", [{"baslik": "kaçak"}], "../olaylar.jsonl", simdi=SIMDI)[0]
        self.assertEqual(self.istek(f"/api/oneri/cikti?id={kotu}")[0], 404)
        self.assertEqual(self.istek("/api/oneri/cikti?id=../../etc/passwd")[0], 400)

    def test_aylik_ucu(self):
        kod, g = self.istek("/api/aylik?ay=2026-12")
        self.assertEqual((kod, "Aylık özet" in json.loads(g)["markdown"]), (200, True))
        self.assertEqual(self.istek("/api/aylik?ay=2026-13")[0], 400)
        self.assertEqual(self.istek("/api/aylik?ay=abc")[0], 400)

    def test_kararlar_sayfasi_sunulur(self):
        kod, g = self.istek("/kararlar.html")
        self.assertEqual((kod, "Karar Defteri" in g), (200, True))


if __name__ == "__main__":
    unittest.main()

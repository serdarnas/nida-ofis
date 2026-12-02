"""Kurulum düzenleyici testleri (ürün tablosu, marj varsayımları, B2B politikası, API): ağ yok, geçici proje kökü.

python -m unittest discover -s testler -v
"""
import csv
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import kurulum as k  # noqa: E402
import panel  # noqa: E402
import teklif  # noqa: E402
from baglayicilar import analiz  # noqa: E402

CSV = ("sku,urun_adi,kategori,hacim,ambalaj,birim_maliyet_tl,ambalaj_maliyet_tl,desi,agirlik_kg,stok_adet,min_stok,kdv_orani,barkod,trendyol_kodu,site_fiyat_tl\n"
       "A1,Sele Zeytin 1 kg,zeytin,,,,,1,,,,1,8683628230008,TY-1,200.00\n"
       "B2,Zeytinyağı 5 L,zeytinyagi,5 L,teneke,250,20,5,,30,3,1,8683628230039,,1561.70\n"
       "C3,Kolonya,kolonya,,,,,,,,,20,,,180.00\n")


def _oku_bayt(yol):
    with open(yol, "rb") as f:
        return f.read()


def _oku_json(yol):
    with open(yol, encoding="utf-8") as f:
        return json.load(f)


class Temel(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.kok = self.t.name
        os.makedirs(os.path.join(self.kok, "veri"))
        self.csv_yolu = os.path.join(self.kok, "veri", "urunler.local.csv")
        with open(self.csv_yolu, "w", encoding="utf-8-sig", newline="") as f:     # Excel BOM'lu da okunur
            f.write(CSV)

    def csv_oku(self):
        with open(self.csv_yolu, encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    def yedekler(self):
        d = os.path.join(self.kok, "veri", "yedek")
        return sorted(os.listdir(d)) if os.path.isdir(d) else []


class SayiTesti(unittest.TestCase):
    def test_sayi(self):
        for ham, beklenen in (("60,50", 60.5), ("60.50", 60.5), (60, 60.0), (" 12 ", 12.0), ("₺45", 45.0), ("12 TL", 12.0), ("", None), (None, None), ("  ", None)):
            self.assertEqual(k.sayi(ham, "x"), beklenen, repr(ham))
        for kotu in ("abc", "1,2,3", "--5", True, "1e5", "12..5"):
            with self.assertRaises(k.KurulumHatasi, msg=repr(kotu)):
                k.sayi(kotu, "alan")
        with self.assertRaises(k.KurulumHatasi) as cm:
            k.sayi("-1", "maliyet", 0)
        self.assertIn("maliyet", str(cm.exception))
        with self.assertRaises(k.KurulumHatasi):
            k.sayi("101", "kdv", 0, 100)
        self.assertEqual((k._bicim(60.0), k._bicim(60.5), k._bicim(1.23456789)), ("60", "60.5", "1.2346"))


class KatalogTesti(Temel):
    def test_listele_ve_bom(self):
        l = k.katalog_listele(self.kok)
        self.assertEqual([x["sku"] for x in l], ["A1", "B2", "C3"])
        self.assertEqual(l[1]["birim_maliyet_tl"], "250")
        self.assertNotIn("barkod", l[0])                                               # ekranda yalnız ilgili alanlar

    def test_guncelle_yalniz_izinli_sutunlar_digerlerine_dokunmaz(self):
        s = k.katalog_guncelle([{"sku": "A1", "birim_maliyet_tl": "60,5", "ambalaj_maliyet_tl": "8", "stok_adet": "40", "min_stok": 5, "kdv_orani": "1", "hacim": "1 kg", "ambalaj": "vakum"},
                                {"sku": "B2", "birim_maliyet_tl": ""}], self.kok)
        self.assertEqual(s, {"guncellenen_satir": 2, "guncellenen_hucre": 7})      # kdv_orani zaten "1": değişmedi, sayılmaz
        r = {x["sku"]: x for x in self.csv_oku()}
        self.assertEqual((r["A1"]["birim_maliyet_tl"], r["A1"]["ambalaj_maliyet_tl"], r["A1"]["stok_adet"], r["A1"]["min_stok"], r["A1"]["hacim"], r["A1"]["ambalaj"]),
                         ("60.5", "8", "40", "5", "1 kg", "vakum"))
        self.assertEqual(r["B2"]["birim_maliyet_tl"], "")                               # boş = bilinmiyor: hücre boşaldı
        for dokunulmayan in (("A1", "barkod", "8683628230008"), ("A1", "trendyol_kodu", "TY-1"), ("A1", "site_fiyat_tl", "200.00"), ("B2", "stok_adet", "30"), ("C3", "kdv_orani", "20")):
            self.assertEqual(r[dokunulmayan[0]][dokunulmayan[1]], dokunulmayan[2], dokunulmayan)
        self.assertEqual([x["sku"] for x in self.csv_oku()], ["A1", "B2", "C3"])         # sıra korundu
        self.assertEqual(len(self.yedekler()), 1)

    def test_hata_durumunda_hicbir_sey_yazilmaz(self):
        once = _oku_bayt(self.csv_yolu)
        for kotu, parca in (([{"sku": "A1", "birim_maliyet_tl": "60"}, {"sku": "YOK", "birim_maliyet_tl": "1"}], "bilinmeyen SKU"),
                            ([{"sku": "A1", "birim_maliyet_tl": "60"}, {"sku": "B2", "birim_maliyet_tl": "-5"}], "en az 0"),
                            ([{"sku": "A1", "barkod": "123"}], "düzenlenemez"), ([{"sku": "A1", "sku2": "x"}], "düzenlenemez"),
                            ([{"sku": "A1", "birim_maliyet_tl": "abc"}], "geçerli bir sayı değil"), ([{"sku": "A1", "kdv_orani": "150"}], "en çok 100"),
                            ([{"sku": "A1", "hacim": "x" * 41}], "en çok 40 karakter"), ([], "boş"), ("x", "boş"), ([{"sku": 5}], "bilinmeyen SKU")):
            with self.assertRaises(k.KurulumHatasi, msg=str(kotu)[:50]) as cm:
                k.katalog_guncelle(kotu, self.kok)
            self.assertIn(parca, str(cm.exception))
        self.assertEqual(_oku_bayt(self.csv_yolu), once)
        self.assertEqual(self.yedekler(), [])

    def test_degisiklik_yoksa_yazilmaz_ve_yedeklenmez(self):
        once = os.path.getmtime(self.csv_yolu)
        s = k.katalog_guncelle([{"sku": "B2", "birim_maliyet_tl": "250"}], self.kok)      # aynı değer
        self.assertEqual(s, {"guncellenen_satir": 0, "guncellenen_hucre": 0})
        self.assertEqual((self.yedekler(), os.path.getmtime(self.csv_yolu)), ([], once))

    def test_ayni_sku_birden_cok_kez_birlesir(self):
        k.katalog_guncelle([{"sku": "A1", "birim_maliyet_tl": "10"}, {"sku": "A1", "stok_adet": "5"}], self.kok)
        a = {x["sku"]: x for x in self.csv_oku()}["A1"]
        self.assertEqual((a["birim_maliyet_tl"], a["stok_adet"]), ("10", "5"))

    def test_dosya_yoksa_ve_sutun_yoksa(self):
        os.remove(self.csv_yolu)
        with self.assertRaises(k.KurulumHatasi) as cm:
            k.katalog_listele(self.kok)
        self.assertIn("site_xml.py --katalog", str(cm.exception))
        with open(self.csv_yolu, "w", encoding="utf-8") as f:
            f.write("sku,urun_adi\nA1,x\n")
        with self.assertRaises(k.KurulumHatasi) as cm:
            k.katalog_guncelle([{"sku": "A1", "birim_maliyet_tl": "1"}], self.kok)
        self.assertIn("sütunu yok", str(cm.exception))

    def test_toplu_sinir(self):
        with self.assertRaises(k.KurulumHatasi):
            k.katalog_guncelle([{"sku": "A1"}] * 2001, self.kok)

    def test_panel_maliyet_maddesi_dolunca_yesillenir(self):
        d = panel.durum(self.kok, {}, datetime(2026, 12, 1))
        self.assertFalse({m["id"]: m for m in d["kurulum"]["maddeler"]}["maliyet"]["tamam"])
        k.katalog_guncelle([{"sku": s, "birim_maliyet_tl": "10", "stok_adet": "5"} for s in ("A1", "B2", "C3")], self.kok)
        m = {x["id"]: x for x in panel.durum(self.kok, {}, datetime(2026, 12, 1))["kurulum"]["maddeler"]}
        self.assertTrue(m["maliyet"]["tamam"] and m["stok"]["tamam"])


class TopluCozTesti(Temel):
    def test_excel_yapistirma_basliklar_turkce_ve_virgullu_sayi(self):
        m = "SKU\tAna Stok\tBirim Maliyet\tAmbalaj\nA1\t40\t60,5\t8\nB2\t\t\t21\r\nX9\t1\t1\t1\n"
        r = k.toplu_coz(m, self.kok)
        self.assertEqual(r["degisiklikler"], [{"sku": "A1", "stok_adet": "40", "birim_maliyet_tl": "60.5", "ambalaj_maliyet_tl": "8"},
                                              {"sku": "B2", "ambalaj_maliyet_tl": "21"}])          # boş hücre mevcut değeri silmez
        self.assertEqual(r["bilinmeyen_sku"], ["X9"])
        self.assertEqual(self.csv_oku()[1]["birim_maliyet_tl"], "250")                          # çözmek yazmaz

    def test_noktalivirgul_ve_hatali_hucre_uyari(self):
        r = k.toplu_coz("sku;stok;kdv\nA1;abc;1\nC3;5;150\n", self.kok)
        self.assertEqual(r["degisiklikler"], [{"sku": "A1", "kdv_orani": "1"}, {"sku": "C3", "stok_adet": "5"}])   # geçerli hücreler korunur
        self.assertEqual(len(r["uyarilar"]), 2)                                                                      # abc ve KDV 150

    def test_gecersiz_girdiler(self):
        for kotu in ("", "sku\tstok\n", "sku,stok\nA1,3", "stok\tmaliyet\n5\t6", "sku\tfoo\nA1\t1"):
            with self.assertRaises(k.KurulumHatasi, msg=repr(kotu)):
                k.toplu_coz(kotu, self.kok)

    def test_cozulen_degisiklik_kaydedilebilir(self):
        r = k.toplu_coz("SKU\tStok\nA1\t12\n", self.kok)
        k.katalog_guncelle(r["degisiklikler"], self.kok)
        self.assertEqual(self.csv_oku()[0]["stok_adet"], "12")


class AjanVeriOzetiTesti(Temel):
    def test_hicbir_sey_girilmediyse_bos(self):
        k.katalog_guncelle([{"sku": "B2", "birim_maliyet_tl": "", "stok_adet": ""}], self.kok)
        self.assertEqual(k.ajan_veri_ozeti(self.kok), "")                   # stok ve maliyet hiç girilmemiş: ajana boş tablo gönderilmez

    def test_ozet_bos_alani_yok_yazar_ve_sayar(self):
        o = k.ajan_veri_ozeti(self.kok)                       # B2'nin maliyeti 250, stoğu 30 girilmiş
        self.assertIn("maliyeti girilmemiş 2", o)
        self.assertIn("B2 | Zeytinyağı 5 L | 1561.70 | 250 | 20 | 30 | 3 | 5 | 1", o)
        self.assertIn("A1 | Sele Zeytin 1 kg | 200.00 | YOK | YOK | YOK | YOK | 1 | 1", o)
        self.assertNotIn("barkod", o)

    def test_dosya_yoksa_bos_ve_sinir(self):
        os.remove(self.csv_yolu)
        self.assertEqual(k.ajan_veri_ozeti(self.kok), "")

    def test_uzunluk_siniri(self):
        o = k.ajan_veri_ozeti(self.kok, maks=330)
        self.assertIn("sığmadı", o)


class KatalogOlusturTesti(Temel):
    XML = ('<Urunler><Urun><StokKodu>NEW1</StokKodu><UrunAdi>Yeni Zeytin</UrunAdi><SatisFiyati>100</SatisFiyati></Urun></Urunler>').encode()

    class Sahte:
        def __init__(self, ham): self.ham = ham
        def al_ham(self, *a, **kw): return self.ham

    def test_olusturur_ve_maliyete_dokunmaz(self):
        from baglayicilar import site_xml
        with mock.patch.object(site_xml, "urunleri_oku", return_value=[{"sku": "NEW1", "baslik": "Yeni", "kategori": "", "desi": 0, "kdv_orani": 1, "barkod": "", "satis_fiyati": 100.0, "gorsel": ""},
                                                                      {"sku": "B2", "baslik": "x", "kategori": "", "desi": 0, "kdv_orani": 0, "barkod": "", "satis_fiyati": 0, "gorsel": ""}]), \
             mock.patch.object(site_xml, "xml_coz", return_value=None), \
             mock.patch.object(site_xml, "ozet_uret", return_value={}):
            s = k.katalog_olustur(self.kok, self.Sahte(b"<x/>"))
        self.assertEqual((s["eklenen"], s["toplam"]), (1, 4))
        satir = {r["sku"]: r for r in self.csv_oku()}
        self.assertEqual(satir["B2"]["birim_maliyet_tl"], "250")                       # elle girilen değişmez
        self.assertEqual(satir["NEW1"]["birim_maliyet_tl"], "")                        # yeni satırda maliyet boş
        self.assertTrue(self.yedekler())

    def test_ag_hatasi_kurulum_hatasi_olur(self):
        from baglayicilar import site_xml, temel
        class Kotu:
            def al_ham(self, *a, **kw): raise temel.BaglayiciHatasi("ulaşılamadı")
        with self.assertRaises(k.KurulumHatasi):
            k.katalog_olustur(self.kok, Kotu())


class AnalizTesti(Temel):
    def test_oku_varsayilan_ve_yaz_birlestir(self):
        a = k.analiz_oku(self.kok)
        self.assertEqual((a["var"], a["komisyon_orani"], a["hedef_marj"]), (False, {}, 0.15))
        self.assertIn("nidazeytin", a["kanallar"])
        yol = k.analiz_yolu(self.kok)
        with open(yol, "w", encoding="utf-8") as f:
            json.dump({"baslik": {"marka_anahtarlari": ["nida"]}, "hedef_kanallar": ["trendyol"]}, f)
        a = k.analiz_yaz({"hedef_marj": 0.2, "min_marj": 0.08, "komisyon_orani": {"trendyol": "18", "n11": "15,5", "ozon": ""},
                          "reklam_payi": {"trendyol": 5}, "siparis_basi_tl": {"trendyol": "8,5"},
                          "kargo_tarifesi": {"trendyol": [[3, 60], ["1", "45"]], "n11": []}}, self.kok)
        self.assertEqual((a["komisyon_orani"], a["reklam_payi"], a["siparis_basi_tl"]), ({"trendyol": 18.0, "n11": 15.5}, {"trendyol": 5.0}, {"trendyol": 8.5}))
        self.assertEqual(a["kargo_tarifesi"], {"trendyol": [[1.0, 45.0], [3.0, 60.0]]})       # sıralandı, boş tarife atıldı
        kayitli = _oku_json(yol)
        self.assertEqual(kayitli["baslik"], {"marka_anahtarlari": ["nida"]})                  # bilinmeyen anahtarlar korundu
        self.assertEqual(kayitli["hedef_kanallar"], ["trendyol"])
        self.assertEqual(len(self.yedekler()), 1)

    def test_analiz_modulu_yazilan_dosyayi_kullanir(self):
        k.analiz_yaz({"hedef_marj": 0.2, "min_marj": 0.05, "komisyon_orani": {"trendyol": 18}, "kargo_tarifesi": {"trendyol": [[1, 45]]}}, self.kok)
        ayar = analiz.ayar_yukle(k.analiz_yolu(self.kok), os.path.join(self.kok, "yok.json"))
        self.assertEqual((ayar["komisyon_orani"], ayar["kargo_tarifesi"], ayar["hedef_marj"]), ({"trendyol": 18.0}, {"trendyol": [[1.0, 45.0]]}, 0.2))
        self.assertEqual(analiz.oran(ayar["komisyon_orani"]["trendyol"]), 0.18)

    def test_dogrulama_hatalari(self):
        for kotu, parca in (({"komisyon_orani": {"trendyol": "150"}}, "en çok 100"), ({"komisyon_orani": {"yokkanal": "5"}}, "bilinmeyen kanal"),
                            ({"komisyon_orani": {"trendyol": "abc"}}, "geçerli bir sayı"), ({"kargo_tarifesi": {"trendyol": [[1, 45], [1, 50]]}}, "aynı desi"),
                            ({"kargo_tarifesi": {"trendyol": [[1]]}}, "[desi, TL]"), ({"kargo_tarifesi": {"trendyol": [[1, ""]]}}, "dolu olmalı"),
                            ({"kargo_tarifesi": {"trendyol": [[i + 1, 1] for i in range(16)]}}, "en çok 15"), ({"kargo_tarifesi": {"yok": [[1, 1]]}}, "bilinmeyen kanal"),
                            ({"hedef_marj": 0.1, "min_marj": 0.2}, "büyük olamaz"), ({"hedef_marj": 0.95}, "en çok"), ({"fiyat_fark_esigi": 0}, "en az"),
                            ({"siparis_basi_tl": {"trendyol": -1}}, "en az"), ("liste", "nesne")):
            with self.assertRaises(k.KurulumHatasi, msg=str(kotu)[:60]) as cm:
                k.analiz_yaz(kotu, self.kok)
            self.assertIn(parca, str(cm.exception))
        self.assertFalse(os.path.isfile(k.analiz_yolu(self.kok)))                             # hatalı istek dosya oluşturmaz


class TeklifTesti(Temel):
    def gecerli(self, **ek):
        v = {"hedef_marj_b2b": 0.18, "min_marj_b2b": 0.1, "gecerlilik_gun": 15, "kademeler": [{"min_adet": 12, "iskonto": 0.03}, {"min_adet": 1, "iskonto": 0}],
             "kargo": {"kdv_orani": "20", "tarife": [[30, 250], [100, 450]], "ucretsiz_esik_tl": "", "aciklama": "Nakliye ayrıca."},
             "teslim": "2-3 iş günü", "odeme": "Havale/EFT; hesap bilgisi onayda iletilir", "dipnot": "Fiyatlar KDV hariçtir.",
             "sirket": {"unvan": "Olive Edremit", "marka": "Nida Zeytin", "eposta": "olive@nidazeytin.com", "telefon": "+90 542 52 34 102", "web": "https://www.nidazeytin.com/"}}
        v.update(ek)
        return v

    def test_yaz_ve_teklif_sistemi_kullanir(self):
        t = k.teklif_yaz(self.gecerli(fiyat_listesi={"A1": "250,5", "B2": ""}), self.kok)
        self.assertEqual((t["var"], t["hedef_marj_b2b"], t["kademeler"], t["fiyat_listesi"]), (True, 0.18, [{"min_adet": 1, "iskonto": 0.0}, {"min_adet": 12, "iskonto": 0.03}], {"A1": 250.5}))
        self.assertEqual(t["kargo"]["tarife"], [[30.0, 250.0], [100.0, 450.0]])
        ayar = teklif.ayar_yukle(k.teklif_yolu(self.kok))                                    # teklif.py'nin kendi doğrulaması geçer
        katalog = {"B2": {"sku": "B2", "urun_adi": "Yağ", "hacim": "5 L", "ambalaj": "teneke", "birim_maliyet_tl": "250", "ambalaj_maliyet_tl": "20", "desi": "5",
                          "stok_adet": "30", "kdv_orani": "1"}}
        q = teklif.teklif_hazirla({"musteri": "Otel", "kalemler": [{"sku": "B2", "adet": 12}]}, ayar, katalog, datetime(2026, 12, 1))
        self.assertGreater(q["genel_toplam"], 0)
        self.assertEqual(q["kargo"]["durum"], "hesaplandi")                                  # 60 desi: tarifeden (100'e kadar 450)

    def test_zorunlu_ve_dogrulama(self):
        for kotu, parca in ((self.gecerli(hedef_marj_b2b=None), "zorunlu"), (self.gecerli(min_marj_b2b=""), "zorunlu"), (self.gecerli(hedef_marj_b2b=0.05), "büyük olamaz"),
                            (self.gecerli(kademeler=[{"min_adet": 5, "iskonto": 0.01}, {"min_adet": 5, "iskonto": 0.02}]), "aynı adet"),
                            (self.gecerli(kademeler=[{"min_adet": "", "iskonto": 0.01}]), "dolu olmalı"), (self.gecerli(kademeler=[{"min_adet": 1, "iskonto": 0.9}]), "en çok"),
                            (self.gecerli(gecerlilik_gun=500), "en çok"), (self.gecerli(odeme="x" * 301), "en çok 300"),
                            (self.gecerli(kargo={"tarife": [[1, 1], [1, 2]]}), "aynı desi"), ("x", "nesne")):
            with self.assertRaises(k.KurulumHatasi, msg=str(kotu)[:70]) as cm:
                k.teklif_yaz(kotu, self.kok)
            self.assertIn(parca, str(cm.exception))
        self.assertFalse(os.path.isfile(k.teklif_yolu(self.kok)))
        self.assertEqual([f for f in os.listdir(os.path.join(self.kok, "veri")) if f.endswith(".dogrula")], [])      # geçici dosya kalmaz

    def test_iban_benzeri_metin_reddedilir_telefon_degil(self):
        for kotu in ("IBAN: TR33 0006 1005 1978 6457 8413 26", "TR330006100519786457841326", "hesap 1234567890123456"):
            with self.assertRaises(k.KurulumHatasi, msg=kotu) as cm:
                k.teklif_yaz(self.gecerli(odeme=kotu), self.kok)
            self.assertIn("IBAN", str(cm.exception))
        with self.assertRaises(k.KurulumHatasi):
            k.teklif_yaz(self.gecerli(dipnot="TR33 0006 1005 1978 6457 8413 26"), self.kok)
        k.teklif_yaz(self.gecerli(sirket={"telefon": "+905425234102"}), self.kok)            # telefon numarası geçerli

    def test_kdv_bos_ise_varsayilan_ve_bilinmeyen_anahtarlar_korunur(self):
        yol = k.teklif_yolu(self.kok)
        with open(yol, "w", encoding="utf-8") as f:
            json.dump({"hedef_marj_b2b": 0.2, "min_marj_b2b": 0.1, "ozel_not": "korunur"}, f)
        k.teklif_yaz(self.gecerli(kargo={"kdv_orani": "", "tarife": []}), self.kok)
        kayit = _oku_json(yol)
        self.assertEqual((kayit["kargo"]["kdv_orani"], kayit["ozel_not"]), (20.0, "korunur"))
        self.assertEqual(len(self.yedekler()), 1)
        self.assertEqual(teklif.teklif_hazirla({"musteri": "O", "kalemler": [{"sku": "B2", "adet": 1}]}, teklif.ayar_yukle(yol),
                                               {"B2": {"sku": "B2", "birim_maliyet_tl": "250", "ambalaj_maliyet_tl": "0", "kdv_orani": "1", "desi": "5"}}, datetime(2026, 12, 1))["kargo"]["durum"], "belirsiz")


class ApiTesti(Temel):
    def setUp(self):
        super().setUp()
        import sunucu

        class Sessiz(sunucu.Isleyici):
            def log_message(self, *a):
                pass

        p = mock.patch.object(k, "KOK", self.kok)
        p.start()
        self.addCleanup(p.stop)
        self.s = ThreadingHTTPServer(("127.0.0.1", 0), Sessiz)
        self.s.daemon_threads = True
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.taban = f"http://127.0.0.1:{self.s.server_address[1]}"

    def istek(self, yol, govde=None):
        veri = json.dumps(govde).encode() if govde is not None else None
        r = urllib.request.Request(self.taban + yol, data=veri, headers={"Content-Type": "application/json"} if veri else {})
        try:
            with urllib.request.urlopen(r) as y:
                return y.status, json.loads(y.read().decode("utf-8") or "{}") if "json" in y.headers.get("Content-Type", "") else y.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_katalog_akisi(self):
        kod, j = self.istek("/api/kurulum/katalog")
        self.assertEqual((kod, len(j["satirlar"])), (200, 3))
        kod, j = self.istek("/api/kurulum/katalog", {"satirlar": [{"sku": "A1", "birim_maliyet_tl": "55"}]})
        self.assertEqual((kod, j["guncellenen_hucre"]), (200, 1))
        self.assertEqual(self.istek("/api/kurulum/katalog", {"satirlar": [{"sku": "A1", "birim_maliyet_tl": "-1"}]})[0], 422)
        self.assertEqual(self.istek("/api/kurulum/katalog", {"satirlar": [{"sku": "ZZ"}]})[0], 422)
        os.remove(self.csv_yolu)
        kod, j = self.istek("/api/kurulum/katalog")
        self.assertEqual(kod, 409)
        self.assertIn("site_xml.py", j["hata"])

    def test_toplu_coz_ucu_yazmaz(self):
        kod, j = self.istek("/api/kurulum/katalog/coz", {"metin": "SKU\tStok\nA1\t9\n"})
        self.assertEqual((kod, j["degisiklikler"]), (200, [{"sku": "A1", "stok_adet": "9"}]))
        self.assertEqual(self.csv_oku()[0]["stok_adet"], "")
        self.assertEqual(self.istek("/api/kurulum/katalog/coz", {"metin": "x"})[0], 422)

    def test_analiz_ve_teklif_akisi(self):
        kod, j = self.istek("/api/kurulum/analiz", {"hedef_marj": 0.2, "komisyon_orani": {"trendyol": "18"}})
        self.assertEqual((kod, j["komisyon_orani"]), (200, {"trendyol": 18.0}))
        self.assertEqual(self.istek("/api/kurulum/analiz", {"komisyon_orani": {"trendyol": "300"}})[0], 422)
        self.assertEqual(self.istek("/api/kurulum/analiz")[1]["var"], True)
        self.assertEqual(self.istek("/api/kurulum/teklif")[1]["var"], False)
        self.assertEqual(self.istek("/api/kurulum/teklif", {"min_marj_b2b": 0.1})[0], 422)
        kod, j = self.istek("/api/kurulum/teklif", TeklifTesti.gecerli(self))
        self.assertEqual((kod, j["var"]), (200, True))
        self.assertEqual(self.istek("/api/kurulum/teklif", TeklifTesti.gecerli(self, odeme="TR330006100519786457841326"))[0], 422)

    def test_sayfa(self):
        kod, g = self.istek("/kurulum.html")
        self.assertEqual(kod, 200)
        self.assertIn("Kurulum", g)


if __name__ == "__main__":
    unittest.main()

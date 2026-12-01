"""SEO düzeltme çalışma sayfası testleri (kural tabanlı, ağ yok, geçici dizin).

python -m unittest discover -s testler -v
"""
import csv
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import seo_onerileri as s, temel  # noqa: E402

H = "https://www.nidazeytin.com"
U_M = H + "/kocaseyit-koklu-pembe-cizik-zeytin-10-kg-m-261-290"
U_XL = H + "/kocaseyit-koklu-pembe-cizik-zeytin-10-kg-xl-201-230"
KISA_YESIL = "Edremit Körfezi coğrafi işaretli doğal fermente yeşil çizik zeytin 10 Kg Kova. Katkısız kaya tuzu ve kaynak suyuyla olgunlaştırılmıştır."


def urun(sku, baslik, kisa, **ek):
    return {"sku": sku, "baslik": baslik, "kisa_tanim": kisa, "aciklama_metni": ek.pop("aciklama_metni", ""), **ek}


def sayfa(url, sorunlar, sku="x", tur="urunler", baslik="Başlık | Nida Zeytin - Nida", aciklama="a"):
    return {"url": url, "tur": tur, "sorunlar": list(sorunlar), "sku": sku, "baslik": baslik, "aciklama": aciklama}


class KuralTesti(unittest.TestCase):
    def test_kalibre_bul(self):
        self.assertEqual(s.kalibre_bul(U_M, "x"), ("M", "261-290"))
        self.assertEqual(s.kalibre_bul(H + "/a-2xs-351-380", "x"), ("2XS", "351-380"))
        self.assertEqual(s.kalibre_bul(H + "/uzun-ad-kova", "kocaseyitkokluPembe231-260"), (None, "231-260"))   # SKU yedek
        self.assertIsNone(s.kalibre_bul(H + "/sabun", "nz-sabun"))
        self.assertEqual(s.kalibre_etiketi(("M", "261-290")), "Kalibre M / 261-290")
        self.assertEqual(s.kalibre_etiketi((None, "231-260")), "Kalibre 231-260")

    def test_ayirt_edici_ekle(self):
        k = ("M", "261-290")
        self.assertEqual(s.ayirt_edici_ekle("Kocaseyit Köklü Pembe Çizik Zeytin 10 Kg Kova - Doğal Fermente", k),
                         "Kocaseyit Köklü Pembe Çizik Zeytin 10 Kg Kova (Kalibre M / 261-290) - Doğal Fermente")
        self.assertEqual(s.ayirt_edici_ekle("Edremit çizik zeytin 10 Kg Kova. Katkısız kaya tuzu.", k),
                         "Edremit çizik zeytin 10 Kg Kova (Kalibre M / 261-290). Katkısız kaya tuzu.")
        self.assertEqual(s.ayirt_edici_ekle("Zeytin 10 Kg Kova (Kalibre S / 291-320)", k), "Zeytin 10 Kg Kova (Kalibre S / 291-320)")   # var: dokunma
        self.assertEqual(s.ayirt_edici_ekle("Sade ürün", k), "Sade ürün (Kalibre M / 261-290)")
        self.assertEqual(s.ayirt_edici_ekle("", k), "")

    def test_baslik_kisalt(self):
        ad, kisaldi, yeterli = s.baslik_kisalt("Kocaseyit Köklü Pembe Çizik Zeytin 10 Kg Kova (Kalibre M / 261-290) - Doğal Fermente")
        self.assertEqual((ad, kisaldi), ("Kocaseyit Köklü Pembe Çizik Zeytin 10 Kg (M 261-290)", True))
        self.assertFalse(yeterli)                                                       # 52 > 46: elle karar notu
        self.assertEqual(s.baslik_kisalt("Kuru Sele Zeytin 1 kg"), ("Kuru Sele Zeytin 1 kg", False, True))
        self.assertEqual(s.baslik_kisalt("Kısa Ürün - Uzun Kuyruk Açıklaması Burada")[0], "Kısa Ürün")

    def test_metin_kes(self):
        self.assertEqual(s.metin_kes("Kısa cümle."), "Kısa cümle.")
        kisa_cumle = "Birinci cümle burada biter. " + "ikinci cümle çok uzun devam eder " * 8
        self.assertTrue(s.metin_kes(kisa_cumle).endswith("…"))                            # cümle sonu çok erken (<%60): sözcük sınırında kes
        uzun_cumle = "Edremit Körfezi coğrafi işaretli doğal fermente zeytin " * 2 + "kaya tuzuyla olgunlaşır. İkinci cümle bunun devamıdır ve kesilir."
        self.assertEqual(s.metin_kes(uzun_cumle), "Edremit Körfezi coğrafi işaretli doğal fermente zeytin " * 2 + "kaya tuzuyla olgunlaşır.")
        kes = s.metin_kes("kelime " * 60)
        self.assertLessEqual(len(kes), 156)
        self.assertTrue(kes.endswith("…"))
        self.assertFalse(kes[:-1].endswith(" "))

    def test_renk_celiskisi(self):
        self.assertEqual(s.renk_celiskisi("Kocaseyit Köklü Pembe Çizik Zeytin", "doğal fermente yeşil çizik zeytin"), "yeşil")
        self.assertIsNone(s.renk_celiskisi("Kocaseyit Köklü Yeşil Çizik Zeytin", "doğal fermente yeşil çizik zeytin"))
        self.assertIsNone(s.renk_celiskisi("Pembe Çizik Zeytin", "pembe ve yeşil çizik zeytin karışımı"))       # ad rengi açıklamada da var
        self.assertIsNone(s.renk_celiskisi("Yeşil Siyah Zeytin Seti", "siyah zeytin"))                          # adda iki renk: karar verilemez
        self.assertEqual(s.renk_celiskisi("KIRMIZI ELMA", "yeşil elma"), "yeşil")                                # Türkçe büyük harf
        self.assertIsNone(s.renk_celiskisi("Natürel Sızma Zeytinyağı", "yeşil zeytin"))

    def test_h1_onerisi(self):
        for ham, beklenen in (("Sabun - Nida", "Sabun"), ("Soğuk Sıkım Zeytinyağı - Nida", "Soğuk Sıkım Zeytinyağı"),
                              ("Hakkımızda | Nida Zeytin - Nida", "Hakkımızda"), ("Kolonya", "Kolonya"), ("", "")):
            self.assertEqual(s.h1_onerisi(ham), beklenen)

    def test_sablon_soneki(self):
        sayfalar = [{"baslik": f"Ürün {i} | Nida Zeytin - Nida"} for i in range(25)] + [{"baslik": "Başka | Diğer"}]
        self.assertEqual(s.sablon_soneki(sayfalar), (" | Nida Zeytin - Nida", 25))
        self.assertIsNone(s.sablon_soneki(sayfalar[:5]))
        self.assertIsNone(s.sablon_soneki([]))


class SatirTesti(unittest.TestCase):
    def test_eksik_kalibre_adresten_tamamlanir(self):
        u = urun("kocaseyitkokluPembe261-290", "Kocaseyit Köklü Yeşil Çizik Zeytin 10 Kg Kova - Doğal Fermente", "Edremit çizik zeytin 10 Kg Kova. Katkısız.")
        satir = s.satir_uret(sayfa(U_M, ["yinelenen_baslik", "yinelenen_aciklama", "baslik_uzun"]), u, {U_M}, {U_M})
        self.assertIn("(M 261-290)", satir["onerilen_urun_adi"])
        self.assertIn("(Kalibre M / 261-290)", satir["onerilen_aciklama"])
        self.assertIn("kalibre eksikti", satir["not"])
        self.assertIn("açıklamaya kalibre eklendi", satir["not"])

    def test_renk_celiskisinde_aciklama_uretilmez(self):
        u = urun("kocaseyitkokluPembe201-230", "Kocaseyit Köklü Pembe Çizik Zeytin 10 Kg Kova (Kalibre XL / 201-230)", KISA_YESIL)
        satir = s.satir_uret(sayfa(U_XL, ["yinelenen_aciklama"]), u, set(), {U_XL})
        self.assertEqual(satir["onerilen_aciklama"], "")
        self.assertIn("İÇERİK ÇELİŞKİSİ", satir["not"])
        self.assertIn("yeşil", satir["not"])

    def test_ayirt_edici_bilgi_yoksa_not(self):
        u = urun("nz-x", "Zeytin Ürünü 1 kg", "Kısa tanım.")
        satir = s.satir_uret(sayfa(H + "/zeytin-urunu", ["yinelenen_baslik"]), u, {H + "/zeytin-urunu"}, set())
        self.assertIn("ayırt edici bilgi bulunamadı", satir["not"])

    def test_h1_ve_ilgisiz_sorunlar(self):
        satir = s.satir_uret(sayfa(H + "/sabun", ["h1_yok"], tur="kategoriler", baslik="Sabun - Nida"), None, set(), set())
        self.assertEqual((satir["onerilen_h1"], satir["onerilen_urun_adi"]), ("Sabun", ""))
        self.assertIsNone(s.satir_uret(sayfa(U_M, ["alt_eksik", "baslik_kisa"]), None, set(), set()))   # bu sorunlar için çalışma sayfası satırı yok

    def test_tekillik_uyarisi(self):
        a = {"onerilen_urun_adi": "Aynı Ad", "onerilen_aciklama": "", "not": ""}
        b = {"onerilen_urun_adi": "aynı ad", "onerilen_aciklama": "", "not": "x"}
        c = {"onerilen_urun_adi": "Başka", "onerilen_aciklama": "", "not": ""}
        s.tekillik_kontrolu([a, b, c])
        self.assertIn("UYARI", a["not"])
        self.assertIn("UYARI", b["not"])
        self.assertEqual(c["not"], "")


class CalistirTesti(unittest.TestCase):
    def test_dosyalar_ve_hata(self):
        with tempfile.TemporaryDirectory() as d:
            kok = os.path.join(d, "veri")
            os.makedirs(os.path.join(kok, "nidazeytin"))
            with self.assertRaises(temel.BaglayiciHatasi):
                s.calistir(kok, os.path.join(d, "cikti"))
            den = {"olusturma": "2026-12-01T10:00:00", "yinelenenler": {"baslik": [{"deger": "x", "sayfalar": [U_M]}], "aciklama": []},
                   "sayfalar": [sayfa(U_M, ["yinelenen_baslik"], sku="kocaseyitkokluPembe261-290"),
                                sayfa(H + "/sabun", ["h1_yok"], tur="kategoriler", baslik="Sabun - Nida", sku=None)]}
            with open(os.path.join(kok, "nidazeytin", "denetim.json"), "w", encoding="utf-8") as f:
                json.dump(den, f)
            with open(os.path.join(kok, "nidazeytin", "urunler.json"), "w", encoding="utf-8") as f:
                json.dump([urun("kocaseyitkokluPembe261-290", "Kocaseyit Köklü Pembe Çizik Zeytin 10 Kg Kova", "Kısa.")], f)
            yazilan, satirlar = s.calistir(kok, os.path.join(d, "cikti"))
            self.assertEqual(len(satirlar), 2)
            with open(yazilan[0], "rb") as f:
                self.assertTrue(f.read(3) == b"\xef\xbb\xbf")                           # Excel için BOM
            with open(yazilan[0], encoding="utf-8-sig", newline="") as f:
                satir = list(csv.DictReader(f))
            self.assertEqual(list(satir[0]), s.SUTUNLAR)
            self.assertIn("(M 261-290)", satir[0]["onerilen_urun_adi"])
            self.assertEqual(satir[1]["onerilen_h1"], "Sabun")
            with open(yazilan[1], encoding="utf-8") as f:
                md = f.read()
            self.assertIn("TASLAKTIR", md)
            self.assertIn("siteye bir şey yazılmaz", md)


if __name__ == "__main__":
    unittest.main()

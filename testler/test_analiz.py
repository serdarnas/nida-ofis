"""Satış analizi testleri (marj, stok senkronu, listeleme): ağ yok, geçici dizin.

python -m unittest discover -s testler -v
"""
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import analiz as a  # noqa: E402
from baglayicilar import temel  # noqa: E402

KATALOG = (
    "sku,urun_adi,hacim,birim_maliyet_tl,ambalaj_maliyet_tl,desi,stok_adet,min_stok,kdv_orani,barkod,trendyol_kodu,hepsiburada_kodu\n"
    "NZ-YAG-EH-1L,Yağ,1 L,60,8,1,20,5,1,869001,TY-1,HB-1\n"
    "NZ-ZEY-CY-1KG,Zeytin,1 kg,,5,2,10,3,1,869002,,\n"
    "NZ-YAG-EH-5L,Yağ 5L,5 L,250,20,5,2,1,1,869003,,\n"
)
AYAR = a.ayar_yukle(os.path.join(tempfile.gettempdir(), "yok-analiz.json"), os.path.join(tempfile.gettempdir(), "yok2.json"))
AYAR["komisyon_orani"] = {"trendyol": 18}
AYAR["kargo_tarifesi"] = {"trendyol": [[1, 45.0], [3, 60.0], [5, 90.0]]}


def urun(sku, fiyat, stok=10, baslik="Nida Zeytin Edremit Soğuk Sıkım Natürel Sızma Zeytinyağı 1 L", **ek):
    return {"sku": sku, "barkod": "", "baslik": baslik, "stok": stok, "satis_fiyati": fiyat, "satista": True,
            "onayli": True, "arsivli": False, **ek}


class AnalizTesti(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.kok = os.path.join(self.t.name, "veri")
        os.makedirs(self.kok)
        self.katalog_yolu = os.path.join(self.kok, "urunler.csv")
        with open(self.katalog_yolu, "w", encoding="utf-8") as f:
            f.write(KATALOG)

    def kanal(self, ad, urunler, siparisler=None):
        d = os.path.join(self.kok, ad)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "urunler.json"), "w", encoding="utf-8") as f:
            json.dump(urunler, f)
        with open(os.path.join(d, "siparisler.json"), "w", encoding="utf-8") as f:
            json.dump(siparisler or [], f)

    def calistir(self, ayar=None):
        with tempfile.TemporaryDirectory() as cikti:
            yazilan, ozet = a.calistir(dizin=cikti, veri_kok=self.kok, katalog_yolu=self.katalog_yolu, ayar=ayar or AYAR)
            veri = {}
            for y in yazilan:
                with open(y, encoding="utf-8") as fh:
                    veri[os.path.basename(y)] = json.load(fh)
        return ozet, veri

    # --- yardımcılar
    def test_oran_ve_kargo_ve_hedef_fiyat(self):
        self.assertEqual((a.oran(18), a.oran("18"), a.oran(0.18), a.oran(1), a.oran(""), a.oran(0)), (0.18, 0.18, 0.18, 0.01, None, None))
        self.assertEqual(a.kargo_tl([[1, 45], [3, 60]], 2), 60.0)
        self.assertIsNone(a.kargo_tl([[1, 45], [3, 60]], 4))       # tarifenin üstü: tahmin yok
        self.assertIsNone(a.kargo_tl(None, 1))
        self.assertIsNone(a.kargo_tl([[1, 45]], None))
        self.assertAlmostEqual(a.hedef_fiyat(113.0, 0.01, 0.18, 0.0, 0.15), 170.8, places=1)
        self.assertIsNone(a.hedef_fiyat(100.0, 0.01, 0.9, 0.0, 0.15))   # komisyon yüzünden imkânsız

    # --- marj
    def test_zarar_ve_iyi_marj_hesabi(self):
        self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 125.5)])
        o, v = self.calistir()
        s = v["marj.json"][0]
        self.assertEqual(s["durum"], "zarar")
        self.assertAlmostEqual(s["net_marj_tl"], 124.2574 - 60 - 8 - 22.59 - 45, places=1)
        self.assertEqual(s["komisyon_kaynagi"], "ayar")
        self.assertAlmostEqual(s["hedef_fiyat"], 170.8, places=1)
        self.assertEqual(o["zarar_edenler"][0]["sku"], "NZ-YAG-EH-1L")
        self.assertEqual(o["hedef_marjin_altinda"][0]["sku"], "NZ-YAG-EH-1L")
        self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 200.0)])
        o, v = self.calistir()
        s = v["marj.json"][0]
        self.assertEqual(s["durum"], "iyi")
        self.assertAlmostEqual(s["net_marj_orani"], 0.2475, places=3)
        self.assertEqual(o["zarar_edenler"], [])

    def test_komisyon_kaynak_onceligi(self):
        sip = [{"satirlar": [{"sku": "NZ-YAG-EH-1L", "komisyon_orani": 10}, {"sku": "NZ-YAG-EH-1L", "komisyon_orani": 14}]}]
        self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 200.0)], sip)
        _, v = self.calistir()
        self.assertEqual((v["marj.json"][0]["komisyon_kaynagi"], v["marj.json"][0]["komisyon_orani"]), ("siparis_ortalamasi", 0.12))
        self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 200.0, komisyon_orani=20)], sip)
        _, v = self.calistir()
        self.assertEqual((v["marj.json"][0]["komisyon_kaynagi"], v["marj.json"][0]["komisyon_orani"]), ("kanal_urun_verisi", 0.2))

    def test_eksik_veri_tahmin_edilmez(self):
        # maliyeti boş SKU; komisyonu bilinmeyen kanal (hepsiburada: ayar yok)
        self.kanal("trendyol", [urun("NZ-ZEY-CY-1KG", 100.0)])
        self.kanal("hepsiburada", [urun("NZ-YAG-EH-1L", 150.0)])
        o, v = self.calistir()
        d = {(s["kanal"], s["sku"]): s for s in v["marj.json"]}
        t = d[("trendyol", "NZ-ZEY-CY-1KG")]
        self.assertEqual(t["durum"], "hesaplanamadi")
        self.assertIn("birim_maliyet_tl", t["eksik"])
        self.assertNotIn("net_marj_tl", t)
        h = d[("hepsiburada", "NZ-YAG-EH-1L")]
        self.assertEqual((h["durum"], h["eksik"]), ("hesaplanamadi", ["komisyon_orani"]))
        self.assertEqual(o["eksik_veri"]["komisyon_bilinmeyen_kanallar"], ["hepsiburada"])
        self.assertEqual(o["eksik_veri"]["maliyet_ya_da_kdv_eksik_sku"], ["NZ-ZEY-CY-1KG"])

    def test_kargo_eksikse_net_marj_yok_ust_sinir_var(self):
        ayar = json.loads(json.dumps(AYAR))
        ayar["kargo_tarifesi"] = {}
        self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 200.0)])
        o, v = self.calistir(ayar)
        s = v["marj.json"][0]
        self.assertEqual(s["durum"], "kargo_eksik")
        self.assertNotIn("net_marj_tl", s)
        self.assertIn("marj_kargo_oncesi_tl", s)
        self.assertEqual(o["eksik_veri"]["kargo_tarifesi_eksik_kanallar"], ["trendyol"])

    def test_tl_olmayan_para_birimi_marjlanmaz(self):
        self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 200.0, para_birimi="RUB")])
        _, v = self.calistir()
        self.assertEqual(v["marj.json"][0]["durum"], "para_birimi_tl_degil")

    def test_reklam_payi_ve_siparis_basi_marji_dusurur(self):
        ayar = json.loads(json.dumps(AYAR))
        self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 200.0)])
        _, v0 = self.calistir(ayar)
        ayar["reklam_payi"], ayar["siparis_basi_tl"] = {"trendyol": 10}, {"trendyol": 8.5}
        _, v1 = self.calistir(ayar)
        fark = v0["marj.json"][0]["net_marj_tl"] - v1["marj.json"][0]["net_marj_tl"]
        self.assertAlmostEqual(fark, 198.0198 * 0.10 + 8.5, places=1)

    # --- eşleştirme
    def test_eslestirme_sku_kanal_kodu_ve_barkod(self):
        self.kanal("trendyol", [urun("TY-1", 200.0)])                                   # kanal kodu
        self.kanal("n11", [{**urun("n11-ozel", 100.0), "barkod": "869003"}])             # barkod
        self.kanal("hepsiburada", [urun("BILINMEYEN", 100.0)])
        o, v = self.calistir()
        skular = {(s["kanal"], s["sku"]) for s in v["marj.json"]}
        self.assertIn(("trendyol", "NZ-YAG-EH-1L"), skular)
        self.assertIn(("n11", "NZ-YAG-EH-5L"), skular)
        self.assertEqual(v["listeleme.json"]["katalogda_olmayan"]["hepsiburada"], ["BILINMEYEN"])

    # --- stok senkronu
    def test_stok_bulgulari(self):
        self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 200.0, stok=35),            # ana 20: fazla
                                urun("NZ-ZEY-CY-1KG", 100.0, stok=0),            # ana 10: kanalda tükenmiş
                                urun("NZ-YAG-EH-5L", 400.0, stok=2)])            # ana 2 <= min 1? hayır -> bulgu yok
        self.kanal("hepsiburada", [urun("HB-1", 200.0, stok=7)])                 # ana 20 içinde: bulgu yok
        o, v = self.calistir()
        b = {(x["sku"], x["kanal"], x["tur"]) for x in v["stok_senkron.json"]}
        self.assertIn(("NZ-YAG-EH-1L", "trendyol", "kanal_stogu_ana_stoktan_fazla"), b)
        self.assertIn(("NZ-ZEY-CY-1KG", "trendyol", "kanalda_tukenmis_ana_stok_var"), b)
        self.assertEqual(len(b), 2)

    def test_ana_stok_min_altinda_ve_bilinmeyen_stok_atlanir(self):
        with open(self.katalog_yolu, "w", encoding="utf-8") as f:
            f.write(KATALOG.replace("NZ-YAG-EH-5L,Yağ 5L,5 L,250,20,5,2,1", "NZ-YAG-EH-5L,Yağ 5L,5 L,250,20,5,1,1"))
        self.kanal("trendyol", [urun("NZ-YAG-EH-5L", 400.0, stok=1),
                                urun("NZ-YAG-EH-1L", 200.0, stok=999, stok_bilinmiyor=True)])
        _, v = self.calistir()
        self.assertEqual([x["tur"] for x in v["stok_senkron.json"]], ["ana_stok_min_altinda_kanal_satista"])

    def test_ana_stok_bos_eksik_veri(self):
        with open(self.katalog_yolu, "w", encoding="utf-8") as f:
            f.write(KATALOG.replace("NZ-YAG-EH-1L,Yağ,1 L,60,8,1,20,5", "NZ-YAG-EH-1L,Yağ,1 L,60,8,1,,5"))
        self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 200.0, stok=5)])
        o, v = self.calistir()
        self.assertEqual(v["stok_senkron.json"], [])
        self.assertEqual(o["eksik_veri"]["ana_stok_bos_sku"], ["NZ-YAG-EH-1L"])

    # --- listeleme / kapsam
    def test_baslik_kalitesi_ve_kapsam(self):
        self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 200.0, baslik="Zeytinyağı"),
                                urun("NZ-ZEY-CY-1KG", 100.0, onayli=False, ilk_hata="Görsel yok",
                                     baslik="Nida Zeytin Edremit Çizik Yeşil Zeytin 1 kg Doğal Fermente Kahvaltılık")])
        self.kanal("hepsiburada", [urun("HB-1", 200.0)])
        o, v = self.calistir()
        l = v["listeleme.json"]
        s = {(x["sku"], x["kanal"]): x["sorunlar"] for x in l["sorunlar"]}
        self.assertEqual(set(s[("NZ-YAG-EH-1L", "trendyol")]), {"marka_yok", "bolge_yok", "hacim_yok", "baslik_kisa"})
        self.assertEqual(s[("NZ-ZEY-CY-1KG", "trendyol")], ["onaysiz"])
        self.assertNotIn(("NZ-YAG-EH-1L", "hepsiburada"), s)
        bosluk = {x["sku"]: x["eksik_kanallar"] for x in l["kapsam_bosluk"]}
        self.assertEqual(bosluk["NZ-ZEY-CY-1KG"], ["hepsiburada"])
        self.assertNotIn("NZ-YAG-EH-1L", bosluk)                    # iki kanalda da var
        self.assertEqual(l["hicbir_kanalda_yok"], ["NZ-YAG-EH-5L"])

    # --- çalıştırma
    def test_kanal_yoksa_ve_katalog_yoksa_hata(self):
        with tempfile.TemporaryDirectory() as cikti:
            with self.assertRaises(temel.BaglayiciHatasi):
                a.calistir(dizin=cikti, veri_kok=self.kok, katalog_yolu=self.katalog_yolu, ayar=AYAR)   # kanal yok
            self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 200.0)])
            with self.assertRaises(temel.BaglayiciHatasi):
                a.calistir(dizin=cikti, veri_kok=self.kok, katalog_yolu=os.path.join(self.kok, "yok.csv"), ayar=AYAR)

    def test_ayar_yukleme_ornek_ve_bozuk(self):
        ayar = a.ayar_yukle(os.path.join(self.kok, "yok.json"), a.AYAR_ORNEGI)
        self.assertEqual(ayar["hedef_marj"], 0.15)
        self.assertEqual(ayar["komisyon_orani"], {})            # örnek değerler (_ornek) yüklenmez, tahmin yok
        self.assertEqual(ayar["kargo_tarifesi"], {})
        yol = os.path.join(self.kok, "bozuk.json")
        with open(yol, "w") as f:
            f.write("{bozuk")
        self.assertEqual(a.ayar_yukle(yol, os.path.join(self.kok, "yok.json"))["komisyon_orani"], {})

    def test_sema_degersiz(self):
        self.kanal("trendyol", [urun("NZ-YAG-EH-1L", 200.0)])
        tampon = io.StringIO()
        with mock.patch.object(a, "VERI_KOK", self.kok), mock.patch.object(temel, "URUNLER_CSV", self.katalog_yolu), \
                mock.patch("sys.stdout", tampon):
            a.sema_goster(self.kok)
        c = json.loads(tampon.getvalue())
        self.assertEqual(c["kanallar"]["trendyol"], {"urun": 1, "katalogla_eslesen": 1, "siparis": 0,
                                                     "komisyon_orani_olan_urun": 0})


if __name__ == "__main__":
    unittest.main()

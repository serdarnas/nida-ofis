"""Durum paneli testleri (dosya tabanlı toplayıcı + API): ağ yok, geçici proje kökü, sır değerleri sızmaz.

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import oneriler  # noqa: E402
import panel  # noqa: E402

SIMDI = datetime(2026, 12, 1, 12, 0)
SIR = "SUPER-GIZLI-ANAHTAR-12345"


class Temel(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.kok = self.t.name
        self.veri = os.path.join(self.kok, "veri")
        os.makedirs(os.path.join(self.kok, "durum"))
        os.makedirs(self.veri)

    def yaz(self, yol, icerik):
        p = os.path.join(self.kok, *yol.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(icerik if isinstance(icerik, str) else json.dumps(icerik))

    def katalog(self, n=10, maliyetli=10, stoklu=0):
        satirlar = ["sku,birim_maliyet_tl,ambalaj_maliyet_tl,stok_adet,min_stok,kdv_orani,barkod"]
        for i in range(n):
            satirlar.append(f"S{i},{'60' if i < maliyetli else ''},8,{'20' if i < stoklu else ''},,1,86836282300{i:02d}")
        self.yaz("veri/urunler.local.csv", "\n".join(satirlar) + "\n")

    def durum(self, ortam=None):
        return panel.durum(self.kok, ortam if ortam is not None else {}, SIMDI)


class ToplayiciTesti(Temel):
    def test_bos_proje_cokmez(self):
        d = self.durum()
        for bolum, v in d.items():
            if isinstance(v, dict):
                self.assertNotIn("hata", v, bolum)
        self.assertEqual(d["kurulum"]["tamam"], 0)
        self.assertTrue(all(not x["var"] for x in d["kanallar"]))
        self.assertEqual((d["analiz"]["var"], d["finans"]["var"]), (False, False))
        self.assertEqual(d["karar_defteri"]["sayim"]["bekliyor"], 0)
        self.assertEqual((d["teklifler"]["toplam"], d["bulgular"]["toplam"]), (0, 0))
        self.assertFalse(d["zamanlayici"]["etkin"])

    def test_kurulum_maddeleri(self):
        self.katalog(10, maliyetli=9, stoklu=9)
        self.yaz("veri/analiz.json", {"komisyon_orani": {"trendyol": 18}, "kargo_tarifesi": {"trendyol": [[1, 45]]}})
        self.yaz("veri/teklif.json", {"hedef_marj_b2b": 0.2, "min_marj_b2b": 0.1})
        self.yaz("zamanlama.json", {"etkin": True})
        self.yaz("yedekler/ofis-yedek-20261130-110000.zip", "x")
        d = self.durum({"TRENDYOL_SATICI_ID": "1", "TRENDYOL_API_KEY": "k", "TRENDYOL_API_SECRET": SIR, "OZON_CLIENT_ID": "x"})
        k = {m["id"]: m for m in d["kurulum"]["maddeler"]}
        self.assertTrue(all(k[i]["tamam"] for i in ("katalog", "maliyet", "stok", "analiz_ayar", "teklif_ayar", "api", "zamanlayici", "yedek")))
        self.assertEqual(d["kurulum"]["tamam"], d["kurulum"]["toplam"])
        self.assertIn("trendyol: dolu", k["api"]["ayrinti"])
        self.assertIn("ozon: boş", k["api"]["ayrinti"])                              # yarım anahtar seti dolu sayılmaz

    def test_yedek_maddesi(self):
        m = lambda: {x["id"]: x for x in self.durum()["kurulum"]["maddeler"]}["yedek"]  # noqa: E731
        self.assertEqual((m()["tamam"], m()["ayrinti"]), (False, "hiç yedek yok"))
        self.yaz("yedekler/ofis-yedek-20261120-100000.zip", "x")                          # 11 gün önce: eski
        self.assertFalse(m()["tamam"])
        self.assertIn("python yedek.py", m()["adim"])
        self.yaz("yedekler/ofis-yedek-20261201-090000.zip", "x")                          # 3 saat önce
        self.assertTrue(m()["tamam"])
        self.assertIn("son yedek 3 saat önce (2 yedek)", m()["ayrinti"])

    def test_kurulum_eksikleri_yapilacak_adimiyla(self):
        self.katalog(10, maliyetli=2)
        k = {m["id"]: m for m in self.durum()["kurulum"]["maddeler"]}
        self.assertFalse(k["maliyet"]["tamam"])
        self.assertEqual(k["maliyet"]["ayrinti"], "2/10 ürünün maliyeti dolu")
        self.assertIn("birim_maliyet_tl", k["maliyet"]["adim"])
        self.assertTrue(k["katalog"]["tamam"])
        self.yaz("veri/urunler.local.csv", "")                                          # boş/bozuk dosya
        self.assertEqual(self.durum()["kurulum"]["katalog"]["urun"], 0)

    def test_sir_degerleri_sizmaz(self):
        self.katalog()
        self.yaz(".env", f"TRENDYOL_API_SECRET={SIR}\n")
        d = self.durum({"TRENDYOL_SATICI_ID": "1", "TRENDYOL_API_KEY": "k", "TRENDYOL_API_SECRET": SIR, "OFIS_PAROLA": SIR, "HAKEDIS_IBAN": "TR26 0006"})
        dump = json.dumps(d, ensure_ascii=False)
        self.assertNotIn(SIR, dump)
        self.assertNotIn("TR26", dump)

    def test_kanallar(self):
        self.yaz("veri/trendyol/ozet.json", {"olusturma": "2026-12-01T10:00:00", "siparis_paketi": 40, "gecerli_ciro_tl": 12000.5, "iptal_orani": 0.05,
                                             "dusuk_stok": [{"sku": "a"}], "onaysiz_urun": ["x", "y"], "bekleyen_soru": 3, "kaynak_hatalari": {"soru": "hata"}})
        self.yaz("veri/pttavm/ozet.json", {"olusturma": "2026-12-01T11:00:00", "dosya_tarihleri": {"siparisler": "2026-11-28T12:00:00", "urunler": "2026-11-29T12:00:00"},
                                           "siparis_paketi": 5, "kaynak_hatalari": {}})
        self.yaz("veri/temu/ozet.json", {"olusturma": "2026-12-01T11:00:00", "siparis_paketi": 0,
                                         "kaynak_hatalari": {"siparis": "dosya yok: veri/ithal/temu/siparisler.csv", "urun": "dosya yok: x"}})
        self.yaz("veri/ozon/ozet.json", {"olusturma": "2026-12-01T11:00:00", "siparis_paketi": 2, "not": "UYARI: RUB para biriminde veri var", "kaynak_hatalari": {}})
        k = {x["kanal"]: x for x in self.durum()["kanallar"]}
        t = k["trendyol"]
        self.assertEqual((t["var"], t["yas_saat"], t["siparis"], t["ciro_tl"], t["dusuk_stok"], t["onaysiz"], t["bekleyen_soru"], t["hatalar"]),
                         (True, 2.0, 40, 12000.5, 1, 2, 3, ["soru"]))
        self.assertEqual(k["pttavm"]["yas_saat"], 72.0)                                   # rapor kanalında en eski dosya tarihi
        self.assertFalse(k["temu"]["var"])                                                # yalnız "dosya yok" = veri yok
        self.assertTrue(k["ozon"]["para_uyarisi"])
        self.assertEqual((k["trendyol"]["tur"], k["pttavm"]["tur"], k["nidazeytin"]["tur"]), ("api", "rapor", "site"))

    def test_analiz_finans_site_zamanlayici_teklif_karar(self):
        self.yaz("veri/analiz/ozet.json", {"olusturma": "x", "marj_durumlari": {"trendyol": {"zarar": 2, "iyi": 3}, "n11": {"zarar": 1, "hesaplanamadi": 4}},
                                           "zarar_edenler": [{"sku": "A", "kanal": "trendyol", "net_marj_tl": -3.5}], "fiyat_farki_sayisi": 2, "stok_bulgu_sayisi": 1,
                                           "listeleme_sorun_sayisi": 5, "eksik_veri": {"maliyet_ya_da_kdv_eksik_sku": ["a", "b"], "ana_stok_bos_sku": []}})
        a = self.durum()["analiz"]
        self.assertEqual((a["marj"], a["fiyat_farki_sayisi"], a["eksik_veri"]["maliyet_ya_da_kdv_eksik_sku"]), ({"zarar": 3, "iyi": 3, "hesaplanamadi": 4}, 2, 2))
        self.yaz("veri/finans/ozet.json", {"olusturma": "x", "kanallar": ["trendyol"], "mutabakat_ozeti": {"toplam_bulunamayan": 770.0}, "hatalar": {}})
        self.assertEqual(self.durum()["finans"]["mutabakat"]["toplam_bulunamayan"], 770.0)
        self.yaz("veri/nidazeytin/denetim.json", {"olusturma": "2026-12-01T11:00:00", "taranan_sayfa": 100, "kirik_baglantilar": [],
                                                  "bulgular": [{"kod": "h1_yok", "onem": "orta", "sayfa": 36}, {"kod": "gecersiz_jsonld", "onem": "yuksek", "sayfa": 1}]})
        self.yaz("cikti/merchant/rapor.json", {"olusturma": "2026-12-01T09:00:00", "beslemede": 52, "urun_xml": 53, "haric": {"a": "x"}, "uyarilar": {"b": ["y"]},
                                               "gtin_yok": ["c"], "stokta_degil": [], "bozuk_jsonld_sayfalar": ["u"]})
        s = self.durum()["site"]
        self.assertEqual((s["denetim"]["onem_sayimi"], s["denetim"]["yas_saat"]), ({"orta": 1, "yuksek": 1}, 1.0))
        self.assertEqual((s["merchant"]["beslemede"], s["merchant"]["haric"], s["merchant"]["bozuk_jsonld"]), (52, 1, 1))
        self.assertFalse(s["xml"]["var"])
        self.yaz("cikti/gunluk/2026-11-30.md", "x")
        self.yaz("cikti/gunluk/2026-12-01.md", "y")
        self.yaz("durum/zamanlayici.json", {"son_tik": "2026-12-01T08:00:00", "model_sayac": {"2026-12-01": 2}})
        z = self.durum()["zamanlayici"]
        self.assertEqual((z["son_gunluk_ozet"], z["son_tik_yas_saat"], z["bugun_model_gorevi"]), ("2026-12-01.md", 4.0, 2))
        oneriler.kaydet("pazaryeri-tr", "k1", [{"baslik": "Fiyat öner", "tur": "fiyat", "kanal": "trendyol"}], simdi=SIMDI, dizin=os.path.join(self.kok, "durum"))
        kd = self.durum()["karar_defteri"]
        self.assertEqual((kd["sayim"]["bekliyor"], kd["bekleyen"][0]["baslik"]), (1, "Fiyat öner"))
        self.yaz("durum/teklifler.json", [{"no": "T-1", "tarih": "2026-12-01", "musteri": "Otel", "genel_toplam": 1000.0, "dosyalar": {}}])
        self.assertEqual(self.durum()["teklifler"]["son"][0]["no"], "T-1")

    def test_bulgular_kural_motorundan(self):
        self.yaz("veri/trendyol/ozet.json", {"olusturma": SIMDI.isoformat(), "siparis_paketi": 40, "iptal_orani": 0.0, "kaynak_hatalari": {},
                                             "dusuk_stok": [{"sku": "A", "baslik": "a", "stok": 1}]})
        b = self.durum()["bulgular"]
        self.assertEqual(b["toplam"], 1)
        self.assertEqual((b["ilk"][0]["onem"], b["ilk"][0]["ajan"]), ("yuksek", "tedarik-stok"))

    def test_bozuk_dosya_bolumu_dusurmez(self):
        self.yaz("veri/analiz/ozet.json", "{bozuk")
        self.yaz("veri/trendyol/ozet.json", "{bozuk")
        self.yaz("durum/oneriler.json", {"oneriler": 5})                                   # beklenmeyen şema: bölüm hata verir, panel ayakta kalır
        d = self.durum()
        self.assertEqual(d["analiz"], {"var": False})
        self.assertFalse(d["kanallar"][0]["var"])
        self.assertIn("hata", d["karar_defteri"])
        self.assertIn("kurulum", d)


class ApiTesti(Temel):
    def test_api_ve_sayfa(self):
        import sunucu

        class Sessiz(sunucu.Isleyici):
            def log_message(self, *a):
                pass

        self.katalog()
        p = mock.patch.object(panel, "KOK", self.kok)
        p.start()
        self.addCleanup(p.stop)
        s = ThreadingHTTPServer(("127.0.0.1", 0), Sessiz)
        s.daemon_threads = True
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        taban = f"http://127.0.0.1:{s.server_address[1]}"
        with urllib.request.urlopen(taban + "/api/panel") as y:
            j = json.loads(y.read())
        self.assertEqual(j["kurulum"]["katalog"]["urun"], 10)
        self.assertIn("kanallar", j)
        with urllib.request.urlopen(taban + "/panel.html") as y:
            self.assertIn("Durum Paneli", y.read().decode("utf-8"))


if __name__ == "__main__":
    unittest.main()

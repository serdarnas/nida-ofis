"""Trendyol bağlayıcısı birim testleri: gerçek ağ/kimlik yok, sahte API.

python -m unittest discover -s testler -v
"""
import base64
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import trendyol as t  # noqa: E402

SIMDI = datetime(2026, 11, 30, 12, 0, tzinfo=timezone(timedelta(hours=3)))


def sahte_api(sayfalar_siparis=2):
    """URL'ye göre sabit yanıt veren sahte http_al; çağrıları kaydeder."""
    cagrilar = []

    def http_al(url, basliklar):
        cagrilar.append((url, basliklar))
        if "/order/" in url:
            sayfa = int(url.split("page=")[1].split("&")[0])
            paket = {"id": 100 + sayfa, "orderNumber": f"N{sayfa}", "orderDate": 1790000000000,
                     "status": "Delivered" if sayfa == 0 else "Cancelled", "grossAmount": 300, "totalDiscount": 50,
                     "totalPrice": 250, "cargoProviderName": "Yurtiçi", "cargoDeci": 3,
                     "customerFirstName": "GIZLI", "shipmentAddress": {"fullAddress": "GIZLI"},
                     "lines": [{"merchantSku": "NZ-YAG-EH-1L", "barcode": "B1", "productName": "Yağ 1L",
                                "quantity": 2, "price": 150, "discount": 25, "amount": 250, "commission": 18}]}
            return 200, json.dumps({"content": [paket], "totalPages": sayfalar_siparis}).encode()
        if "/product/" in url:
            onayli = "approved=true" in url
            urun = {"stockCode": "NZ-YAG-EH-1L" if onayli else "YENI-1", "barcode": "B1", "title": "Yağ 1L",
                    "quantity": 3 if onayli else 50, "listPrice": 300, "salePrice": 250,
                    "approved": onayli, "onSale": onayli, "archived": False}
            return 200, json.dumps({"content": [urun], "totalPages": 1}).encode()
        if "/qna/" in url:
            q = {"id": 7, "creationDate": 1790000000000, "productName": "Yağ", "text": "Asit oranı?",
                 "status": "WAITING_FOR_ANSWER", "userName": "GIZLI"}
            return 200, json.dumps({"content": [q], "totalPages": 1}).encode()
        return 404, b""

    return http_al, cagrilar


class TrendyolTesti(unittest.TestCase):
    def istemci(self, http_al):
        return t.Istemci("12345", "anahtar", "gizli", http_al=http_al, uyku=lambda s: None)

    def test_kimlik_basligi_ve_user_agent(self):
        http_al, cagrilar = sahte_api()
        self.istemci(http_al).al(t.YOL_URUN, {"page": 0, "size": 50})
        _, b = cagrilar[0]
        self.assertEqual(b["Authorization"], "Basic " + base64.b64encode(b"anahtar:gizli").decode())
        self.assertEqual(b["User-Agent"], "12345 - SelfIntegration")

    def test_yalniz_izinli_host_ve_https(self):
        http_al, cagrilar = sahte_api()
        self.istemci(http_al).al(t.YOL_URUN, {})
        self.assertTrue(cagrilar[0][0].startswith("https://apigw.trendyol.com/integration/product/sellers/12345/"))

    def test_sayfalama_tum_sayfalari_gezer(self):
        http_al, cagrilar = sahte_api(sayfalar_siparis=3)
        sonuc = t.siparisleri_cek(self.istemci(http_al), gun=7)
        self.assertEqual(len(sonuc), 3)  # 3 farklı paket id
        self.assertEqual(len(cagrilar), 3)

    def test_pii_cikmaz(self):
        http_al, _ = sahte_api()
        sonuc = t.siparisleri_cek(self.istemci(http_al), gun=7)
        self.assertNotIn("GIZLI", json.dumps(sonuc, ensure_ascii=False))
        soru = t.sorulari_cek(self.istemci(http_al))
        self.assertNotIn("GIZLI", json.dumps(soru, ensure_ascii=False))

    def test_14_gunluk_dilimler(self):
        d = t.zaman_dilimleri(30, SIMDI)
        self.assertEqual(len(d), 3)  # 14 + 14 + 2
        for bas, bit in d:
            self.assertLessEqual(bit - bas, 14 * 24 * 3600 * 1000)
        self.assertEqual(len(t.zaman_dilimleri(9999, SIMDI)), 9)  # MAKS_GUN=120 -> 9 dilim

    def test_429_yeniden_dener_sonra_basarir(self):
        cevaplar = [(429, b""), (503, b""), (200, b'{"content": [], "totalPages": 0}')]
        uykular = []
        ist = t.Istemci("1", "a", "b", http_al=lambda u, b: cevaplar.pop(0), uyku=uykular.append)
        self.assertEqual(ist.al(t.YOL_URUN, {}), {"content": [], "totalPages": 0})
        self.assertEqual(uykular, [2, 4])

    def test_401_hemen_durur_ve_sir_sizdirmaz(self):
        sayac = []

        def http_al(u, b):
            sayac.append(1)
            raise urllib.error.HTTPError(u, 401, "x", {}, None)

        ist = t.Istemci("1", "ANAHTAR-SIR", "GIZLI-SIR", http_al=http_al, uyku=lambda s: None)
        with self.assertRaises(t.BaglayiciHatasi) as cm:
            ist.al(t.YOL_URUN, {})
        self.assertEqual(len(sayac), 1)
        self.assertNotIn("SIR", str(cm.exception))

    def test_kimlik_eksikse_hata(self):
        eski = {k: os.environ.pop(k, None) for k in ("TRENDYOL_SATICI_ID", "TRENDYOL_API_KEY", "TRENDYOL_API_SECRET")}
        try:
            with self.assertRaises(t.BaglayiciHatasi) as cm:
                t.kimlik_oku()
            self.assertIn("TRENDYOL_API_KEY", str(cm.exception))
        finally:
            for k, v in eski.items():
                if v is not None:
                    os.environ[k] = v

    def test_ozet_ve_dosyalar(self):
        http_al, _ = sahte_api(sayfalar_siparis=2)
        katalog = {"NZ-YAG-EH-1L": {"sku": "NZ-YAG-EH-1L", "birim_maliyet_tl": ""},
                   "NZ-YAG-EH-5L": {"sku": "NZ-YAG-EH-5L", "birim_maliyet_tl": "900"}}
        with tempfile.TemporaryDirectory() as d:
            yazilan = t.calistir(self.istemci(http_al), gun=7, dizin=d, katalog=katalog)
            self.assertEqual(sorted(os.path.basename(y) for y in yazilan),
                             ["ozet.json", "siparisler.json", "sorular.json", "urunler.json"])
            with open(os.path.join(d, "ozet.json"), encoding="utf-8") as f:
                o = json.load(f)
        self.assertEqual(o["siparis_paketi"], 2)
        self.assertEqual((o["gecerli_paket"], o["iptal_paket"]), (1, 1))
        self.assertEqual(o["gecerli_ciro_tl"], 250.0)
        self.assertEqual(o["iptal_orani"], 0.5)
        self.assertEqual(o["en_cok_satanlar"][0]["adet"], 2)
        self.assertEqual(o["en_cok_satanlar"][0]["iptal_adet"], 2)
        self.assertEqual([u["sku"] for u in o["dusuk_stok"]], ["NZ-YAG-EH-1L"])  # stok 3 <= 5
        self.assertEqual(o["onaysiz_urun"], ["YENI-1"])
        self.assertEqual(o["bekleyen_soru"], 1)
        self.assertEqual(o["maliyeti_bos_sku"], ["NZ-YAG-EH-1L"])
        self.assertEqual(o["katalogda_olmayan_sku"], ["YENI-1"])

    def test_sadece_urun_ozet_yazmaz(self):
        http_al, _ = sahte_api()
        with tempfile.TemporaryDirectory() as d:
            yazilan = t.calistir(self.istemci(http_al), sadece="urun", dizin=d)
            self.assertEqual([os.path.basename(y) for y in yazilan], ["urunler.json"])


if __name__ == "__main__":
    unittest.main()

"""Ozon bağlayıcısı birim testleri: gerçek ağ/kimlik yok, sahte API.

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import ozon as o  # noqa: E402
from baglayicilar import temel  # noqa: E402


def sahte_api(toplam_gonderi=3, para="RUB", stok_hatasi=False):
    cagrilar = []

    def gonderi(i):
        return {"posting_number": f"0100-{i}-1", "order_id": 900 + i, "order_number": f"0100-{i}",
                "status": "delivered" if i == 0 else ("cancelled" if i == 1 else "awaiting_deliver"),
                "in_process_at": "2026-11-20T10:00:00Z",
                "delivery_method": {"name": "Ozon Global Logistics"},
                "customer": {"name": "GIZLI", "phone": "GIZLI", "address": {"city": "GIZLI"}},
                "analytics_data": {"region": "GIZLI", "city": "GIZLI"},
                "products": [{"sku": 555, "offer_id": "NZ-YAG-EH-1L", "name": "Olive oil 1L", "quantity": 2,
                              "price": "125.50", "currency_code": para}],
                "financial_data": {"products": [{"product_id": 555, "commission_percent": 12,
                                                 "total_discount_value": 5.0}]}}

    def http_al(url, basliklar, govde=None):
        cagrilar.append((url, basliklar, govde))
        yol = urllib.parse.urlparse(url).path
        g = json.loads(govde) if govde else {}
        if yol == "/v3/posting/fbs/list":
            bas = g["offset"]
            kayit = [gonderi(i) for i in range(bas, min(bas + g["limit"], toplam_gonderi))]
            return 200, json.dumps({"result": {"postings": kayit, "has_next": bas + g["limit"] < toplam_gonderi}}).encode()
        if yol == "/v3/product/list":
            if g["last_id"]:
                return 200, json.dumps({"result": {"items": [], "total": 2, "last_id": ""}}).encode()
            return 200, json.dumps({"result": {"items": [{"product_id": 555, "offer_id": "NZ-YAG-EH-1L"},
                                                          {"product_id": 556, "offer_id": "YENI-1"}],
                                                "total": 2, "last_id": "SON"}}).encode()
        if yol == "/v3/product/info/list":
            return 200, json.dumps({"items": [
                {"id": 555, "offer_id": "NZ-YAG-EH-1L", "name": "Olive oil 1L", "price": "125.50", "old_price": "150",
                 "currency_code": para, "barcodes": ["869001"], "statuses": {"status": "price_sent"},
                 "visible": True, "is_archived": False},
                {"id": 556, "offer_id": "YENI-1", "name": "Yeni", "price": "99", "currency_code": para,
                 "statuses": {"status": "failed_moderation"}, "errors": [{"description": "Görsel yok"}]}]}).encode()
        if yol == "/v4/product/info/stocks":
            if stok_hatasi:
                return 500, b""
            if g["cursor"]:
                return 200, json.dumps({"items": [], "cursor": ""}).encode()
            return 200, json.dumps({"items": [
                {"product_id": 555, "offer_id": "NZ-YAG-EH-1L", "stocks": [{"type": "fbs", "present": 9, "reserved": 5}]},
                {"product_id": 556, "offer_id": "YENI-1", "stocks": [{"type": "fbs", "present": 40, "reserved": 0}]}],
                "cursor": "C1"}).encode()
        return 404, b""

    return http_al, cagrilar


class OzonTesti(unittest.TestCase):
    def istemci(self, http_al):
        return o.Istemci("12345", "api-sir", http_al=http_al, uyku=lambda s: None)

    def test_basliklar_ve_post_beyaz_liste(self):
        http_al, cagrilar = sahte_api()
        ist = self.istemci(http_al)
        ist.sorgu(o.URL_URUN_LISTE, {"filter": {}, "last_id": "", "limit": 1}, "x")
        _, b, g = cagrilar[0]
        self.assertEqual((b["Client-Id"], b["Api-Key"], b["Content-Type"]), ("12345", "api-sir", "application/json"))
        for kotu in ("https://api-seller.ozon.ru/v2/products/import", "https://api-seller.ozon.ru/v2/product/import/prices",
                     "https://api-seller.ozon.ru/v1/product/archive", "https://evil.example.com/v3/product/list"):
            with self.assertRaises(temel.BaglayiciHatasi, msg=kotu):
                ist.post_url(kotu, b"{}", "application/json", "x")

    def test_gonderi_sayfalama_pii_ve_alanlar(self):
        http_al, cagrilar = sahte_api(toplam_gonderi=230)
        sonuc = o.gonderileri_cek(self.istemci(http_al), gun=7)
        self.assertEqual(len(sonuc), 230)
        self.assertEqual(len(cagrilar), 3)  # 100 + 100 + 30
        self.assertNotIn("GIZLI", json.dumps(sonuc, ensure_ascii=False))
        s = sonuc[0]
        self.assertEqual((s["siparis_no"], s["paket_id"], s["durum"], s["kargo_firmasi"]),
                         ("0100-0", "0100-0-1", "delivered", "Ozon Global Logistics"))
        l = s["satirlar"][0]
        self.assertEqual((l["sku"], l["barkod"], l["adet"], l["tutar"], l["komisyon_orani"]),
                         ("NZ-YAG-EH-1L", "555", 2, 251.0, 12))
        self.assertEqual(l["indirim"], 5.0)

    def test_dilimler_30_gun(self):
        http_al, cagrilar = sahte_api(toplam_gonderi=1)
        o.gonderileri_cek(self.istemci(http_al), gun=75)
        self.assertEqual(len(cagrilar), 3)  # 30 + 30 + 15

    def test_urunler_bilgi_ve_stok_birlesir(self):
        http_al, _ = sahte_api()
        u = o.urunleri_cek(self.istemci(http_al))
        self.assertEqual(len(u), 2)
        self.assertEqual((u[0]["sku"], u[0]["barkod"], u[0]["stok"], u[0]["rezerve"], u[0]["satis_fiyati"]),
                         ("NZ-YAG-EH-1L", "869001", 4, 5, 125.5))  # 9 - 5 rezerve
        self.assertTrue(u[0]["satista"] and u[0]["onayli"])
        self.assertFalse(u[1]["onayli"] or u[1]["satista"])
        self.assertEqual(u[1]["ilk_hata"], "Görsel yok")

    def test_ozet_ve_yabanci_para_uyarisi(self):
        http_al, _ = sahte_api(para="RUB")
        katalog = {"NZ-YAG-EH-1L": {"sku": "NZ-YAG-EH-1L", "birim_maliyet_tl": ""}}
        with tempfile.TemporaryDirectory() as d:
            yazilan, hatalar = o.calistir(self.istemci(http_al), gun=7, dizin=d, katalog=katalog)
            self.assertEqual(hatalar, {})
            with open(os.path.join(d, "ozet.json"), encoding="utf-8") as f:
                r = json.load(f)
        self.assertEqual((r["siparis_paketi"], r["gecerli_paket"], r["iptal_paket"]), (3, 2, 1))
        self.assertIn("RUB", r["not"])
        self.assertEqual(r["para_birimleri"], ["RUB"])
        self.assertIsNone(r["bekleyen_soru"])
        self.assertEqual([x["sku"] for x in r["dusuk_stok"]], ["NZ-YAG-EH-1L"])
        self.assertEqual(r["onaysiz_urun"], ["YENI-1"])
        self.assertIn("kapsam", r["desteklenmeyen"])

    def test_try_ise_para_uyarisi_yok(self):
        http_al, _ = sahte_api(para="TRY")
        with tempfile.TemporaryDirectory() as d:
            o.calistir(self.istemci(http_al), gun=7, dizin=d, katalog={})
            with open(os.path.join(d, "ozet.json"), encoding="utf-8") as f:
                self.assertNotIn("para biriminde", json.load(f)["not"])

    def test_stok_dusse_urun_kaynagi_hata_verir(self):
        http_al, _ = sahte_api(stok_hatasi=True)
        with tempfile.TemporaryDirectory() as d:
            yazilan, hatalar = o.calistir(self.istemci(http_al), gun=7, dizin=d, katalog={})
            self.assertEqual(list(hatalar), ["urun"])
            self.assertEqual(sorted(os.path.basename(y) for y in yazilan), ["ozet.json", "siparisler.json"])

    def test_401_sir_sizdirmaz(self):
        def http_al(u, b, g=None):
            raise urllib.error.HTTPError(u, 401, "x", {}, None)

        ist = o.Istemci("CID-SIR", "ANAHTAR-SIR", http_al=http_al, uyku=lambda s: None)
        with self.assertRaises(temel.BaglayiciHatasi) as cm:
            ist.sorgu(o.URL_GONDERI, {}, "siparis")
        self.assertNotIn("SIR", str(cm.exception))

    def test_kimlik_eksik(self):
        eski = {k: os.environ.pop(k, None) for k in ("OZON_CLIENT_ID", "OZON_API_KEY")}
        try:
            with self.assertRaises(temel.BaglayiciHatasi) as cm:
                o.kimlik_oku()
            self.assertIn("OZON_API_KEY", str(cm.exception))
        finally:
            for k, v in eski.items():
                if v is not None:
                    os.environ[k] = v

    def test_durum_siniflari(self):
        self.assertTrue(o.iptal_mi("cancelled"))
        self.assertTrue(o.iade_mi("returned_to_seller"))
        self.assertFalse(o.iptal_mi("delivered"))


if __name__ == "__main__":
    unittest.main()

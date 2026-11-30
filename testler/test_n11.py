"""N11 bağlayıcısı birim testleri: gerçek ağ/kimlik yok, sahte API.

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import n11 as n  # noqa: E402
from baglayicilar import temel  # noqa: E402


def sahte_api(toplam_paket=3):
    cagrilar = []

    def paket(i):
        return {"id": 1000 + i, "orderNumber": f"N{i}", "lastModifiedDate": 1790000000000,
                "shipmentPackageStatus": "Delivered" if i == 0 else ("Cancelled" if i == 1 else "Shipped"),
                "cargoProviderName": "Yurtiçi", "totalAmount": 230.0, "totalDiscountAmount": 20.0,
                "packageHistories": [{"createdDate": 1789000000000, "status": "Created"}],
                "billingAddress": {"fullName": "GIZLI", "address": "GIZLI"},
                "shippingAddress": {"fullName": "GIZLI", "gsm": "GIZLI"},
                "lines": [{"orderLineId": 1, "stockCode": "NZ-YAG-EH-1L", "barcode": "B1", "productName": "Yağ 1L",
                           "quantity": 2, "price": 125.0, "sellerDiscount": 15.0, "sellerCouponDiscount": 5.0,
                           "sellerInvoiceAmount": 230.0, "commissionRate": 20, "sellerCampaignCommissionRate": 3,
                           "orderItemLineItemStatusName": "Picking"}]}

    def http_al(url, basliklar):
        cagrilar.append((url, basliklar))
        sayfa = int(url.split("page=")[1].split("&")[0])
        if "/shipmentPackages" in url:
            boyut = int(url.split("size=")[1].split("&")[0])
            bas = sayfa * boyut
            kayit = [paket(i) for i in range(bas, min(bas + boyut, toplam_paket))]
            return 200, json.dumps({"content": kayit, "page": sayfa, "size": boyut,
                                    "totalPages": -(-toplam_paket // boyut)}).encode()
        if "/product-query" in url:
            urunler = [
                {"stockCode": "NZ-YAG-EH-1L", "barcode": "B1", "title": "Yağ 1L", "quantity": 4, "listPrice": 150,
                 "salePrice": 125, "status": "Active", "saleStatus": "On_Sale", "commissionRate": 20, "vatRate": 1},
                {"stockCode": "YENI-1", "barcode": "B2", "title": "Yeni", "quantity": 30, "listPrice": 99,
                 "salePrice": 99, "status": "CatalogRejected", "saleStatus": "Out_Of_Stock",
                 "rejectInfo": {"neden": "görsel"}}]
            return 200, json.dumps({"content": urunler if sayfa == 0 else [], "totalPages": 1}).encode()
        return 404, b""

    return http_al, cagrilar


class N11Testi(unittest.TestCase):
    def istemci(self, http_al):
        return n.Istemci("anahtar-x", "gizli-x", http_al=http_al, uyku=lambda s: None)

    def test_basliklar_ve_host(self):
        http_al, cagrilar = sahte_api()
        self.istemci(http_al).al(n.URL_URUN, {"page": 0, "size": 1}, "urun")
        url, b = cagrilar[0]
        self.assertTrue(url.startswith("https://api.n11.com/ms/product-query?"))
        self.assertEqual((b["appKey"], b["appSecret"]), ("anahtar-x", "gizli-x"))
        with self.assertRaises(temel.BaglayiciHatasi):
            self.istemci(http_al).al_url("https://evil.example.com/x", {}, "x")

    def test_sayfalama_bos_sayfaya_ya_da_totalpages_a_kadar(self):
        http_al, cagrilar = sahte_api(toplam_paket=250)
        sonuc = n.siparisleri_cek(self.istemci(http_al), gun=7)
        self.assertEqual(len(sonuc), 250)  # 100 + 100 + 50
        self.assertEqual(len(cagrilar), 3)

    def test_pii_cikmaz_ve_alanlar(self):
        http_al, _ = sahte_api()
        sonuc = n.siparisleri_cek(self.istemci(http_al), gun=7)
        self.assertNotIn("GIZLI", json.dumps(sonuc, ensure_ascii=False))
        s = sonuc[0]
        self.assertEqual((s["siparis_no"], s["paket_id"], s["durum"]), ("N0", 1000, "Delivered"))
        self.assertEqual(s["odenen_tutar"], 230.0)
        self.assertEqual(s["brut_tutar"], 250.0)
        self.assertTrue(s["tarih"].startswith("2026-"))
        l = s["satirlar"][0]
        self.assertEqual((l["sku"], l["adet"], l["tutar"], l["indirim"]), ("NZ-YAG-EH-1L", 2, 230.0, 20.0))
        self.assertEqual(l["komisyon_orani"], 17.0)  # 20 - 3 kampanya

    def test_net_tutar_yoksa_hesaplanir(self):
        s = n.siparis_sade({"id": 1, "shipmentPackageStatus": "Shipped",
                            "lines": [{"stockCode": "A", "quantity": 3, "price": 100, "sellerDiscount": 30}]})
        self.assertEqual(s["satirlar"][0]["tutar"], 270.0)
        self.assertEqual(s["odenen_tutar"], 270.0)

    def test_urun_durumlari(self):
        http_al, _ = sahte_api()
        u = n.urunleri_cek(self.istemci(http_al))
        self.assertTrue(u[0]["satista"] and u[0]["onayli"])
        self.assertFalse(u[1]["onayli"] or u[1]["satista"])
        self.assertIn("görsel", u[1]["red_nedeni"])

    def test_ozet_ve_soru_null(self):
        http_al, _ = sahte_api()
        katalog = {"NZ-YAG-EH-1L": {"sku": "NZ-YAG-EH-1L", "birim_maliyet_tl": ""}}
        with tempfile.TemporaryDirectory() as d:
            yazilan, hatalar = n.calistir(self.istemci(http_al), gun=7, dizin=d, katalog=katalog)
            self.assertEqual(hatalar, {})
            self.assertEqual(sorted(os.path.basename(y) for y in yazilan),
                             ["ozet.json", "siparisler.json", "urunler.json"])
            with open(os.path.join(d, "ozet.json"), encoding="utf-8") as f:
                o = json.load(f)
        self.assertEqual((o["siparis_paketi"], o["gecerli_paket"], o["iptal_paket"]), (3, 2, 1))
        self.assertEqual(o["gecerli_ciro_tl"], 460.0)
        self.assertIsNone(o["bekleyen_soru"])
        self.assertIn("soru", o["desteklenmeyen"])
        self.assertEqual([x["sku"] for x in o["dusuk_stok"]], ["NZ-YAG-EH-1L"])
        self.assertEqual(o["onaysiz_urun"], ["YENI-1"])
        self.assertEqual(o["maliyeti_bos_sku"], ["NZ-YAG-EH-1L"])

    def test_kaynak_dusse_digeri_yazilir(self):
        http_al, _ = sahte_api()

        def kismi(url, b):
            if "/product-query" in url:
                raise urllib.error.HTTPError(url, 500, "x", {}, None)
            return http_al(url, b)

        with tempfile.TemporaryDirectory() as d:
            yazilan, hatalar = n.calistir(self.istemci(kismi), gun=7, dizin=d, katalog={})
            self.assertEqual(list(hatalar), ["urun"])
            self.assertEqual(sorted(os.path.basename(y) for y in yazilan), ["ozet.json", "siparisler.json"])

    def test_401_sir_sizdirmaz(self):
        def http_al(u, b):
            raise urllib.error.HTTPError(u, 401, "x", {}, None)

        ist = n.Istemci("ANAHTAR-SIR", "GIZLI-SIR", http_al=http_al, uyku=lambda s: None)
        with self.assertRaises(temel.BaglayiciHatasi) as cm:
            ist.al(n.URL_SIPARIS, {}, "siparis")
        self.assertNotIn("SIR", str(cm.exception))

    def test_kimlik_eksik(self):
        eski = {k: os.environ.pop(k, None) for k in ("N11_API_KEY", "N11_API_SECRET")}
        try:
            with self.assertRaises(temel.BaglayiciHatasi) as cm:
                n.kimlik_oku()
            self.assertIn("N11_API_KEY", str(cm.exception))
        finally:
            for k, v in eski.items():
                if v is not None:
                    os.environ[k] = v

    def test_dilimler_15_gunu_asmaz(self):
        for bas, bit in temel.zaman_dilimleri(90, dilim_gun=n.DILIM_GUN):
            self.assertLessEqual((bit - bas).days, 15)


if __name__ == "__main__":
    unittest.main()

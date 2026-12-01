"""Amazon bağlayıcısı birim testleri: gerçek ağ/kimlik yok, sahte API.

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
from baglayicilar import amazon as a  # noqa: E402
from baglayicilar import temel  # noqa: E402


def sahte_api(kalem_hatasi_siparis=None):
    cagrilar = []

    def siparis(i, durum):
        return {"AmazonOrderId": f"404-000000{i}", "PurchaseDate": "2026-11-20T10:00:00Z", "OrderStatus": durum,
                "FulfillmentChannel": "MFN", "ShipServiceLevel": "Std TR",
                "OrderTotal": {"CurrencyCode": "TRY", "Amount": "250.00"},
                "BuyerInfo": {"BuyerEmail": "GIZLI@x.com"}, "ShippingAddress": {"Name": "GIZLI"}}

    def http_al(url, basliklar, govde=None):
        cagrilar.append((url, basliklar, govde))
        ayrik = urllib.parse.urlparse(url)
        q = urllib.parse.parse_qs(ayrik.query)
        if ayrik.path == "/auth/o2/token":
            return 200, json.dumps({"access_token": "ERISIM-1", "expires_in": 3600, "token_type": "bearer"}).encode()
        if ayrik.path == "/orders/v0/orders":
            if "NextToken" in q:
                return 200, json.dumps({"payload": {"Orders": [siparis(2, "Pending")]}}).encode()
            return 200, json.dumps({"payload": {"Orders": [siparis(0, "Shipped"), siparis(1, "Canceled")],
                                                "NextToken": "SONRAKI"}}).encode()
        if ayrik.path.endswith("/orderItems"):
            if kalem_hatasi_siparis and kalem_hatasi_siparis in ayrik.path:
                raise urllib.error.HTTPError(url, 503, "x", {}, None)
            return 200, json.dumps({"payload": {"OrderItems": [{
                "ASIN": "B0TEST", "SellerSKU": "NZ-YAG-EH-1L", "Title": "Yağ 1L", "QuantityOrdered": 2,
                "ItemPrice": {"CurrencyCode": "TRY", "Amount": "270.00"},
                "PromotionDiscount": {"CurrencyCode": "TRY", "Amount": "20.00"}}]}}).encode()
        if ayrik.path.startswith("/listings/2021-08-01/items/"):
            if "pageToken" in q:
                return 200, json.dumps({"items": [{"sku": "YENI-1", "summaries": [{"asin": "B0YENI", "itemName": "Yeni",
                                                                                   "status": ["DISCOVERABLE"]}],
                                                   "issues": [{"severity": "ERROR", "message": "Eksik görsel"}]}]}).encode()
            return 200, json.dumps({"items": [{
                "sku": "NZ-YAG-EH-1L",
                "summaries": [{"marketplaceId": "A33AVAJ2PDY3EV", "asin": "B0TEST", "itemName": "Yağ 1L",
                               "status": ["BUYABLE", "DISCOVERABLE"]}],
                "offers": [{"price": {"currencyCode": "TRY", "amount": "135.00"}}],
                "fulfillmentAvailability": [{"fulfillmentChannelCode": "DEFAULT", "quantity": 4}]}],
                "pagination": {"nextToken": "LST2"}}).encode()
        return 404, b""

    return http_al, cagrilar


class AmazonTesti(unittest.TestCase):
    def istemci(self, http_al, saat=None):
        return a.Istemci("cid", "csec", "yenileme-sir", "A1SATICI", http_al=http_al, uyku=lambda s: None,
                         saat=saat or (lambda: 1000.0))

    def test_token_lwa_ve_erisim_basligi(self):
        http_al, cagrilar = sahte_api()
        self.istemci(http_al).al(a.URL_SIPARIS, {"x": 1}, "siparis")
        (u0, _, g0), (u1, b1, _) = cagrilar[0], cagrilar[1]
        self.assertEqual(u0, a.URL_TOKEN)
        form = urllib.parse.parse_qs(g0.decode())
        self.assertEqual(form["grant_type"], ["refresh_token"])
        self.assertEqual(form["refresh_token"], ["yenileme-sir"])
        self.assertEqual(b1["x-amz-access-token"], "ERISIM-1")
        self.assertIn("User-Agent", b1)

    def test_post_yalniz_token_ucuna(self):
        http_al, _ = sahte_api()
        ist = self.istemci(http_al)
        for kotu in ("https://sellingpartnerapi-eu.amazon.com/orders/v0/orders",
                     "https://sellingpartnerapi-eu.amazon.com/listings/2021-08-01/items/A1/X",
                     "https://evil.example.com/auth/o2/token"):
            with self.assertRaises(temel.BaglayiciHatasi, msg=kotu):
                ist.post_url(kotu, b"", "application/json", "x")

    def test_varsayilan_pazar_dogrulanmis_kimlik(self):
        self.assertEqual(a.VARSAYILAN_PAZAR, "A33AVAJ2PDY3EV")

    def test_nexttoken_sayfalama_kalemler_ve_pii(self):
        http_al, cagrilar = sahte_api()
        sonuc = a.siparisleri_cek(self.istemci(http_al), gun=7)
        self.assertEqual([s["siparis_no"] for s in sonuc], ["404-0000000", "404-0000001", "404-0000002"])
        self.assertNotIn("GIZLI", json.dumps(sonuc, ensure_ascii=False))
        self.assertEqual(sum(c[0].endswith("/orderItems") for c in cagrilar), 2)  # Pending'in kalemi çekilmez
        l = sonuc[0]["satirlar"][0]
        self.assertEqual((l["sku"], l["barkod"], l["adet"], l["tutar"], l["indirim"]),
                         ("NZ-YAG-EH-1L", "B0TEST", 2, 250.0, 20.0))
        self.assertEqual(l["liste_fiyati"], 135.0)
        self.assertEqual(sonuc[0]["lojistik"], "MFN")
        # ikinci istek NextToken taşır ve filtreleri korur
        sip = [c[0] for c in cagrilar if c[0].startswith(a.URL_SIPARIS) and "NextToken" in c[0]]
        self.assertEqual(len(sip), 1)
        self.assertIn("MarketplaceIds=A33AVAJ2PDY3EV", sip[0])

    def test_listeleme_alanlari_ve_sayfalama(self):
        http_al, _ = sahte_api()
        u = a.urunleri_cek(self.istemci(http_al))
        self.assertEqual(len(u), 2)
        self.assertEqual((u[0]["sku"], u[0]["stok"], u[0]["satis_fiyati"], u[0]["satista"]),
                         ("NZ-YAG-EH-1L", 4, 135.0, True))
        self.assertFalse(u[1]["onayli"] or u[1]["satista"])
        self.assertEqual(u[1]["ilk_hata"], "Eksik görsel")

    def test_ozet(self):
        http_al, _ = sahte_api()
        katalog = {"NZ-YAG-EH-1L": {"sku": "NZ-YAG-EH-1L", "birim_maliyet_tl": ""}}
        with tempfile.TemporaryDirectory() as d:
            yazilan, hatalar = a.calistir(self.istemci(http_al), gun=7, dizin=d, katalog=katalog)
            self.assertEqual(hatalar, {})
            with open(os.path.join(d, "ozet.json"), encoding="utf-8") as f:
                o = json.load(f)
        self.assertEqual((o["siparis_paketi"], o["gecerli_paket"], o["iptal_paket"]), (3, 2, 1))
        self.assertEqual(o["gecerli_ciro_tl"], 500.0)
        self.assertIsNone(o["bekleyen_soru"])
        self.assertEqual(o["kalemsiz_siparis"], 1)          # Pending
        self.assertIn("kalemi çekilemedi", o["not"])
        self.assertIn("iade_paket her zaman 0", o["iade_notu"])
        self.assertEqual([x["sku"] for x in o["dusuk_stok"]], ["NZ-YAG-EH-1L"])
        self.assertEqual(o["onaysiz_urun"], ["YENI-1"])
        self.assertEqual(o["maliyeti_bos_sku"], ["NZ-YAG-EH-1L"])

    def test_tek_siparisin_kalemi_dusse_digerleri_devam(self):
        http_al, _ = sahte_api(kalem_hatasi_siparis="404-0000000")
        sonuc = a.siparisleri_cek(self.istemci(http_al), gun=7)
        self.assertEqual(sonuc[0]["satirlar"], [])
        self.assertEqual(len(sonuc[1]["satirlar"]), 1)

    def test_yabanci_para_birimi_uyarisi(self):
        s = a.siparis_sade({"AmazonOrderId": "X", "OrderStatus": "Shipped",
                            "OrderTotal": {"CurrencyCode": "EUR", "Amount": "10"}}, [])
        self.assertIn("EUR", a.ozet_uret([s], [], {})["not"])

    def test_payload_yoksa_hata_ve_sir_sizmaz(self):
        ist = self.istemci(lambda u, b, g=None: (200, b'{"access_token":"t","expires_in":3600}')
                           if "o2/token" in u else (200, b'{"errors": []}'))
        with self.assertRaises(temel.BaglayiciHatasi):
            a.siparisleri_cek(ist, gun=1)

        def reddet(u, b, g=None):
            raise urllib.error.HTTPError(u, 401, "x", {}, None)

        ist = a.Istemci("CID-SIR", "SECRET-SIR", "REFRESH-SIR", "A1", http_al=reddet, uyku=lambda s: None)
        with self.assertRaises(temel.BaglayiciHatasi) as cm:
            ist.al(a.URL_SIPARIS, {}, "siparis")
        self.assertNotIn("SIR", str(cm.exception))

    def test_kimlik_eksik_ve_pazar_ezme(self):
        anahtarlar = ("AMAZON_SP_CLIENT_ID", "AMAZON_SP_CLIENT_SECRET", "AMAZON_SP_REFRESH_TOKEN",
                      "AMAZON_TR_SELLER_ID", "AMAZON_SP_MARKETPLACE_ID")
        eski = {k: os.environ.pop(k, None) for k in anahtarlar}
        try:
            with self.assertRaises(temel.BaglayiciHatasi) as cm:
                a.kimlik_oku()
            self.assertIn("AMAZON_SP_REFRESH_TOKEN", str(cm.exception))
            os.environ.update({"AMAZON_SP_CLIENT_ID": "a", "AMAZON_SP_CLIENT_SECRET": "b",
                               "AMAZON_SP_REFRESH_TOKEN": "c", "AMAZON_TR_SELLER_ID": "d"})
            self.assertEqual(a.kimlik_oku()[4], "A33AVAJ2PDY3EV")
            os.environ["AMAZON_SP_MARKETPLACE_ID"] = "BASKA"
            self.assertEqual(a.kimlik_oku()[4], "BASKA")
        finally:
            for k in anahtarlar:
                os.environ.pop(k, None)
            for k, v in eski.items():
                if v is not None:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main()

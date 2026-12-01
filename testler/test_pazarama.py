"""Pazarama bağlayıcısı birim testleri: gerçek ağ/kimlik yok, sahte API.

python -m unittest discover -s testler -v
"""
import base64
import json
import os
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import pazarama as p  # noqa: E402
from baglayicilar import temel  # noqa: E402


def sahte_api(toplam_siparis=3, token_omru=3600):
    cagrilar = []

    def siparis(i):
        return {"orderNumber": f"PZ{i}", "orderId": 500 + i, "orderDate": "2026-11-20T10:00:00",
                "orderStatus": "Delivered" if i == 0 else ("Cancelled" if i == 1 else "Shipped"),
                "totalPrice": 230.0, "customerName": "GIZLI", "shipmentAddress": {"address": "GIZLI"},
                "phone": "GIZLI", "email": "gizli@x.com",
                "orderItems": [{"productCode": "NZ-YAG-EH-1L", "productName": "Yağ 1L", "quantity": 2,
                                "listPrice": 135.0, "salePrice": 125.0, "totalPrice": 250.0, "commissionRate": 15}]}

    def http_al(url, basliklar, govde=None):
        cagrilar.append((url, basliklar, govde))
        if "connect/token" in url:
            return 200, json.dumps({"access_token": "BELIRTEC-1", "expires_in": token_omru,
                                    "token_type": "Bearer"}).encode()
        if "getOrdersForApi" in url:
            g = json.loads(govde)
            bas = (g["pageNumber"] - 1) * g["pageSize"]
            kayit = [siparis(i) for i in range(bas, min(bas + g["pageSize"], toplam_siparis))]
            return 200, json.dumps({"success": True, "data": kayit}).encode()
        if "/product/products" in url:
            sayfa = int(url.split("Page=")[1].split("&")[0])
            urunler = [
                {"code": "NZ-YAG-EH-1L", "displayName": "Yağ 1L", "stockCount": 4, "listPrice": 135,
                 "salePrice": 125, "approved": True, "isActive": True},
                {"code": "YENI-1", "displayName": "Yeni", "stockCount": 30, "listPrice": 99, "salePrice": 99,
                 "approved": False, "isActive": False}]
            return 200, json.dumps({"success": True, "data": urunler if sayfa == 1 else []}).encode()
        return 404, b""

    return http_al, cagrilar


class PazaramaTesti(unittest.TestCase):
    def istemci(self, http_al, saat=None):
        return p.Istemci("kimlik-x", "gizli-x", http_al=http_al, uyku=lambda s: None,
                         saat=saat or (lambda: 1000.0))

    def test_token_basic_ile_alinir_ve_bearer_kullanilir(self):
        http_al, cagrilar = sahte_api()
        self.istemci(http_al).al(p.URL_URUN, {"Page": 1, "Size": 1}, "urun")
        (url0, b0, g0), (url1, b1, _) = cagrilar[0], cagrilar[1]
        self.assertEqual(url0, p.URL_TOKEN)
        self.assertEqual(b0["Authorization"], "Basic " + base64.b64encode(b"kimlik-x:gizli-x").decode())
        self.assertIn(b"grant_type=client_credentials", g0)
        self.assertEqual(b1["Authorization"], "Bearer BELIRTEC-1")

    def test_token_onbelleklenir_ve_suresi_dolunca_yenilenir(self):
        http_al, cagrilar = sahte_api(token_omru=3600)
        t = [1000.0]
        ist = self.istemci(http_al, saat=lambda: t[0])
        ist.al(p.URL_URUN, {"Page": 1, "Size": 1}, "urun")
        ist.al(p.URL_URUN, {"Page": 1, "Size": 1}, "urun")
        self.assertEqual(sum("connect/token" in c[0] for c in cagrilar), 1)
        t[0] += 3600
        ist.al(p.URL_URUN, {"Page": 1, "Size": 1}, "urun")
        self.assertEqual(sum("connect/token" in c[0] for c in cagrilar), 2)

    def test_post_yalniz_izinli_uclara(self):
        http_al, _ = sahte_api()
        ist = self.istemci(http_al)
        for kotu in ("https://isortagimapi.pazarama.com/product/create",
                     "https://isortagimapi.pazarama.com/order/anything",
                     "https://evil.example.com/connect/token",
                     "http://isortagimapi.pazarama.com/order/getOrdersForApi"):
            with self.assertRaises(temel.BaglayiciHatasi, msg=kotu):
                ist.post_url(kotu, b"{}", "application/json", "x")

    def test_get_host_beyaz_liste(self):
        http_al, _ = sahte_api()
        with self.assertRaises(temel.BaglayiciHatasi):
            self.istemci(http_al).al_url("https://evil.example.com/x", {}, "x")

    def test_siparis_sayfalama_ve_pii(self):
        http_al, cagrilar = sahte_api(toplam_siparis=230)
        sonuc = p.siparisleri_cek(self.istemci(http_al), gun=7)
        self.assertEqual(len(sonuc), 230)  # 100 + 100 + 30
        self.assertEqual(sum("getOrdersForApi" in c[0] for c in cagrilar), 3)
        self.assertNotIn("GIZLI", json.dumps(sonuc, ensure_ascii=False))
        self.assertNotIn("gizli@x.com", json.dumps(sonuc))
        l = sonuc[0]["satirlar"][0]
        self.assertEqual((l["sku"], l["adet"], l["tutar"], l["indirim"]), ("NZ-YAG-EH-1L", 2, 250.0, 20.0))

    def test_ozet_ve_soru_null(self):
        http_al, _ = sahte_api()
        katalog = {"NZ-YAG-EH-1L": {"sku": "NZ-YAG-EH-1L", "birim_maliyet_tl": ""}}
        with tempfile.TemporaryDirectory() as d:
            yazilan, hatalar = p.calistir(self.istemci(http_al), gun=7, dizin=d, katalog=katalog)
            self.assertEqual(hatalar, {})
            with open(os.path.join(d, "ozet.json"), encoding="utf-8") as f:
                o = json.load(f)
        self.assertEqual((o["siparis_paketi"], o["gecerli_paket"], o["iptal_paket"]), (3, 2, 1))
        self.assertIsNone(o["bekleyen_soru"])
        self.assertIn("soru", o["desteklenmeyen"])
        self.assertEqual([x["sku"] for x in o["dusuk_stok"]], ["NZ-YAG-EH-1L"])
        self.assertEqual(o["onaysiz_urun"], ["YENI-1"])
        self.assertEqual(o["maliyeti_bos_sku"], ["NZ-YAG-EH-1L"])

    def test_sayisal_durum_uyari_verir(self):
        s = p.siparis_sade({"orderNumber": "A", "orderId": 1, "orderStatus": 5, "totalPrice": 10})
        o = p.ozet_uret([s], [], {})
        self.assertIn("sayısal kod", o["not"])

    def test_success_false_hata(self):
        with self.assertRaises(temel.BaglayiciHatasi):
            p.kayitlar({"success": False, "userMessage": "yetkisiz"})

    def test_token_hatasi_sir_sizdirmaz(self):
        def http_al(url, b, g=None):
            raise urllib.error.HTTPError(url, 401, "x", {}, None)

        ist = p.Istemci("KIMLIK-SIR", "GIZLI-SIR", http_al=http_al, uyku=lambda s: None, saat=lambda: 0.0)
        with self.assertRaises(temel.BaglayiciHatasi) as cm:
            ist.al(p.URL_URUN, {}, "urun")
        self.assertNotIn("SIR", str(cm.exception))

    def test_token_yanitinda_access_token_yoksa_hata(self):
        ist = self.istemci(lambda u, b, g=None: (200, b'{"x": 1}'))
        with self.assertRaises(temel.BaglayiciHatasi):
            ist.al(p.URL_URUN, {}, "urun")

    def test_kimlik_eksik(self):
        eski = {k: os.environ.pop(k, None) for k in ("PAZARAMA_CLIENT_ID", "PAZARAMA_CLIENT_SECRET")}
        try:
            with self.assertRaises(temel.BaglayiciHatasi) as cm:
                p.kimlik_oku()
            self.assertIn("PAZARAMA_CLIENT_ID", str(cm.exception))
        finally:
            for k, v in eski.items():
                if v is not None:
                    os.environ[k] = v


if __name__ == "__main__":
    unittest.main()

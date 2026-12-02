# Nida Zeytin (Olive Edremit Zeytincilik) — Kurumsal Marka ve Kanal Profili

> **Güvenlik Notu:** Tüm API anahtarları (`FB_APP_SECRET`, `LINKEDIN_CLIENT_SECRET`) ve pazaryeri/webmail parolaları yalnız `.env` dosyasında tutulur. Bu dosya ajanların bağlam ve kanal bilgisi için **parolasız** referans kaynağıdır.

## 1. Kurumsal Kimlik
- **Marka Adı:** Nida Zeytin
- **Resmi Ticari Unvan:** Olive Edremit Zeytincilik San. ve Tic. Ltd. Şti.
- **Bölge / Menşei:** Edremit Körfezi / Balıkesir — Coğrafi işaretli Edremit tipi zeytin ve soğuk sıkım natürel sızma zeytinyağı uzmanlığı.
- **Web Sitesi:** https://www.nidazeytin.com/
- **Müşteri İletişim & Mobil Hat:** +90 542 52 34 102
- **Kurumsal E-Posta Adresleri:**
  - `info@nidazeytin.com` (Genel iletişim, müşteri destek, Amazon bildirimleri)
  - `olive@nidazeytin.com` (Pazaryeri operasyonları, B2B/toptan satış, ihracat)
  - Webmail Arayüzü: https://nidazeytin.com/webmail/
- **Banka & Hakediş Hesabı:**
  - Banka: Garanti BBVA
  - Alıcı Unvan: Olive Edremit Zeytincilik San ve Tic Ltd Şti
  - IBAN: repoda tutulmaz (`.env` içinde `HAKEDIS_IBAN`; ajanlar kullanmaz, çıktıya yazmaz)

## 2. Satış Kanalları ve Pazaryeri Ekosistemi

### A. Kendi E-Ticaret Kanalı (DTC)
- **nidazeytin.com:** Doğrudan tüketiciye satış, yüksek marjlı özel hasat serileri, zeytinyağı ve sofralık zeytin paketleri, SEO odaklı blog ve tarif içerikleri.

### B. Yurt İçi Pazaryerleri
1. **Trendyol Partner:** https://partner.trendyol.com/ (`olive@nidazeytin.com`)
2. **Hepsiburada Merchant:** https://merchant.hepsiburada.com/ (`olive@nidazeytin.com`)
3. **N11 Mağaza (`oliveedremit`):** https://so.n11.com/ — Mağaza: https://www.n11.com/magaza/olive-edremit
4. **Pazarama İş Ortağım:** https://isortagimgiris.pazarama.com/ (`olive@nidazeytin.com`)
5. **PttAVM Merchant:** https://merchant.pttavm.com/ (`olive@nidazeytin.com`)
6. **PTT Akıllı Esnaf:** https://akilliesnaf.ptt.gov.tr/ (`olive@nidazeytin.com`)

### C. Global / Sınır Ötesi Pazaryerleri (Cross-Border)
1. **Amazon Seller Central:** https://sellercentral.amazon.com/ (`info@nidazeytin.com` & `olive@nidazeytin.com`)
   - **Amazon.com.tr (Türkiye pazarı):** Aynı Seller Central hesabında Türkiye pazaryeri olarak yönetilir (https://sellercentral.amazon.com.tr/); Türkçe listeleme, TL fiyat, FBA/FBM seçimi bu pazarın konusudur. Not: GittiGidiyor 2022'de kapandı, kanal listesinde yoktur.
2. **Ozon Global (Rusya & BDT):** https://seller.ozon.com/tr/
3. **Temu Türkiye & Global:** https://tr.seller.temu.com/ (`olive@nidazeytin.com`)

## 3. Sosyal Medya ve Kurumsal İletişim Kanalları
1. **Facebook Resmi Sayfası:** https://www.facebook.com/profile.php?id=61588278569018 (Meta App ID: `1675669933795630` — API kimlik bilgileri `.env` içinde)
2. **Instagram:** {{@kullanici_adi — kullanıcıdan alınacak}} (hesap tipi Profesyonel olmalı; yayını kullanıcı elle yapar, ofis yalnız taslak üretir)
3. **LinkedIn Kurumsal Sayfası:** https://www.linkedin.com/company/olive-edremit-zeytincilik (Client ID: `77dyyp7cu0z36l` — API kimlik bilgileri `.env` içinde)

## 4. Ürün Gamı ve Değer Önerisi
- **Natürel Sızma Zeytinyağı:** Erken Hasat Soğuk Sıkım, Olgun Hasat, Özel Rezerv (Cam şişe 250ml, 500ml, 750ml, 1L ve 2L/3L/5L teneke ambalajlar).
- **Sofralık Zeytin:** Edremit Çizik Yeşil Zeytin, Kırma Zeytin, Siyah Sele Zeytin, Gemlik tipi doğal fermente siyah zeytin, dolgulu/baharatlı gurme seriler.
- **Doğal yan ürünler:** Geleneksel Edremit zeytinyağlı el yapımı sabunlar, zeytin yaprağı çayı ve gurme hediyelik kutular.
- **Temel Mesajlar:** %100 saf Edremit Körfezi zeytini, analiz garantili düşük asit oranı, katkısız doğal fermantasyon, bahçeden sofraya izlenebilir üretim.

## 5. Canlı Veri, Fiyat ve Ürün Kaynakları
- **Canlı E-Ticaret Kataloğu & Perakende Fiyatları:** `veri/urun-fiyat-stok.md` (SoftTR Google XML Export akışından anlık ve periyodik olarak çekilir: 50+ ürün, güncel stok durumları, perakende satış fiyatları, barkod/SKU ve doğrudan ürün linkleri).
- **Dahili Maliyet, Toptan & Taban Fiyat Listesi:** `veri/fiyat-listesi.csv` veya `veri/dahili-fiyat-listesi.md` (Pazaryeri komisyon, kargo baremi ve net kâr marjı hesaplarında bu dosyalar referans alınır).


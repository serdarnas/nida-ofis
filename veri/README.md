# veri/ — tek doğru kaynak (ürün, maliyet, stok)

`urunler.csv` fiyat, marj, stok ve kampanya önerilerinin dayanağıdır. Ajanlar bu dosyayı `Read` ile okur;
boş alanlar "bilinmiyor" sayılır ve ajan **tahmin etmek yerine eksik veriyi listeler**.

## Doldurma kuralları
- UTF-8, virgül ayracı, ondalık için nokta (`249.90`). Virgül içeren metni çift tırnağa al.
- `sku`: benzersiz, boşluksuz, tüm kanallarda aynı iç kod.
- `birim_maliyet_tl`: ürünün KDV hariç üretim/alış maliyeti (yağ ya da zeytin + dolum). Ambalajı ayrı yaz.
- `ambalaj_maliyet_tl`: şişe/teneke/kavanoz + kapak + etiket + koli/airbag.
- `desi`: kargo desisi (koli boyutlarından). `agirlik_kg`: dolu koli ağırlığı.
- `stok_adet` ve `min_stok`: sipariş verilebilir stok ve uyarı eşiği.
- `kdv_orani`: yüzde olarak (`1` ya da `10`). Ürüne göre muhasebeden doğrula.
- `*_kodu` sütunları: ürünün o kanaldaki ürün/listing kodu (yoksa boş bırak).

## Gizlilik
Maliyet ve stok ticari sırdır. `urunler.csv` repoda **şablon** olarak durur; gerçek rakamlarla doldurunca
yerelde tut ve commit etme (isteğe bağlı: `veri/urunler.csv` yerine `veri/urunler.local.csv` kullan, o ignore'da).
Pazaryeri bağlayıcıları (Faz 1) çıktısını `veri/<kanal>/` altına yazacak; bunlar da ignore'dadır.

## Pazaryeri çekimleri
```powershell
python baglayicilar/trendyol.py              # son 14 gün + ürünler + bekleyen sorular
python baglayicilar/trendyol.py --gun 60     # 14 günlük dilimlerle geriye
python baglayicilar/hepsiburada.py          # son 14 gün + listeleme + bekleyen sorular
python baglayicilar/hepsiburada.py --sema   # canlı yanıtın yalnız ALAN ADLARI (değer yok): alan uyuşmazlığı teşhisi
python baglayicilar/n11.py                  # son 14 gün sipariş paketleri + ürünler (soru servisi SOAP: çekilmez)
python baglayicilar/n11.py --sema           # yalnız alan adları/tipler
python baglayicilar/pazarama.py             # DOĞRULANMAMIŞ uçlar: önce --sema ile yanıt şeklini gör
python baglayicilar/pazarama.py --sema
python baglayicilar/ithal.py pttavm --sema  # PttAVM: panel raporunun (veri/ithal/pttavm/) yalnız sütun başlıkları + eşleşme
python baglayicilar/ithal.py akilliesnaf    # PTT Akıllı Esnaf: aynı panel raporu yolu
python baglayicilar/ithal.py temu           # Temu: API yok, aynı panel raporu yolu (İngilizce başlıklar tanınır)
python baglayicilar/ithal.py pttavm         # raporu içe aktar -> veri/pttavm/ (API yok: akilliesnaf, temu da aynı yolla)
python baglayicilar/amazon.py                # Amazon.com.tr (SP-API): önce --sema ile yanıt şeklini doğrula
python baglayicilar/amazon.py --sema
python baglayicilar/ozon.py                  # Ozon Seller API (FBS): önce --sema; Ozon Global hesabı aynı API'de mi, doğrulanmadı
python baglayicilar/ozon.py --sema
python baglayicilar/finans.py              # hakediş raporları + banka ekstresi -> veri/finans/{hakedis,mutabakat,ozet}.json
python baglayicilar/finans.py --sema       # yalnız sütun başlıkları ve eşleşme (değer yok)
python baglayicilar/analiz.py              # marj + stok senkronu + listeleme/kapsam (kodla, ağsız) -> veri/analiz/
python baglayicilar/analiz.py --sema       # kanal başına ürün sayısı ve katalog eşleşmesi (değer yok)
python baglayicilar/site_xml.py            # nidazeytin.com ürün XML'i -> veri/nidazeytin/ (herkese açık, anahtar yok)
python baglayicilar/site_xml.py --katalog  # + veri/urunler.local.csv'yi site ürünleriyle doldur/birleştir (maliyete/stoğa dokunmaz)
python baglayicilar/merchant_feed.py        # Google Merchant Center beslemesi -> cikti/merchant/feed.xml + rapor.json (önce site_xml.py)
python baglayicilar/site_denetim.py        # nidazeytin.com site sağlığı/teknik SEO denetimi (~100 sayfa, ~7 dk) -> veri/nidazeytin/denetim.json + cikti/site_denetim/<gün>.md
python baglayicilar/seo_onerileri.py       # denetim bulgularından SEO düzeltme çalışma sayfası -> cikti/seo/seo_onerileri.csv (Excel) + .md (taslak, siteye yazmaz)
python -m unittest discover -s testler -v    # bağlayıcı testleri (ağ gerekmez)
```
Çıktı `veri/trendyol/` altına yazılır: `ozet.json` (ajanın ilk okuyacağı özet), `siparisler.json`, `urunler.json`, `sorular.json`.
Gerekli `.env` anahtarları: Trendyol için `TRENDYOL_SATICI_ID`, `TRENDYOL_API_KEY`, `TRENDYOL_API_SECRET`; N11 için `N11_API_KEY`, `N11_API_SECRET` (panel: Hesabım > API Hesapları); Ozon için `OZON_CLIENT_ID`, `OZON_API_KEY`; Amazon için `AMAZON_SP_CLIENT_ID`, `AMAZON_SP_CLIENT_SECRET`, `AMAZON_SP_REFRESH_TOKEN`, `AMAZON_TR_SELLER_ID` (isteğe bağlı `AMAZON_SP_MARKETPLACE_ID`, varsayılan Türkiye `A33AVAJ2PDY3EV`); Pazarama için `PAZARAMA_CLIENT_ID`, `PAZARAMA_CLIENT_SECRET`; Hepsiburada için `HEPSIBURADA_MERCHANT_ID` (UUID), `HEPSIBURADA_SERVIS_ANAHTARI`, `HEPSIBURADA_KULLANICI_ADI`.
Bağlayıcı yalnız GET yapar; müşteri adı/adres/telefon dosyalara yazılmaz.

## API'si olmayan/doğrulanamayan kanallar: panel raporu (PttAVM, Akıllı Esnaf, Temu)
PttAVM'nin resmi API belgesine erişilemedi ve kaynaklar birbiriyle çelişiyor; uydurma uçlarla canlı hesaba
istek atmak yerine panel raporunu okuruz (ağ yok, kimlik yok).
1. Panelden sipariş ve ürün raporunu indir (CSV ya da XLSX); `veri/ithal/pttavm/siparisler.xlsx` ve `urunler.xlsx`
   (ya da `.csv`) adıyla koy. Rapor tarihi ne kadar yeniyse veri o kadar günceldir.
2. `python baglayicilar/ithal.py pttavm --sema`: sütun başlıklarını ve hangi alana eşlendiğini gösterir (hücre değeri yok).
3. Sütun adları tanınmazsa kodu değil `veri/ithal/pttavm.eslesme.json` dosyasını düzenle:
   `{"siparis": {"siparis_no": "Sipariş Kodu"}, "urun": {"stok": "Mevcut Stok"}}`
4. `python baglayicilar/ithal.py pttavm` -> `veri/pttavm/{siparisler,urunler,ozet}.json` (şema diğer kanallarla aynı).
Müşteri sütunları (ad, adres, telefon) eşlenmediği için hiç okunmaz. Sipariş raporunda satır başına bir kalem
olması beklenir (aynı sipariş no tek siparişte toplanır).

### Temu
Temu'nun satıcı API'si yalnız onaylı/kendi geliştirdiğin uygulama (app key, app secret, erişim belirteci, imzalı
istekler) ile açılır; Türkiye için ağ geçidi ve imza algoritması doğrulanamadı. Bu yüzden Temu de panel raporuyla
çalışır: Satıcı Merkezi'nden sipariş ve ürün raporunu indirip `veri/ithal/temu/siparisler.xlsx` / `urunler.xlsx` olarak
koy, `python baglayicilar/ithal.py temu --sema` ile eşleşmeyi gör. Rapor para birimi taşımaz: ozet.json notu
"tutarların TL olduğu doğrulanmadı" der; ajan ciroyu TL diye raporlamaz. Temu "Ödemeler" (mutabakat) dosyası ayrı bir
dosyadır (ödeme/kesinti) ve bu içe aktarıcıda yok; hakediş kontrolü için sonraki iştir.

### PTT Akıllı Esnaf
Resmi bir API belgesi bulunamadı (yalnız gayriresmî üçüncü taraf bir PHP sarmalayıcı var; PttAVM API'siyle karıştırma).
PttAVM gibi panel raporu kullanılır: `veri/ithal/akilliesnaf/siparisler.xlsx` / `urunler.xlsx` (ya da `.csv`) ->
`python baglayicilar/ithal.py akilliesnaf --sema` -> `python baglayicilar/ithal.py akilliesnaf`. Çıktı `veri/akilliesnaf/`.
Sütun başlıkları tutmazsa `veri/ithal/akilliesnaf.eslesme.json` yaz (bkz. yukarısı).

## Finans: hakediş raporları + banka ekstresi (`finans.py`)
Satış bağlayıcılarından ayrı, dosya tabanlı bir mutabakat katmanıdır (ağ yok, kimlik yok):
- Her pazaryerinin panelinden "hakediş / ödeme / cari hesap" raporunu indir -> `veri/ithal/<kanal>/hakedis.xlsx|csv`
  (kanal: trendyol, hepsiburada, n11, pazarama, pttavm, akilliesnaf, amazon, ozon, temu). En az "net hakediş" sütunu gerekir;
  brüt, komisyon, kargo, hizmet bedeli, işlem tarihi ve ödeme (vade) tarihi sütunları varsa kesinti analizi ve eşleştirme
  daha iyi çalışır.
- Bankadan hesap hareketlerini indir -> `veri/ithal/banka/ekstre.xlsx|csv` (tarih + tutar ya da alacak sütunu yeter).
- `python baglayicilar/finans.py --sema` önce sütun eşleşmesini gösterir; tutmazsa `veri/ithal/<kanal>.eslesme.json`
  (bölüm `"hakedis"`) ve `veri/ithal/banka.eslesme.json` (bölüm `"banka"`) ile düzelt.
- Çıktı `veri/finans/`: `ozet.json` (ajanın ilk okuyacağı), `hakedis.json` (kanal bazlı brüt/komisyon/kargo/net, efektif
  komisyon oranı, ödeme günü grupları, brüt-kesinti-net tutmayan satırlar), `mutabakat.json` (vadesi gelen hakedişlerin
  bankadaki karşılığı: tutar toleransı ve gün penceresiyle birebir eşleştirme; bulunamayanlar, vadesi gelmeyenler,
  bankada eşleşmeyen girişler).
- Gizlilik: hesap sahibi, IBAN, hesap no sütunları okunmaz; açıklamalarda IBAN/10+ haneli sayılar `***` olur; yalnız
  para GİRİŞLERİ saklanır. Bu bir kontrol aracıdır: ödeme ya da itiraz kararı kullanıcıdadır.

## Satış analizi (`analiz.py`, Faz 3)
Kanal bağlayıcılarının çıktısını ana katalogla (`veri/urunler.csv`) birleştirir; hesapları kodla yapar, ajan yorumlar.
- **Marj:** KDV-dahil satış fiyatından KDV-hariç net satışı, maliyeti (`birim_maliyet_tl`), ambalajı, komisyonu, kargoyu,
  reklam payını ve sipariş başı gideri düşer; net marj TL/oranı ve `hedef_marj`a ulaşan en düşük fiyatı (`hedef_fiyat`) verir.
  Formül `baglayicilar/analiz.py` başında. **Hiçbir şey tahmin edilmez:** komisyon, kargo tarifesi, maliyet ya da KDV
  bilinmiyorsa o satırın marjı hesaplanmaz ve "eksik veri" olarak listelenir.
- **Varsayımlar:** `cp veri/analiz.example.json veri/analiz.json`; `komisyon_orani` (kanal başına, yüzde), `kargo_tarifesi`
  (kanal başına `[[desi_max, TL], ...]`, KDV hariç), `reklam_payi`, `siparis_basi_tl`, `hedef_marj`, `min_marj`. Komisyon
  sırası: kanalın ürün verisi > sipariş satırı ortalaması > `analiz.json`.
- **Stok senkronu:** kanal stoğu ana stoktan fazla (stoksuz satış riski), ana stok min altında ama kanalda satışta,
  ana stokta var kanalda 0 (kayıp satış). Ana stok `urunler.csv` `stok_adet`/`min_stok`.
- **Listeleme/kapsam:** başlıkta marka/bölge/hacim yok, başlık kısa/uzun, onaysız; SKU hangi kanalda yok; katalogda olmayan kanal ürünleri.
- Eşleştirme: kanal `sku` = katalog `sku`, ya da katalogdaki `<kanal>_kodu`, ya da `barkod`.
- Çıktı `veri/analiz/`: `ozet.json` (ajanın ilk okuyacağı), `marj.json`, `stok_senkron.json`, `listeleme.json`.
- Zamanlayıcı açıksa her çekimin sonunda otomatik yenilenir ve bulgular (zararına satış, stok tutarsızlığı, listeleme,
  kapsam, eksik veri) kural motoruna girer.
- Kapsam dışı (henüz yok): reklam (ACOS/ROAS) optimizasyonu, çünkü reklam raporlarının biçimi doğrulanamadı.

## Kendi site: nidazeytin.com ürün XML'i (`site_xml.py`)
Sitenin Softtr `xmlexport` çıktısı (herkese açık, kimlik yok) ürünlerin tek güvenilir kaynağıdır: kod, barkod, başlık, kategori, fiyat/indirim,
stok, KDV, desi, açıklama, görseller, varyantlar. **Sipariş ve ürün bağlantısı (URL) yoktur.**
- `python baglayicilar/site_xml.py`: `veri/nidazeytin/{urunler,siparisler,ozet}.json`. `nidazeytin` bir **kanal** olarak marj, stok senkronu,
  listeleme/kapsam ve **kanallar arası fiyat karşılaştırması**na girer; şema pazaryeri bağlayıcılarıyla aynıdır. `ozet.json` →
  `site_kalitesi`: barkodsuz, görselsiz, tek görsel, kısa açıklama, stok 0, varyantlı, http (https olmayan) görsel.
- Güvenlik: yalnız `nidazeytin.com` https; yanıt ≤ 30 MB; XML'de DOCTYPE/ENTITY varsa reddedilir.
- Fiyatın **KDV dahil** olduğu varsayılır (tüketici sitesi): sitede doğrula. Sitedeki stok bir satış kanalı stoğudur, ana stok değildir;
  bu yüzden `stok_adet` otomatik doldurulmaz (XML'deki 500/2000/5000 gibi değerler gerçek stok olmayabilir).
- `--katalog`: `veri/urunler.local.csv` (git'e girmez) oluşturur/birleştirir: yeni SKU eklenir, mevcut satırda yalnız **boş** hücreler (ürün adı,
  kategori, desi, KDV, barkod, `site_fiyat_tl`, `gorsel_url`) doldurulur. **Maliyet, ambalaj, stok, min stok ve elle girdiğin hiçbir değer
  değişmez.** Maliyetleri bu dosyaya sen girersin. Katalog okunurken `urunler.local.csv` varsa şablon `urunler.csv` yerine o kullanılır.
- Zamanlayıcı açıksa site XML'i her çekimde yenilenir (kapatmak için `cekim.kapali_kanallar: ["nidazeytin"]`).
- Site için `veri/analiz.json` içinde `komisyon_orani.nidazeytin` = ödeme altyapısı komisyonu (yüzde) ve kargo tarifesi gerekir; yoksa site
  marjı hesaplanmaz ("eksik veri"). `fiyat_fark_esigi` (varsayılan %15): kanallar arası fiyat farkı bunu aşarsa `fiyat_karsilastirma.json`'a düşer.

## Google Shopping / Merchant Center beslemesi (`merchant_feed.py`)
Sitenin XML'inden (`site_xml.py`) **besleme dosyası** üretir (RSS 2.0 + `g:` alanları: id, başlık, açıklama, link, görsel, fiyat/indirim, stok durumu, marka,
mpn, GTIN, ürün tipi, ek görseller). **Yayınlamaz ve Merchant Center hesabına bağlanmaz:** `cikti/merchant/feed.xml` dosyasını sen yüklersin
(Merchant Center > Ürünler > Beslemeler > dosya yükle) ya da kendi sunucunda barındırıp zamanlı getirme tanımlarsın.
- **Ürün bağlantısı (URL):** XML'de yok. Site haritasındaki (`sitemap.xml` → `urunler*.xml`) ürün sayfaları gezilir (sayfa başına 0,4 sn, çalıştırma başına
  en çok 200) ve her sayfanın JSON-LD `Product` bloğundaki `sku` ile XML `Kod`u eşlenir (`veri/nidazeytin/urun_url.json` önbelleği: sonraki
  çalıştırmada yalnız yeni/değişen sayfa çekilir). Sayfanın JSON-LD fiyat/stok bilgisi XML ile çapraz kontrol edilir: fiyat uyuşmazlığı Merchant Center'ın
  başlıca ret nedenidir; rapor `uyarilar`da listeler.
- **Beslemeye girmeyenler** (neden `rapor.json` → `haric`): URL'si bulunamayan, görselsiz, fiyatsız, arşivli (`Durum != 1`) ürünler ve `veri/merchant.json` →
  `haric_sku`. **Tahmin yok:** GTIN yalnız geçerli sağlama haneli barkodlarla yazılır (yoksa `mpn` + marka); `google_product_category` yalnız
  `kategori_esleme` ile sen verirsen yazılır. Stok 0 ya da sayfa "OutOfStock" ise `out_of_stock`. Varyantlı ürün (varyant başına URL yok) üst ürün olarak
  girer. Görsel adresleri `http://` ise `https://`e çevrilir (siteden doğrulandı; kapatmak için `https_gorsel: false`).
- Ayar: `cp veri/merchant.example.json veri/merchant.json`. `--kuru` ağ kullanmadan önbellekten üretir.
- Merchant Center'da ayrıca hesap düzeyinde gönderim (kargo) ve vergi ayarları, işletme bilgileri ve alan doğrulaması gerekir; bu dosya onların yerine geçmez.

## Site denetimi (`site_denetim.py`)
Site haritasındaki tüm sayfaları (ürün, kategori, sayfa, blog; ~100) ve sayfalardaki iç bağlantıları (en çok 300) tarar; yalnız GET, yalnız nidazeytin.com
https (yönlendirmeler dahil), sayfa başına 0,4 sn bekleme, hiçbir şeyi değiştirmez. Kodla denetler:
- **Yüksek:** HTTP hatası, `noindex`, **geçersiz JSON-LD**, kullanıcı içeriğinde **enjeksiyon denemesi izleri** (yapısal veride `%25xx`, ` `, `<script`, SQL kalıpları; örnekler
  arındırılarak raporlanır), **kırık iç bağlantılar** (hangi sayfalardan verildiğiyle).
- **Orta:** canonical eksik/farklı, başlık/açıklama yok, **yinelenen başlık/açıklama**, H1 yok/çoklu, ürün sayfasında Product yapısal verisi yok, **sayfa fiyatı ile XML fiyatı uyuşmazlığı**.
- **Düşük:** başlık/açıklama uzunluğu (başlık 30-65, açıklama 70-160 karakter), görselde alt metni eksik, karışık (http) içerik, ince içerik, Open Graph/lang/viewport eksikleri.
- Zamanlayıcı kuralları: güvenlik bulgusu kullanıcıya gider (model yok); kırık bağlantı ve orta SEO sorunları `web-seo` ajanına TASLAK görev olarak önerilir. Denetim uzun sürdüğü için
  zamanlayıcıya bağlı değildir: elle ya da haftalık çalıştır.

### SEO düzeltme çalışma sayfası (`seo_onerileri.py`)
`site_xml.py` (ürün XML'i) ve `site_denetim.py` (denetim) çalıştırıldıktan sonra, bulguları **uygulanabilir satırlara** çevirir: `cikti/seo/seo_onerileri.csv` (Excel'de
Türkçe karakterler doğru açılır) ve `.md` özeti. Siteye bir şey yazmaz; önerileri Softtr panelinde sen uygularsın. Kural tabanlıdır, metin uydurmaz:
- **Yinelenen başlık/açıklama:** ürün adında/kısa tanımda ayırt edici bilgi (kalibre) eksikse sayfa adresinden ve SKU'dan okunur (`...-m-261-290` → "Kalibre M / 261-290") ve
  önerilen ürün adına/açıklamaya eklenir; bulunamazsa satır "ayırt edici bilgi bulunamadı" notuyla işaretlenir.
- **İçerik çelişkisi:** ürün adı "Pembe" iken açıklama "yeşil çizik zeytin" diyorsa (kopyala-yapıştır hatası) açıklama ÜRETİLMEZ, satır işaretlenir; elle yazılmalıdır.
- **Uzun başlık/açıklama:** ürün adı bütçeye (soneksiz ~46 karakter) yaklaştırılır (" - ..." kuyruğu, "Kalibre", "Kova" düşer); açıklama ≤ 155 karakterde cümle/sözcük sınırında kesilir.
  Hâlâ uzunsa kısaltma anlamı bozabileceği için "elle karar ver" notu düşer.
- **H1 eksik** sayfalar için başlıktan sonek atılmış H1 önerisi; çoğu sayfada yinelenen şablon soneki ayrıca raporlanır (tek hamlede çok sayıda uzunluk bulgusunu azaltır).

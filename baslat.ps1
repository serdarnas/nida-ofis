# Ajan Ofisi başlatıcı: sunucu çalışmıyorsa başlatır, durum panelini tarayıcıda açar.
#   baslat.bat            (çift tıkla)  ya da  powershell -File baslat.ps1 [-Sayfa kurulum.html] [-Sessiz]
# -Sessiz: tarayıcı açmaz (deneme/otomasyon için). Zaten çalışan bir sunucu varsa İKİNCİSİNİ başlatmaz, onu açar.
param(
    [string]$Sayfa = "panel.html",
    [switch]$Sessiz
)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$portDosyasi = Join-Path $PSScriptRoot "port"

function Dinleniyor([int]$port) {
    return [bool](Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
}
function Port-Oku {
    if (Test-Path $portDosyasi) {
        $p = (Get-Content $portDosyasi -ErrorAction SilentlyContinue | Select-Object -First 1)
        if ($p -match '^\d{2,5}$') { return [int]$p }
    }
    return $null
}

# 1) zaten çalışıyor mu? (port dosyası + gerçekten dinleyen süreç)
$port = Port-Oku
if ($port -and (Dinleniyor $port)) {
    Write-Host "Ajan Ofisi zaten çalışıyor: http://127.0.0.1:$port/$Sayfa"
    if (-not $Sessiz) { Start-Process "http://127.0.0.1:$port/$Sayfa" }
    exit 0
}

# 2) Python var mı?
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Host "Python bulunamadı. https://www.python.org/downloads/ adresinden Python 3.10+ kurun (kurulumda 'Add python.exe to PATH' seçili olsun)." -ForegroundColor Red
    exit 1
}

# 3) eski (ölü sunucudan kalan) port dosyasını temizle ve sunucuyu başlat
if (Test-Path $portDosyasi) { Remove-Item $portDosyasi -Force }
$surec = Start-Process -FilePath $py.Source -ArgumentList "sunucu.py" -WorkingDirectory $PSScriptRoot -WindowStyle Minimized -PassThru
Write-Host "Sunucu başlatılıyor (PID $($surec.Id))..."

# 4) hazır olana kadar bekle (en çok 20 sn)
$hazir = $false
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Milliseconds 500
    if ($surec.HasExited) { break }
    $port = Port-Oku
    if ($port -and (Dinleniyor $port)) { $hazir = $true; break }
}
if (-not $hazir) {
    Write-Host "Sunucu başlamadı. Hatayı görmek için bu klasörde 'python sunucu.py' çalıştırın." -ForegroundColor Red
    exit 1
}
Write-Host "Hazır: http://127.0.0.1:$port/$Sayfa  (kapatmak için görev çubuğundaki küçültülmüş sunucu penceresini kapatın)"
if (-not $Sessiz) { Start-Process "http://127.0.0.1:$port/$Sayfa" }
exit 0

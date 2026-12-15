# Instalator obsługi klientów StykCompany (Windows 10/11, bez uprawnień administratora). Wszystko działa przez Twoją subskrypcję Claude.
# Uruchomienie (PowerShell):  irm https://raw.githubusercontent.com/mmatioskcode/cold-leady/main/odpowiedzi/instaluj.ps1 | iex
# Ponowne uruchomienie = aktualizacja programu. Twoje pliki (hasło, ustawienia.json, oferta.md, demo\prompt.md, demo\wzory, stan) zostają.
$ErrorActionPreference = "Stop"
$Repo = if ($env:STYK_REPO) { $env:STYK_REPO } else { "https://codeload.github.com/mmatioskcode/cold-leady/zip/refs/heads/main" }
$Dom = Join-Path $env:USERPROFILE "StykPoczta"
$Prog = Join-Path $Dom "program"
$Tajne = Join-Path $env:USERPROFILE ".styk"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Krok($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function OdswiezPath {
  $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function ZnajdzPythonw {
  foreach ($k in @("pythonw", "python")) {
    $c = Get-Command $k -ErrorAction SilentlyContinue
    if ($c -and $c.Source -notlike "*WindowsApps*") {
      $w = Join-Path (Split-Path $c.Source) "pythonw.exe"
      if (Test-Path $w) { return $w }
    }
  }
  $p = Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\pythonw.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
  if ($p) { return $p.FullName }
  return $null
}
function Winget($id) {
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw "Brak programu winget (Microsoft Store: 'Instalator aplikacji'). Zainstaluj go i uruchom instalator ponownie." }
  winget install -e --id $id --scope user --accept-source-agreements --accept-package-agreements --silent
  OdswiezPath
}

Krok "1/8 Python"
$pyw = ZnajdzPythonw
if (-not $pyw) {
  Write-Host "Instaluję Python 3.12 (winget)..."
  Winget "Python.Python.3.12"
  $pyw = ZnajdzPythonw
}
if (-not $pyw) { throw "Nie znalazłem Pythona. Zainstaluj go z python.org (zaznacz 'Add python.exe to PATH') i uruchom instalator ponownie." }
$py = Join-Path (Split-Path $pyw) "python.exe"
Write-Host "Python: $py"

Krok "2/8 Claude Code"
$binClaude = Join-Path $env:USERPROFILE ".local\bin"
$claude = Join-Path $binClaude "claude.exe"
if (-not (Test-Path $claude) -and -not (Get-Command claude -ErrorAction SilentlyContinue)) {
  Write-Host "Instaluję Claude Code (oficjalny instalator Anthropic)..."
  irm https://claude.ai/install.ps1 | iex
}
# folder Claude Code w ścieżce użytkownika (instalator Anthropic tego nie robi), żeby działało „claude” w nowym oknie
$sciezkaU = [Environment]::GetEnvironmentVariable("Path", "User")
if ((Test-Path $claude) -and ($sciezkaU -notlike "*$binClaude*")) {
  [Environment]::SetEnvironmentVariable("Path", ($sciezkaU.TrimEnd(";") + ";" + $binClaude), "User")
}
OdswiezPath
if (-not (Test-Path $claude)) { $c = Get-Command claude -ErrorAction SilentlyContinue; if ($c) { $claude = $c.Source } }
if (-not (Test-Path $claude)) { throw "Nie znalazłem Claude Code po instalacji. Zobacz https://code.claude.com/docs/en/troubleshoot-install" }
Write-Host "Claude Code: $claude"

Krok "3/8 Node.js (publikacja dem na Cloudflare Pages)"
if (-not (Get-Command npx -ErrorAction SilentlyContinue)) {
  Write-Host "Instaluję Node.js LTS (winget)..."
  Winget "OpenJS.NodeJS.LTS"
  if (-not (Get-Command npx -ErrorAction SilentlyContinue)) {
    $n = Get-ChildItem "$env:LOCALAPPDATA\Programs\nodejs", "$env:ProgramFiles\nodejs" -Filter npx.cmd -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($n) { $env:Path += ";" + $n.DirectoryName; [Environment]::SetEnvironmentVariable("Path", ([Environment]::GetEnvironmentVariable("Path", "User").TrimEnd(";") + ";" + $n.DirectoryName), "User") }
  }
}
if (-not (Get-Command npx -ErrorAction SilentlyContinue)) { throw "Nie znalazłem Node.js po instalacji – uruchom instalator ponownie w nowym oknie PowerShell." }

Krok "4/8 Pliki programu -> $Prog"
New-Item -ItemType Directory -Force -Path $Prog, $Tajne, (Join-Path $Dom "demo\wzory") | Out-Null
$zip = Join-Path $env:TEMP "styk-repo.zip"; $tmp = Join-Path $env:TEMP "styk-repo"
Invoke-WebRequest -UseBasicParsing -Uri $Repo -OutFile $zip
if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
Expand-Archive -Path $zip -DestinationPath $tmp -Force
$src = Join-Path (Get-ChildItem $tmp | Select-Object -First 1).FullName "odpowiedzi"
Copy-Item -Path (Join-Path $src "*") -Destination $Prog -Recurse -Force
foreach ($para in @(@("oferta.md", "oferta.md"), @("ustawienia.przyklad.json", "ustawienia.json"))) {
  $cel = Join-Path $Dom $para[1]
  if (-not (Test-Path $cel)) { Copy-Item (Join-Path $src $para[0]) $cel; Write-Host "Utworzono $cel" } else { Write-Host "Zostawiam Twój plik $cel" }
}
# Twój prompt i wzory stron: z repo (odpowiedzi\demo) tylko, jeśli nie masz własnych w StykPoczta\demo
$demoSrc = Join-Path $src "demo"
if (Test-Path (Join-Path $demoSrc "prompt.md")) {
  $cel = Join-Path $Dom "demo\prompt.md"; if (-not (Test-Path $cel)) { Copy-Item (Join-Path $demoSrc "prompt.md") $cel }
}
if (Test-Path (Join-Path $demoSrc "wzory")) {
  Get-ChildItem (Join-Path $demoSrc "wzory") | ForEach-Object {
    $cel = Join-Path $Dom "demo\wzory\$($_.Name)"; if (-not (Test-Path $cel)) { Copy-Item $_.FullName $cel -Recurse }
  }
}
Remove-Item -Recurse -Force $tmp, $zip

Krok "5/8 Hasło do skrzynek (wklejasz RAZ, potem wpisuje się samo)"
$konta = Join-Path $Tajne "konta.json"
if (-not (Test-Path $konta)) {
  $sec = Read-Host -AsSecureString "Wklej hasło do skrzynek kontakt@ (to samo dla wszystkich 42) i naciśnij Enter"
  $env:STYK_HASLO = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
  & $py -c "import json,os,sys; k=json.load(open(sys.argv[1],encoding='utf-8')); [a.__setitem__('haslo',os.environ['STYK_HASLO'].strip()) for a in k]; json.dump(k,open(sys.argv[2],'w',encoding='utf-8'),indent=1)" (Join-Path $Prog "konta-adresy.json") $konta
  Remove-Item Env:STYK_HASLO
  Write-Host "Zapisano $konta (tylko na tym komputerze)."
} else { Write-Host "Hasło już zapisane ($konta)." }
icacls $Tajne /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" | Out-Null

Krok "6/8 Skill frontend-design i logowanie Claude"
& $claude plugin marketplace add anthropics/claude-plugins-official 2>$null | Out-Null
& $claude plugin install frontend-design@claude-plugins-official 2>$null | Out-Null
$ok = $false
try { $t = "Odpowiedz jednym slowem: OK" | & $claude -p --max-turns 1 2>$null; $ok = ($LASTEXITCODE -eq 0 -and "$t" -match "OK") } catch {}
if (-not $ok) {
  Write-Host "Claude Code nie jest zalogowany. Otwieram okno: zaloguj się kontem z subskrypcją, potem wpisz /exit." -ForegroundColor Yellow
  Start-Process -Wait $claude
}

Krok "7/8 Cloudflare Pages (hosting dem, darmowy)"
$cfOk = $false
try { npx --yes wrangler@3 whoami 2>$null | Out-String | ForEach-Object { if ($_ -match "associated with the email") { $cfOk = $true } } } catch {}
if (-not $cfOk) {
  Write-Host "Za chwilę otworzy się przeglądarka: zaloguj się do Cloudflare (albo załóż darmowe konto) i kliknij Allow." -ForegroundColor Yellow
  npx --yes wrangler@3 login
}
npx --yes wrangler@3 pages project create styk-demo --production-branch main 2>$null | Out-Null

Krok "8/8 Harmonogram (co 15 min, 7:00–22:00) i test"
$xml = Get-Content (Join-Path $Prog "StykPoczta-zadanie.xml") -Raw -Encoding UTF8
$esc = { param($s) [Security.SecurityElement]::Escape($s) }
$xml = $xml.Replace("__PYTHONW__", (& $esc $pyw)).Replace("__FOLDER__", (& $esc $Prog)).Replace("__START__", (Get-Date -Format "yyyy-MM-dd"))
Register-ScheduledTask -TaskName "StykPoczta" -Xml $xml -Force | Out-Null
Write-Host "Zadanie 'StykPoczta' zarejestrowane."

# skróty do kliknięcia; ścieżki przez %USERPROFILE% i %~dp0, więc polskie znaki w nazwie konta Windows nie przeszkadzają
$pyCmd = $py.Replace($env:USERPROFILE, "%USERPROFILE%")
$clCmd = $claude.Replace($env:USERPROFILE, "%USERPROFILE%")
$skroty = @{
  "TEST.cmd"      = "`"$pyCmd`" obsluga.py test";
  "TERAZ.cmd"     = "`"$pyCmd`" obsluga.py przebieg";
  "SZKICE.cmd"    = "`"$pyCmd`" obsluga.py szkice";
  "TERMINY.cmd"   = "`"$pyCmd`" obsluga.py terminy";
  "ZATWIERDZ.cmd" = "set /p NR=Numer szkicu do wyslania: `r`n`"$pyCmd`" obsluga.py zatwierdz %NR%";
  "ODRZUC.cmd"    = "set /p NR=Numer szkicu do odrzucenia: `r`n`"$pyCmd`" obsluga.py odrzuc %NR%";
  "LOGOWANIE.cmd" = "echo Zaloguj sie w przegladarce, potem wpisz /exit`r`n`"$clCmd`""
}
foreach ($n in $skroty.Keys) {
  "@echo off`r`nchcp 65001 >nul`r`ncd /d `"%~dp0program`"`r`n$($skroty[$n])`r`npause`r`n" | Out-File -Encoding ascii (Join-Path $Dom $n)
}

& $py (Join-Path $Prog "obsluga.py") test
Write-Host ""
Write-Host "GOTOWE. Komputer ma być włączony (może być zablokowany). Folder: $Dom" -ForegroundColor Green
Write-Host "Twój prompt do stron: $Dom\demo\prompt.md, wzory stron: $Dom\demo\wzory\ (podfolder na wzór)."
Start-Process explorer.exe $Dom

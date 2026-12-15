# Instalator obsługi odpowiedzi Styk Company (Windows 10/11, bez uprawnień administratora).
# Uruchomienie (PowerShell):  irm https://raw.githubusercontent.com/mmatioskcode/cold-leady/main/odpowiedzi/instaluj.ps1 | iex
# Ponowne uruchomienie = aktualizacja programu. Twoje pliki (konta.json, ustawienia.json, oferta.md, stan) zostają.
$ErrorActionPreference = "Stop"
$Zrodlo = if ($env:STYK_ZRODLO) { $env:STYK_ZRODLO } else { "https://raw.githubusercontent.com/mmatioskcode/cold-leady/main/odpowiedzi" }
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

Krok "1/6 Python"
$pyw = ZnajdzPythonw
if (-not $pyw) {
  if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw "Brak programu winget. Zainstaluj Pythona ręcznie z https://www.python.org/downloads/ (zaznacz 'Add python.exe to PATH') i uruchom instalator ponownie."
  }
  Write-Host "Instaluję Python 3.12 (winget)..."
  winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
  OdswiezPath
  $pyw = ZnajdzPythonw
}
if (-not $pyw) { throw "Nie znalazłem Pythona. Zainstaluj go z python.org (zaznacz 'Add python.exe to PATH') i uruchom instalator ponownie." }
$py = Join-Path (Split-Path $pyw) "python.exe"
Write-Host "Python: $py"

Krok "2/6 Claude Code"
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

Krok "3/6 Pliki programu -> $Prog"
New-Item -ItemType Directory -Force -Path $Prog, $Tajne | Out-Null
foreach ($f in @("obsluga.py", "prompt.md", "szablony.md", "StykPoczta-zadanie.xml")) {
  Invoke-WebRequest -UseBasicParsing -Uri "$Zrodlo/$f" -OutFile (Join-Path $Prog $f)
}
foreach ($para in @(@("oferta.md", "oferta.md"), @("ustawienia.przyklad.json", "ustawienia.json"))) {
  $cel = Join-Path $Dom $para[1]
  if (-not (Test-Path $cel)) { Invoke-WebRequest -UseBasicParsing -Uri "$Zrodlo/$($para[0])" -OutFile $cel; Write-Host "Utworzono $cel" }
  else { Write-Host "Zostawiam Twój plik $cel" }
}

Krok "4/6 Plik z hasłami (tylko na tym komputerze)"
$konta = Join-Path $Tajne "konta.json"
if (-not (Test-Path $konta)) {
  Invoke-WebRequest -UseBasicParsing -Uri "$Zrodlo/konta.przyklad.json" -OutFile $konta
  Write-Host "Utworzono $konta – wpisz w nim loginy i hasła skrzynek pocztowych (ten sam tekst co sekret KONTA_JSON w GitHubie)."
}
# dostęp do folderu z hasłami tylko dla Twojego konta Windows
icacls $Tajne /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" | Out-Null

Krok "5/6 Zadanie w Harmonogramie (8:00, 11:00, 14:00, 17:00, 20:00)"
$xml = Get-Content (Join-Path $Prog "StykPoczta-zadanie.xml") -Raw -Encoding UTF8
$esc = { param($s) [Security.SecurityElement]::Escape($s) }
$xml = $xml.Replace("__PYTHONW__", (& $esc $pyw)).Replace("__FOLDER__", (& $esc $Prog)).Replace("__START__", (Get-Date -Format "yyyy-MM-dd"))
$xml | Out-File -Encoding Unicode (Join-Path $Prog "StykPoczta-zadanie-gotowe.xml")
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

Krok "6/6 Co dalej"
Write-Host "a) Otwieram w Notatniku: konta.json (hasła skrzynek), ustawienia.json (Twój adres do powiadomień i serwer poczty) i oferta.md (ceny, terminy)."
Write-Host "b) Zaloguj Claude Code: kliknij dwa razy LOGOWANIE.cmd w folderze $Dom (konto z subskrypcją), potem /exit."
Write-Host "c) Sprawdź wszystko: kliknij dwa razy TEST.cmd w folderze $Dom"
Start-Process explorer.exe $Dom
Start-Process notepad.exe $konta
Start-Process notepad.exe (Join-Path $Dom "ustawienia.json")
Start-Process notepad.exe (Join-Path $Dom "oferta.md")

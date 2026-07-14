param(
  [Parameter(Mandatory = $false)]
  [string]$Text,

  [Parameter(Mandatory = $false)]
  [string]$TextFile,

  [Parameter(Mandatory = $false)]
  [string]$Ssml,

  [Parameter(Mandatory = $false)]
  [string]$SsmlFile,

  [Parameter(Mandatory = $true)]
  [string]$OutWav,

  [Parameter(Mandatory = $false)]
  [string]$Voice,

  [Parameter(Mandatory = $false)]
  [int]$Rate = 0,

  [Parameter(Mandatory = $false)]
  [int]$Volume = 100,

  [Parameter(Mandatory = $false)]
  [switch]$ListVoices
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

Add-Type -AssemblyName System.Speech

$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {
  if ($ListVoices) {
    $synth.GetInstalledVoices() | ForEach-Object { $_.VoiceInfo.Name }
    exit 0
  }

  if (-not $Text -and $TextFile) {
    $Text = Get-Content -Raw -Encoding UTF8 $TextFile
  }

  if (-not $Ssml -and $SsmlFile) {
    $Ssml = Get-Content -Raw -Encoding UTF8 $SsmlFile
  }

  if (-not $Text -and -not $Ssml) {
    throw "Provide -Text/-TextFile or -Ssml/-SsmlFile (or use -ListVoices)."
  }

  if ($Voice) {
    $synth.SelectVoice($Voice)
  }

  $synth.Rate = $Rate
  $synth.Volume = $Volume

  $outPath = [System.IO.Path]::GetFullPath($OutWav)
  $outDir = [System.IO.Path]::GetDirectoryName($outPath)
  if ($outDir -and -not (Test-Path $outDir)) {
    New-Item -ItemType Directory -Path $outDir | Out-Null
  }

  $synth.SetOutputToWaveFile($outPath)
  if ($Ssml) {
    $synth.SpeakSsml($Ssml)
  } else {
    $synth.Speak($Text)
  }
} finally {
  try { $synth.Dispose() } catch {}
}

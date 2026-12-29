<# Offline verification of a personal SignPilot release. Read-only, never launches the EXE. #>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Directory,
    [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$CertificateSha256
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Security
$root = Get-Item -LiteralPath $Directory
if (!$root.PSIsContainer -or $root.PSProvider.Name -ne 'FileSystem') { throw 'Expected a release directory.' }
function Get-ReleaseFile([string]$Name, [int64]$Limit) {
    $file = Get-Item -LiteralPath (Join-Path $root.FullName $Name)
    if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        $file.Length -lt 1 -or $file.Length -gt $Limit) { throw "Invalid release file: $Name" }
    return $file.FullName
}
function Get-ReleaseDigest([byte[]]$Bytes) {
    $hash = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($hash.ComputeHash($Bytes)).Replace('-', '') }
    finally { $hash.Dispose() }
}
$fileName = Get-ReleaseFile 'SignPilot.exe' 67108864
$proofName = Get-ReleaseFile 'SignPilot.exe.p7s' 131072
$sumsName = Get-ReleaseFile 'SHA256SUMS.txt' 4096
$bytes = [IO.File]::ReadAllBytes($fileName)
$digest = Get-ReleaseDigest $bytes
$sums = [IO.File]::ReadAllText($sumsName)
if ($sums -cnotmatch '\A([A-Fa-f0-9]{64}) [ *]SignPilot\.exe(?:\r?\n)?\z' -or $Matches[1] -ne $digest) {
    throw 'File checksum mismatch.'
}
$proof = [Security.Cryptography.Pkcs.SignedCms]::new([Security.Cryptography.Pkcs.ContentInfo]::new($bytes), $true)
$proof.Decode([IO.File]::ReadAllBytes($proofName))
if (!$proof.Detached -or $proof.SignerInfos.Count -ne 1 -or
    $proof.SignerInfos[0].DigestAlgorithm.Value -ne '2.16.840.1.101.3.4.2.1' -or
    (Get-ReleaseDigest $proof.ContentInfo.Content) -ne $digest) { throw 'Invalid detached signature.' }
$proof.CheckSignature($true)
$cert = $proof.SignerInfos[0].Certificate
if (!$cert -or (Get-ReleaseDigest $cert.RawData) -ne $CertificateSha256) { throw 'Unexpected release signer.' }
$win = Get-AuthenticodeSignature -LiteralPath $fileName
if (!$win.SignerCertificate -or $win.Status -eq 'HashMismatch' -or
    (Get-ReleaseDigest $win.SignerCertificate.RawData) -ne $CertificateSha256) {
    throw 'Unexpected embedded signer.'
}
$info = [Diagnostics.FileVersionInfo]::GetVersionInfo($fileName)
if ($info.ProductName -cne 'SignPilot') { throw 'Unexpected application.' }
[pscustomobject]@{ Version=$info.ProductVersion; FileSha256=$digest; PinnedSignature='Verified'
    WindowsTrust=[string]$win.Status; CertificateSha256=$CertificateSha256 }

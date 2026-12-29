<#
Sign a finished Windows build. No key is exported or added to the trust store.
-Personal selects a dedicated non-exportable certificate in CurrentUser\My.
-Thumbprint selects an existing code signing certificate. Pass -TimestampUrl for RFC 3161.
#>
[CmdletBinding(DefaultParameterSetName='Existing')]
param(
    [string]$File = (Join-Path $PSScriptRoot '..\dist\SignPilot.exe'),
    [Parameter(Mandatory,ParameterSetName='Personal')][switch]$Personal,
    [Parameter(Mandatory,ParameterSetName='Existing')][ValidatePattern('^[A-Fa-f0-9]{40}$')][string]$Thumbprint,
    [uri]$TimestampUrl
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Windows is required.' }
$exe = Get-Item -LiteralPath $File -ErrorAction Stop
if ($exe.Name -cne 'SignPilot.exe' -or $exe.VersionInfo.ProductName -cne 'SignPilot' -or
    $exe.VersionInfo.ProductVersion -notmatch '^\d+\.\d+\.\d+$' -or
    ($exe.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Expected an original SignPilot Windows build.' }
if ((Get-AuthenticodeSignature -LiteralPath $exe.FullName).Status -ne 'NotSigned') {
    throw 'This build is already signed or has an invalid signature. Rebuild before signing.'
}
$kits = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Windows Kits\10\bin'
$tool = Get-ChildItem -LiteralPath $kits -Recurse -File -Filter signtool.exe |
    Where-Object { $_.Directory.Name -eq 'x64' -and $_.Directory.Parent.Name -match '^\d+\.\d+\.\d+\.\d+$' } |
    Sort-Object { [version]$_.Directory.Parent.Name } -Descending | Select-Object -First 1
if (!$tool -or (Get-AuthenticodeSignature -LiteralPath $tool.FullName).Status -ne 'Valid') {
    throw 'Install a signed x64 SignTool from the Windows SDK.'
}
if ($TimestampUrl -and (!$TimestampUrl.IsAbsoluteUri -or $TimestampUrl.Scheme -notin @('https','http'))) {
    throw 'Expected a timestamp server URL.'
}
$label = 'SignPilot Personal Code Signing'
if ($Personal) {
    $found = @(Get-ChildItem -LiteralPath Cert:\CurrentUser\My -CodeSigningCert |
        Where-Object { $_.FriendlyName -eq $label -and $_.Subject -like 'CN=SignPilot Local *' })
    if ($found.Count -gt 1) { throw 'Choose a certificate explicitly with -Thumbprint.' }
    if ($found.Count -eq 0) {
        $identity = [Guid]::NewGuid().ToString('N').Substring(0,12)
        $cert = New-SelfSignedCertificate -Type CodeSigningCert -Subject ("CN=SignPilot Local " + $identity) -FriendlyName $label -CertStoreLocation Cert:\CurrentUser\My -Provider 'Microsoft Software Key Storage Provider' -KeyAlgorithm RSA -KeyLength 3072 -KeyExportPolicy NonExportable -HashAlgorithm SHA256 -NotAfter (Get-Date).AddYears(3)
    } else { $cert = $found[0] }
} else {
    $cert = Get-ChildItem -LiteralPath Cert:\CurrentUser\My -CodeSigningCert | Where-Object { $_.Thumbprint -eq $Thumbprint }
}
if (!$cert -or !$cert.HasPrivateKey -or $cert.NotBefore -gt (Get-Date) -or $cert.NotAfter -le (Get-Date)) {
    throw 'A valid code-signing certificate with a private key is required.'
}
$argsSign = @('sign', '/s', 'My', '/sha1', $cert.Thumbprint, '/fd', 'SHA256')
if ($TimestampUrl) { $argsSign += @('/tr', $TimestampUrl.AbsoluteUri, '/td', 'SHA256') }
& $tool.FullName @argsSign $exe.FullName
if ($LASTEXITCODE -ne 0) { throw 'Signing failed.' }
$win = Get-AuthenticodeSignature -LiteralPath $exe.FullName
if (!$win.SignerCertificate -or $win.SignerCertificate.Thumbprint -ne $cert.Thumbprint -or
    $win.Status -eq 'HashMismatch' -or (!$Personal -and $cert.Subject -ne $cert.Issuer -and $win.Status -ne 'Valid')) {
    throw 'Windows signature verification failed.'
}
# A second, detached proof covers every byte including the Authenticode certificate.
Add-Type -AssemblyName System.Security
$body = [System.Security.Cryptography.Pkcs.ContentInfo]::new([IO.File]::ReadAllBytes($exe.FullName))
$cms = [System.Security.Cryptography.Pkcs.SignedCms]::new($body, $true)
$signer = [System.Security.Cryptography.Pkcs.CmsSigner]::new($cert)
$signer.DigestAlgorithm = [System.Security.Cryptography.Oid]::new('2.16.840.1.101.3.4.2.1')
$signer.IncludeOption = [System.Security.Cryptography.X509Certificates.X509IncludeOption]::EndCertOnly
$cms.ComputeSignature($signer, $true)
$proof = $cms.Encode()
$check = [System.Security.Cryptography.Pkcs.SignedCms]::new($body, $true)
$check.Decode($proof)
$check.CheckSignature($true)
if ($check.SignerInfos.Count -ne 1 -or $check.SignerInfos[0].Certificate.Thumbprint -ne $cert.Thumbprint) {
    throw 'Unexpected detached signer.'
}
[IO.File]::WriteAllBytes($exe.FullName + '.p7s', $proof)
$digest = (Get-FileHash -Algorithm SHA256 -LiteralPath $exe.FullName).Hash.ToLowerInvariant()
[IO.File]::WriteAllText((Join-Path $exe.DirectoryName 'SHA256SUMS.txt'), $digest + ' *SignPilot.exe' + [char]10, [Text.Encoding]::ASCII)
[pscustomobject]@{ Version=$exe.VersionInfo.ProductVersion; SHA256=$digest; WindowsTrust=[string]$win.Status; Personal=[bool]$Personal; DetachedProof='Verified'; CertificateId=$cert.Thumbprint.Substring(0,12) }

# N03. Do not save host addresses or PAC URLs. Compare stable network fields by digest.
$ErrorActionPreference = 'Stop'
function Measure-DareState($Items) {
    $list = @($Items | ForEach-Object { ConvertTo-Json $_ -Compress -Depth 4 } | Sort-Object)
    $sum = [Security.Cryptography.SHA256]::Create()
    try { return "$($list.Count) " + [BitConverter]::ToString($sum.ComputeHash([Text.Encoding]::UTF8.GetBytes(($list -join "|")))).Replace('-','') }
    finally { $sum.Dispose() }
}
$routes = @(Get-NetRoute -PolicyStore ActiveStore)
$links = @(Get-NetIPInterface)
$proxy = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
[ordered]@{
    adapter = @($links | Where-Object InterfaceAlias -eq DareTun).Count
    tunRoutes = @($routes | Where-Object InterfaceAlias -eq DareTun).Count
    IPv4 = Measure-DareState ($routes | Where-Object AddressFamily -eq IPv4 | Select-Object InterfaceIndex,DestinationPrefix,NextHop,RouteMetric,Protocol)
    IPv6 = Measure-DareState ($routes | Where-Object AddressFamily -eq IPv6 | Select-Object InterfaceIndex,DestinationPrefix,NextHop,RouteMetric,Protocol)
    metrics = Measure-DareState ($links | Select-Object InterfaceIndex,AddressFamily,InterfaceMetric,AutomaticMetric,NlMtu)
    dns = Measure-DareState (Get-DnsClientServerAddress | Select-Object InterfaceIndex,AddressFamily,ServerAddresses)
    proxy = Measure-DareState ($proxy | Select-Object ProxyEnable,ProxyServer,ProxyOverride,AutoConfigURL)
    policies = Measure-DareState (Get-NetFirewallRule -PolicyStore ActiveStore | Select-Object Name,Enabled,Direction,Action)
} | ConvertTo-Json -Compress

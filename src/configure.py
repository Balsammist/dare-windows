"""Built-in service routes for the Windows proxy."""

TELEGRAM_NETWORKS = (
    '91.108.56.0/22', '91.108.4.0/22', '91.108.8.0/22', '91.108.16.0/22',
    '91.108.12.0/22', '149.154.160.0/20', '91.105.192.0/23', '91.108.20.0/22',
    '185.76.151.0/24', '2001:b28:f23d::/48', '2001:b28:f23f::/48',
    '2001:67c:4e8::/48', '2001:b28:f23c::/48', '2a0a:f280::/32',
)


def service_rules(backup):
    domains = {
        'YouTube': ('youtube.com', 'youtu.be', 'googlevideo.com', 'ytimg.com',
                    'youtubei.googleapis.com', 'youtube-nocookie.com', 'ggpht.com'),
        'Telegram': ('t.me', 'telegram.org', 'telegram.me', 'telegram-cdn.org', 'cdn-telegram.org', 'telesco.pe', 'telegra.ph'),
        'Discord': ('discord.com', 'discord.gg', 'discordapp.com', 'discordapp.net',
                    'discord.media', 'discordcdn.com'),
    }
    tor_only = (
        'DOMAIN-SUFFIX,onion',
        'DOMAIN-SUFFIX,chatgpt.com',
        'DOMAIN-SUFFIX,openai.com',
        'DOMAIN-SUFFIX,oaistatic.com',
        'DOMAIN-SUFFIX,oaiusercontent.com',
        'DOMAIN-SUFFIX,openaimerge.com',
    )
    routes = ['IN-NAME,probe-wg,WireGuard', 'IN-NAME,probe-tor,Tor']
    routes.extend(f'AND,(({name}),(NETWORK,udp)),REJECT' for name in tor_only)
    routes.extend(f'{name},Tor' for name in tor_only)
    routes.append(f'NETWORK,udp,{"UDP" if backup else "WireGuard"}')
    routes.extend(f'DOMAIN-SUFFIX,{name},{service}'
                  for service, names in domains.items() for name in names)
    routes.extend(f'IP-CIDR{"6" if ":" in cidr else ""},{cidr},Telegram Native,no-resolve'
                  for cidr in TELEGRAM_NETWORKS)
    routes.append('MATCH,Web')

    return routes

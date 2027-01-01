import { spawn } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { mkdtemp, readFile, readdir, appendFile, rm } from 'node:fs/promises'
import { resolve } from 'node:path'
import { once } from 'node:events'
import { setTimeout } from 'node:timers/promises'

const diagnostic = process.argv[3] === '--diagnostic'
const root = fileURLToPath(new URL('.', import.meta.url))
const windows = process.platform === 'win32'
const port = Number(process.argv[2] ?? 12080)
const videoId = diagnostic ? 'aqz-KE-bpKQ' : process.argv[3] ?? 'aqz-KE-bpKQ'
const playbackTarget = diagnostic ? 8 : Number(process.env.YOUTUBE_SECONDS ?? 12)
const quality = process.env.YOUTUBE_QUALITY
if (!Number.isInteger(port) || !/^[\w-]{11}$/.test(videoId)) {
  throw new Error('Usage: node youtube.mjs SOCKS_PORT YOUTUBE_VIDEO_ID')
}
const directory = await mkdtemp(resolve(diagnostic ? process.env.TMPDIR : resolve(root,'private'), 'browser-'))
// Chromium uses TMPDIR for a Unix socket limited to 108 bytes.
if (diagnostic && !windows) process.chdir(directory)
const socketDir = diagnostic && !windows ? '/proc/'+process.pid+'/cwd' : directory
const proxy = port ? [`--proxy-server=http://127.0.0.1:${port}`, '--disable-quic'] : []
const browser = spawn(windows ? resolve(process.execPath,'../chrome-headless-shell.exe') : 'chromium', [
  '--headless', '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
  '--disable-component-update', '--disable-sync', '--disable-extensions', '--mute-audio',
  '--autoplay-policy=no-user-gesture-required', '--window-size=1920,1080',
  '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1', '--disable-breakpad', '--disable-crash-reporter', `--user-data-dir=${directory}`, ...proxy, 'about:blank',
], {
  stdio: 'ignore', windowsHide: true, detached: !diagnostic,
  env: { ...process.env, XDG_CACHE_HOME: directory, XDG_CONFIG_HOME: directory, TMPDIR: socketDir },
})

let client
try {
  let tab
  for (let attempt = 0; attempt < 50; attempt++) {
    if (browser.exitCode !== null || browser.signalCode !== null) throw new Error(`Chromium exited with ${browser.exitCode}`)
    try {
      const debugPort = parseInt(await readFile(resolve(directory,'DevToolsActivePort'),'utf8'),10)
      const response = await fetch('http://127.0.0.1:'+debugPort+'/json/list', {
        signal: AbortSignal.timeout(300),
      })
      tab = (await response.json()).find(target => target.type === 'page')
      if (tab) break
    } catch {
      await setTimeout(150)
    }
  }
  if (!tab) throw new Error('Test Chromium did not expose its DevTools port')

  client = new WebSocket(tab.webSocketDebuggerUrl)
  await once(client, 'open')
  const pending = new Map()
  const media = new Map()
  let downloaded = 0
  let id = 0
  const started = performance.now()

  client.addEventListener('message', ({ data }) => {
    const message = JSON.parse(data)
    const resolveResponse = pending.get(message.id)
    if (resolveResponse) {
      pending.delete(message.id)
      resolveResponse(message)
    }
    const event = message.params
    if (message.method === 'Network.responseReceived') {
      try {
        const url = new URL(event.response.url)
        if (url.hostname.endsWith('.googlevideo.com') && url.pathname === '/videoplayback') {
          media.set(event.requestId, {
            status: event.response.status, protocol: event.response.protocol, bytes: 0,
          })
        }
      } catch {}
    }
    if (message.method === 'Network.dataReceived' && media.has(event.requestId)) {
      const count = event.encodedDataLength || event.dataLength
      media.get(event.requestId).bytes += count
      downloaded += count
    }
  })

  function command(method, params = {}) {
    return new Promise((complete, reject) => {
      const requestId = ++id
      const timer = globalThis.setTimeout(() => {
        pending.delete(requestId)
        reject(new Error(`DevTools command timed out: ${method}`))
      }, 8000)
      pending.set(requestId, result => {
        clearTimeout(timer)
        if (result.error) reject(new Error(result.error.message))
        else complete(result.result)
      })
      client.send(JSON.stringify({ id: requestId, method, params }))
    })
  }

  await command('Network.enable')
  await command('Network.setCacheDisabled', { cacheDisabled: true })
  const navigation = await command('Page.navigate', { url: 'https://www.youtube.com/watch?v='+videoId })

  let state
  let firstPlayback
  let previousTime = 0
  let stalledSeconds = 0
  for (let second = 0; second < playbackTarget + 45; second++) {
    await setTimeout(1000)
    const evaluation = await command('Runtime.evaluate', {
      returnByValue: true,
      expression: `(() => {
        const video = document.querySelector('video');
        const player = document.querySelector('#movie_player');
        const quality = ${JSON.stringify(quality)};
        if (quality && player?.getAvailableQualityLevels?.().includes(quality) &&
            player.dataset.codexQuality !== quality) {
          player.setPlaybackQualityRange?.(quality, quality);
          player.dataset.codexQuality = quality;
        }
        if (video && video.paused) {
          video.muted = true;
          video.play().catch(() => {});
        }
        return {
          player: !!player,
          challenge: !!document.querySelector('ytd-enforcement-message-view-model, #captcha-form, #recaptcha') ||
            /confirm you.re not a bot|подтвердите, что вы не робот/i.test(document.body?.innerText || ''),
          ad: !!player?.classList.contains('ad-showing'),
          time: video?.currentTime ?? 0,
          width: video?.videoWidth ?? 0,
          height: video?.videoHeight ?? 0,
          frames: video?.getVideoPlaybackQuality().totalVideoFrames ?? 0,
          code: video?.error?.code ?? 0,
          playerError: document.querySelector('.ytp-error-content-wrap')?.innerText.slice(0, 250),
          consent: !!document.querySelector('form[action*="consent"]'),
          quality: player?.getPlaybackQuality?.(),
        };
      })()`,
    })
    state = evaluation.result.value
    if (!state || state.ad) continue
    if (state.consent || state.challenge || navigation.errorText) break
    if (state.time > 0.15 && firstPlayback === undefined) {
      firstPlayback = +((performance.now() - started) / 1000).toFixed(2)
    } else if (firstPlayback !== undefined && state.time <= previousTime + 0.05) {
      stalledSeconds++
    }
    previousTime = state.time
    if (state.time >= playbackTarget || state.code || state.playerError) break
  }

  const output = {
    videoId, firstPlaybackSeconds: firstPlayback, stalledSeconds, state, mediaBytes: downloaded,
    media: [...media.values()].map(({ status, protocol, bytes }) => ({ status, protocol, bytes })),
  }
  if (diagnostic) {
    console.log(JSON.stringify({bytes:downloaded, first:firstPlayback, stalls:stalledSeconds,
      height:state?.height, frames:state?.frames, consent:Boolean(state?.consent),
      challenge:Boolean(state?.challenge), player:Boolean(state?.player), pageError:Boolean(navigation.errorText),
      cdnStatus:[...new Set([...media.values()].map(x=>x.status))],
      playerError:Boolean(state?.playerError || state?.code), ad:Boolean(state?.ad)}))
  } else console.log(JSON.stringify(output))
  if (!(!state?.ad && state?.time >= playbackTarget && state.frames > 0 && downloaded > 0 &&
        [...media.values()].some(request => [200, 206].includes(request.status)))) {
    process.exitCode = 1
  }
} finally {
  client?.close()
  if (browser.exitCode === null) {
    process.kill(diagnostic ? browser.pid : -browser.pid, 'SIGTERM')
    await Promise.race([once(browser, 'exit'), setTimeout(3000)])
    if (browser.exitCode === null && browser.signalCode === null) process.kill(diagnostic ? browser.pid : -browser.pid, 'SIGKILL')
  }
  if (diagnostic) {
    await rm(directory, { recursive: true, force: true, maxRetries: windows ? 8 : 3 })
  } else {
    const files = await readdir(directory, { recursive: true })
    const timestamp = new Date().toISOString()
    const paths = [directory, ...files.map(file => resolve(directory, file))]
    const changelog = resolve(root, '../CHANGELOG.md')
    await appendFile(changelog, paths.map(path =>
      `${timestamp} CREATE ${path} — isolated Chromium test profile/cache\n`).join(''))
    await rm(directory, { recursive: true })
    const removedAt = new Date().toISOString()
    await appendFile(changelog, paths.reverse().map(path =>
      `${removedAt} DELETE ${path} — retire temporary Chromium test profile/cache\n`).join(''))
  }
}

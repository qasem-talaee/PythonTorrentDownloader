import time
import libtorrent as lt
import requests  # pip install "requests[socks]"

# ======================= SETTINGS =======================
TORRENT_FILE = "[Bitsearch.to]Van-Tharps-Definitive-guide-to-position-sizing.pdf.torrent"
SAVE_PATH = "./downloads"

PROXY_HOST = "127.0.0.1"   # v2rayN SOCKS5 IP
PROXY_PORT = 10808         # v2rayN SOCKS5 port

STATUS_EVERY = 3           # seconds between status lines
REANNOUNCE_EVERY = 10 * 60 # ask trackers for new peers every 10 minutes

LIST_URLS = [
    "https://raw.githubusercontent.com/ngosang/trackerslist/master/trackers_all_http.txt",
    "https://raw.githubusercontent.com/ngosang/trackerslist/master/trackers_all_https.txt",
]
FALLBACK_TRACKERS = [
    "http://tracker.opentrackr.org:1337/announce",
]
# ========================================================

PROXIES = {"http": f"socks5h://{PROXY_HOST}:{PROXY_PORT}",
           "https": f"socks5h://{PROXY_HOST}:{PROXY_PORT}"}


def is_tcp_tracker(url):
    """Only HTTP/HTTPS trackers. No udp:// (blocked by ISP), no wss://."""
    return url.startswith(("http://", "https://"))


def load_trackers():
    """Download public HTTP/HTTPS tracker lists through the proxy."""
    urls = []
    for list_url in LIST_URLS:
        try:
            r = requests.get(list_url, proxies=PROXIES, timeout=15)
            r.raise_for_status()
            found = [line.strip() for line in r.text.splitlines() if line.strip()]
            print(f"[INFO] {len(found)} trackers from {list_url}")
            urls += found
        except Exception as e:
            print(f"[WARN] could not download {list_url}: {e}")
    return urls + FALLBACK_TRACKERS


# -------------------- SESSION (TCP ONLY) --------------------
ses = lt.session({
    'listen_interfaces': '0.0.0.0:0',

    # Proxy: everything goes through v2rayN
    'proxy_type': lt.proxy_type_t.socks5,
    'proxy_hostname': PROXY_HOST,
    'proxy_port': PROXY_PORT,
    'proxy_peer_connections': True,
    'proxy_tracker_connections': True,
    'proxy_hostnames': True,          # resolve tracker names through the proxy

    # No UDP at all
    'enable_dht': False,
    'enable_lsd': False,
    'enable_upnp': False,
    'enable_natpmp': False,
    'enable_outgoing_utp': False,
    'enable_incoming_utp': False,

    # Use every tracker at the same time
    'announce_to_all_tiers': True,
    'announce_to_all_trackers': True,

    # More patience for slow connections through the proxy
    'handshake_timeout': 30,
    'peer_connect_timeout': 30,
    'peer_timeout': 180,

    # Encryption: allowed, not forced (works with more peers)
    'out_enc_policy': 1,
    'in_enc_policy': 1,
    'allowed_enc_level': 3,
    'validate_https_trackers': False,

    'alert_mask': (lt.alert_category.error | lt.alert_category.status
                   | lt.alert_category.tracker | lt.alert_category.connect
                   | lt.alert_category.peer),
})

# -------------------- ADD TORRENT (PAUSED) --------------------
# Added paused so it doesn't announce to the original udp:// trackers
ti = lt.torrent_info(TORRENT_FILE)
atp = lt.add_torrent_params()
atp.ti = ti
atp.save_path = SAVE_PATH
atp.flags |= lt.torrent_flags.paused
atp.flags &= ~lt.torrent_flags.auto_managed
h = ses.add_torrent(atp)

# -------------------- TRACKERS --------------------
seen = set()
trackers = []

for t in h.trackers():                       # torrent's own trackers
    url = t['url']
    if is_tcp_tracker(url) and url not in seen:
        seen.add(url)
        trackers.append({'url': url, 'tier': 0})

for url in load_trackers():                  # public lists
    if is_tcp_tracker(url) and url not in seen:
        seen.add(url)
        trackers.append({'url': url, 'tier': 1})

print(f"[INFO] Using {len(trackers)} HTTP/HTTPS trackers")
h.replace_trackers(trackers)

# Start now that only TCP trackers are left
h.resume()
h.force_reannounce()
h.scrape_tracker()

# -------------------- MAIN LOOP --------------------
tracker_errors_shown = set()   # print each tracker error only once
peers_found = set()
last_reannounce = time.time()

try:
    while True:
        for a in ses.pop_alerts():
            msg = a.message()

            if isinstance(a, lt.tracker_reply_alert):
                if a.num_peers > 0:
                    print(f"[TRACKER] {a.url} -> {a.num_peers} peers")

            elif isinstance(a, (lt.tracker_error_alert, lt.scrape_failed_alert)):
                if a.url not in tracker_errors_shown:
                    tracker_errors_shown.add(a.url)
                    print(f"[TRACKER-ERR] {msg}")

            elif isinstance(a, lt.peer_connect_alert):
                ip = str(a.endpoint[0]).replace("::ffff:", "")
                peers_found.add(ip)
                print(f"[PEER] connecting {ip}")

            elif isinstance(a, (lt.peer_disconnected_alert, lt.peer_error_alert)):
                print(f"[PEER] {msg}")

            elif isinstance(a, lt.listen_failed_alert):
                print(f"[LISTEN-ERR] {msg}")

            elif isinstance(a, lt.torrent_finished_alert):
                print("[DONE] Download finished!")

        s = h.status()
        if s.is_seeding or s.is_finished:
            print(f"[DONE] Saved to {SAVE_PATH}")
            break

        # Ask trackers again from time to time (small swarms change slowly)
        if time.time() - last_reannounce > REANNOUNCE_EVERY:
            print("[INFO] Re-announcing to trackers...")
            h.force_reannounce()
            last_reannounce = time.time()

        seeds_on_tracker = s.num_complete if s.num_complete >= 0 else "?"
        leechers_on_tracker = s.num_incomplete if s.num_incomplete >= 0 else "?"
        print(f"{s.state} | {s.progress*100:.1f}% "
              f"| down {s.download_rate/1024:.1f} kB/s "
              f"| connected {s.num_peers} (seeds {s.num_seeds}) "
              f"| tracker says: seeds {seeds_on_tracker}, leechers {leechers_on_tracker} "
              f"| known peers {len(peers_found)}")

        time.sleep(STATUS_EVERY)

except KeyboardInterrupt:
    print("\n[INFO] Stopped by user")
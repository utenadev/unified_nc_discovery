import asyncio
import logging
import re
import socket
import subprocess
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

# --- 依存ライブラリのインポート（利用不可な場合はスキップ） ---
try:
    from zeroconf import ServiceBrowser, ServiceListener, Zeroconf
    HAS_ZEROCONF = True
except ImportError:
    HAS_ZEROCONF = False

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger(__name__)

@dataclass
class CameraDevice:
    """統合されたカメラ情報データモデル"""
    ip: str
    port: int = 80
    name: str = "Unknown"
    source: str = ""  # mDNS, WS-Discovery, SSDP, PortScan
    properties: Dict[str, Any] = field(default_factory=dict)
    rtsp_paths: List[str] = field(default_factory=list)
    onvif_xaddr: Optional[str] = None
    is_onvif: bool = False

    def __hash__(self):
        return hash(self.ip)

    def __eq__(self, other):
        return isinstance(other, CameraDevice) and self.ip == other.ip

# --- 1. 環境適応ロジック (from nc-discovery-hack) ---
async def get_local_network_prefix() -> str:
    """WSL2 環境を考慮したローカルネットワークプレフィックスの取得"""
    def _detect():
        # WSL2 の判定
        try:
            with open("/proc/version") as f:
                if "microsoft" in f.read().lower():
                    # ip route からデフォルトゲートウェイを取得
                    res = subprocess.run(["ip", "route"], capture_output=True, text=True)
                    for line in res.stdout.splitlines():
                        if "default via" in line:
                            gw = line.split()[2]
                            return ".".join(gw.split(".")[:-1])
        except Exception:
            pass

        # 標準的な手法
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
            s.close()
            return ".".join(local_ip.split(".")[:-1])
        except Exception:
            return "192.168.1"

    return await asyncio.to_thread(_detect)

# --- 2. マルチプロトコル探索 (from nc-discovery-hack2/3) ---
class UnifiedDiscovery:
    def __init__(self, timeout: float = 5.0):
        self.timeout = timeout
        self.found_devices: Set[CameraDevice] = set()

    async def scan_all(self):
        """全てのプロトコルを並列で実行"""
        prefix = await get_local_network_prefix()
        logger.info(f"Scanning network: {prefix}.0/24")

        tasks = [
            self.discover_mdns(),
            self.discover_ws_discovery(),
            self.discover_ssdp(),
            self.port_scan_fallback(prefix)
        ]
        await asyncio.gather(*tasks)
        return list(self.found_devices)

    async def discover_mdns(self):
        """mDNS (Zeroconf) による探索"""
        if not HAS_ZEROCONF:
            return

        class CameraListener(ServiceListener):
            def __init__(self, outer):
                self.outer = outer
            def add_service(self, zc, type_, name):
                info = zc.get_service_info(type_, name)
                if info:
                    ips = [socket.inet_ntoa(a) for a in info.addresses]
                    for ip in ips:
                        dev = CameraDevice(ip=ip, port=info.port, name=name, source="mDNS")
                        self.outer.found_devices.add(dev)

        zc = Zeroconf()
        listener = CameraListener(self)
        types = ["_onvif._tcp.local.", "_rtsp._tcp.local.", "_http._tcp.local."]
        for t in types:
            ServiceBrowser(zc, t, listener)

        await asyncio.sleep(self.timeout)
        zc.close()

    async def discover_ws_discovery(self):
        """WS-Discovery (ONVIF Probe) による探索 (from hack2)"""
        msg = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
            'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
            'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery">'
            '<e:Header><w:MessageID>uuid:{uuid}</w:MessageID>'
            '<w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>'
            '<w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header>'
            '<e:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body>'
            '</e:Envelope>'
        ).format(uuid=uuid.uuid4())

        def _send_probe():
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.settimeout(self.timeout)
            try:
                sock.sendto(msg.encode(), ("239.255.255.250", 3702))
                while True:
                    data, addr = sock.recvfrom(4096)
                    resp = data.decode(errors='ignore')
                    if "XAddrs" in resp:
                        xaddr = re.search(r"<d:XAddrs>(.*?)</d:XAddrs>", resp)
                        dev = CameraDevice(
                            ip=addr[0],
                            source="WS-Discovery",
                            is_onvif=True,
                            onvif_xaddr=xaddr.group(1) if xaddr else None
                        )
                        self.found_devices.add(dev)
            except socket.timeout:
                pass
            finally:
                sock.close()

        await asyncio.to_thread(_send_probe)

    async def discover_ssdp(self):
        """SSDP (UPnP) による探索"""
        msg = (
            "M-SEARCH * HTTP/1.1\r\n"
            "HOST: 239.255.255.250:1900\r\n"
            'MAN: "ssdp:discover"\r\n'
            "MX: 2\r\n"
            "ST: urn:schemas-upnp-org:device:VideoServer:1\r\n\r\n"
        )
        def _send_ssdp():
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.settimeout(self.timeout)
            try:
                sock.sendto(msg.encode(), ("239.255.255.250", 1900))
                while True:
                    data, addr = sock.recvfrom(4096)
                    if b"HTTP/1.1 200 OK" in data:
                        dev = CameraDevice(ip=addr[0], source="SSDP")
                        self.found_devices.add(dev)
            except socket.timeout:
                pass
            finally:
                sock.close()
        await asyncio.to_thread(_send_ssdp)

    async def port_scan_fallback(self, prefix: str):
        """Discovery に無反応なデバイス（ルーターやカメラ）への高速ポートスキャン"""
        common_ports = [
            80, 554, 8899, 8000, 37777,
            8080, 8554, 2020, 34567, 23, 9527
        ]
        async def check(ip, port):
            try:
                _, writer = await asyncio.wait_for(asyncio.open_connection(ip, port), timeout=0.5)
                writer.close()
                await writer.wait_closed()

                name = "Unknown"
                if ip.endswith(".1"):
                    name = "Possible Gateway / Router"

                dev = CameraDevice(ip=ip, port=port, source="PortScan", name=name)
                self.found_devices.add(dev)
                logger.info(f"Found active device at {ip}:{port}")
            except:
                pass

        tasks = []
        for i in range(1, 255):
            ip = f"{prefix}.{i}"
            for p in common_ports:
                tasks.append(check(ip, p))
        await asyncio.gather(*tasks)

async def main():
    scanner = UnifiedDiscovery()
    devices = await scanner.scan_all()

    if not devices:
        print("\n❌ 残念ですが、ネットワーク上にカメラデバイスは見つかりませんでした。")
        print("\n【考えられる原因】")
        print("  ・カメラが電源オフ、またはネットワークに接続されていない")
        print("  ・ファイアウォールが探索パケットをブロックしている")
        print("  ・カメラが標準プロトコル（mDNS/WS-Discovery/SSDP）に対応していない")
        print("  ・ネットワークプレフィックスの自動検出が失敗している")
        print("\n【次のアクション】")
        print("  ・カメラの電源とネットワーク接続を確認してください")
        print("  ・ルーターの管理画面からカメラの IP を直接確認してください")
        print("  ・カメラメーカー製の専用ツールを使用してください")
        print("  ・ARP スキャンや総当たりポートスキャンなど、別のアプローチを検討してください")
        print("\n🏳️ 白旗：このツールでは発見できませんでした。")
        return

    print(f"\n✅ {len(devices)} 個のデバイスを発見しました！")
    # IP 順にソートして表示
    for d in sorted(devices, key=lambda x: x.ip.split('.')):
        print(f"IP: {d.ip:<15} | Port: {d.port:<5} | Source: {d.source:<12} | Name: {d.name}")

if __name__ == "__main__":
    asyncio.run(main())

# 統合ネットワークカメラ発見ツール

ネットワーク上の ONVIF 対応カメラ、RTSP ストリーミングカメラ、ネットワークビデオレコーダー（NVR）を自動的に発見・検出する Python ツールです。

## 特徴

- **4 つの発見プロトコルを同時実行**: mDNS、WS-Discovery、SSDP、ポートスキャン
- **マルチプラットフォーム対応**: Windows、WSL2、macOS、Raspberry Pi (Raspbian) など
- **高速スキャン**: 非同期処理でネットワーク全体を効率的にスキャン
- **ONVIF 対応**: ONVIF デバイスの XAddr 情報を自動取得

## インストールと使い方

### uv を使用する場合（推奨）

```bash
# zeroconf をインストールして実行
uv run --with zeroconf und.py

# または、依存関係を管理する場合
uv init
uv add zeroconf
uv run und.py
```

### pip を使用する場合

```bash
# zeroconf をインストール（mDNS 発見に必要）
pip install zeroconf

# 実行
python und.py
```

> **注**: `zeroconf` がインストールされていなくても、他のプロトコル（WS-Discovery、SSDP、ポートスキャン）は動作します。

## 対応環境

- **Windows**: Python 3.12+
- **WSL2**: Python 3.12+（ネットワーク自動検出対応）
- **macOS**: Python 3.12+
- **Linux**: Python 3.12+（Ubuntu、Debian、Raspberry Pi OS など）
- **Raspberry Pi**: Python 3.12+（Raspbian/Raspberry Pi OS）

## 出力例

```bash
$ uv run --with zeroconf und.py
INFO: Scanning network: 192.168.1.0/24
INFO: Found active device at 192.168.1.10:80
INFO: Found active device at 192.168.1.20:554

--- Discovered 5 Devices ---
IP: 192.168.1.10    | Port: 80    | Source: PortScan     | Name: Possible Gateway / Router
IP: 192.168.1.20    | Port: 554   | Source: mDNS         | Name: _rtsp._tcp.local.
IP: 192.168.1.30    | Port: 80    | Source: WS-Discovery | Name: Unknown
```

## 発見プロトコルの詳細

このツールは、以下の 4 つのプロトコルを**並列実行**してデバイスを発見します：

### 1. mDNS（マルチキャスト DNS）
- **使用ポート**: 5353
- **検出対象**: `_onvif._tcp`、`_rtsp._tcp`、`_http._tcp` サービス
- **特徴**: Bonjour/Avahi 対応デバイスが自動広告
- **必要なライブラリ**: `zeroconf`

### 2. WS-Discovery（ONVIF プローブ）
- **使用ポート**: 3702
- **検出対象**: ONVIF 対応ネットワークビデオトランスミッター
- **特徴**: ONVIF デバイスの XAddr 情報を取得可能
- **必要なライブラリ**: なし（標準ライブラリのみ）

### 3. SSDP（UPnP 発見）
- **使用ポート**: 1900
- **検出対象**: UPnP ビデオサーバーデバイス
- **特徴**: 家庭用ネットワークカメラに一般的
- **必要なライブラリ**: なし（標準ライブラリのみ）

### 4. ポートスキャン（フォールバック）
- **スキャン対象**: 192.168.x.1〜254
- **対象ポート**: 80, 554, 8899, 8000, 37777, 8080, 8554, 2020, 34567, 23, 9527
- **特徴**: 発見プロトコルに反応しないデバイスも検出
- **タイムアウト**: 0.5 秒/ポート

## 内部動作

### ネットワーク検出の仕組み

1. **WSL2 の自動検出**: `/proc/version` に "microsoft" が含まれているかチェック
2. **デフォルトゲートウェイ取得**: WSL2 の場合は `ip route` からゲートウェイ IP を取得
3. **ネットワークプレフィックス決定**: ゲートウェイ IP から `/24` ネットワークを推定
4. **標準環境**: 8.8.8.8 への接続からローカル IP を取得

### 非同期処理の利点

- 4 つのプロトコルが**並列実行**され、合計スキャン時間が短縮
- ポートスキャンは 254 IP × 11 ポート = 約 2800 接続を並列処理
- 各接続は 0.5 秒タイムアウトで、全体として効率的に動作

## カスタマイズ

### タイムアウトの変更

```python
# スキャンタイムアウトを 10 秒に変更
scanner = UnifiedDiscovery(timeout=10.0)
```

### 発見結果のプログラム利用

```python
import asyncio
from und import UnifiedDiscovery, CameraDevice

async def main():
    scanner = UnifiedDiscovery(timeout=5.0)
    devices: list[CameraDevice] = await scanner.scan_all()
    
    # ONVIF デバイスのみ抽出
    onvif_devices = [d for d in devices if d.is_onvif]
    
    # RTSP ポート（554）のデバイスのみ抽出
    rtsp_devices = [d for d in devices if d.port == 554]
    
    # 各デバイスの詳細情報
    for device in devices:
        print(f"IP: {device.ip}")
        print(f"  ポート：{device.port}")
        print(f"  発見元：{device.source}")
        print(f"  名前：{device.name}")
        print(f"  ONVIF: {device.is_onvif}")
        if device.onvif_xaddr:
            print(f"  XAddr: {device.onvif_xaddr}")

asyncio.run(main())
```

## 注意点

### ネットワーク環境による制限

- **/24 ネットワークのみ対応**: 192.168.1.0/24 のようなクラス C ネットワークを想定
- **管理者権限**: 一部環境では sudo 権限が必要な場合があります
- **ファイアウォール**: ローカルファイアウォールが UDP ブロードキャストをブロックしている場合、一部プロトコルが機能しない可能性があります

### スキャン時間

- **mDNS**: 5 秒間リスニング
- **WS-Discovery/SSDP**: 5 秒間レスポンス待機
- **ポートスキャン**: IP 数とポート数に依存（通常 10-30 秒）

### 既知の制限

- **ゼロコンフィグ依存**: mDNS 発見には `zeroconf` ライブラリが必要
- **並列接続数**: 多数の IP/ポート组合せで一時に多数の接続を試みる
- **ネットワーク負荷**: 大規模ネットワークではブロードキャストトラフィックが増加

## トラブルシューティング

### デバイスが発見できない

1. **ネットワーク接続を確認**: 同一ネットワーク上に接続されているか確認
2. **ファイアウォール設定**: UDP 3702, 1900, 5353 ポートがブロックされていないか確認
3. **カメラの電源**: カメラデバイスが電源オンでネットワーク接続されているか確認
4. **スキャン時間延長**: `timeout` パラメータを大きくする（例：10.0 秒）

### WSL2 で正しくスキャンできない

1. **WSL2 バージョン確認**: `wsl --version` で最新か確認
2. **ネットワークアダプター**: Windows 側と WSL2 側のネットワークが異なる場合がある
3. **手動プレフィックス指定**: 必要に応じてコードを修正

### zeroconf がインストールできない

```bash
# 代替インストール方法
pip install --user zeroconf

# または、mDNS なしで実行（他のプロトコルは動作します）
```

## 開発者向け情報

### データ構造

#### `CameraDevice` クラス

```python
@dataclass
class CameraDevice:
    ip: str                      # IP アドレス
    port: int = 80               # ポート番号
    name: str = "Unknown"        # デバイス名
    source: str = ""             # 発見プロトコル
    properties: Dict = {}        # 追加プロパティ
    rtsp_paths: List[str] = []   # RTSP パス候補
    onvif_xaddr: str = None      # ONVIF XAddr
    is_onvif: bool = False       # ONVIF フラグ
```

### 追加機能の実装

新しい発見プロトコルを追加するには、`UnifiedDiscovery` クラスにメソッドを追加し、`scan_all()` の tasks リストに追加します：

```python
async def scan_all(self):
    tasks = [
        self.discover_mdns(),
        self.discover_ws_discovery(),
        self.discover_ssdp(),
        self.port_scan_fallback(prefix),
        self.discover_your_new_protocol()  # 新規追加
    ]
    await asyncio.gather(*tasks)
```

## ライセンス

MIT License

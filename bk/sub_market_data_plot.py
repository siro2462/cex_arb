#!/usr/bin/env python3
import asyncio, websockets, json, time, logging, signal, sys, requests
from datetime import datetime, timezone, timedelta
import threading
from collections import deque
import matplotlib.pyplot as plt
import matplotlib.animation as animation
from matplotlib.dates import DateFormatter
import numpy as np

SYMBOL = "SUIUSDT"
EXCHANGES = {
    "binance": {"ws_url": f"wss://stream.binance.com:9443/ws/{SYMBOL.lower()}@ticker", "symbol": SYMBOL},
    "okx": {"ws_url": "wss://ws.okx.com:8443/ws/v5/public", "symbol": "SUI-USDT"},
    "bybit": {"ws_url": "wss://stream.bybit.com/v5/public/spot", "symbol": SYMBOL},
    "mexc": {"ws_url": "wss://wbs.mexc.com/ws", "symbol": SYMBOL}
}

logging.basicConfig(level=logging.WARNING, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# グローバルデータストレージ（直近200個のデータを保存）
price_history = {
    "binance": deque(maxlen=200),
    "okx": deque(maxlen=200),
    "bybit": deque(maxlen=200),
    "mexc": deque(maxlen=200)
}

class Monitor:
    def __init__(self, exchange_id: str):
        self.exchange_id = exchange_id
        self.config = EXCHANGES[exchange_id]
        self.is_connected = False
        self.buy_price = self.sell_price = self.mid_price = None
        self.price_timestamp = None
        self.is_monitoring = False
        self.reconnect_attempts = 0

    async def start_monitoring(self):
        self.is_monitoring = True
        while self.is_monitoring:
            try:
                if self.exchange_id == "mexc":
                    await self._monitor_mexc()
                else:
                    await self._connect_websocket()
            except Exception as e:
                self.is_connected = False
                logger.error(f"{self.exchange_id}の接続エラー: {e}")
                wait_time = min(10 * (2 ** self.reconnect_attempts), 120) if self.exchange_id == "mexc" else min(5 * (2 ** self.reconnect_attempts), 60)
                await asyncio.sleep(wait_time)
                self.reconnect_attempts += 1

    async def _connect_websocket(self):
        try:
            async with websockets.connect(self.config['ws_url'], ping_interval=30, ping_timeout=10, close_timeout=10) as ws:
                self.is_connected = True
                # 接続成功ログを削除（うざいため）
                # logger.info(f"{self.exchange_id}に接続しました")
                await self._send_subscription(ws)
                try:
                    async for message in ws:
                        try:
                            self._parse_price_data(json.loads(message))
                        except json.JSONDecodeError:
                            pass
                except websockets.exceptions.ConnectionClosed as e:
                    self.is_connected = False
                    logger.warning(f"{self.exchange_id}の接続が閉じられました: {e}")
                except Exception as e:
                    self.is_connected = False
                    logger.error(f"{self.exchange_id}接続で予期しないエラー: {e}")
        except Exception as e:
            self.is_connected = False
            raise e

    async def _monitor_mexc(self):
        try:
            self.is_connected = True
            # MEXC監視開始ログを削除（うざいため）
            # logger.info(f"{self.exchange_id}のMEXC REST API監視を開始します")
            url = f"https://api.mexc.com/api/v3/ticker/bookTicker"
            params = {'symbol': self.config['symbol']}
            while self.is_monitoring:
                try:
                    response = requests.get(url, params=params, timeout=10)
                    if response.status_code == 429:
                        logger.warning("MEXC APIレート制限に達しました。10分待機中...")
                        await asyncio.sleep(600)  # 10分待機
                        continue
                    response.raise_for_status()
                    self._parse_price_data(response.json())
                    await asyncio.sleep(0.5)  # 0.5秒間隔（2倍の頻度）
                except requests.exceptions.RequestException as e:
                    logger.error(f"MEXC REST APIリクエストエラー: {e}")
                    await asyncio.sleep(5)
        except Exception as e:
            self.is_connected = False
            raise e

    async def _send_subscription(self, ws):
        if self.exchange_id == "okx":
            await ws.send(json.dumps({"op": "subscribe", "args": [{"channel": "tickers", "instId": self.config['symbol']}]}))
        elif self.exchange_id == "bybit":
            await ws.send(json.dumps({"op": "subscribe", "args": [f"orderbook.1.{self.config['symbol']}"]}))

    def _parse_price_data(self, data):
        try:
            if self.exchange_id == "binance" and 'b' in data and 'a' in data:
                self.buy_price, self.sell_price = float(data['b']), float(data['a'])
            elif self.exchange_id == "okx" and 'data' in data and len(data['data']) > 0:
                ticker = data['data'][0]
                if 'bidPx' in ticker and 'askPx' in ticker:
                    self.buy_price, self.sell_price = float(ticker['bidPx']), float(ticker['askPx'])
            elif self.exchange_id == "bybit" and 'data' in data and 'b' in data['data'] and 'a' in data['data']:
                orderbook = data['data']
                bids, asks = orderbook['b'], orderbook['a']
                if bids and asks and len(bids) > 0 and len(asks) > 0:
                    self.buy_price, self.sell_price = float(bids[0][0]), float(asks[0][0])
            elif self.exchange_id == "mexc" and 'bidPrice' in data and 'askPrice' in data:
                self.buy_price, self.sell_price = float(data['bidPrice']), float(data['askPrice'])
            
            if self.buy_price and self.sell_price:
                self.mid_price = (self.buy_price + self.sell_price) / 2
                self.price_timestamp = datetime.now()
                
                # 価格履歴に追加
                price_data = {
                    'timestamp': self.price_timestamp,
                    'buy': self.buy_price,
                    'sell': self.sell_price,
                    'mid': self.mid_price
                }
                price_history[self.exchange_id].append(price_data)
        except (ValueError, KeyError, IndexError) as e:
            logger.error(f"{self.exchange_id}の価格解析エラー: {e}")

    def stop_monitoring(self):
        self.is_monitoring = False
    
    def get_price_data(self):
        """現在の価格データを辞書形式で返す"""
        if self.buy_price and self.sell_price and self.price_timestamp:
            return {
                "buy": round(self.buy_price, 6),
                "sell": round(self.sell_price, 6),
                "mid": round(self.mid_price, 6),
                "data_timestamp_utc": self.price_timestamp.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
            }
        return None

def get_market_snapshot(monitors):
    """現在の市場スナップショットをJSON形式で返す"""
    snapshot_time = datetime.now(timezone.utc)
    prices = {}
    
    for exchange_id, monitor in monitors.items():
        price_data = monitor.get_price_data()
        if price_data:
            prices[exchange_id] = price_data
    
    return {
        "snapshot_timestamp_utc": snapshot_time.strftime('%Y-%m-%dT%H:%M:%S.%fZ'),
        "symbol": "SUI/USDT",
        "prices": prices
    }

def display_prices(monitors):
    print("\n" + "="*140)
    print(f"SUI/USDT リアルタイム価格監視 - 開始時刻: {datetime.now().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]}")
    print("="*140)
    print(f"{'Exchange':<12} {'Buy Price':<12} {'Sell Price':<12} {'Mid Price':<12} {'Spread %':<10} {'Last Update':<20}")
    print("-"*120)
    while True:
        current_time = time.time()
        print(f"\033[{len(monitors) + 5}A", end="")
        
        
        for exchange_id, monitor in monitors.items():
            if monitor.price_timestamp and (current_time - monitor.price_timestamp.timestamp()) < 5:
                buy_str = f"{monitor.buy_price:.6f}" if monitor.buy_price else "N/A"
                sell_str = f"{monitor.sell_price:.6f}" if monitor.sell_price else "N/A"
                mid_str = f"{monitor.mid_price:.6f}" if monitor.mid_price else "N/A"
                spread_str = "N/A"
                if monitor.buy_price and monitor.sell_price and monitor.buy_price > 0:
                    spread = ((monitor.sell_price - monitor.buy_price) / monitor.buy_price) * 100
                    spread_str = f"{spread:.4f}%"
                
                timestamp_str = monitor.price_timestamp.strftime('%H:%M:%S.%f')[:-3] if monitor.price_timestamp else "N/A"
                status_icon = "🟢" if monitor.is_connected else "🔴"
                print(f"{status_icon} {exchange_id:<10} {buy_str:<12} {sell_str:<12} {mid_str:<12} {spread_str:<10} {timestamp_str:<20}")
            else:
                print(f"🔴 {exchange_id:<10} {'N/A':<12} {'N/A':<12} {'N/A':<12} {'N/A':<10} {'N/A':<20}")
        print("-"*120)
        print(f"最終更新: {datetime.now().strftime('%H:%M:%S.%f')[:-3]}")
        time.sleep(0.1)

async def main(plot_mode=False):
    monitors = {exchange_id: Monitor(exchange_id) for exchange_id in EXCHANGES}
    
    if plot_mode:
        # プロットモードの場合、監視を別スレッドで開始
        def start_monitoring():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            tasks = [loop.create_task(monitor.start_monitoring()) for monitor in monitors.values()]
            try:
                loop.run_until_complete(asyncio.gather(*tasks))
            finally:
                for monitor in monitors.values():
                    monitor.stop_monitoring()
                loop.close()
        
        # 監視を別スレッドで開始
        monitor_thread = threading.Thread(target=start_monitoring)
        monitor_thread.daemon = True
        monitor_thread.start()
        
        # 少し待ってからプロットを開始（メインスレッドで）
        await asyncio.sleep(2)
        
        # プロットを同期的に実行
        try:
            start_realtime_plot()
        except KeyboardInterrupt:
            print("プロットが停止されました")
        finally:
            # 監視スレッドも停止
            for monitor in monitors.values():
                monitor.stop_monitoring()
        
    else:
        # 通常の表示モード
        display_thread = threading.Thread(target=display_prices, args=(monitors,))
        display_thread.daemon = True
        display_thread.start()
        tasks = [asyncio.create_task(monitor.start_monitoring()) for monitor in monitors.values()]
        try:
            await asyncio.gather(*tasks)
        finally:
            for monitor in monitors.values():
                monitor.stop_monitoring()

async def get_current_market_data():
    """現在の市場データをJSON形式で取得する関数（非同期版）"""
    monitors = {exchange_id: Monitor(exchange_id) for exchange_id in EXCHANGES}
    
    # 各取引所の監視を開始（非同期で実行）
    tasks = [asyncio.create_task(monitor.start_monitoring()) for monitor in monitors.values()]
    # 少し待ってからデータを取得
    await asyncio.sleep(2)
    snapshot = get_market_snapshot(monitors)
    # 監視を停止
    for monitor in monitors.values():
        monitor.stop_monitoring()
    return snapshot

# グローバルな監視器インスタンス（接続再利用用）
_global_monitors = None

async def get_market_data_with_reuse():
    """接続を再利用して市場データを取得"""
    global _global_monitors
    
    if _global_monitors is None:
        _global_monitors = {exchange_id: Monitor(exchange_id) for exchange_id in EXCHANGES}
        # 初期接続を開始
        tasks = [asyncio.create_task(monitor.start_monitoring()) for monitor in _global_monitors.values()]
        await asyncio.sleep(2)  # 初期接続待機
    
    # データを取得
    snapshot = get_market_snapshot(_global_monitors)
    return snapshot

def cleanup_global_monitors():
    """グローバル監視器をクリーンアップ"""
    global _global_monitors
    if _global_monitors:
        for monitor in _global_monitors.values():
            monitor.stop_monitoring()
        _global_monitors = None

class RealTimePlotter:
    def __init__(self):
        # 日本語フォントの設定
        try:
            import matplotlib.font_manager as fm
            # Windows用の日本語フォントを設定
            font_candidates = ['Yu Gothic', 'Meiryo', 'MS Gothic', 'DejaVu Sans']
            for font_name in font_candidates:
                try:
                    plt.rcParams['font.family'] = font_name
                    break
                except:
                    continue
        except:
            # フォント設定に失敗した場合は英語のタイトルを使用
            pass
        
        # ダークモードの設定
        plt.style.use('dark_background')
        self.fig, self.ax = plt.subplots(figsize=(15, 8))
        self.fig.patch.set_facecolor('#1e1e1e')
        self.ax.set_facecolor('#2d2d2d')
        
        # 各取引所の色設定
        self.colors = {
            'binance': '#f0b90b',  # Binance yellow
            'okx': '#0052ff',      # OKX blue
            'bybit': '#f7931a',    # Bybit orange
            'mexc': '#00d4aa'      # MEXC green
        }
        
        self.lines = {}
        self.setup_plot()
        
    def setup_plot(self):
        """プロットの初期設定"""
        self.ax.set_title('SUI/USDT Real-time Price Monitor (Last 200 Data Points)', 
                         fontsize=16, color='white', pad=20)
        self.ax.set_xlabel('Time', fontsize=12, color='white')
        self.ax.set_ylabel('Price (USDT)', fontsize=12, color='white')
        
        # グリッドの設定
        self.ax.grid(True, alpha=0.3, color='gray')
        
        # 各取引所の線を初期化
        for exchange in EXCHANGES.keys():
            line, = self.ax.plot([], [], 
                               color=self.colors[exchange], 
                               linewidth=2, 
                               label=exchange.upper(),
                               marker='o', 
                               markersize=3,
                               alpha=0.8)
            self.lines[exchange] = line
        
        # 凡例の設定
        self.ax.legend(loc='upper left', framealpha=0.8, facecolor='#2d2d2d')
        
        # 軸の色設定
        self.ax.tick_params(colors='white')
        self.ax.spines['bottom'].set_color('white')
        self.ax.spines['top'].set_color('white')
        self.ax.spines['right'].set_color('white')
        self.ax.spines['left'].set_color('white')
        
    def update_plot(self, frame):
        """プロットを更新する関数"""
        try:
            all_timestamps = []
            all_prices = []
            
            for exchange in EXCHANGES.keys():
                if len(price_history[exchange]) > 0:
                    # 最新のデータを取得
                    data = list(price_history[exchange])
                    timestamps = [d['timestamp'] for d in data]
                    mid_prices = [d['mid'] for d in data]
                    
                    # 線を更新
                    self.lines[exchange].set_data(timestamps, mid_prices)
                    
                    all_timestamps.extend(timestamps)
                    all_prices.extend(mid_prices)
            
            # 軸の範囲を自動調整
            if all_timestamps and all_prices:
                # X軸（時間）の範囲設定
                min_time = min(all_timestamps)
                max_time = max(all_timestamps)
                time_margin = (max_time - min_time).total_seconds() * 0.05
                self.ax.set_xlim(min_time - timedelta(seconds=time_margin),
                               max_time + timedelta(seconds=time_margin))
                
                # Y軸（価格）の範囲設定
                min_price = min(all_prices)
                max_price = max(all_prices)
                price_margin = (max_price - min_price) * 0.05
                self.ax.set_ylim(min_price - price_margin, max_price + price_margin)
                
                # 時刻フォーマットの設定
                self.ax.xaxis.set_major_formatter(DateFormatter('%H:%M:%S'))
                self.fig.autofmt_xdate()
                
        except Exception as e:
            logger.error(f"プロット更新エラー: {e}")
        
        return list(self.lines.values())
    
    def start_animation(self):
        """アニメーションを開始"""
        self.ani = animation.FuncAnimation(
            self.fig, self.update_plot, interval=100, blit=False, cache_frame_data=False
        )
        plt.tight_layout()
        plt.show()

def start_realtime_plot():
    """リアルタイムプロットを開始する関数"""
    plotter = RealTimePlotter()
    plotter.start_animation()

def get_current_market_data_sync():
    """現在の市場データをJSON形式で取得する関数（同期版）"""
    monitors = {exchange_id: Monitor(exchange_id) for exchange_id in EXCHANGES}
    
    # 各取引所の監視を開始（非同期で実行）
    async def collect_data():
        tasks = [asyncio.create_task(monitor.start_monitoring()) for monitor in monitors.values()]
        # 少し待ってからデータを取得
        await asyncio.sleep(2)
        snapshot = get_market_snapshot(monitors)
        # 監視を停止
        for monitor in monitors.values():
            monitor.stop_monitoring()
        return snapshot
    
    # 非同期関数を実行
    return asyncio.run(collect_data())

if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1 and sys.argv[1] == "--json":
        # JSON形式でデータを取得
        try:
            data = get_current_market_data_sync()
            print(json.dumps(data, indent=2))
        except Exception as e:
            logger.error(f"データ取得エラー: {e}", exc_info=True)
    elif len(sys.argv) > 1 and sys.argv[1] == "--plot":
        # プロットモード
        try:
            print("取引所接続監視を開始しています...")
            print("監視取引所: Binance, OKX, Bybit, MEXC")
            print("シンボル: SUI/USDT")
            print("リアルタイムプロットモード（直近200データポイント）")
            print("Ctrl+Cで監視を停止")
            asyncio.run(main(plot_mode=True))
        except KeyboardInterrupt:
            logger.info("ユーザーによって監視が停止されました (Ctrl+C)。")
        except Exception as e:
            logger.error(f"アプリケーションエラー: {e}", exc_info=True)
        finally:
            logger.info("取引所接続監視が終了しました。")
    else:
        # 通常の監視モード
        try:
            print("取引所接続監視を開始しています...")
            print("監視取引所: Binance, OKX, Bybit, MEXC")
            print("シンボル: SUI/USDT")
            print("Ctrl+Cで監視を停止")
            print("使用可能なオプション:")
            print("  --json : JSON形式でデータを取得")
            print("  --plot : リアルタイムプロット表示")
            asyncio.run(main())
        except KeyboardInterrupt:
            logger.info("ユーザーによって監視が停止されました (Ctrl+C)。")
        except Exception as e:
            logger.error(f"アプリケーションエラー: {e}", exc_info=True)
        finally:
            logger.info("取引所接続監視が終了しました。")

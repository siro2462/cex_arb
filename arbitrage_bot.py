#!/usr/bin/env python3
"""
MEXC鞘取りボット - Playwright版
警告: このコードは教育目的のみです。実際の使用は取引所の利用規約違反となる可能性があります。
"""

import asyncio
import json
import logging
import threading
import requests
import tkinter as tk
from tkinter import ttk, scrolledtext
from datetime import datetime
from typing import Optional, Tuple
import time
from concurrent.futures import ThreadPoolExecutor
import functools

# 既存の価格監視モジュールをインポート
from sub_market_data import get_market_data_with_reuse, cleanup_global_monitors
# ボタンクリック機能をインポート
from button_click import run_trade, run_trade_fast

# ログ設定
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class ArbitrageBot:
    """鞘取りボット本体 - button_clickベース"""
    def __init__(self):
        self.is_running = False
        self.position_open = False
        self.position_direction = None  # 'long' or 'short'
        self.entry_time = None
        
        # 鞘取り設定
        self.min_spread_threshold = 0.001  # 最小スプレッド閾値（USDT）0.5セント
        self.max_position_time = 300  # 最大ポジション保持時間（秒）
        self.leading_exchanges = ['binance', 'okx', 'bybit']  # 先行レート取引所
        
        # ブラウザ設定（button_clickで使用）
        self.entry_browser = "Edge"    # エントリー用ブラウザ
        self.exit_browser = "Chrome"   # 決済用ブラウザ
        self.trade_amount = "100"        # 取引数量（USDT）
        
    def configure_browsers(self, entry_browser="Edge", exit_browser="Chrome", amount="5"):
        """ブラウザ設定"""
        self.entry_browser = entry_browser
        self.exit_browser = exit_browser
        self.trade_amount = amount
    
    
    def analyze_spread(self, market_data: dict) -> Tuple[Optional[str], Optional[float]]:
        """スプレッド分析"""
        try:
            prices = market_data.get('prices', {})
            mexc_price = None
            leading_prices = []
            
            # MEXC価格取得
            if 'mexc' in prices and prices['mexc']:
                mexc_price = prices['mexc']['mid']
            
            if mexc_price is None:
                return None, None
            
            # 先行取引所の価格取得
            for exchange in self.leading_exchanges:
                if exchange in prices and prices[exchange]:
                    leading_prices.append(prices[exchange]['mid'])
            
            if not leading_prices:
                return None, None
            
            # 最高価格と最低価格を取得
            max_leading_price = max(leading_prices)
            min_leading_price = min(leading_prices)
            
            # スプレッド計算
            long_spread = max_leading_price - mexc_price  # ロング機会
            short_spread = mexc_price - min_leading_price  # ショート機会
            
            # 閾値チェック
            if long_spread >= self.min_spread_threshold:
                return 'long', long_spread
            elif short_spread >= self.min_spread_threshold:
                return 'short', short_spread
            
            return None, None
            
        except Exception as e:
            logger.error(f"スプレッド分析エラー: {e}")
            return None, None
    
    async def execute_entry(self, direction: str, spread: float):
        """エントリー実行 - Edgeブラウザでbutton_clickを使用"""
        if self.position_open:
            return False
        
        try:
            # 方向に応じてアクションを決定
            if direction == 'long':
                action = 'buy'  # ロング = 買い
            else:
                action = 'sell'  # ショート = 売り
            
            # エントリーブラウザで実行
            results = await run_trade(action, [self.entry_browser], self.trade_amount)
            success = results.get(self.entry_browser, False)
            
            if success:
                self.position_open = True
                self.position_direction = direction
                self.entry_time = datetime.now()
                logger.info(f"エントリー成功: {direction} ({action})")
                return True
            else:
                logger.error(f"エントリー失敗: {direction} ({action})")
            
        except Exception as e:
            logger.error(f"エントリー実行エラー: {e}")
        
        return False
    
    async def execute_exit(self):
        """決済実行 - Chromeブラウザで反対方向のポジションを取る"""
        if not self.position_open:
            return False
        
        try:
            # 反対方向のアクションを決定
            if self.position_direction == 'long':
                action = 'sell'  # ロングポジションの決済 = 売り
            else:
                action = 'buy'   # ショートポジションの決済 = 買い
            
            # 決済ブラウザで実行
            results = await run_trade(action, [self.exit_browser], self.trade_amount)
            success = results.get(self.exit_browser, False)
            
            if success:
                hold_time = (datetime.now() - self.entry_time).total_seconds()
                logger.info(f"決済成功: {self.position_direction} -> {action}, 保持時間: {hold_time:.2f}秒")
                
                self.position_open = False
                self.position_direction = None
                self.entry_time = None
                return True
            else:
                logger.error(f"決済失敗: {self.position_direction} -> {action}")
            
        except Exception as e:
            logger.error(f"決済実行エラー: {e}")
        
        return False
    
    def should_exit_position(self, market_data: dict) -> bool:
        """決済判定"""
        if not self.position_open:
            return False
        
        # 最大保持時間チェック
        if self.entry_time:
            hold_time = (datetime.now() - self.entry_time).total_seconds()
            if hold_time >= self.max_position_time:
                logger.info("最大保持時間に達したため決済")
                return True
        
        # スプレッド消失チェック
        direction, spread = self.analyze_spread(market_data)
        if direction != self.position_direction or spread is None or spread < 0.01:
            logger.info("スプレッドが消失したため決済")
            return True
        
        return False
    
    async def run_arbitrage_loop(self):
        """鞘取りメインループ"""
        self.is_running = True
        logger.info("鞘取りボット開始")
        
        try:
            while self.is_running:
                # 市場データ取得
                market_data = await get_market_data_with_reuse()
                
                if not market_data or 'prices' not in market_data:
                    await asyncio.sleep(0.1)
                    continue
                
                # ポジション保有中の場合
                if self.position_open:
                    if self.should_exit_position(market_data):
                        await self.execute_exit()
                else:
                    # 新規エントリー機会を探す
                    direction, spread = self.analyze_spread(market_data)
                    if direction and spread:
                        logger.info(f"鞘検知: {direction}, スプレッド: {spread:.4f}")
                        await self.execute_entry(direction, spread)
                
                await asyncio.sleep(0.05)  # 50ms間隔
                
        except KeyboardInterrupt:
            logger.info("ユーザーによって停止されました")
        except Exception as e:
            logger.error(f"メインループエラー: {e}")
        finally:
            self.is_running = False
            cleanup_global_monitors()
    
    async def cleanup(self):
        """リソースクリーンアップ"""
        self.is_running = False
        for account in self.accounts.values():
            await account.cleanup()

class TradingGUI:
    """tkinter GUI ダッシュボード"""
    
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("MEXC鞘取りボット - GUI Mock版")
        self.root.geometry("800x600")
        self.root.configure(bg='#2b2b2b')  # ダークテーマ
        
        # データ
        self.status = "待機中"
        self.total_pnl = 0.0
        self.binance_price = 0.0
        self.mexc_price = 0.0
        self.spread = 0.0
        self.is_monitoring = False
        self.is_price_updating = False
        self.is_arbitrage_active = False  # 鞘取りモード
        self.update_thread = None
        self.price_update_thread = None
        self.arbitrage_thread = None
        self.last_update_time = ""
        
        # 変動追跡用
        self.prev_binance_price = 0.0
        self.prev_mexc_price = 0.0
        
        # 鞘取り設定
        self.min_spread_threshold = 0.002  # 最小スプレッド閾値（USDT）0.5セント
        self.position_open = False
        self.position_direction = None
        self.entry_time = None
        self.trade_count = 0
        
        # クールダウン設定
        self.last_exit_time = None
        self.cooldown_seconds = 30  # EXIT後のクールダウン時間（秒）
        
        # 高速モード設定
        self.fast_mode = True  # 0.05秒以内対応の並列実行モード
        
        # スレッドプール（ブラウザ操作用）- 並列実行対応
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="browser_trade")
        
        # ブラウザ接続キャッシュ
        self.browser_connections = {}
        self.setup_gui()
    
    def initialize_browser_connections(self):
        """ブラウザ接続を事前に確立（高速化のため）"""
        def init_connections():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                # button_clickの接続確認のみ（実際の取引は行わない）
                from button_click import find_browser_processes
                browser_processes = find_browser_processes()
                
                if browser_processes:
                    self.add_log(f"✅ ブラウザプロセス検出: {len(browser_processes)}個")
                    return True
                else:
                    self.add_log("❌ ブラウザプロセスが見つかりません")
                    return False
                    
            except Exception as e:
                self.add_log(f"❌ ブラウザ接続エラー: {e}")
                return False
            finally:
                loop.close()
        
        # 初期化を別スレッドで実行
        future = self.executor.submit(init_connections)
        return future.result(timeout=10)

    def run_async_trade(self, action, browser, amount):
        """スレッドプールで非同期取引を実行（高速版）"""
        def run_trade_sync():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                # 初期化済みの場合は高速版を使用
                return loop.run_until_complete(run_trade_fast(action, [browser], amount))
            except Exception:
                # 高速版で失敗した場合は通常版にフォールバック
                return loop.run_until_complete(run_trade(action, [browser], amount))
            finally:
                loop.close()
        
        return run_trade_sync()
    
    def execute_parallel_trades(self, entry_action, exit_action):
        """ENTRY/EXITを並列実行（0.05秒以内対応）"""
        def run_parallel():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                # EdgeとChromeを同時実行
                edge_task = run_trade_fast(entry_action, ["Edge"], "5")
                chrome_task = run_trade_fast(exit_action, ["Chrome"], "5")
                
                # 並列実行
                edge_result, chrome_result = loop.run_until_complete(
                    asyncio.gather(edge_task, chrome_task, return_exceptions=True)
                )
                
                # 結果を統合
                results = {}
                if isinstance(edge_result, dict):
                    results.update(edge_result)
                if isinstance(chrome_result, dict):
                    results.update(chrome_result)
                    
                return results
            except Exception as e:
                return {"error": str(e)}
            finally:
                loop.close()
        
        return run_parallel()
    
    def execute_fast_entry_exit_combo(self, new_direction, new_spread):
        """ENTRY/EXITを同時実行（0.05秒対応）"""
        try:
            # EXITアクション
            if self.position_direction == 'long':
                exit_action = 'sell'
            else:
                exit_action = 'buy'
            
            # 新ENTRYアクション  
            if new_direction == 'long':
                entry_action = 'buy'
            else:
                entry_action = 'sell'
            
            self.add_log(f"⚡ 【高速COMBO】 EXIT:{self.position_direction} + ENTRY:{new_direction}")
            
            # 並列実行
            future = self.executor.submit(self.execute_parallel_trades, entry_action, exit_action)
            results = future.result(timeout=30)
            
            if "error" in results:
                self.add_log(f"❌ 並列実行エラー: {results['error']}")
                return False
            
            exit_success = results.get("Chrome", False)
            entry_success = results.get("Edge", False)
            
            if exit_success and entry_success:
                # 両方成功
                hold_time = (datetime.now() - self.entry_time).total_seconds()
                self.add_log(f"✅ 【COMBO成功】 EXIT+ENTRY完了, 保持時間: {hold_time:.1f}秒")
                
                # 新しいポジション設定
                self.position_direction = new_direction
                self.entry_time = datetime.now()
                self.trade_count += 1
                return True
                
            elif exit_success:
                # EXIT成功、ENTRY失敗
                self.add_log(f"✅ EXIT成功 ❌ ENTRY失敗")
                self.last_exit_time = datetime.now()
                self.position_open = False
                self.position_direction = None
                self.entry_time = None
                return False
                
            else:
                self.add_log(f"❌ 【COMBO失敗】 EXIT/ENTRY両方失敗")
                return False
                
        except Exception as e:
            self.add_log(f"❌ 高速COMBO エラー: {e}")
            return False
    
    def is_in_cooldown(self):
        """クールダウン期間中かチェック"""
        if self.last_exit_time is None:
            return False, 0
        
        elapsed = (datetime.now() - self.last_exit_time).total_seconds()
        remaining = self.cooldown_seconds - elapsed
        
        if remaining > 0:
            return True, remaining
        else:
            return False, 0
        
    def setup_gui(self):
        """GUI設定"""
        # メインフレーム
        main_frame = tk.Frame(self.root, bg='#2b2b2b')
        main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        # タイトル
        title_frame = tk.Frame(main_frame, bg='#2b2b2b')
        title_frame.pack(fill=tk.X, pady=(0, 10))
        
        title_label = tk.Label(title_frame, text="取引ボット シミュレーター [GUI Mock]", 
                              font=('Arial', 16, 'bold'), fg='white', bg='#2b2b2b')
        title_label.pack()
        
        # ステータスフレーム
        status_frame = tk.Frame(main_frame, bg='#3b3b3b', relief=tk.RIDGE, bd=2)
        status_frame.pack(fill=tk.X, pady=(0, 10))
        
        self.status_label = tk.Label(status_frame, text=f"STATUS: {self.status}", 
                                    font=('Arial', 12), fg='white', bg='#3b3b3b')
        self.status_label.pack(side=tk.LEFT, padx=10, pady=5)
        
        self.update_time_label = tk.Label(status_frame, text="最終更新: --:--:--", 
                                         font=('Arial', 10), fg='#cccccc', bg='#3b3b3b')
        self.update_time_label.pack(side=tk.LEFT, padx=(20, 10), pady=5)
        
        self.pnl_label = tk.Label(status_frame, text=f"TOTAL P/L: {self.total_pnl:+.2f} USDT", 
                                 font=('Arial', 12), fg='white', bg='#3b3b3b')
        self.pnl_label.pack(side=tk.RIGHT, padx=10, pady=5)
        
        # 価格表示フレーム
        price_frame = tk.Frame(main_frame, bg='#3b3b3b', relief=tk.RIDGE, bd=2)
        price_frame.pack(fill=tk.X, pady=(0, 10))
        
        # 価格テーブルヘッダー
        headers = ["Exchange", "Price", "Status", "変動"]
        for i, header in enumerate(headers):
            width = 15 if i < 3 else 10
            label = tk.Label(price_frame, text=header, font=('Arial', 11, 'bold'), 
                           fg='white', bg='#3b3b3b', width=width)
            label.grid(row=0, column=i, padx=5, pady=5, sticky='w')
        
        # Binance価格
        self.binance_label = tk.Label(price_frame, text="BINANCE (基準)", 
                                     font=('Arial', 10), fg='white', bg='#3b3b3b', width=15)
        self.binance_label.grid(row=1, column=0, padx=5, pady=2, sticky='w')
        
        self.binance_price_label = tk.Label(price_frame, text="0.000000", 
                                           font=('Arial', 10), fg='#00ff00', bg='#3b3b3b', width=15)
        self.binance_price_label.grid(row=1, column=1, padx=5, pady=2, sticky='w')
        
        self.binance_status_label = tk.Label(price_frame, text="🟢 接続中", 
                                            font=('Arial', 10), fg='white', bg='#3b3b3b', width=15)
        self.binance_status_label.grid(row=1, column=2, padx=5, pady=2, sticky='w')
        
        self.binance_change_label = tk.Label(price_frame, text="0.000000", 
                                           font=('Arial', 10), fg='#cccccc', bg='#3b3b3b', width=10)
        self.binance_change_label.grid(row=1, column=3, padx=5, pady=2, sticky='w')
        
        # MEXC価格
        self.mexc_label = tk.Label(price_frame, text="MEXC (実行)", 
                                  font=('Arial', 10), fg='white', bg='#3b3b3b', width=15)
        self.mexc_label.grid(row=2, column=0, padx=5, pady=2, sticky='w')
        
        self.mexc_price_label = tk.Label(price_frame, text="0.000000", 
                                        font=('Arial', 10), fg='#00ff00', bg='#3b3b3b', width=15)
        self.mexc_price_label.grid(row=2, column=1, padx=5, pady=2, sticky='w')
        
        self.mexc_status_label = tk.Label(price_frame, text="🟢 接続中", 
                                         font=('Arial', 10), fg='white', bg='#3b3b3b', width=15)
        self.mexc_status_label.grid(row=2, column=2, padx=5, pady=2, sticky='w')
        
        self.mexc_change_label = tk.Label(price_frame, text="0.000000", 
                                        font=('Arial', 10), fg='#cccccc', bg='#3b3b3b', width=10)
        self.mexc_change_label.grid(row=2, column=3, padx=5, pady=2, sticky='w')
        
        # コントロールボタン
        control_frame = tk.Frame(main_frame, bg='#2b2b2b')
        control_frame.pack(fill=tk.X, pady=(0, 10))
        
        self.start_button = tk.Button(control_frame, text="START", command=self.start_monitoring,
                                     font=('Arial', 12, 'bold'), bg='#00aa00', fg='white', 
                                     width=15, height=2)
        self.start_button.pack(side=tk.LEFT, padx=5)
        
        self.stop_button = tk.Button(control_frame, text="END", command=self.stop_monitoring,
                                    font=('Arial', 12, 'bold'), bg='#aa0000', fg='white', 
                                    width=15, height=2, state=tk.DISABLED)
        self.stop_button.pack(side=tk.LEFT, padx=5)
        
        # ログフレーム
        log_frame = tk.Frame(main_frame, bg='#3b3b3b', relief=tk.RIDGE, bd=2)
        log_frame.pack(fill=tk.BOTH, expand=True)
        
        log_title = tk.Label(log_frame, text="ログ", font=('Arial', 11, 'bold'), 
                           fg='white', bg='#3b3b3b')
        log_title.pack(anchor='w', padx=5, pady=(5, 0))
        
        self.log_text = scrolledtext.ScrolledText(log_frame, height=10, bg='#1e1e1e', 
                                                 fg='white', font=('Consolas', 9))
        self.log_text.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # 初期ログ
        self.add_log("取引ボットシミュレーターを開始しました。")
        self.add_log("STARTボタンで鞘取り開始、ENDボタンで終了")
        self.add_log(f"鞘取り閾値: {self.min_spread_threshold} USDT")
        
        # 起動時に価格更新を自動開始
        self.start_price_updates()
    
    def add_log(self, message):
        """ログを追加"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_entry = f"[{timestamp}] {message}\n"
        self.log_text.insert(tk.END, log_entry)
        self.log_text.see(tk.END)
    
    def update_prices(self):
        """価格を更新"""
        try:
            # Binance REST API
            binance_url = "https://api.binance.com/api/v3/ticker/bookTicker?symbol=SUIUSDT"
            binance_resp = requests.get(binance_url, timeout=2)
            if binance_resp.status_code == 200:
                data = binance_resp.json()
                new_binance_price = (float(data['bidPrice']) + float(data['askPrice'])) / 2
                
                # 変動計算
                if self.prev_binance_price != 0:
                    binance_change = new_binance_price - self.prev_binance_price
                    change_color = '#00ff00' if binance_change > 0 else '#ff0000' if binance_change < 0 else '#cccccc'
                    self.binance_change_label.config(text=f"{binance_change:+.6f}", fg=change_color)
                
                self.prev_binance_price = self.binance_price
                self.binance_price = new_binance_price
                
                self.binance_price_label.config(text=f"{self.binance_price:.6f}")
                self.binance_status_label.config(text="🟢 接続中", fg='#00ff00')
            else:
                self.binance_status_label.config(text="🔴 エラー", fg='#ff0000')
            
            # MEXC REST API
            mexc_url = "https://api.mexc.com/api/v3/ticker/bookTicker?symbol=SUIUSDT"
            mexc_resp = requests.get(mexc_url, timeout=2)
            if mexc_resp.status_code == 200:
                data = mexc_resp.json()
                new_mexc_price = (float(data['bidPrice']) + float(data['askPrice'])) / 2
                
                # 変動計算
                if self.prev_mexc_price != 0:
                    mexc_change = new_mexc_price - self.prev_mexc_price
                    change_color = '#00ff00' if mexc_change > 0 else '#ff0000' if mexc_change < 0 else '#cccccc'
                    self.mexc_change_label.config(text=f"{mexc_change:+.6f}", fg=change_color)
                
                self.prev_mexc_price = self.mexc_price
                self.mexc_price = new_mexc_price
                
                self.mexc_price_label.config(text=f"{self.mexc_price:.6f}")
                self.mexc_status_label.config(text="🟢 接続中", fg='#00ff00')
            else:
                self.mexc_status_label.config(text="🔴 エラー", fg='#ff0000')
            
            # スプレッド計算（内部用、表示はしない）
            self.spread = self.binance_price - self.mexc_price
            
            # 更新時刻を記録
            self.last_update_time = datetime.now().strftime("%H:%M:%S")
            self.update_time_label.config(text=f"最終更新: {self.last_update_time}")
            
        except Exception as e:
            self.add_log(f"価格更新エラー: {e}")
    
    def analyze_spread(self):
        """スプレッド分析（鞘取り判定）"""
        if self.binance_price == 0 or self.mexc_price == 0:
            return None, None
        
        # スプレッド計算
        spread_value = self.binance_price - self.mexc_price
        
        # デバッグ: スプレッド値を表示（5秒に1回）
        current_time = datetime.now()
        if not hasattr(self, 'last_spread_log') or (current_time - self.last_spread_log).total_seconds() > 5:
            self.add_log(f"📊 スプレッド監視: Binance={self.binance_price:.6f}, MEXC={self.mexc_price:.6f}, 差={spread_value:+.6f}, 閾値=±{self.min_spread_threshold}")
            self.last_spread_log = current_time
        
        # 閾値チェック
        if spread_value >= self.min_spread_threshold:
            self.add_log(f"🔥 LONG機会検出: スプレッド={spread_value:.6f} >= 閾値={self.min_spread_threshold}")
            return 'long', spread_value  # MEXC でロング
        elif spread_value <= -self.min_spread_threshold:
            self.add_log(f"🔥 SHORT機会検出: スプレッド={spread_value:.6f} <= 閾値={-self.min_spread_threshold}")
            return 'short', abs(spread_value)  # MEXC でショート
        
        return None, None
    
    def execute_arbitrage_trade(self, direction, spread):
        """鞘取りトレード実行（実際のブラウザ操作）"""
        if self.position_open:
            return False
        
        # クールダウン期間中はエントリーを見送り
        in_cooldown, remaining = self.is_in_cooldown()
        if in_cooldown:
            if remaining > 25:  # 25秒以上残っている場合のみログ出力（スパム防止）
                self.add_log(f"⏳ クールダウン中: あと{remaining:.0f}秒")
            return False
        
        # 実際のブラウザでエントリー実行
        self.add_log(f"🔥 【エントリー開始】 {direction.upper()}")
        self.add_log(f"   Edge ブラウザで取引実行中...")
        
        try:
            # 方向に応じてアクションを決定
            if direction == 'long':
                action = 'buy'  # ロング = 買い
            else:
                action = 'sell'  # ショート = 売り
            
            # Edgeブラウザで実際の取引実行（非同期で並列処理）
            future_edge = self.executor.submit(self.run_async_trade, action, "Edge", "5")
            results = future_edge.result(timeout=30)  # 30秒でタイムアウト
            success = results.get("Edge", False)
            
            if success:
                # エントリー成功
                self.position_open = True
                self.position_direction = direction
                self.entry_time = datetime.now()
                self.trade_count += 1
                
                entry_price = self.mexc_price
                binance_price = self.binance_price
                
                self.add_log(f"✅ 【エントリー成功】 {direction.upper()}")
                self.add_log(f"   MEXC価格: {entry_price:.6f} USDT")
                self.add_log(f"   BINANCE価格: {binance_price:.6f} USDT")
                self.add_log(f"   スプレッド: {spread:+.6f} USDT")
                self.add_log(f"   取引回数: #{self.trade_count}")
                
                # 簡単なP/L計算
                estimated_pnl = spread * 0.8
                self.total_pnl += estimated_pnl
                self.pnl_label.config(text=f"TOTAL P/L: {self.total_pnl:+.2f} USDT")
                
                return True
            else:
                self.add_log(f"❌ 【エントリー失敗】 {direction.upper()}")
                return False
                
        except Exception as e:
            self.add_log(f"❌ エントリーエラー: {e}")
            return False
    
    def check_exit_condition(self):
        """決済条件チェック"""
        if not self.position_open:
            return False
        
        # 5秒経過で強制決済（デモ用）
        if self.entry_time:
            hold_time = (datetime.now() - self.entry_time).total_seconds()
            if hold_time >= 5:
                return True
        
        # スプレッド消失チェック
        direction, spread = self.analyze_spread()
        if direction != self.position_direction or spread is None:
            return True
        
        return False
    
    def execute_exit(self):
        """決済実行（実際のブラウザ操作）"""
        if not self.position_open:
            return False
        
        hold_time = (datetime.now() - self.entry_time).total_seconds()
        
        self.add_log(f"💰 【イグジット開始】 {self.position_direction.upper()}")
        self.add_log(f"   Chrome ブラウザで決済実行中...")
        
        try:
            # 反対方向のアクションを決定
            if self.position_direction == 'long':
                action = 'sell'  # ロングポジションの決済 = 売り
            else:
                action = 'buy'   # ショートポジションの決済 = 買い
            
            # Chromeブラウザで実際の決済実行（非同期で並列処理）
            future_chrome = self.executor.submit(self.run_async_trade, action, "Chrome", "5")
            results = future_chrome.result(timeout=30)  # 30秒でタイムアウト
            success = results.get("Chrome", False)
            
            if success:
                # 決済成功
                exit_price = self.mexc_price
                binance_price = self.binance_price
                current_spread = binance_price - exit_price
                
                self.add_log(f"✅ 【イグジット成功】 {self.position_direction.upper()}")
                self.add_log(f"   MEXC価格: {exit_price:.6f} USDT")
                self.add_log(f"   BINANCE価格: {binance_price:.6f} USDT")
                self.add_log(f"   現在スプレッド: {current_spread:+.6f} USDT")
                self.add_log(f"   保持時間: {hold_time:.1f}秒")
                self.add_log(f"   ⏳ クールダウン開始: {self.cooldown_seconds}秒")
                self.add_log(f"   ────────────────────────")
                
                # クールダウンタイマー開始
                self.last_exit_time = datetime.now()
                
                self.position_open = False
                self.position_direction = None
                self.entry_time = None
                
                return True
            else:
                self.add_log(f"❌ 【イグジット失敗】 {self.position_direction.upper()}")
                return False
                
        except Exception as e:
            self.add_log(f"❌ イグジットエラー: {e}")
            return False
    
    def arbitrage_loop(self):
        """鞘取りメインループ"""
        while self.is_arbitrage_active:
            try:
                if self.position_open:
                    # ポジション保有中：決済条件チェック
                    if self.check_exit_condition():
                        # 高速モード: 新しいエントリー機会があれば同時実行
                        if self.fast_mode:
                            new_direction, new_spread = self.analyze_spread()
                            if new_direction and new_spread and not self.is_in_cooldown()[0]:
                                self.execute_fast_entry_exit_combo(new_direction, new_spread)
                            else:
                                self.execute_exit()
                        else:
                            self.execute_exit()
                else:
                    # ポジション未保有：エントリー機会を探す
                    direction, spread = self.analyze_spread()
                    if direction and spread:
                        self.add_log(f"⚡ エントリー実行開始: {direction}, スプレッド={spread:.6f}")
                        self.execute_arbitrage_trade(direction, spread)
                    # else:
                    #     # スプレッド機会なし（ログは5秒に1回のみ表示）
                    #     pass
                
                time.sleep(0.1)  # 100ms間隔でチェック
                
            except Exception as e:
                self.add_log(f"鞘取りエラー: {e}")
                time.sleep(1)
    
    def start_arbitrage(self):
        """鞘取り開始"""
        if not self.is_arbitrage_active:
            self.is_arbitrage_active = True
            self.arbitrage_thread = threading.Thread(target=self.arbitrage_loop, daemon=True)
            self.arbitrage_thread.start()
            self.add_log("🎯 鞘取り自動トレード開始")
    
    def stop_arbitrage(self):
        """鞘取り停止"""
        self.is_arbitrage_active = False
        if self.position_open:
            self.execute_exit()
        self.add_log("⏹️ 鞘取り自動トレード停止")
    
    def start_price_updates(self):
        """価格更新を開始（常時実行）"""
        if not self.is_price_updating:
            self.is_price_updating = True
            
            def price_update_loop():
                while self.is_price_updating:
                    self.update_prices()
                    time.sleep(0.5)  # 0.5秒間隔で更新（tickごと）
            
            self.price_update_thread = threading.Thread(target=price_update_loop, daemon=True)
            self.price_update_thread.start()
            self.add_log("価格更新を開始しました")
    
    def stop_price_updates(self):
        """価格更新を停止"""
        self.is_price_updating = False
        self.add_log("価格更新を停止しました")
    
    def start_monitoring(self):
        """監視開始（鞘取り開始）"""
        self.is_monitoring = True
        self.status = "鞘取り中..."
        self.status_label.config(text=f"STATUS: {self.status}")
        self.start_button.config(state=tk.DISABLED)
        self.stop_button.config(state=tk.NORMAL)
        
        # 価格更新を開始（まだ開始していない場合）
        self.start_price_updates()
        
        # ブラウザ接続を初期化（高速化のため）
        self.add_log("🔗 ブラウザ接続を初期化中...")
        try:
            if self.initialize_browser_connections():
                self.add_log("✅ ブラウザ接続初期化完了")
            else:
                self.add_log("⚠️ 一部ブラウザ接続に失敗（継続）")
        except Exception as e:
            self.add_log(f"⚠️ ブラウザ接続初期化エラー: {e}")
        
        # 鞘取り開始
        self.start_arbitrage()
        self.add_log("🚀 鞘取りボット開始しました！")
    
    def stop_monitoring(self):
        """監視停止（鞘取り停止）"""
        self.is_monitoring = False
        self.status = "待機中"
        self.status_label.config(text=f"STATUS: {self.status}")
        self.start_button.config(state=tk.NORMAL)
        self.stop_button.config(state=tk.DISABLED)
        
        # 鞘取り停止
        self.stop_arbitrage()
        self.add_log("🛑 鞘取りボット停止しました")
    
    def run(self):
        """GUIメインループ開始"""
        try:
            self.root.mainloop()
        finally:
            # スレッドプールをクリーンアップ
            self.executor.shutdown(wait=True)

def main():
    """メイン関数"""
    gui = TradingGUI()
    gui.run()

if __name__ == "__main__":
    # tkinter GUIを直接起動
    main()

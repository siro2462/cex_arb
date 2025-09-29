#!/usr/bin/env python3
"""
MEXC 自動取引ボット - 最低限実装
"""

import asyncio
from playwright.async_api import async_playwright
import psutil

# 成行買いボタンのセレクター（data-testid最優先）
BUY_BUTTON_SELECTORS = [
    "[data-testid='contract-trade-quick-open-long-btn']",  # 最確実（data-testid）
    "div.quickTrading_title__nNcBw:has-text('成行買い')",  # テキスト基準
    ".quickTrading_callBtn__9W79S .quickTrading_title__nNcBw",  # クラス組み合わせ
    "div:has-text('成行買い')",  # 汎用的
    "[class*='quickTrading_title']:has-text('成行買い')",  # フォールバック
]

# 成行売りボタンのセレクター（data-testid最優先）
SELL_BUTTON_SELECTORS = [
    "[data-testid='contract-trade-quick-open-short-btn']",  # 最確実（data-testid）
    "div.quickTrading_title__nNcBw:has-text('成行売り')",  # テキスト基準
    ".quickTrading_putBtn__KPHo7 .quickTrading_title__nNcBw",  # クラス組み合わせ
    "div:has-text('成行売り')",  # 汎用的
    "[class*='quickTrading_title']:has-text('成行売り')",  # フォールバック
]

# 数量入力欄のセレクター
AMOUNT_INPUT_SELECTORS = [
    ".quickTrading_sizeInput__1RFOS",  # 具体的なクラス名
    "input.ant-input.quickTrading_sizeInput__1RFOS",  # より具体的
    "input[placeholder*='数量']",  # プレースホルダーで検索
    ".quickTrading_inputWrapper__S6bIF input",  # 親要素から辿る
    "input[type='text'][placeholder='数量を入力してください']",  # 完全なプレースホルダー一致
]

async def input_amount(page, browser_name, amount="5"):
    """数量入力欄に値を入力
    
    Args:
        page: Playwrightのページオブジェクト
        browser_name: ブラウザ名（ログ用）
        amount: 入力する数量（文字列）
    
    Returns:
        bool: 入力成功時True、失敗時False
    """
    for selector in AMOUNT_INPUT_SELECTORS:
        try:
            # 入力欄が存在するかチェック
            element = await page.query_selector(selector)
            if element:
                # 表示されているかチェック
                is_visible = await element.is_visible()
                if is_visible:
                    # 既存の値をクリアしてから入力
                    await element.click()  # フォーカス
                    await element.fill("")  # クリア
                    await page.wait_for_timeout(100)  # クリア後少し待機
                    await element.type(amount, delay=50)  # 遅延入力で確実に
                    
                    # 入力値を確認
                    input_value = await element.input_value()
                    if input_value == amount:
                        print(f"[{browser_name}] 数量欄に「{amount}」を入力しました")
                        return True
                    else:
                        print(f"[{browser_name}] 入力値確認失敗: 期待「{amount}」実際「{input_value}」")
                        continue
            
        except Exception as e:
            print(f"[{browser_name}] 数量入力エラー ({selector}): {e}")
            continue
    
    print(f"[{browser_name}] 数量入力欄が見つかりませんでした")
    return False

async def click_trade_button(page, browser_name, action="buy", amount="5"):
    """数量を入力してから成行取引ボタンをクリック
    
    Args:
        page: Playwrightのページオブジェクト
        browser_name: ブラウザ名（ログ用）
        action: "buy" または "sell"
        amount: 入力する数量（文字列）
    
    Returns:
        bool: 実行成功時True、失敗時False
    """
    if action == "buy":
        selectors = BUY_BUTTON_SELECTORS
        action_text = "買い"
    elif action == "sell":
        selectors = SELL_BUTTON_SELECTORS
        action_text = "売り"
    else:
        print(f"[{browser_name}] 無効なアクション: {action}")
        return False
    
    # まず数量を入力
    amount_success = await input_amount(page, browser_name, amount)
    if not amount_success:
        print(f"[{browser_name}] 数量入力に失敗したため、取引を中止します")
        return False
    
    # 入力完了後、フォーカスを外す
    await page.keyboard.press('Tab')  # フォーカスを移動
    
    # ページの状態確認
    await page.wait_for_load_state('domcontentloaded')
    
    # 次に取引ボタンをクリック
    for selector in selectors:
        try:
            # ボタンが存在するかチェック
            element = await page.query_selector(selector)
            if element:
                # 表示されているかと有効かチェック
                is_visible = await element.is_visible()
                is_enabled = await element.is_enabled()
                if is_visible and is_enabled:
                    # 10回連打で確実に実行
                    await element.scroll_into_view_if_needed()
                    print(f"[{browser_name}] ボタン発見: {selector}")
                    
                    # 0.1秒間隔で10回連打
                    for i in range(10):
                        await element.click(force=True)
                        await page.wait_for_timeout(100)  # 0.1秒間隔
                    
                    print(f"[{browser_name}] 成行{action_text}ボタンを10回連打しました")
                    return True
                elif is_visible and not is_enabled:
                    print(f"[{browser_name}] ボタンが無効状態です ({selector})")
                    continue
                else:
                    print(f"[{browser_name}] ボタンが非表示です ({selector})")
            
        except Exception:
            continue
    
    print(f"[{browser_name}] 成行{action_text}ボタンが見つかりませんでした")
    return False


def find_browser_processes():
    """実行中のブラウザプロセスを探す"""
    browsers = []
    
    for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
        try:
            if proc.info['name'] in ['chrome.exe', 'msedge.exe']:
                cmdline = proc.info['cmdline'] or []
                
                # デバッグポートが開いているプロセスを探す
                for arg in cmdline:
                    if '--remote-debugging-port=' in arg:
                        port = arg.split('=')[1]
                        browser_type = 'Chrome' if 'chrome' in proc.info['name'] else 'Edge'
                        browsers.append((browser_type, f"http://localhost:{port}"))
                        break
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    
    return browsers

async def connect_to_existing_browser(playwright, browser_type, debug_url):
    """既存のブラウザに接続"""
    try:
        # IPv4を明示的に指定
        debug_url = debug_url.replace('localhost', '127.0.0.1')
        browser = await playwright.chromium.connect_over_cdp(debug_url)
        contexts = browser.contexts
        
        if contexts:
            # 最初のコンテキストの最初のページを使用
            pages = contexts[0].pages
            if pages:
                page = pages[0]
                print(f"[{browser_type}] アタッチしました")
                return browser, page
            else:
                # ページがない場合は新しいページを作成
                page = await contexts[0].new_page()
                print(f"[{browser_type}] アタッチしました")
                return browser, page
        else:
            return None, None
            
    except Exception as e:
        # デバッグ用：どんなエラーか表示
        print(f"[{browser_type}] 接続エラー詳細: {str(e)[:100]}")
        return None, None

async def execute_trade(action="buy", browser_types=None, amount="5"):
    """
    指定された取引アクションを実行する関数
    
    Args:
        action: "buy" または "sell"
        browser_types: 対象ブラウザリスト（None の場合は全て）
        amount: 入力する数量（文字列）
        
    Returns:
        dict: {browser_type: success_status} の形式で結果を返す
    """
    # 実行中のブラウザプロセスを探す
    browser_processes = find_browser_processes()
    
    if not browser_processes:
        # 標準ポートで試行
        browser_processes = [
            ('Chrome', 'http://localhost:9222'),
            ('Chrome', 'http://localhost:9224'),  # 別ポートも試行
            ('Edge', 'http://localhost:9223')
        ]
    
    async with async_playwright() as p:
        connected_browsers = []
        results = {}
        
        # 各ブラウザに接続（重複除去）
        seen_browsers = set()
        for browser_type, debug_url in browser_processes:
            if browser_type not in seen_browsers:
                # 指定されたブラウザタイプのみ処理（指定がない場合は全て）
                if browser_types is None or browser_type in browser_types:
                    browser, page = await connect_to_existing_browser(p, browser_type, debug_url)
                    if browser and page:
                        connected_browsers.append((browser_type, browser, page))
                    else:
                        print(f"[{browser_type}] アタッチに失敗しました")
                seen_browsers.add(browser_type)
        
        if not connected_browsers:
            print("接続できるブラウザがありませんでした")
            return {}
        
        # 各ブラウザで指定された取引ボタンをクリック
        for browser_type, browser, page in connected_browsers:
            try:
                success = await click_trade_button(page, browser_type, action, amount)
                results[browser_type] = success
                
            except Exception as e:
                print(f"[{browser_type}] エラー: {e}")
                results[browser_type] = False
        
        return results

async def run_trade(action="buy", browsers=None, amount="5"):
    """取引実行関数"""
    return await execute_trade(action, browsers, amount)

async def run_trade_fast(action="buy", browsers=None, amount="5"):
    """高速取引実行関数（接続キャッシュ済み前提）"""
    # ブラウザプロセス検索をスキップして、標準ポートで直接接続を試行
    standard_ports = {
        'Edge': 'http://localhost:9223',
        'Chrome': 'http://localhost:9222'
    }
    
    if not browsers:
        browsers = ['Chrome', 'Edge']
    
    async with async_playwright() as p:
        results = {}
        
        for browser_type in browsers:
            if browser_type in standard_ports:
                try:
                    debug_url = standard_ports[browser_type]
                    browser = await p.chromium.connect_over_cdp(debug_url)
                    
                    if browser.contexts:
                        page = browser.contexts[0].pages[0] if browser.contexts[0].pages else await browser.contexts[0].new_page()
                        success = await click_trade_button(page, browser_type, action, amount)
                        results[browser_type] = success
                    else:
                        results[browser_type] = False
                        
                except Exception:
                    results[browser_type] = False
        
        return results

async def main():
    """メイン処理"""
    results = await run_trade("sell", ["Edge"], "5")
    print("結果:", results)

if __name__ == "__main__":
    asyncio.run(main())
# MEXC鞘取りボット - テストガイド

## 📋 概要

モック画面を使用してPlaywrightボットをテストするための完全なテスト環境です。

## 🚀 クイックスタート

### 1. 依存関係のインストール
```bash
pip install -r requirements.txt
playwright install chromium
```

### 2. モックサーバーの起動
```bash
python mock_server.py
```
- サーバーが `http://localhost:8080` で起動します
- ブラウザが自動で開きます

### 3. テストの実行
```bash
python test_mock_bot.py
```

## 📱 モック画面の機能

### Account A (エントリー専用)
- **URL**: `http://localhost:8080/mock_mexc_account_a.html`
- **機能**:
  - ロング/ショートエントリー
  - リアルタイム価格表示
  - スプレッド監視
  - ポジション情報表示
  - 取引ログ

### Account B (エグジット専用)
- **URL**: `http://localhost:8080/mock_mexc_account_b.html`
- **機能**:
  - オープンポジション一覧
  - ポジション決済
  - PnL計算
  - Account Aとの同期
  - 一括決済機能

## 🧪 テスト項目

### 自動テストスイート
1. **価格監視テスト**: 価格の自動更新確認
2. **スプレッド検知テスト**: スプレッド値の変動確認
3. **セレクタ互換性テスト**: ボタンセレクタの動作確認
4. **ロングエントリーテスト**: ロングポジション建て
5. **ショートエントリーテスト**: ショートポジション建て
6. **ポジション決済テスト**: ポジション決済機能

### 手動テスト
1. **ブラウザで画面を開く**
2. **ボタンクリックの動作確認**
3. **価格更新の確認**
4. **ログ出力の確認**

## 🔧 カスタマイズ

### ポート変更
```bash
python mock_server.py --port 8081
```

### ヘッドレスモード無効
```bash
python test_mock_bot.py  # デフォルトでGUI表示
```

## 📊 テスト用JavaScript API

### Account A
```javascript
window.testLongClick()          // ロングエントリー
window.testShortClick()         // ショートエントリー
window.getCurrentPosition()     // 現在のポジション取得
window.getCurrentPrice()        // 現在価格取得
window.getSpread()             // スプレッド値取得
```

### Account B
```javascript
window.testClosePosition(id)    // 指定ポジション決済
window.testCloseAllPositions()  // 全ポジション決済
window.getPositions()          // 全ポジション取得
window.addTestPosition(dir, size) // テスト用ポジション追加
```

## 🎯 実際のボットテスト

### 1. ボット設定の更新
`arbitrage_bot.py`のURLを変更：
```python
# MEXCのURLをローカルに変更
await self.page.goto('http://localhost:8080/mock_mexc_account_a.html')
```

### 2. セレクタの確認
モック画面で使用されているセレクタ：
- ロング: `button:has-text("Long")` または `button:has-text("買入/做多")`
- ショート: `button:has-text("Short")` または `button:has-text("卖出/做空")`
- 決済: `button:has-text("Market Close")` または `button:has-text("平仓")`

### 3. テスト実行
```bash
python arbitrage_bot.py
```

## 📈 期待される動作

1. **価格監視**: 100ms間隔で価格が更新される
2. **スプレッド検知**: ランダムなスプレッド値が生成される
3. **エントリー**: ボタンクリックでポジションが建つ
4. **決済**: 決済ボタンでポジションが閉じる
5. **ログ**: 全ての操作がログに記録される

## ⚠️ 注意事項

1. **モックデータ**: 実際の市場データではありません
2. **テスト専用**: 実際の取引は行われません
3. **セレクタ**: 実際のMEXCとは異なる場合があります
4. **パフォーマンス**: 実際の環境とは異なる可能性があります

## 🐛 トラブルシューティング

### サーバーが起動しない
```bash
# ポートが使用中の場合
python mock_server.py --port 8081
```

### テストが失敗する
1. モックサーバーが起動しているか確認
2. ブラウザが正常に開くか確認
3. JavaScriptエラーがないか確認

### ボットが動作しない
1. セレクタが正しいか確認
2. ページの読み込みが完了しているか確認
3. JavaScript関数が利用可能か確認

## 📝 ログ例

```
2025-09-28 13:00:00,000 - INFO - テスト環境セットアップ完了
2025-09-28 13:00:01,000 - INFO - === ロングエントリーテスト開始 ===
2025-09-28 13:00:02,000 - INFO - ✅ ロングエントリー成功: 100 USDT at 1.8250
2025-09-28 13:00:03,000 - INFO - 📊 テスト結果サマリー
2025-09-28 13:00:04,000 - INFO - 🎉 全テスト通過！
```
